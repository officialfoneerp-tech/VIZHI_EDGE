/* VIZHI EDGE V2 — shared client runtime.
 *
 * Loaded on every page by base.html. Provides:
 *   VE.fmt      number / money / time formatting (one copy, not three)
 *   VE.api      fetch wrapper: CSRF, timeouts, never throws, checks res.ok
 *   VE.poll     interval polling that pauses while the tab is hidden
 *   VE.toast    transient messages
 *   VE.confirm  promise-based confirm modal (optional typed confirmation)
 *   VE.sheet    mobile bottom sheets
 *   VE.status   StatusCluster + safety banner, driven by /api/status
 *
 * Real data only: when a value is unknown this renders "—", never 0.
 */
(function () {
  'use strict';

  var VE = window.VE = window.VE || {};
  var DASH = '—';

  // ------------------------------------------------------------------
  // Helpers
  // ------------------------------------------------------------------
  VE.DASH = DASH;

  VE.esc = function (s) {
    if (s === null || s === undefined) return '';
    return String(s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  };

  VE.isNum = function (v) {
    return v !== null && v !== undefined && v !== '' && isFinite(Number(v));
  };

  /** CSS token as an rgb()/rgba() string, e.g. VE.color('profit', .1). */
  VE.color = function (name, alpha) {
    var ch = getComputedStyle(document.documentElement).getPropertyValue('--ve-' + name).trim();
    if (!ch) return '';
    return alpha === undefined ? 'rgb(' + ch + ')' : 'rgb(' + ch + ' / ' + alpha + ')';
  };

  /** Server timestamps are UTC but some arrive without an offset. */
  VE.parseUTC = function (s) {
    if (!s) return null;
    var str = String(s);
    if (!/[zZ]|[+-]\d\d:?\d\d$/.test(str)) str = str.replace(' ', 'T') + 'Z';
    var d = new Date(str);
    return isNaN(d.getTime()) ? null : d;
  };

  VE.csrf = function () {
    var m = document.querySelector('meta[name="csrf-token"]');
    return m ? m.getAttribute('content') : '';
  };

  // ------------------------------------------------------------------
  // Formatting
  // ------------------------------------------------------------------
  var fmt = VE.fmt = {};

  fmt.num = function (v, d) {
    if (!VE.isNum(v)) return DASH;
    d = d === undefined ? 2 : d;
    return Number(v).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
  };

  fmt.money = function (v, d) {
    if (!VE.isNum(v)) return DASH;
    var n = Number(v);
    return (n < 0 ? '-$' : '$') + fmt.num(Math.abs(n), d === undefined ? 2 : d);
  };

  /** Round to `d` places; -0 becomes 0 so "-$0.00" can never appear. */
  function roundTo(v, d) {
    var r = Number(Number(v).toFixed(d));
    return r === 0 ? 0 : r;
  }
  VE.roundTo = roundTo;

  /** +$1.23 / -$1.23; a value that rounds to zero is "$0.00". */
  fmt.signed = function (v, d) {
    if (!VE.isNum(v)) return DASH;
    d = d === undefined ? 2 : d;
    var n = roundTo(v, d);
    if (n === 0) return '$' + fmt.num(0, d);
    return (n > 0 ? '+$' : '-$') + fmt.num(Math.abs(n), d);
  };

  /** +1.2% / -1.2% (signed) or 1.2%; zero is "0.0%". */
  fmt.pct = function (v, d, signed) {
    if (!VE.isNum(v)) return DASH;
    d = d === undefined ? 1 : d;
    var n = roundTo(v, d);
    var s = fmt.num(Math.abs(n), d) + '%';
    if (n === 0 || signed === false) return (n < 0 ? '-' : '') + s;
    return (n > 0 ? '+' : '-') + s;
  };

  /** Prices: more decimals for cheaper coins. */
  fmt.price = function (v) {
    if (!VE.isNum(v)) return DASH;
    var n = Math.abs(Number(v));
    var d = n >= 1000 ? 2 : n >= 1 ? 4 : n >= 0.01 ? 5 : 8;
    return fmt.num(v, d);
  };

  fmt.duration = function (ms) {
    if (!VE.isNum(ms) || ms < 0) return DASH;
    var m = Math.floor(ms / 60000), h = Math.floor(m / 60), dd = Math.floor(h / 24);
    if (dd > 0) return dd + 'd ' + (h % 24) + 'h';
    if (h > 0) return h + 'h ' + (m % 60) + 'm';
    if (m > 0) return m + 'm';
    return Math.max(0, Math.floor(ms / 1000)) + 's';
  };

  /** Time since an ISO timestamp, e.g. "3h 12m". */
  fmt.age = function (iso) {
    var d = VE.parseUTC(iso);
    return d ? fmt.duration(Date.now() - d.getTime()) : DASH;
  };

  /** Local HH:MM:SS for an ISO timestamp or Date. */
  fmt.time = function (v) {
    var d = v instanceof Date ? v : VE.parseUTC(v);
    if (!d) return DASH;
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
  };

  /** Local "Mon 14:05" style for activity feeds. */
  fmt.stamp = function (v) {
    var d = v instanceof Date ? v : VE.parseUTC(v);
    if (!d) return DASH;
    var today = new Date();
    var sameDay = d.toDateString() === today.toDateString();
    var t = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
    return sameDay ? t : d.toLocaleDateString([], { month: 'short', day: 'numeric' }) + ' ' + t;
  };

  /** Tailwind text class for a signed value. */
  VE.tone = function (v, d) {
    if (!VE.isNum(v)) return 'text-fg';
    var n = roundTo(v, d === undefined ? 2 : d);   // colour what is displayed
    return n === 0 ? 'text-fg' : n > 0 ? 'text-profit' : 'text-loss';
  };

  // ------------------------------------------------------------------
  // API — never throws. Resolves {ok, status, data, error}.
  // ------------------------------------------------------------------
  function request(method, url, body, opts) {
    opts = opts || {};
    var ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    var timer = ctrl ? setTimeout(function () { ctrl.abort(); }, opts.timeout || 20000) : null;
    var init = {
      method: method,
      credentials: 'same-origin',
      headers: { 'Accept': 'application/json' },
      signal: ctrl ? ctrl.signal : undefined,
    };
    if (method !== 'GET') {
      init.headers['X-CSRFToken'] = VE.csrf();
      if (body !== undefined) {
        init.headers['Content-Type'] = 'application/json';
        init.body = JSON.stringify(body);
      }
    }
    return fetch(url, init).then(function (res) {
      return res.text().then(function (text) {
        var data = null;
        try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
        var ok = res.ok && !(data && data.success === false);
        var error = ok ? null : ((data && (data.error || data.message)) || ('Request failed (' + res.status + ')'));
        if (res.status === 401) error = 'Your session has ended. Sign in again.';
        if (res.status === 402) error = 'An active subscription is required.';
        if (res.status === 403) error = 'Not allowed for this account.';
        return { ok: ok, status: res.status, data: data, error: error, headers: res.headers };
      });
    }).catch(function (e) {
      var aborted = e && e.name === 'AbortError';
      return { ok: false, status: 0, data: null, error: aborted ? 'Request timed out.' : 'Network error.' };
    }).then(function (r) {
      if (timer) clearTimeout(timer);
      return r;
    });
  }

  VE.api = {
    get: function (url, opts) { return request('GET', url, undefined, opts); },
    post: function (url, body, opts) { return request('POST', url, body === undefined ? {} : body, opts); },
  };

  // ------------------------------------------------------------------
  // Polling — one timer per task, paused while the tab is hidden so a
  // background tab does not keep hitting the exchange-backed endpoints.
  // ------------------------------------------------------------------
  VE.poll = function (fn, ms, opts) {
    opts = opts || {};
    var timer = null, running = false, stopped = false;
    function tick() {
      if (stopped || running) return;
      if (document.hidden) return;
      running = true;
      Promise.resolve().then(fn).catch(function (e) { console.debug('poll task failed', e); })
        .then(function () { running = false; });
    }
    function start() { if (!timer) timer = setInterval(tick, ms); }
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) tick();
    });
    if (opts.immediate !== false) tick();
    start();
    return {
      now: tick,
      stop: function () { stopped = true; clearInterval(timer); timer = null; },
    };
  };

  // ------------------------------------------------------------------
  // Toasts
  // ------------------------------------------------------------------
  var TOAST_ICON = { success: 'check_circle', warn: 'warning', error: 'error', info: 'info' };
  var TOAST_TONE = { success: 'text-profit', warn: 'text-warn', error: 'text-loss', info: 'text-fg-muted' };
  VE.toast = function (msg, kind) {
    kind = kind || 'info';
    var holder = document.getElementById('veToasts');
    if (!holder) return;
    var el = document.createElement('div');
    el.className = 've-toast ' + ({ success: 'is-success', warn: 'is-warn', error: 'is-error' }[kind] || '');
    el.setAttribute('role', kind === 'error' ? 'alert' : 'status');
    el.innerHTML = '<span class="material-symbols-outlined text-[16px] ' + TOAST_TONE[kind] + '" aria-hidden="true">' +
      TOAST_ICON[kind] + '</span><span class="min-w-0 break-words">' + VE.esc(msg) + '</span>';
    holder.appendChild(el);
    requestAnimationFrame(function () { el.classList.add('is-shown'); });
    setTimeout(function () {
      el.classList.remove('is-shown');
      setTimeout(function () { el.remove(); }, 200);
    }, kind === 'error' ? 7000 : 4200);
  };

  // ------------------------------------------------------------------
  // Confirm modal. Resolves true/false.
  //   VE.confirm({title, body, confirmText, tone:'danger'|'primary',
  //               typed:'CONFIRM', typedLabel:'Type CONFIRM'})
  // `body` is plain text (escaped); pass bodyHtml for trusted markup.
  // ------------------------------------------------------------------
  VE.confirm = function (o) {
    o = o || {};
    return new Promise(function (resolve) {
      var backdrop = document.getElementById('globalModalBackdrop');
      var modal = document.getElementById('globalModal');
      if (!modal || !backdrop) { resolve(window.confirm(o.body || o.title || 'Are you sure?')); return; }
      var btnOk = document.getElementById('globalModalConfirm');
      var btnNo = document.getElementById('globalModalCancel');
      var typedWrap = document.getElementById('globalModalTyped');
      var input = document.getElementById('globalModalInput');

      document.getElementById('globalModalTitle').textContent = o.title || 'Confirm action';
      document.getElementById('globalModalBody').innerHTML = o.bodyHtml || VE.esc(o.body || '');
      btnOk.textContent = o.confirmText || 'Confirm';
      btnOk.className = 've-btn ' + (o.tone === 'primary' ? 've-btn-primary' : 've-btn-danger');

      if (o.typed) {
        typedWrap.style.display = '';
        typedWrap.querySelector('label').textContent = o.typedLabel || ('Type ' + o.typed + ' to confirm');
        input.value = '';
        btnOk.disabled = true;
        input.oninput = function () { btnOk.disabled = input.value.trim() !== o.typed; };
      } else {
        typedWrap.style.display = 'none';
        btnOk.disabled = false;
        input.oninput = null;
      }

      var last = document.activeElement;
      function done(v) {
        backdrop.style.display = 'none';
        modal.style.display = 'none';
        document.removeEventListener('keydown', onKey);
        if (last && last.focus) last.focus();
        resolve(v);
      }
      function onKey(e) { if (e.key === 'Escape') done(false); }
      btnOk.onclick = function () { done(true); };
      btnNo.onclick = function () { done(false); };
      backdrop.onclick = function () { done(false); };
      document.addEventListener('keydown', onKey);

      backdrop.style.display = 'block';
      modal.style.display = 'block';
      (o.typed ? input : btnNo).focus();
    });
  };

  // Legacy entry point still called by older page scripts.
  window.showConfirmModal = function (title, body, confirmText, onConfirm) {
    VE.confirm({ title: title, bodyHtml: body, confirmText: confirmText })
      .then(function (ok) { if (ok && onConfirm) onConfirm(); });
  };

  // ------------------------------------------------------------------
  // Bottom sheets
  // ------------------------------------------------------------------
  VE.sheet = {
    open: function (id) {
      var s = document.getElementById(id);
      var b = document.querySelector('[data-sheet-backdrop="' + id + '"]');
      if (!s) return;
      s.classList.add('is-open'); s.setAttribute('aria-hidden', 'false');
      if (b) b.classList.add('is-open');
      document.documentElement.style.overflow = 'hidden';
    },
    close: function (id) {
      var s = document.getElementById(id);
      var b = document.querySelector('[data-sheet-backdrop="' + id + '"]');
      if (!s) return;
      s.classList.remove('is-open'); s.setAttribute('aria-hidden', 'true');
      if (b) b.classList.remove('is-open');
      document.documentElement.style.overflow = '';
    },
  };
  document.addEventListener('click', function (e) {
    var t = e.target.closest('[data-sheet-close],[data-sheet-backdrop]');
    if (t) VE.sheet.close(t.getAttribute('data-sheet-close') || t.getAttribute('data-sheet-backdrop'));
  });
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    document.querySelectorAll('.ve-sheet.is-open').forEach(function (s) { VE.sheet.close(s.id); });
  });

  // ------------------------------------------------------------------
  // UI snippets for page scripts (HTML strings)
  // ------------------------------------------------------------------
  // Full class names, never concatenated: Tailwind only keeps classes it can
  // find literally in the source.
  var PILL = {
    neutral: 've-pill-neutral', fg: 've-pill-fg', profit: 've-pill-profit', loss: 've-pill-loss',
    warn: 've-pill-warn', 'warn-solid': 've-pill-warn-solid', paper: 've-pill-paper',
  };
  VE.ui = {
    icon: function (name, cls) {
      return '<span class="material-symbols-outlined ' + (cls || '') + '" aria-hidden="true">' + name + '</span>';
    },
    skel: function (w, h) {
      return '<span class="ve-skel ' + (w || 'w-16') + ' ' + (h || 'h-4') + '" aria-hidden="true"></span>';
    },
    skelRows: function (n) {
      var out = '';
      for (var i = 0; i < (n || 3); i++) out += '<div class="py-1.5">' + VE.ui.skel('w-full', 'h-4') + '</div>';
      return '<div class="p-3" aria-busy="true">' + out + '</div>';
    },
    empty: function (text, icon) {
      return '<div class="ve-state" data-state="empty">' + (icon ? VE.ui.icon(icon) : '') + '<span>' + VE.esc(text) + '</span></div>';
    },
    /** Error block with a retry button; retry calls window[fnName](). */
    error: function (text, retryFn) {
      return '<div class="ve-state" data-state="error">' + VE.ui.icon('error', 'text-loss') +
        '<span>' + VE.esc(text || 'Could not load.') + '</span>' +
        (retryFn ? '<button type="button" class="ve-btn ve-btn-ghost" data-retry="' + VE.esc(retryFn) + '">Retry</button>' : '') +
        '</div>';
    },
    pill: function (text, variant, o) {
      o = o || {};
      var dot = o.dot ? '<span class="ve-dot ' + o.dot + (o.pulse ? ' ve-dot-pulse' : '') + '"></span>' : '';
      return '<span class="ve-pill ' + (PILL[variant] || PILL.neutral) + '"' +
        (o.title ? ' title="' + VE.esc(o.title) + '"' : '') + '>' + dot + VE.esc(text) + '</span>';
    },
    paperTag: function () { return VE.ui.pill('Paper', 'paper'); },
  };
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-retry]');
    if (!b) return;
    var fn = window[b.getAttribute('data-retry')];
    if (typeof fn === 'function') fn();
  });

  /** Set text and flash the cell when the value actually changes. */
  VE.setText = function (el, text, cls) {
    if (typeof el === 'string') el = document.getElementById(el);
    if (!el) return;
    var changed = el.textContent !== text && el.dataset.loaded === '1';
    el.textContent = text;
    el.dataset.loaded = '1';
    if (cls !== undefined) el.dataset.tone = cls;
    if (cls !== undefined) {
      el.classList.remove('text-profit', 'text-loss', 'text-fg', 'text-fg-muted', 'text-warn', 'text-paper');
      if (cls) el.classList.add(cls);
    }
    if (changed) {
      el.classList.remove('ve-flash'); void el.offsetWidth; el.classList.add('ve-flash');
    }
  };

  // ------------------------------------------------------------------
  // Status — StatusCluster, mobile headline pill, safety banner.
  // Single /api/status poll per page; pages subscribe instead of polling
  // it again:  VE.status.on(function (data, derived) { ... })
  // ------------------------------------------------------------------
  var STALE_S = 180;   // same threshold the old dashboard used
  var SLOW_S = 60;

  var status = VE.status = {
    data: null, derived: null, updatedAt: null, failures: 0, disabled: false,
    listeners: [],
    on: function (fn) {
      status.listeners.push(fn);
      if (status.data) fn(status.data, status.derived);
    },
    refresh: function () { return load(); },
  };

  function derive(d) {
    var safe = String(d.health_status || '').toUpperCase() === 'SAFE';
    var mode = d.paper_mode ? 'PAPER' : (d.dry_run ? 'DRY_RUN' : 'LIVE');
    var runtime = d.runtime || {};
    var state = runtime.state || 'HEARTBEAT_MISSING';
    var available = ['RUNNING', 'PAPER_RUNNING', 'WAITING_SIGNAL', 'WAITING_MARKET_FILTER'];
    var run = d.platform_status === 'paused' ? 'PLATFORM_PAUSED'
      : available.indexOf(state) >= 0 ? 'RUNNING' : state;
    var last = VE.parseUTC(runtime.heartbeat);
    var ageS = last ? Math.round((Date.now() - last.getTime()) / 1000) : null;
    var hb = state === 'STALE' ? 'STALE' : state.indexOf('HEARTBEAT_') === 0 ? 'NONE'
      : ageS === null ? 'NONE' : ageS > SLOW_S ? 'SLOW' : 'OK';
    var headline = safe ? 'SAFE' : run === 'RUNNING' && mode === 'DRY_RUN' ? 'DRY_RUN' : run;
    return { safe: safe, mode: mode, run: run, lastCycle: last, ageS: ageS, hb: hb, headline: headline,
             runLabel: runtime.label, reason: d.safe_mode_reason || null };
  }

  function modePill(x) {
    if (x.mode === 'PAPER') return VE.ui.pill('Paper', 'paper', { title: 'Simulated fills — no orders reach the exchange' });
    if (x.mode === 'DRY_RUN') return VE.ui.pill('Dry run', 'neutral', { title: 'Real mode, but dry_run is on: the engine simulates orders' });
    return VE.ui.pill('Live', 'fg', { dot: 'bg-loss', title: 'Real money: orders are sent to your exchange account' });
  }
  function healthPill(x) {
    if (x.safe) return VE.ui.pill('Safe', 'warn-solid', { title: 'Safety gate active: ' + (x.reason || 'review needed') });
    return VE.ui.pill('Ready', 'profit', { title: 'Health check: READY' });
  }
  function runPill(x) {
    if (x.run === 'PLATFORM_PAUSED') return VE.ui.pill('Platform paused', 'warn', { title: 'Trading is paused platform-wide by the administrator' });
    if (x.run === 'RUNNING') return VE.ui.pill('Running', 'fg', { dot: 'bg-profit', pulse: true, title: 'Your bot is enabled' });
    if (x.run === 'STOPPED') return VE.ui.pill('Stopped', 'neutral', { dot: 'bg-fg-faint' });
    if (x.run === 'STALE') return VE.ui.pill('Stale', 'warn', { title: x.runLabel });
    if (x.run.indexOf('HEARTBEAT_') === 0) return VE.ui.pill('Unverified', 'warn', { title: x.runLabel });
    return VE.ui.pill('Blocked', 'warn', { title: x.runLabel });
  }
  function hbText(x) {
    if (x.ageS === null) return 'No scan yet';
    return 'Scan ' + fmt.duration(x.ageS * 1000) + (x.hb === 'STALE' ? ' · stale' : '');
  }
  function hbInner(x) {
    var variant = x.hb === 'STALE' ? 'loss' : x.hb === 'SLOW' ? 'warn' : 'neutral';
    var title = x.lastCycle ? 'Last engine heartbeat: ' + x.lastCycle.toLocaleString() : 'Engine heartbeat unavailable';
    return VE.ui.pill(hbText(x), variant, { title: title });
  }
  function hbPill(x) { return '<span data-status-hb>' + hbInner(x) + '</span>'; }
  function headlinePill(x) {
    switch (x.headline) {
      case 'SAFE': return healthPill(x);
      case 'PLATFORM_PAUSED':
      case 'STOPPED': return runPill(x);
      case 'STALE': return VE.ui.pill('Stale', 'loss', { title: hbText(x) });
      case 'DRY_RUN': return runPill(x);
      default: return runPill(x);
    }
  }

  function renderCluster() {
    var x = status.derived;
    document.querySelectorAll('[data-status-cluster]').forEach(function (el) {
      el.innerHTML = x ? modePill(x) + healthPill(x) + runPill(x) + hbPill(x)
        : VE.ui.pill(status.failures ? 'Status unavailable' : 'Loading', status.failures ? 'loss' : 'neutral');
    });
    document.querySelectorAll('[data-status-headline]').forEach(function (el) {
      el.innerHTML = x ? modePill(x) + headlinePill(x)
        : VE.ui.pill(status.failures ? 'Offline' : 'Loading', status.failures ? 'loss' : 'neutral');
    });
    document.querySelectorAll('[data-status-detail]').forEach(function (el) {
      if (!x) { el.innerHTML = ''; return; }
      var d = status.data;
      el.innerHTML =
        '<div class="ve-kv"><dt>Mode</dt><dd>' + (x.mode === 'DRY_RUN' ? 'Dry run' : x.mode === 'PAPER' ? 'Paper' : 'Live') + '</dd></div>' +
        '<div class="ve-kv"><dt>Health</dt><dd class="' + (x.safe ? 'text-warn' : '') + '">' + (x.safe ? 'SAFE' : 'READY') + '</dd></div>' +
        (x.safe ? '<div class="ve-kv"><dt>Reason</dt><dd class="whitespace-normal">' + VE.esc(x.reason || 'Review needed') + '</dd></div>' : '') +
        '<div class="ve-kv"><dt>Your bot</dt><dd>' + (d.status === 'running' ? 'Enabled' : 'Stopped') + '</dd></div>' +
        '<div class="ve-kv"><dt>Platform</dt><dd class="' + (x.run === 'PLATFORM_PAUSED' ? 'text-warn' : '') + '">' + (x.run === 'PLATFORM_PAUSED' ? 'Paused by admin' : 'Active') + '</dd></div>' +
        '<div class="ve-kv"><dt>Last scan</dt><dd data-status-hb-text>' + (x.lastCycle ? fmt.time(x.lastCycle) + ' (' + fmt.duration(x.ageS * 1000) + ' ago)' : 'No scan yet') + '</dd></div>';
    });
  }

  function bannerItem(tone, iconName, html, link) {
    var toneCls = tone === 'loss' ? 'text-loss bg-loss/10' : 'text-warn bg-warn/10';
    return '<div class="flex items-center gap-2 px-4 lg:px-6 min-h-9 py-1.5 text-ui-sm ' + toneCls + '">' +
      VE.ui.icon(iconName, 'text-[16px] shrink-0') + '<span class="min-w-0 flex-1">' + html + '</span>' +
      (link ? '<a href="' + link.href + '" class="shrink-0 underline underline-offset-2 hover:no-underline">' + VE.esc(link.text) + '</a>' : '') +
      '</div>';
  }

  function renderBanner() {
    var el = document.getElementById('veBanner');
    if (!el) return;
    var x = status.derived;
    if (!x) { el.innerHTML = ''; return; }
    var out = '';
    if (x.safe) {
      out += bannerItem('warn', 'shield',
        '<b class="font-semibold">Safety gate active</b> — ' + VE.esc(String(x.reason || 'review needed').replace(/[.\s]+$/, '')) + '.',
        { href: '/mybot', text: 'Review' });
    }
    if (x.run === 'PLATFORM_PAUSED') {
      out += bannerItem('warn', 'pause_circle', 'Trading is paused platform-wide by the administrator.');
    }
    if (x.hb === 'STALE') {
      out += bannerItem('loss', 'heart_broken',
        'Engine heartbeat is stale — last scan ' + fmt.duration(x.ageS * 1000) + ' ago.');
    }
    el.innerHTML = out;
  }

  function tickHeartbeat() {
    if (!status.data) return;
    var before = status.derived;
    status.derived = derive(status.data);
    var x = status.derived;
    var changed = !before || before.hb !== x.hb || before.headline !== x.headline;
    if (changed) { renderCluster(); renderBanner(); return; }
    document.querySelectorAll('[data-status-hb]').forEach(function (el) { el.innerHTML = hbInner(x); });
    document.querySelectorAll('[data-status-hb-text]').forEach(function (el) {
      el.textContent = x.lastCycle ? fmt.time(x.lastCycle) + ' (' + fmt.duration(x.ageS * 1000) + ' ago)' : 'No scan yet';
    });
  }

  function load() {
    if (status.disabled) return Promise.resolve();
    return VE.api.get('/api/status', { timeout: 12000 }).then(function (r) {
      if (r.status === 401 || r.status === 402 || r.status === 403) {
        // No trading surface for this account (no subscription / signed out):
        // show nothing rather than a state we can't vouch for.
        status.disabled = true;
        document.querySelectorAll('[data-status-cluster],[data-status-headline]').forEach(function (el) { el.innerHTML = ''; });
        return;
      }
      if (!r.ok || !r.data || r.data.error) {
        status.failures += 1;
        if (status.failures >= 2 || !status.data) { status.data = null; status.derived = null; }
        renderCluster(); renderBanner();
        return;
      }
      status.failures = 0;
      status.data = r.data;
      status.derived = derive(r.data);
      status.updatedAt = new Date();
      renderCluster(); renderBanner();
      status.listeners.forEach(function (fn) {
        try { fn(status.data, status.derived); } catch (e) { console.error('status listener failed', e); }
      });
    });
  }

  document.addEventListener('DOMContentLoaded', function () {
    if (!document.querySelector('[data-status-cluster],[data-status-headline],#veBanner')) return;
    renderCluster();
    VE.poll(load, 10000);
    setInterval(tickHeartbeat, 1000);
  });
})();
