import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';

// Free Pi provider for headless pi runs.
//
// The model list comes from the Free Pi server (`GET /client-version`), which
// labels each model with an access class: `free_unlimited`, `free` (spends the
// daily allowance) or `premium_only` (purchased credits). This extension has a
// STRICT allowlist: only the three named ids below, and only when the live
// catalog labels that id `free_unlimited` and not unavailable, are registered.
// Any other id -- including another free_unlimited, a free credit-spending
// model, a premium model or a legacy alias -- is rejected. There is no
// automatic paid fallback.
//
// The session id is STABLE: Free Pi counts one concurrent session per id, and
// a fresh uuid per process (the previous behaviour) filled the account's four
// slots after four attempts and then failed with `concurrent_session`.
export const PREFERRED = ['glm-5.3-flash', 'deepseek-v4.1-flash', 'particle'];
const ALLOWED = new Set(PREFERRED);

const CONTEXT = {
  'glm-5.3-flash': 1048576,
  'deepseek-v4.1-flash': 1048576,
  particle: 262144,
};
const MAX_OUTPUT = 32768;

function sessionFile() {
  const dir = process.env.FREEPI_AGENT_DIR
    || path.join(process.env.HOME || os.homedir(), '.free-pi', 'agent');
  fs.mkdirSync(dir, { recursive: true });
  return path.join(dir, 'vizhi-audit-session');
}

export function stableSessionId() {
  if (process.env.FREEPI_SESSION_ID) return process.env.FREEPI_SESSION_ID;
  const file = sessionFile();
  try {
    const existing = fs.readFileSync(file, 'utf8').trim();
    if (existing) return existing;
  } catch { /* create below */ }
  const id = crypto.randomUUID();
  fs.writeFileSync(file, id + '\n', { mode: 0o600 });
  return id;
}

async function catalog(base, token) {
  const url = `${base.replace(/\/+$/, '')}/client-version`;
  // Two attempts: a single transient failure must not kill the run, but a
  // persistent failure must (we never guess a model id).
  for (let i = 0; i < 2; i += 1) {
    try {
      const res = await fetch(url, {
        headers: {
          authorization: `Bearer ${token}`,
          'x-client-version': process.env.FREEPI_CLIENT_VERSION || '0.6.30',
          'x-freepi-cost-exp': '1',
        },
        signal: AbortSignal.timeout(8000),
      });
      if (res.ok) {
        const json = await res.json();
        if (Array.isArray(json.models)) return json.models;
      }
    } catch { /* retry once */ }
  }
  return null;
}

export function pickModels(models, only = null) {
  const free = (models || []).filter(
    (m) => m && m.access === 'free_unlimited' && !m.unavailable
      && ALLOWED.has(m.id),
  );
  const byId = new Map(free.map((m) => [m.id, m]));
  const ordered = [];
  for (const id of PREFERRED) {
    if (byId.has(id)) ordered.push(byId.get(id));
  }
  if (only) {
    return ALLOWED.has(only) ? ordered.filter((m) => m.id === only) : [];
  }
  return ordered;
}

export default async function (pi) {
  const credPath = process.env.FREEPI_CREDENTIALS
    || path.join(process.env.HOME || os.homedir(), '.free-pi', 'agent',
                 'credentials.json');
  const token = JSON.parse(fs.readFileSync(credPath, 'utf8')).token;
  const base = (process.env.FREEPI_BASE_URL || 'https://api.freepi.ai')
    .replace(/\/+$/, '');
  const wanted = process.env.FREEPI_MODEL || null;
  if (wanted && !ALLOWED.has(wanted)) {
    throw new Error(
      `refusing non-allowlisted model ${wanted}; allowed free_unlimited ids: `
      + PREFERRED.join(', '),
    );
  }
  const serverModels = await catalog(base, token);
  const models = pickModels(serverModels, wanted);
  if (models.length === 0) {
    // No verified free-unlimited model: refuse to register anything rather
    // than fall through to a credit model.
    throw new Error(
      'no free_unlimited model available from /client-version'
      + (wanted ? ` (wanted ${wanted})` : ''),
    );
  }
  const sessionId = stableSessionId();
  const clientVersion = process.env.FREEPI_CLIENT_VERSION || '0.6.30';
  pi.registerProvider('free-pi', {
    name: 'free-pi',
    baseUrl: `${base}/v1`,
    apiKey: token,
    api: 'openai-completions',
    headers: {
      'x-session-id': sessionId,
      'x-client-version': clientVersion,
    },
    models: models.map((m) => ({
      id: m.id,
      name: m.display_name || m.name || m.id,
      reasoning: true,
      compat: { supportsDeveloperRole: false },
      input: ['text'],
      cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
      contextWindow: CONTEXT[m.id] || 262144,
      maxTokens: MAX_OUTPUT,
    })),
  });
}
