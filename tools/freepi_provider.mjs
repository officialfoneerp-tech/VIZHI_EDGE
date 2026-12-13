import fs from 'node:fs';
import crypto from 'node:crypto';

// Free Pi provider for headless pi runs. The token stays in the user's
// credentials file; nothing is printed or committed.
export default function (pi) {
  const path = process.env.FREEPI_CREDENTIALS
    || `${process.env.HOME}/.free-pi/agent/credentials.json`;
  const token = JSON.parse(fs.readFileSync(path, 'utf8')).token;
  const model = process.env.FREEPI_MODEL || 'deepseek/deepseek-v4-flash';
  const base = process.env.FREEPI_BASE_URL || 'https://api.freepi.ai';
  const id = model.includes('/') ? model : `deepseek/${model}`;
  pi.registerProvider('free-pi', {
    name: 'free-pi',
    baseUrl: `${base.replace(/\/+$/, '')}/v1`,
    apiKey: token,
    api: 'openai-completions',
    headers: {
      'x-session-id': crypto.randomUUID(),
      'x-client-version': '0.6.30',
    },
    models: [{
      id,
      name: id,
      reasoning: true,
      compat: { supportsDeveloperRole: false },
      input: ['text'],
      cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
      contextWindow: 420000,
      maxTokens: 32768,
    }],
  });
}
