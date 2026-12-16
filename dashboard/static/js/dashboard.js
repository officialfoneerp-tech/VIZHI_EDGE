/* VIZHI EDGE V2 — Dashboard.
 *
 * One responsive page; data comes only from endpoints that already exist:
 *   /api/status        (via VE.status — polled once by ve-core.js)
 *   /api/my_bot        readiness, blockers, balance, bot on/off   (POST: start/stop)
 *   /api/trades        REAL open positions + trades closed today (by exit time)
 *   /api/resting_orders this account's live resting entry orders (PENDING)
 *   /api/my_paper      the PAPER track (equity, open book, curve, recent)
 *   /api/signals       this account's latest signals
 *   /api/daily_report  real daily P&L        (real mode only)
 *   /api/full_report   real lifetime stats   (real mode only)
 *   /api/pair_breakdown real P&L by pair     (real mode only)
 *   /api/ticker        market pulse
 *   /api/margin_status why live entries are paused by the margin budget (banner)
 *   /api/my_close_all  emergency close (POST)
 *
 * Real and paper money are never mixed: the mode decides which source feeds
 * every card, and paper cards carry a PAPER tag. Unknown values render "—".
 */
(function () {
  'use strict';

  var fmt = VE.fmt, esc = VE.esc, isNum = VE.isNum, ui = VE.ui, DASH = VE.DASH;
  var $ = function (id) { return document.getElementById(id); };
  var LG = window.matchMedia('(min-width: 1024px)');

  var S = {
    status: null, x: null, paper: null,
    bot: null, botAt: null, botErr: null,
    trades: null, tradesAt: null, tradesErr: null,
    ord: null, ordAt: null, ordErr: null, ordMargin: null, ordMarginErr: null,
    margin: null,
    pap: null, papAt: null, papErr: null,
    sig: null, sigAt: null, sigErr: null,
    daily: null, dailyAt: null, dailyErr: null,
    report: null, pairs: null, perfAt: null, perfErr: null,
    ticker: null, tickerAt: null, tickerErr: null,
    events: [], range: 30, actAll: false, busy: false,
    refSymbol: null, tvLoaded: false,
  };
  var polls = {};
  var eqChart = null, eqChartKind = null;

  // ------------------------------------------------------------------ utils
  function meta(el, at, err) {
    el = typeof el === 'string' ? $(el) : el;
    if (!el) return;
    el.classList.remove('text-warn', 'text-fg-faint');
    if (err && at) { el.textContent = 'stale · ' + fmt.time(at); el.classList.add('text-warn'); el.title = err; }
    else if (err) { el.textContent = ''; el.title = ''; }
    else if (at) { el.textContent = 'as of ' + fmt.time(at); el.classList.add('text-fg-faint'); el.title = ''; }
  }
  function setHTML(id, html) { var el = $(id); if (el) el.innerHTML = html; }
  function show(id, on) { var el = $(id); if (el) el.classList.toggle('hidden', !on); }
  function sideHTML(side) {
    var s = String(side || '').toUpperCase();
    return '<span class="font-mono text-ui-xs font-semibold ' + (s === 'SHORT' ? 'text-loss' : 'text-profit') + '">' + esc(s || DASH) + '</span>';
  }
  function signedHTML(v, extraCls) {
    return '<span class="' + VE.tone(v) + ' ' + (extraCls || '') + '">' + fmt.signed(v) + '</span>';
  }
  function reasonHTML(r) {
    if (!r) return '<span class="text-fg-faint">' + DASH + '</span>';
    var cls = /profit|trail/i.test(r) ? 'text-profit' : /stop/i.test(r) ? 'text-loss' : 'text-fg-muted';
    return '<span class="font-sans text-ui-xs ' + cls + '">' + esc(r) + '</span>';
  }
  /** Why a signal was not taken, in plain words. Subscribers never receive
   *  the raw engine code; for an admin it is kept as a tooltip. */
  function sigReasonHTML(s, cls) {
    var text = s.rejection_text || '';
    if (!text) return '';
    var title = s.rejection_reason ? ' title="' + esc(s.rejection_reason) + '"' : '';
    return '<span class="' + cls + '"' + title + '>' + esc(text) + '</span>';
  }
  function strategyLabel() {
    if (!S.bot || !S.bot.strategies) return '';
    var key = S.bot.strategy_mode;
    for (var i = 0; i < S.bot.strategies.length; i++) {
      if (S.bot.strategies[i].key === key) return S.bot.strategies[i].label;
    }
    return key || '';
  }
  function modePill() {
    if (!S.x) return '';
    if (S.x.mode === 'PAPER') return ui.pill('Paper', 'paper');
    if (S.x.mode === 'DRY_RUN') return ui.pill('Dry run', 'neutral', { title: 'dry_run is on: the engine simulates orders' });
    return ui.pill('Live', 'fg', { dot: 'bg-loss', title: 'Real money' });
  }
  function onAuthFail(r) {
    if (r && r.status === 401) { window.location.href = '/login?next=/'; return true; }
    return false;
  }
  function maxOpen() {
    if (S.paper && S.pap && isNum(S.pap.max_open)) return Number(S.pap.max_open);
    if (S.status && isNum(S.status.max_open_trades)) return Number(S.status.max_open_trades);
    if (S.bot && isNum(S.bot.max_open_trades)) return Number(S.bot.max_open_trades);
    return null;
  }

  // ------------------------------------------------------ normalised views
  /** Open positions in one shape for both modes, or null while unknown. */
  function openPositions() {
    if (S.paper) {
      if (!S.pap) return null;
      return (S.pap.open || []).map(function (t) {
        return { pair: t.pair, side: t.side, entry: t.entry, now: t.price, sl: t.stop, tp: t.target,
                 pnl: isNum(t.price) ? t.pnl : null, pnlPct: isNum(t.price) ? t.pnl_pct : null,
                 opened: t.entry_time, pending: t.pending, amount: null };
      });
    }
    if (!S.trades) return null;
    return S.trades.filter(function (t) { return t.status === 'OPEN'; }).map(function (t) {
      var live = isNum(t.current_price);
      var d = String(t.side).toUpperCase() === 'SHORT' ? -1 : 1;
      return { pair: t.pair, side: t.side, entry: t.entry_price, now: live ? t.current_price : null,
               sl: t.stop_loss, tp: t.take_profit,
               // Without a live price the API falls back to the stored pnl
               // (null for an open row) — never show that as a real number.
               pnl: live ? t.pnl : null,
               pnlPct: live && t.entry_price ? (t.current_price - t.entry_price) / t.entry_price * 100 * d : null,
               opened: t.entry_time, pending: null, amount: t.amount };
    });
  }

  /** Closed trades, newest first, or null while unknown. */
  function closedTrades() {
    var rows;
    if (S.paper) {
      if (!S.pap) return null;
      rows = (S.pap.recent || []).map(function (t) {
        return { pair: t.pair, side: t.side, pnl: t.pnl, r: t.r_multiple, rApprox: false,
                 entry: t.entry_price, exit: t.exit_price, opened: t.entry_time, closed: t.exit_time, reason: t.exit_reason };
      });
    } else {
      if (!S.trades) return null;
      rows = S.trades.filter(function (t) { return t.status === 'CLOSED'; }).map(function (t) {
        // R from the stop the trade was opened with: pnl / (|entry - stop| x size).
        var stop = isNum(t.original_stop_loss) ? Number(t.original_stop_loss) : (isNum(t.stop_loss) ? Number(t.stop_loss) : null);
        var r = null;
        if (stop !== null && isNum(t.entry_price) && isNum(t.amount) && isNum(t.pnl)) {
          var risk = Math.abs(Number(t.entry_price) - stop) * Number(t.amount);
          if (risk > 0) r = Number(t.pnl) / risk;
        }
        return { pair: t.pair, side: t.side, pnl: t.pnl, r: r, rApprox: false,
                 entry: t.entry_price, exit: t.exit_price, opened: t.entry_time, closed: t.exit_time, reason: t.exit_reason };
      });
    }
    rows.sort(function (a, b) {
      var ta = VE.parseUTC(a.closed), tb = VE.parseUTC(b.closed);
      return (tb ? tb.getTime() : 0) - (ta ? ta.getTime() : 0);
    });
    return rows;
  }

  // ------------------------------------------------------------- loaders
  function loadCore() {
    if (S.paper === null) return Promise.resolve();
    var paper = S.paper;
    var url = paper ? '/api/my_paper' : '/api/trades';
    return VE.api.get(url).then(function (r) {
      if (onAuthFail(r) || paper !== S.paper) return;
      if (paper) {
        if (r.ok && r.data && r.data.paper === false) { VE.status.refresh(); return; }   // mode flipped server-side
        if (r.ok && r.data) { S.pap = r.data; S.papAt = new Date(); S.papErr = null; }
        else S.papErr = r.error || 'Could not load the paper track.';
      } else {
        if (r.ok && Array.isArray(r.data)) { S.trades = r.data; S.tradesAt = new Date(); S.tradesErr = null; }
        else S.tradesErr = r.error || 'Could not load trades.';
      }
      renderCore();
    });
  }

  function loadBot() {
    return VE.api.get('/api/my_bot').then(function (r) {
      if (onAuthFail(r)) return;
      if (r.ok && r.data) {
        S.bot = r.data; S.botAt = new Date(); S.botErr = null;
        if (S.paper === null && typeof r.data.paper_mode === 'boolean') setMode(r.data.paper_mode);
      } else S.botErr = r.error || 'Could not load bot status.';
      renderKpi(); renderReady(); renderPos();
    });
  }

  function loadOrders() {
    return VE.api.get('/api/resting_orders').then(function (r) {
      if (onAuthFail(r)) return;
      if (r.ok && r.data && Array.isArray(r.data.orders)) {
        S.ord = r.data.orders; S.ordAt = new Date(); S.ordErr = null;
        S.ordMargin = r.data.order_margin; S.ordMarginErr = r.data.order_margin_error;
      } else S.ordErr = r.error || 'Could not load resting orders.';
      renderOrd();
    });
  }

  function loadMargin() {
    return VE.api.get('/api/margin_status').then(function (r) {
      if (onAuthFail(r)) return;
      S.margin = r.ok && r.data ? r.data : null;
      renderMargin();
    });
  }

  function loadSignals() {
    return VE.api.get('/api/signals').then(function (r) {
      if (onAuthFail(r)) return;
      if (r.ok && r.data && !r.data.error) { S.sig = r.data.signals || []; S.sigAt = new Date(); S.sigErr = null; }
      else S.sigErr = (r.data && r.data.error) || r.error || 'Could not load signals.';
      renderSig(); renderAct();
    });
  }

  function loadDaily() {
    if (S.paper !== false) return Promise.resolve();
    return VE.api.get('/api/daily_report').then(function (r) {
      if (onAuthFail(r) || S.paper !== false) return;
      if (r.ok && Array.isArray(r.data)) { S.daily = r.data; S.dailyAt = new Date(); S.dailyErr = null; }
      else S.dailyErr = r.error || 'Could not load daily P&L.';
      renderEq();
    });
  }

  function loadPerf() {
    if (S.paper !== false) return Promise.resolve();
    return Promise.all([VE.api.get('/api/full_report'), VE.api.get('/api/pair_breakdown')]).then(function (rs) {
      if (onAuthFail(rs[0]) || S.paper !== false) return;
      if (rs[0].ok && rs[0].data && rs[1].ok && Array.isArray(rs[1].data)) {
        S.report = rs[0].data; S.pairs = rs[1].data; S.perfAt = new Date(); S.perfErr = null;
      } else S.perfErr = rs[0].error || rs[1].error || 'Could not load performance.';
      renderPerf();
    });
  }

  function loadTicker() {
    // Reads the snapshot the engine publishes each cycle (DB only — no
    // exchange call from the web process). X-Snapshot-Time is when the
    // engine took it, which is what "as of" should mean here.
    return VE.api.get('/api/ticker').then(function (r) {
      if (r.ok && Array.isArray(r.data) && r.data.length) {
        var t = r.headers && VE.parseUTC(r.headers.get('X-Snapshot-Time'));
        S.ticker = r.data; S.tickerAt = t || new Date(); S.tickerErr = null;
      } else if (r.ok && Array.isArray(r.data)) {
        S.ticker = null;
        S.tickerErr = 'Not published yet — the engine shares its pair list at the end of each scan cycle.';
      } else {
        S.tickerErr = r.error || 'Market data unavailable.';
      }
      renderMkt();
    });
  }

  function loadAll() {
    loadBot(); loadCore(); loadOrders(); loadMargin(); loadSignals(); loadDaily(); loadPerf();
  }
  window.VE_dashRetry = function () { loadAll(); };
  window.VE_dashRetryTicker = function () { loadTicker(); };

  // ------------------------------------------------------ mode & status
  function setMode(paper) {
    if (S.paper === paper) return;
    var first = S.paper === null;
    S.paper = paper;
    // Drop everything that belonged to the other mode so no real number is
    // ever shown under a paper label or the other way round.
    S.trades = S.pap = S.daily = S.report = S.pairs = null;
    S.tradesErr = S.papErr = S.dailyErr = S.perfErr = null;
    if (eqChart) { eqChart.destroy(); eqChart = null; eqChartKind = null; }
    renderAll();
    if (!first || polls.core) { loadCore(); loadDaily(); loadPerf(); }
  }

  function noteTransition(prev, x, d) {
    if (!prev) return;
    var now = new Date();
    function add(icon, tone, text) { S.events.push({ t: now, icon: icon, tone: tone, text: text }); }
    if (prev.mode !== x.mode) add('swap_horiz', 'text-fg', 'Mode changed to ' + (x.mode === 'PAPER' ? 'paper' : x.mode === 'DRY_RUN' ? 'dry run' : 'live'));
    if (!prev.safe && x.safe) add('shield', 'text-warn', 'Safety gate activated — ' + (x.reason || 'review needed'));
    if (prev.safe && !x.safe) add('verified_user', 'text-profit', 'Safety gate cleared');
    if (prev.run !== x.run) {
      if (x.run === 'RUNNING') add('play_arrow', 'text-profit', 'Bot running');
      else if (x.run === 'STOPPED') add('stop', 'text-fg-muted', 'Bot stopped');
      else add('pause_circle', 'text-warn', 'Platform paused by the administrator');
    }
    if (prev.hb !== 'STALE' && x.hb === 'STALE') add('heart_broken', 'text-loss', 'Engine heartbeat went stale');
    if (S.events.length > 50) S.events = S.events.slice(-50);
  }

  function onStatus(d, x) {
    var prev = S.x;
    S.status = d; S.x = x;
    noteTransition(prev, x, d);
    setMode(!!d.paper_mode);
    renderKpi(); renderReady(); renderAct(); renderMktScan();
    if (prev && prev.run !== x.run) loadBot();
  }

  // --------------------------------------------------------------- KPIs
  function renderKpi() {
    var card = $('cardKpi');
    var safe = S.x && S.x.safe;
    card.classList.toggle('border-t-2', !!safe);
    card.classList.toggle('border-t-warn', !!safe);
    setHTML('kpiMode', modePill());
    $('kpiStrategy').textContent = strategyLabel();
    var at = S.paper ? S.papAt : S.tradesAt;
    meta('kpiMeta', at, S.paper ? S.papErr : S.tradesErr);

    if (S.paper === null) return;
    return S.paper ? renderKpiPaper() : renderKpiReal();
  }

  function renderKpiReal() {
    var st = S.status, bot = S.bot, pos = openPositions();
    // Equity
    if (bot) {
      if (!bot.connected) {
        VE.setText('kEquity', 'Not connected', 'text-fg-muted');
        $('kEquitySub').innerHTML = '<a class="underline underline-offset-2 hover:text-fg" href="/mybot">Connect in Bot &amp; Safety</a>';
      } else if (bot.balance_error || !isNum(bot.balance)) {
        VE.setText('kEquity', 'Unavailable', 'text-fg-muted');
        $('kEquitySub').textContent = bot.balance_error ? 'Exchange: ' + bot.balance_error : 'Balance not reported';
        $('kEquitySub').title = bot.balance_error || '';
      } else {
        VE.setText('kEquity', fmt.money(bot.balance), 'text-fg');
        $('kEquitySub').textContent = 'Available ' + fmt.money(bot.available);
      }
    } else if (S.botErr) { VE.setText('kEquity', DASH, 'text-fg-muted'); $('kEquitySub').textContent = S.botErr; }

    // Today (realized, real money only)
    if (st && isNum(st.daily_pnl)) {
      var pnl = Number(st.daily_pnl);
      VE.setText('kToday', fmt.signed(pnl), VE.tone(pnl));
      var bal = bot && isNum(bot.balance) && !bot.balance_error ? Number(bot.balance) : null;
      var base = bal !== null ? bal - pnl : null;
      $('kTodaySub').textContent = 'Realized' + (base && base > 0 ? ' · ' + fmt.pct(pnl / base * 100, 2) : '');
    }

    // Open P&L
    if (pos) {
      var known = pos.filter(function (p) { return isNum(p.pnl); });
      if (!pos.length) { VE.setText('kRealOpen', fmt.signed(0), 'text-fg'); $('kRealOpenSub').textContent = 'No open positions'; }
      else if (known.length < pos.length) {
        VE.setText('kRealOpen', DASH, 'text-fg-muted');
        $('kRealOpenSub').textContent = 'Live price unavailable';
      } else {
        var u = known.reduce(function (s, p) { return s + Number(p.pnl); }, 0);
        VE.setText('kRealOpen', fmt.signed(u), VE.tone(u));
        $('kRealOpenSub').textContent = pos.length + ' open position' + (pos.length === 1 ? '' : 's');
      }
    } else if (S.tradesErr) VE.setText('kRealOpen', DASH, 'text-fg-muted');

    renderExposure(pos);

    // Daily loss used vs the account's own limit
    $('kRiskLabel').textContent = 'Daily loss vs limit';
    if (st && isNum(st.daily_loss_limit_percent) && isNum(st.daily_pnl)) {
      var limPct = Number(st.daily_loss_limit_percent), p = Number(st.daily_pnl);
      var b = bot && isNum(bot.balance) && !bot.balance_error ? Number(bot.balance) - p : null;
      if (b && b > 0) {
        var limit = b * limPct / 100, used = Math.max(0, -p) / limit * 100;
        VE.setText('kRisk', fmt.num(used, 0) + '%', used >= 100 ? 'text-loss' : used >= 50 ? 'text-warn' : 'text-fg');
        $('kRiskSub').textContent = 'of ' + fmt.num(limPct, 1) + '% limit ≈ ' + fmt.money(limit);
        $('kRiskSub').title = "Estimated from today's starting balance (wallet balance minus today's realized P&L).";
      } else {
        VE.setText('kRisk', DASH, 'text-fg-muted');
        $('kRiskSub').textContent = fmt.num(limPct, 1) + '% limit · balance unknown';
      }
    }

    // Win rate (today)
    var closed = closedTrades();
    if (closed) {
      var n = closed.length, w = closed.filter(function (t) { return Number(t.pnl) > 0; }).length;
      if (!n) { VE.setText('kWin', DASH, 'text-fg-muted'); $('kWinSub').textContent = 'No closed trades today'; }
      else { VE.setText('kWin', fmt.num(w / n * 100, 0) + '%', 'text-fg'); $('kWinSub').textContent = w + 'W / ' + (n - w) + 'L today'; }
    }
  }

  function renderKpiPaper() {
    var p = S.pap;
    if (!p) {
      if (S.papErr) ['kEquity', 'kToday', 'kRealOpen', 'kExposure', 'kRisk', 'kWin'].forEach(function (id) { VE.setText(id, DASH, 'text-fg-muted'); });
      return;
    }
    // V14: name every money component. The headline is mark-to-market (what
    // the book is worth now); the sub-line shows realised money, fees and
    // funding, which V13 published nowhere.
    var eq = isNum(p.equity_mtm) ? p.equity_mtm
           : (isNum(p.equity_live) ? p.equity_live : p.equity);
    VE.setText('kEquity', fmt.money(eq), 'text-fg');
    var realised = isNum(p.equity_realised) ? p.equity_realised : p.equity;
    var eqBits = ['Realised ' + fmt.money(realised)];
    if (isNum(p.fees)) eqBits.push('fees ' + fmt.money(p.fees));
    if (isNum(p.funding)) eqBits.push('funding ' + fmt.signed(p.funding));
    // The sub-line is one 154 px column on a phone. Showing the full
    // breakdown there clipped it to "Realised $101.49 · fees $0…" (measured
    // at 390 px), which is worse than showing less: the phone gets the
    // realised figure and the complete breakdown stays in the tooltip, the
    // paper report and the JSON API.
    // The KPI sub-line is ~154-171 px wide at every breakpoint (six cards in
    // one grid), so the full breakdown never fits there. It shows the realised
    // figure; fees and funding are rendered in the equity summary strip below,
    // which wraps, and remain in the tooltip and the JSON API.
    $('kEquitySub').textContent = eqBits[0];
    $('kEquitySub').title = eqBits.join(' · ')
      + ' · start ' + fmt.money(p.start_equity, 0)
      + ' · realised P&L ' + fmt.pct(p.pnl_pct, 2)
      + (isNum(p.unrealised) ? ' · open P&L ' + fmt.signed(p.unrealised) : '')
      // A11: when a bracket has already been passed, say what the simulation
      // will book, so the headline (mark-to-market) is never mistaken for it.
      + (isNum(p.equity_bracket) && p.valuation === 'bracket_pending'
         ? ' · bracket exit ' + fmt.money(p.equity_bracket) : '');

    VE.setText('kToday', fmt.signed(p.today_pnl), VE.tone(p.today_pnl));
    $('kTodaySub').textContent = 'Realized · paper';

    var pos = openPositions();
    if (!pos.length) { VE.setText('kRealOpen', fmt.signed(0), 'text-fg'); $('kRealOpenSub').textContent = 'No open positions'; }
    else if (pos.some(function (x) { return !isNum(x.pnl); })) { VE.setText('kRealOpen', DASH, 'text-fg-muted'); $('kRealOpenSub').textContent = 'Live price unavailable'; }
    else {
      VE.setText('kRealOpen', fmt.signed(p.unrealised), VE.tone(p.unrealised));
      var openBits = ['Total realized ' + fmt.signed(p.pnl)];
      if (isNum(p.funding)) openBits.push('funding ' + fmt.signed(p.funding));
      $('kRealOpenSub').textContent = openBits[0];
      $('kRealOpenSub').title = openBits.join(' · ');
    }

    renderExposure(pos);

    $('kRiskLabel').textContent = 'Drawdown';
    if (isNum(p.current_drawdown)) {
      var dd = Number(p.current_drawdown);
      VE.setText('kRisk', fmt.pct(dd, 1, false), dd >= 10 ? 'text-warn' : 'text-fg');
      // 154 px on a phone: "Max 1.0% · peak $101.49" clipped. The peak goes
      // to the tooltip and the visible line stays whole.
      $('kRiskSub').textContent = 'Max ' + fmt.pct(p.max_drawdown, 1, false);
      $('kRiskSub').title = 'Peak equity ' + fmt.money(p.peak_equity);
    }

    if (!isNum(p.win_rate)) { VE.setText('kWin', DASH, 'text-fg-muted'); $('kWinSub').textContent = 'No closed trades yet'; }
    else { VE.setText('kWin', fmt.num(p.win_rate, 0) + '%', 'text-fg'); $('kWinSub').textContent = p.wins + 'W / ' + (p.closed - p.wins) + 'L · all time'; }
  }

  function renderExposure(pos) {
    var mx = maxOpen();
    if (!pos) return;
    var n = pos.length;
    VE.setText('kExposure', n + ' / ' + (mx === null ? DASH : mx), mx !== null && n >= mx ? 'text-warn' : 'text-fg');
    var bar = $('kExposureBar');
    bar.style.width = mx ? Math.min(100, n / mx * 100) + '%' : '0%';
    bar.classList.toggle('bg-warn', mx !== null && n >= mx);
  }

  // ---------------------------------------------------------- readiness
  function renderReady() {
    var card = $('cardReady'), bot = S.bot, st = S.status, x = S.x;
    var safe = x && x.safe;
    card.classList.toggle('border-t-2', !!safe);
    card.classList.toggle('border-t-warn', !!safe);
    meta('readyMeta', S.botAt, S.botErr);

    if (!bot) {
      if (S.botErr) setHTML('readyVerdict', ui.icon('error', 'text-loss text-[18px]') + '<span class="text-loss">' + esc(S.botErr) + '</span>' +
        '<button type="button" class="ve-btn ve-btn-ghost h-6 ml-auto" data-retry="VE_dashRetry">Retry</button>');
      return;
    }
    var blockers = (bot.blockers || []).slice();
    // /api/my_bot can't see the engine's heartbeat; if the engine has stopped
    // scanning, nothing will trade no matter what the account settings say.
    var stale = x && x.hb === 'STALE';
    if (stale) blockers.unshift('The engine has not completed a scan for ' + fmt.duration(x.ageS * 1000) +
      ' — no trades are placed until it recovers.');
    if (stale && !safe) {
      setHTML('readyVerdict', ui.icon('heart_broken', 'text-loss text-[18px]') +
        '<span class="text-loss font-medium">Engine not scanning</span>');
    } else if (safe) {
      setHTML('readyVerdict', ui.icon('shield', 'text-warn text-[18px]') +
        '<span class="text-warn font-medium">Safety gate active</span>');
    } else if (bot.can_trade) {
      setHTML('readyVerdict', ui.icon('check_circle', 'text-profit text-[18px]') +
        '<span class="font-medium">Ready to trade</span>');
    } else {
      setHTML('readyVerdict', ui.icon('warning', 'text-warn text-[18px]') +
        '<span class="font-medium">' + blockers.length + ' thing' + (blockers.length === 1 ? '' : 's') + ' blocking trades</span>');
    }
    setHTML('readyBlockers', blockers.map(function (b) {
      return '<li class="flex items-start gap-2 text-ui-sm text-fg-muted">' + ui.icon('chevron_right', 'text-[16px] text-warn mt-0.5') +
        '<span class="min-w-0">' + esc(b) + '</span></li>';
    }).join(''));

    var rows = [];
    function kv(k, v, title) {
      rows.push('<div class="ve-kv"' + (title ? ' title="' + esc(title) + '"' : '') + '><dt>' + esc(k) + '</dt><dd>' + v + '</dd></div>');
    }
    kv('Strategy', esc(strategyLabel() || DASH));
    // What the engine actually uses: a strategy may size from its own risk %
    // (Adaptive), and open slots are capped so all stops together stay within
    // the platform's total-risk limit.
    var effRisk = isNum(bot.effective_risk_percent) ? bot.effective_risk_percent : bot.risk_per_trade_percent;
    kv('Risk per trade', isNum(effRisk) ? fmt.num(effRisk, 1) + '%' : DASH,
       bot.risk_source === 'strategy' ? 'Set by the strategy itself, not by your account setting' : '');
    var effMax = isNum(bot.effective_max_open) ? bot.effective_max_open : maxOpen();
    kv('Max open', isNum(effMax) ? String(effMax) : DASH,
       (isNum(bot.effective_max_open) && isNum(maxOpen()) && bot.effective_max_open < maxOpen())
         ? 'Your setting is ' + maxOpen() + '; capped so all stops together lose at most 10%' : '');
    kv('Daily loss limit', st && isNum(st.daily_loss_limit_percent) ? fmt.num(st.daily_loss_limit_percent, 1) + '%' : DASH);
    if (st) {
      kv('Risk / reward', isNum(st.risk_reward) ? '1 : ' + fmt.num(st.risk_reward, 1) : DASH,
         st.risk_reward ? '' : 'Not measured yet');
      // No current strategy trails or moves a stop: each stays where it was placed.
      kv('Stop', 'Fixed at entry', 'Placed on the exchange; never moved');
    }
    setHTML('readyRules', rows.join(''));

    var btn = $('btnBot');
    if (!S.busy) {
      btn.disabled = false;
      btn.title = '';
      if (bot.bot_enabled) {
        btn.textContent = 'Stop bot';
        btn.className = 've-btn ve-btn-ghost max-lg:h-11';
      } else {
        btn.textContent = 'Start bot';
        btn.className = 've-btn ve-btn-primary max-lg:h-11';
        if (isSafe()) {
          // The server refuses start while SAFE too; this just says so first.
          btn.disabled = true;
          btn.title = 'Safety gate active — resolve it, then send /resume to the Telegram bot';
        } else if (!bot.paper_mode && !bot.connected) { btn.disabled = true; btn.title = 'Connect your exchange first'; }
      }
    }
  }

  /** SAFE from either source: the status poll or the bot settings. */
  function isSafe() {
    return !!((S.x && S.x.safe) || (S.bot && String(S.bot.health_status || '').toUpperCase() === 'SAFE'));
  }

  function toggleBot() {
    var bot = S.bot;
    if (!bot || S.busy) return;
    var action = bot.bot_enabled ? 'stop' : 'start';
    if (action === 'start' && isSafe()) {
      VE.toast('The safety gate is active. Resolve it, then send /resume to the Telegram bot.', 'warn');
      return;
    }
    var live = action === 'start' && !bot.paper_mode && S.x && S.x.mode === 'LIVE';
    var ask = live ? VE.confirm({
      title: 'Start live trading?',
      body: 'Your bot will place real orders on your exchange account, using your limits: ' +
        (isNum(bot.risk_per_trade_percent) ? fmt.num(bot.risk_per_trade_percent, 1) + '% risk per trade, ' : '') +
        (isNum(maxOpen()) ? 'max ' + maxOpen() + ' open positions.' : 'your configured maximum open positions.'),
      confirmText: 'Start live bot', tone: 'primary',
    }) : Promise.resolve(true);
    ask.then(function (ok) {
      if (!ok) return;
      S.busy = true;
      var btn = $('btnBot');
      btn.disabled = true; btn.textContent = action === 'start' ? 'Starting…' : 'Stopping…';
      // Per-user switch. (The old dashboard posted to /api/control, the
      // admin-only platform kill switch, and reported success regardless.)
      VE.api.post('/api/my_bot', { action: action }).then(function (r) {
        S.busy = false;
        if (r.ok) VE.toast(action === 'start' ? 'Bot started.' : 'Bot stopped.', 'success');
        else VE.toast(r.error || 'Could not ' + action + ' the bot.', 'error');
        VE.status.refresh(); loadBot();
      });
    });
  }

  function closeAll() {
    var pos = openPositions() || [];
    if (!pos.length || S.busy) return;
    var paper = !!S.paper;
    VE.confirm({
      title: 'Close ' + pos.length + ' ' + (paper ? 'paper' : 'live') + ' position' + (pos.length === 1 ? '' : 's') + '?',
      body: paper
        ? 'Simulated positions are closed at the current price and your bot is stopped.'
        : 'Each open position is closed at market on your exchange account and your bot is stopped. This cannot be undone.',
      confirmText: 'Close all & stop bot', tone: 'danger',
    }).then(function (ok) {
      if (!ok) return;
      S.busy = true;
      var btn = $('btnCloseAll');
      btn.disabled = true; btn.textContent = 'Closing…';
      VE.api.post('/api/my_close_all', {}).then(function (r) {
        S.busy = false; btn.textContent = 'Close all';
        if (r.ok) {
          var d = r.data || {};
          var msg = 'Closed ' + (d.closed_count || 0) + ' position(s). Bot stopped.';
          if (d.failed_count) msg += ' ' + d.failed_count + ' failed — check your exchange.';
          VE.toast(msg, d.failed_count ? 'warn' : 'success');
        } else VE.toast(r.error || 'Emergency close failed.', 'error');
        VE.status.refresh(); loadAll();
      });
    });
  }

  // ---------------------------------------------------------- positions
  function bracketHTML(p) {
    var sl = Number(p.sl), tp = Number(p.tp), e = Number(p.entry);
    if (!isNum(p.sl) || !isNum(p.tp) || !sl || !tp) return '<span class="text-fg-faint">' + DASH + '</span>';
    var long = String(p.side).toUpperCase() !== 'SHORT';
    var span = long ? tp - sl : sl - tp;
    if (!(span > 0)) return '<span class="text-fg-faint">' + DASH + '</span>';
    var at = function (v) { return Math.max(0, Math.min(100, (long ? v - sl : sl - v) / span * 100)); };
    var ePct = at(e);
    var nowHTML = '', fillHTML = '';
    if (isNum(p.now)) {
      var nPct = at(Number(p.now));
      var good = isNum(p.pnl) ? Number(p.pnl) >= 0 : nPct >= ePct;
      var lo = Math.min(ePct, nPct), hi = Math.max(ePct, nPct);
      fillHTML = '<span class="fill ' + (good ? 'bg-profit/60' : 'bg-loss/60') + '" style="left:' + lo.toFixed(1) + '%;width:' + (hi - lo).toFixed(1) + '%"></span>';
      nowHTML = '<span class="now" style="left:calc(' + nPct.toFixed(1) + '% - 1.5px)"></span>';
    }
    return '<div class="flex flex-col gap-1" title="Stop ' + fmt.price(sl) + ' → target ' + fmt.price(tp) + '">' +
      '<div class="ve-bracket">' + fillHTML + '<span class="entry" style="left:' + ePct.toFixed(1) + '%"></span>' + nowHTML + '</div>' +
      '<div class="flex justify-between text-[10px] text-fg-faint"><span>' + fmt.price(sl) + '</span><span>' + fmt.price(tp) + '</span></div></div>';
  }

  function pendingHTML(p) {
    return p.pending ? ' <span class="ve-pill ve-pill-warn" title="Price has passed this level; the exit books at candle close">exit · ' + esc(p.pending) + '</span>' : '';
  }

  function renderPos() {
    var pos = openPositions(), mx = maxOpen();
    var btn = $('btnCloseAll');
    if (!S.busy) btn.disabled = !(pos && pos.length);
    meta('posMeta', S.paper ? S.papAt : S.tradesAt, S.paper ? S.papErr : S.tradesErr);

    if (!pos) {
      $('posRows').innerHTML = ''; $('posCards').innerHTML = '';
      var err = S.paper ? S.papErr : S.tradesErr;
      setHTML('posState', err ? ui.error(err, 'VE_dashRetry') : ui.skelRows(3));
      $('posCount').textContent = '';
      return;
    }
    $('posCount').textContent = pos.length + (mx !== null ? ' / ' + mx : '');
    if (!pos.length) {
      $('posRows').innerHTML = ''; $('posCards').innerHTML = '';
      setHTML('posState', ui.empty('No open positions' + (mx !== null ? ' · ' + mx + ' slot' + (mx === 1 ? '' : 's') + ' free' : ''), 'inventory_2'));
      return;
    }
    setHTML('posState', '');

    $('posRows').innerHTML = pos.map(function (p, i) {
      return '<tr class="is-clickable" data-pos="' + i + '" title="Open ' + esc(p.pair) + ' in the reference chart">' +
        '<td><div class="flex items-center gap-2"><span class="text-fg font-medium">' + esc(p.pair) + '</span>' + sideHTML(p.side) + pendingHTML(p) + '</div></td>' +
        '<td class="num">' + signedHTML(p.pnl) + (isNum(p.pnlPct) ? ' <span class="text-ui-xs ' + VE.tone(p.pnlPct) + '">' + fmt.pct(p.pnlPct, 2) + '</span>' : '') + '</td>' +
        '<td class="num text-fg-muted">' + fmt.price(p.entry) + '</td>' +
        '<td class="num">' + fmt.price(p.now) + '</td>' +
        '<td class="py-1.5">' + bracketHTML(p) + '</td>' +
        '<td class="num text-fg-muted">' + fmt.age(p.opened) + '</td></tr>';
    }).join('');

    $('posCards').innerHTML = pos.map(function (p, i) {
      return '<button type="button" class="w-full text-left px-3 py-3 space-y-2 active:bg-panel-2" data-pos-card="' + i + '">' +
        '<div class="flex items-center justify-between gap-2"><div class="flex items-center gap-2 min-w-0"><span class="font-mono font-medium">' + esc(p.pair) + '</span>' + sideHTML(p.side) + pendingHTML(p) + '</div>' +
        '<div class="font-mono">' + signedHTML(p.pnl) + '</div></div>' +
        bracketHTML(p) +
        '<div class="flex items-center justify-between font-mono text-ui-xs text-fg-muted"><span>' + fmt.price(p.entry) + ' → ' + fmt.price(p.now) + '</span><span>' + fmt.age(p.opened) + '</span></div>' +
        '</button>';
    }).join('');
  }

  function openPosSheet(i) {
    var p = (openPositions() || [])[i];
    if (!p) return;
    function row(k, v) { return '<div class="ve-kv"><dt>' + k + '</dt><dd>' + v + '</dd></div>'; }
    var dist = function (lvl) {
      return isNum(lvl) && isNum(p.now) && Number(p.now) ? fmt.pct((Number(lvl) - p.now) / p.now * 100, 2) : DASH;
    };
    $('posSheetTitle').textContent = p.pair + ' · ' + String(p.side).toUpperCase() + (S.paper ? ' · paper' : '');
    setHTML('posSheetBody',
      '<div class="mb-3">' + bracketHTML(p) + '</div><dl>' +
      row('Unrealized', signedHTML(p.pnl) + (isNum(p.pnlPct) ? ' (' + fmt.pct(p.pnlPct, 2) + ')' : '')) +
      row('Entry', fmt.price(p.entry)) + row('Now', fmt.price(p.now)) +
      row('Stop', fmt.price(p.sl) + ' <span class="text-fg-faint">' + dist(p.sl) + '</span>') +
      row('Target', fmt.price(p.tp) + ' <span class="text-fg-faint">' + dist(p.tp) + '</span>') +
      (isNum(p.amount) ? row('Size', fmt.num(p.amount, 6)) : '') +
      row('Opened', fmt.stamp(p.opened) + ' · ' + fmt.age(p.opened)) +
      (p.pending ? row('Exit pending', esc(p.pending)) : '') + '</dl>' +
      '<button type="button" class="mt-4 ve-btn ve-btn-ghost w-full h-touch" data-open-ref="' + esc(p.pair) + '">Open reference chart</button>');
    VE.sheet.open('posSheet');
  }

  // ------------------------------------------------------- margin banner
  // Shown only while the engine refuses new live entries because of the
  // margin budget. Numbers are Binance's, read with this account's own key.
  function renderMargin() {
    var el = $('marginBanner'), m = S.margin;
    if (!el) return;
    if (!m || !m.applies || !m.entries_paused) { el.classList.add('hidden'); el.innerHTML = ''; return; }
    var sn = m.snapshot || {}, lim = m.limits || {};
    var resume = m.reason_code === 'INSUFFICIENT_AVAILABLE_MARGIN'
      ? 'New entries resume automatically when enough free margin is available again.'
      : 'New entries resume automatically when margin in use falls below the limit, for example as positions close.';
    var nums = isNum(sn.used) && isNum(sn.wallet)
      ? 'Margin in use ' + fmt.money(sn.used) + ' of ' + fmt.money(sn.wallet) + ' wallet' +
        (isNum(sn.used_pct) ? ' (' + fmt.num(sn.used_pct, 0) + '%)' : '') +
        (isNum(lim.max_margin_utilization_pct) ? ' · limit ' + fmt.num(lim.max_margin_utilization_pct, 0) + '%' : '') +
        (isNum(sn.available) ? ' · free on Binance ' + fmt.money(sn.available) : '')
      : '';
    el.className = 'flex items-start gap-2 px-3 py-2 text-ui-sm text-warn bg-warn/10 border-b border-line';
    el.innerHTML = ui.icon('pause_circle', 'text-[16px] shrink-0') +
      '<div class="min-w-0 flex-1"><b class="font-semibold">New entries paused — margin limit.</b> ' +
      esc(m.reason_text || '') + ' Your open positions, their stops and your resting orders are not affected. ' + esc(resume) +
      (nums ? '<div class="mt-0.5 font-mono text-ui-xs text-fg-muted">' + esc(nums) + '</div>' : '') + '</div>';
  }

  // ------------------------------------------------------ resting orders
  // Live limit entries waiting at a zone (PENDING rows). Real orders exist on
  // the exchange whatever the viewing mode, so this card is never paper.
  function qty(v) {
    return isNum(v) ? Number(v).toLocaleString('en-US', { maximumFractionDigits: 6 }) : DASH;
  }
  function ordBracketHTML(o) {
    if (!isNum(o.stop_loss) && !isNum(o.take_profit)) return '<span class="text-fg-faint">' + DASH + '</span>';
    return '<span class="font-mono text-ui-xs"><span class="text-loss">' + fmt.price(o.stop_loss) + '</span>' +
      ' <span class="text-fg-faint">→</span> <span class="text-profit">' + fmt.price(o.take_profit) + '</span></span>';
  }
  function ordStatusHTML(o) {
    return '<span class="ve-pill ve-pill-warn" title="Limit order resting on the exchange' +
      (o.order_id ? ' · order ' + esc(o.order_id) : '') + '">' + esc(String(o.status || '').toLowerCase() || 'pending') + '</span>';
  }
  function renderOrd() {
    meta('ordMeta', S.ordAt, S.ordErr);
    var m = $('ordMargin');
    if (!S.ord) {
      $('ordRows').innerHTML = ''; $('ordCards').innerHTML = ''; $('ordCount').textContent = '';
      m.classList.add('hidden');
      setHTML('ordState', S.ordErr ? ui.error(S.ordErr, 'VE_dashRetry') : ui.skelRows(2));
      return;
    }
    $('ordCount').textContent = S.ord.length ? String(S.ord.length) : '';
    if (!S.ord.length) {
      $('ordRows').innerHTML = ''; $('ordCards').innerHTML = '';
      m.classList.add('hidden');
      setHTML('ordState', ui.empty('No resting orders. Limit entries waiting at a zone appear here.', 'pending_actions'));
      return;
    }
    setHTML('ordState', '');
    m.classList.remove('hidden');
    m.innerHTML = isNum(S.ordMargin)
      ? 'Margin held by open orders (Binance): <span class="text-fg">' + fmt.money(S.ordMargin) + '</span>'
      : 'Margin held by open orders: <span class="text-fg-faint">' + esc(S.ordMarginErr || DASH) + '</span>';

    $('ordRows').innerHTML = S.ord.map(function (o) {
      return '<tr title="Order ' + esc(o.order_id || DASH) + '">' +
        '<td><div class="flex items-center gap-2"><span class="text-fg font-medium">' + esc(o.pair) + '</span>' + sideHTML(o.side) + '</div></td>' +
        '<td class="num">' + fmt.price(o.price) + '</td>' +
        '<td class="num text-fg-muted">' + qty(o.amount) + '</td>' +
        '<td class="num">' + fmt.money(o.notional) + '</td>' +
        '<td>' + ordBracketHTML(o) + '</td>' +
        '<td class="num text-fg-muted">' + fmt.age(o.placed_at) + '</td>' +
        '<td>' + ordStatusHTML(o) + '</td></tr>';
    }).join('');
    $('ordCards').innerHTML = S.ord.map(function (o) {
      return '<div class="px-3 py-2.5 space-y-1">' +
        '<div class="flex items-center justify-between gap-2"><div class="flex items-center gap-2 min-w-0"><span class="font-mono font-medium">' + esc(o.pair) + '</span>' + sideHTML(o.side) + '</div>' + ordStatusHTML(o) + '</div>' +
        '<div class="flex items-center justify-between font-mono text-ui-xs text-fg-muted"><span>' + qty(o.amount) + ' @ ' + fmt.price(o.price) + ' · ' + fmt.money(o.notional) + '</span><span>' + fmt.age(o.placed_at) + '</span></div>' +
        '<div class="flex items-center justify-between font-mono text-ui-xs text-fg-faint"><span>' + ordBracketHTML(o) + '</span><span class="truncate">#' + esc(o.order_id || DASH) + '</span></div>' +
        '</div>';
    }).join('');
  }

  // ----------------------------------------------------------- activity
  function renderAct() {
    var pos = openPositions(), closed = closedTrades();
    var coreKnown = pos !== null && closed !== null;
    if (!coreKnown && !S.sig) {
      var err = (S.paper ? S.papErr : S.tradesErr) || S.sigErr;
      setHTML('actState', err ? ui.error(err, 'VE_dashRetry') : ui.skelRows(4));
      $('actList').innerHTML = '';
      return;
    }
    var ev = [];
    (pos || []).forEach(function (p) {
      ev.push({ t: VE.parseUTC(p.opened), icon: 'login', tone: 'text-fg-muted',
        html: 'Opened ' + sideHTML(p.side) + ' <b class="font-medium">' + esc(p.pair) + '</b> @ ' + fmt.price(p.entry) });
    });
    (closed || []).forEach(function (t) {
      ev.push({ t: VE.parseUTC(t.closed), icon: 'logout', tone: VE.tone(t.pnl),
        html: 'Closed <b class="font-medium">' + esc(t.pair) + '</b> ' + signedHTML(t.pnl) + (t.reason ? ' · ' + esc(t.reason) : '') });
    });
    (S.sig || []).forEach(function (s) {
      var st = String(s.signal_status || '').toUpperCase();
      ev.push({ t: VE.parseUTC(s.timestamp), icon: 'bolt', tone: st === 'ACCEPTED' ? 'text-fg' : 'text-fg-faint',
        html: 'Signal ' + esc(st.toLowerCase() || 'detected') + ' · ' + sideHTML(s.side) + ' ' + esc(s.symbol) +
          (s.rejection_text ? ' — ' + sigReasonHTML(s, 'text-fg-faint') : '') });
    });
    S.events.forEach(function (e) { ev.push({ t: e.t, icon: e.icon, tone: e.tone, html: esc(e.text) }); });
    ev = ev.filter(function (e) { return e.t; }).sort(function (a, b) { return b.t - a.t; });

    $('actMeta').textContent = S.paper ? 'paper · latest first' : 'latest first';
    if (!ev.length) {
      $('actList').innerHTML = '';
      setHTML('actState', ui.empty('Nothing yet. Trades, signals and status changes appear here.', 'history'));
      show('actMore', false);
      return;
    }
    setHTML('actState', '');
    var limit = S.actAll ? 30 : 8;
    $('actList').innerHTML = ev.slice(0, limit).map(function (e) {
      return '<li class="flex items-start gap-2.5 px-3 py-2 text-ui-sm">' +
        '<time class="font-mono text-ui-xs text-fg-faint w-[74px] shrink-0 pt-px">' + fmt.stamp(e.t) + '</time>' +
        ui.icon(e.icon, 'text-[16px] shrink-0 ' + e.tone) +
        '<span class="min-w-0 break-words">' + e.html + '</span></li>';
    }).join('');
    show('actMore', ev.length > 8);
    $('actMore').textContent = S.actAll ? 'Show less' : 'Show more (' + Math.min(ev.length, 30) + ')';
  }

  // ------------------------------------------------------------ signals
  function renderSig() {
    meta('sigMeta', S.sigAt, S.sigErr);
    if (!S.sig) {
      $('sigList').innerHTML = '';
      setHTML('sigState', S.sigErr ? ui.error(S.sigErr, 'VE_dashRetry') : ui.skelRows(4));
      return;
    }
    if (!S.sig.length) {
      $('sigList').innerHTML = '';
      setHTML('sigState', ui.empty('No signals yet. The engine logs every detection here.', 'bolt'));
      return;
    }
    setHTML('sigState', '');
    var PILLV = { ACCEPTED: 'profit', REJECTED: 'neutral', DETECTED: 'fg' };
    $('sigList').innerHTML = S.sig.slice(0, 6).map(function (s) {
      var st = String(s.signal_status || 'DETECTED').toUpperCase();
      return '<li class="px-3 py-2">' +
        '<div class="flex items-center gap-2 min-w-0">' +
        '<time class="font-mono text-ui-xs text-fg-faint w-[74px] shrink-0">' + fmt.stamp(s.timestamp) + '</time>' +
        '<span class="font-mono text-ui-sm text-fg truncate">' + esc(s.symbol) + '</span>' + sideHTML(s.side) +
        '<span class="ml-auto flex items-center gap-2 shrink-0">' +
        (isNum(s.signal_score) ? '<span class="font-mono text-ui-xs text-fg-muted" title="Signal score (0–100)">' + fmt.num(s.signal_score, 0) + '</span>' : '') +
        ui.pill(st.toLowerCase(), PILLV[st] || 'neutral') + '</span></div>' +
        (s.rejection_text ? '<div class="mt-0.5 pl-[82px] text-ui-xs text-fg-faint break-words">' + sigReasonHTML(s, '') + '</div>' : '') +
        '</li>';
    }).join('');
  }

  // ----------------------------------------------------- equity & P&L
  function cutoff() {
    if (!S.range) return null;
    var d = new Date(); d.setUTCHours(0, 0, 0, 0); d.setUTCDate(d.getUTCDate() - (S.range - 1));
    return d;
  }

  function renderEq() {
    setHTML('eqTag', S.paper ? ui.paperTag() : '');
    var wrap = $('eqWrap'), state = $('eqState');
    function stateOnly(html) { wrap.classList.add('hidden'); state.classList.remove('hidden'); state.innerHTML = html; $('eqSummary').innerHTML = ''; }
    if (S.paper === null) return;
    if (typeof Chart === 'undefined') { stateOnly(ui.error('Chart library failed to load.')); return; }

    var labels = [], series = {}, summary = [];
    var cut = cutoff();
    if (S.paper) {
      if (!S.pap) { stateOnly(S.papErr ? ui.error(S.papErr, 'VE_dashRetry') : ui.skelRows(5)); return; }
      var pts = (S.pap.curve || []).filter(function (c) { var t = VE.parseUTC(c.t); return t && (!cut || t >= cut); });
      if (!pts.length) { stateOnly(ui.empty((S.pap.curve || []).length ? 'No closed paper trades in this range.' : 'The equity curve appears after the first closed trade.', 'show_chart')); return; }
      labels = pts.map(function (c) { return fmt.stamp(c.t); });
      series = { kind: 'paper', equity: pts.map(function (c) { return c.equity; }), start: Number(S.pap.start_equity) };
      var eqShown = isNum(S.pap.equity_mtm) ? S.pap.equity_mtm
                  : (isNum(S.pap.equity_live) ? S.pap.equity_live : S.pap.equity);
      var startEq = Number(S.pap.start_equity);
      // The headline is mark-to-market equity; its "Since start" percentage
      // must use the same equity, not the realised-only pnl_pct.
      var sincePct = (isNum(startEq) && startEq > 0 && isNum(eqShown))
                   ? (eqShown / startEq - 1) * 100 : S.pap.pnl_pct;
      summary.push('Equity <span class="text-fg">' + fmt.money(eqShown) + '</span>');
      summary.push('Since start <span class="' + VE.tone(sincePct) + '">' + fmt.pct(sincePct, 2) + '</span>');
      summary.push('Peak ' + fmt.money(S.pap.peak_equity));
      summary.push('Max DD ' + fmt.pct(S.pap.max_drawdown, 1, false));
      // V14 (audit M3): fees and funding are money the book actually paid;
      // V13 published neither anywhere a customer could see them.
      if (isNum(S.pap.unrealised)) summary.push('Open P&L <span class="' + VE.tone(S.pap.unrealised) + '">' + fmt.signed(S.pap.unrealised) + '</span>');
      if (isNum(S.pap.fees)) summary.push('Fees ' + fmt.money(S.pap.fees));
      if (isNum(S.pap.funding)) summary.push('Funding <span class="' + VE.tone(S.pap.funding) + '">' + fmt.signed(S.pap.funding) + '</span>');
    } else {
      if (!S.daily) { stateOnly(S.dailyErr ? ui.error(S.dailyErr, 'VE_dashRetry') : ui.skelRows(5)); return; }
      var days = S.daily.slice().sort(function (a, b) { return a.date < b.date ? -1 : 1; })
        .filter(function (d) { return !cut || new Date(d.date + 'T00:00:00Z') >= cut; });
      if (!days.length) { stateOnly(ui.empty(S.daily.length ? 'No closed trades in this range.' : 'The chart appears after the first closed real trade.', 'show_chart')); return; }
      var cum = 0, net = 0, best = null, worst = null, up = 0;
      labels = days.map(function (d) { return d.date; });
      series = { kind: 'real', daily: [], cum: [] };
      days.forEach(function (d) {
        var v = Number(d.daily_pnl) || 0;
        cum += v; net += v; if (v > 0) up++;
        best = best === null ? v : Math.max(best, v); worst = worst === null ? v : Math.min(worst, v);
        series.daily.push(v); series.cum.push(Math.round(cum * 100) / 100);
      });
      summary.push('Net <span class="' + VE.tone(net) + '">' + fmt.signed(net) + '</span>');
      summary.push(days.length + ' trading day' + (days.length === 1 ? '' : 's'));
      summary.push('Green days ' + up + '/' + days.length);
      summary.push('Best ' + fmt.signed(best));
      summary.push('Worst ' + fmt.signed(worst));
    }
    wrap.classList.remove('hidden'); state.classList.add('hidden');
    $('eqSummary').innerHTML = summary.map(function (s) { return '<span>' + s + '</span>'; }).join('');
    drawEq(labels, series);
  }

  function drawEq(labels, s) {
    var profit = VE.color('profit'), loss = VE.color('loss'), fg = VE.color('fg'), faint = VE.color('fg-faint'), line = VE.color('line-strong');
    var datasets, scales;
    var tick = { display: false };
    var zeroGrid = { color: function (c) { return c.tick && c.tick.value === 0 ? line : 'transparent'; }, drawTicks: false };
    if (s.kind === 'real') {
      datasets = [
        { type: 'bar', label: 'Daily P&L', data: s.daily, yAxisID: 'y', order: 2, borderRadius: 2, maxBarThickness: 18,
          backgroundColor: s.daily.map(function (v) { return v >= 0 ? VE.color('profit', 0.55) : VE.color('loss', 0.55); }) },
        { type: 'line', label: 'Cumulative', data: s.cum, yAxisID: 'y1', order: 1, borderColor: fg, borderWidth: 1.5,
          pointRadius: 0, pointHoverRadius: 3, tension: 0.25 },
      ];
      scales = { x: { display: false }, y: { ticks: tick, grid: zeroGrid, border: { display: false } },
                 y1: { position: 'right', ticks: tick, grid: { display: false }, border: { display: false } } };
    } else {
      var last = s.equity[s.equity.length - 1], up = last >= s.start;
      datasets = [
        { type: 'line', label: 'Equity', data: s.equity, borderColor: up ? profit : loss, borderWidth: 1.5,
          backgroundColor: up ? VE.color('profit', 0.08) : VE.color('loss', 0.08), fill: true, pointRadius: 0, pointHoverRadius: 3, tension: 0.25 },
        { type: 'line', label: 'Start', data: s.equity.map(function () { return s.start; }), borderColor: faint, borderWidth: 1,
          borderDash: [4, 4], pointRadius: 0, pointHoverRadius: 0 },
      ];
      scales = { x: { display: false }, y: { ticks: tick, grid: { display: false }, border: { display: false } } };
    }
    var opts = {
      responsive: true, maintainAspectRatio: false, animation: false,
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: VE.color('panel-2'), borderColor: line, borderWidth: 1, titleColor: fg, bodyColor: fg,
          titleFont: { family: 'JetBrains Mono', size: 11 }, bodyFont: { family: 'JetBrains Mono', size: 11 },
          padding: 8, displayColors: false,
          callbacks: { label: function (c) { return c.dataset.label + ': ' + (s.kind === 'real' ? fmt.signed(c.parsed.y) : fmt.money(c.parsed.y)); } },
        },
      },
      scales: scales,
    };
    if (eqChart && eqChartKind === s.kind) {
      eqChart.data.labels = labels; eqChart.data.datasets = datasets; eqChart.options = opts; eqChart.update('none');
      return;
    }
    if (eqChart) eqChart.destroy();
    eqChart = new Chart($('eqChart').getContext('2d'), { data: { labels: labels, datasets: datasets }, options: opts });
    eqChartKind = s.kind;
  }

  // ------------------------------------------------------ market pulse
  function renderMktScan() {
    var x = S.x;
    $('mktScan').textContent = x ? (x.ageS === null ? 'no engine scan yet' : 'engine scan ' + fmt.duration(x.ageS * 1000) + ' ago') : '';
  }
  function renderMkt() {
    meta('mktMeta', S.tickerAt, S.tickerErr);
    // The snapshot is only as fresh as the engine's last cycle.
    if (S.tickerAt && !S.tickerErr && Date.now() - S.tickerAt.getTime() > 10 * 60000) {
      var m = $('mktMeta'); m.textContent = 'engine data ' + fmt.time(S.tickerAt);
      m.classList.remove('text-fg-faint'); m.classList.add('text-warn');
    }
    if (!S.ticker) {
      $('mktList').innerHTML = '';
      var notYet = S.tickerErr && /^Not published/.test(S.tickerErr);
      setHTML('mktState', !S.tickerErr ? ui.skelRows(5)
        : notYet ? ui.empty(S.tickerErr, 'hourglass_empty')
        : ui.error(S.tickerErr, 'VE_dashRetryTicker'));
      return;
    }
    setHTML('mktState', S.tickerErr ? '<div class="px-3 pb-2 font-mono text-ui-xs text-warn">' + esc(S.tickerErr) + ' <button type="button" class="underline" data-retry="VE_dashRetryTicker">Retry</button></div>' : '');
    $('mktList').innerHTML = S.ticker.map(function (t) {
      var sym = String(t.symbol || '').replace(/USDT$/, '/USDT');
      var chg = parseFloat(t.priceChangePercent);
      return '<div class="shrink-0 max-lg:ve-card max-lg:px-3 max-lg:py-2 lg:flex lg:items-center lg:justify-between lg:px-3 lg:h-row font-mono text-ui-sm">' +
        '<div class="text-fg">' + esc(sym) + '</div>' +
        '<div class="flex items-center gap-3 max-lg:gap-2 max-lg:text-ui-xs"><span class="text-fg-muted">' + fmt.price(t.lastPrice) + '</span>' +
        '<span class="w-[64px] text-right ' + VE.tone(chg) + '">' + fmt.pct(chg, 2) + '</span></div></div>';
    }).join('');
  }

  // ------------------------------------------------------ closed trades
  function renderClosed() {
    $('closedTitle').textContent = S.paper ? 'Recent closed' : 'Closed today';
    setHTML('closedTag', S.paper ? ui.paperTag() : '');
    meta('closedMeta', S.paper ? S.papAt : S.tradesAt, S.paper ? S.papErr : S.tradesErr);
    var rows = closedTrades();
    if (!rows) {
      $('closedRows').innerHTML = ''; $('closedCards').innerHTML = '';
      var err = S.paper ? S.papErr : S.tradesErr;
      setHTML('closedState', err ? ui.error(err, 'VE_dashRetry') : ui.skelRows(4));
      return;
    }
    if (!rows.length) {
      $('closedRows').innerHTML = ''; $('closedCards').innerHTML = '';
      setHTML('closedState', ui.empty(S.paper ? 'No closed paper trades yet.' : 'No closed trades today.', 'receipt_long'));
      return;
    }
    setHTML('closedState', '');
    rows = rows.slice(0, 20);
    function rHTML(t) {
      if (!isNum(t.r)) return '<span class="text-fg-faint">' + DASH + '</span>';
      var title = t.rApprox ? 'Estimated: entry ATR × configured stop multiple' : 'From the stop set at entry';
      return '<span class="' + VE.tone(t.r) + '" title="' + title + '">' + (t.rApprox ? '≈' : '') + (t.r >= 0 ? '+' : '') + fmt.num(t.r, 2) + 'R</span>';
    }
    function held(t) {
      var a = VE.parseUTC(t.opened), b = VE.parseUTC(t.closed);
      return a && b ? fmt.duration(b - a) : DASH;
    }
    $('closedRows').innerHTML = rows.map(function (t) {
      return '<tr><td><div class="flex items-center gap-2"><span class="text-fg">' + esc(t.pair) + '</span>' + sideHTML(t.side) + '</div></td>' +
        '<td class="num">' + signedHTML(t.pnl) + '</td><td class="num">' + rHTML(t) + '</td>' +
        '<td class="num text-fg-muted">' + fmt.price(t.entry) + '</td><td class="num text-fg-muted">' + fmt.price(t.exit) + '</td>' +
        '<td class="num text-fg-muted">' + held(t) + '</td><td>' + reasonHTML(t.reason) + '</td></tr>';
    }).join('');
    $('closedCards').innerHTML = rows.map(function (t) {
      return '<div class="px-3 py-2.5 space-y-1">' +
        '<div class="flex items-center justify-between gap-2"><div class="flex items-center gap-2"><span class="font-mono">' + esc(t.pair) + '</span>' + sideHTML(t.side) + '</div>' +
        '<div class="font-mono">' + signedHTML(t.pnl) + ' <span class="text-ui-xs">' + rHTML(t) + '</span></div></div>' +
        '<div class="flex items-center justify-between font-mono text-ui-xs text-fg-muted"><span>' + fmt.price(t.entry) + ' → ' + fmt.price(t.exit) + ' · ' + held(t) + '</span>' + reasonHTML(t.reason) + '</div></div>';
    }).join('');
  }

  // --------------------------------------------------------- performance
  function statHTML(k, v, cls) {
    return '<div class="py-1.5 min-w-0"><dt class="ve-label">' + esc(k) + '</dt><dd class="mt-0.5 font-mono text-ui truncate ' + (cls || 'text-fg') + '">' + v + '</dd></div>';
  }
  function pairRowsHTML(list, emptyText) {
    if (!list.length) return '<div class="py-2 text-ui-sm text-fg-faint">' + esc(emptyText) + '</div>';
    return list.map(function (p) {
      return '<div class="ve-kv"><dt class="font-mono">' + esc(p.pair) + ' <span class="text-fg-faint">×' + p.trades + '</span></dt><dd class="' + VE.tone(p.total_pnl) + '">' + fmt.signed(p.total_pnl) + '</dd></div>';
    }).join('');
  }
  function renderPerf() {
    setHTML('perfTag', S.paper ? ui.paperTag() : '');
    if (S.paper === null) return;
    if (S.paper) {
      $('perfMeta').textContent = 'paper track';
      var p = S.pap;
      if (!p) { setHTML('perfStats', ''); setHTML('perfState', S.papErr ? ui.error(S.papErr, 'VE_dashRetry') : ''); return; }
      setHTML('perfState', '');
      setHTML('perfStats', [
        statHTML('Closed trades', String(p.closed)),
        statHTML('Win rate', isNum(p.win_rate) ? fmt.num(p.win_rate, 1) + '%' : DASH),
        statHTML('Net P&L', fmt.signed(p.pnl), VE.tone(p.pnl)),
        statHTML('Return', fmt.pct(p.pnl_pct, 2), VE.tone(p.pnl_pct)),
        statHTML('Max drawdown', fmt.pct(p.max_drawdown, 1, false)),
        statHTML('Peak equity', fmt.money(p.peak_equity)),
        statHTML('Best win streak', String(p.best_winning_streak)),
        statHTML('Worst loss streak', String(p.worst_losing_streak)),
      ].join(''));
      // Per-pair split from the rows the API returns (the most recent 30).
      var agg = {};
      (p.recent || []).forEach(function (t) {
        if (!isNum(t.pnl)) return;
        agg[t.pair] = agg[t.pair] || { pair: t.pair, total_pnl: 0, trades: 0 };
        agg[t.pair].total_pnl += Number(t.pnl); agg[t.pair].trades += 1;
      });
      var list = Object.keys(agg).map(function (k) { return agg[k]; }).sort(function (a, b) { return b.total_pnl - a.total_pnl; });
      var note = (p.recent || []).length ? 'from last ' + p.recent.length + ' closed' : '';
      setHTML('perfBest', pairRowsHTML(list.filter(function (x) { return x.total_pnl > 0; }).slice(0, 4), 'No winning pairs yet') +
        (note ? '<div class="pt-1 font-mono text-[10.5px] text-fg-faint">' + note + '</div>' : ''));
      setHTML('perfWorst', pairRowsHTML(list.filter(function (x) { return x.total_pnl < 0; }).reverse().slice(0, 4), 'No losing pairs'));
      return;
    }
    meta('perfMeta', S.perfAt, S.perfErr);
    if (S.perfAt && !S.perfErr) $('perfMeta').textContent = 'lifetime · real money';
    if (!S.report) {
      setHTML('perfStats', ''); setHTML('perfBest', ''); setHTML('perfWorst', '');
      setHTML('perfState', S.perfErr ? ui.error(S.perfErr, 'VE_dashRetry') : ui.skelRows(3));
      return;
    }
    var r = S.report;
    if (!r.total_trades) {
      setHTML('perfStats', ''); setHTML('perfBest', ''); setHTML('perfWorst', '');
      setHTML('perfState', ui.empty('Lifetime stats appear after your first closed real-money trade.', 'insights'));
      return;
    }
    setHTML('perfState', '');
    setHTML('perfStats', [
      statHTML('Trades', String(r.total_trades)),
      statHTML('Win rate', fmt.num(r.win_rate, 1) + '%'),
      statHTML('Net P&L', fmt.signed(r.total_pnl), VE.tone(r.total_pnl)),
      statHTML('Avg hold', isNum(r.avg_duration_minutes) ? fmt.duration(r.avg_duration_minutes * 60000) : DASH),
      statHTML('Avg win', fmt.signed(r.avg_win), 'text-profit'),
      statHTML('Avg loss', fmt.signed(r.avg_loss), 'text-loss'),
      statHTML('Largest win', fmt.signed(r.largest_win), VE.tone(r.largest_win)),
      statHTML('Largest loss', fmt.signed(r.largest_loss), VE.tone(r.largest_loss)),
    ].join(''));
    var pairs = S.pairs || [];
    setHTML('perfBest', pairRowsHTML(pairs.filter(function (x) { return x.total_pnl > 0; }).slice(0, 4), 'No winning pairs yet'));
    setHTML('perfWorst', pairRowsHTML(pairs.filter(function (x) { return x.total_pnl < 0; }).slice(-4).reverse(), 'No losing pairs'));
  }

  // ---------------------------------------------------- reference chart
  function tvSymbol(pair) { return 'BINANCE:' + String(pair).replace('/', '') + '.P'; }
  function mountTV() {
    var sym = S.refSymbol || (function () { var p = openPositions(); return p && p.length ? tvSymbol(p[0].pair) : 'BINANCE:BTCUSDT'; })();
    $('refSymbol').textContent = sym.replace('BINANCE:', '');
    var build = function () {
      if (typeof TradingView === 'undefined') { $('tvChart').innerHTML = ui.error('The TradingView chart could not be loaded.'); return; }
      $('tvChart').innerHTML = '';
      new TradingView.widget({
        autosize: true, symbol: sym, interval: '15', timezone: 'Etc/UTC', theme: 'dark', style: '1',
        locale: 'en', enable_publishing: false, hide_top_toolbar: true, hide_legend: true, save_image: false,
        backgroundColor: '#0E0E10', gridColor: '#1A1A1A', container_id: 'tvChart',
      });
    };
    if (S.tvLoaded) { build(); return; }
    var s = document.createElement('script');
    s.src = 'https://s3.tradingview.com/tv.js';
    s.onload = function () { S.tvLoaded = true; build(); };
    s.onerror = function () { $('tvChart').innerHTML = ui.error('The TradingView chart could not be loaded.'); };
    document.head.appendChild(s);
  }
  function openRef(pair) {
    S.refSymbol = tvSymbol(pair);
    var d = $('refDetails');
    if (d.open) mountTV(); else d.open = true;   // the toggle handler mounts it
    $('cardRef').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  // -------------------------------------------------------------- render
  function renderCore() { renderKpi(); renderPos(); renderAct(); renderEq(); renderClosed(); if (S.paper) renderPerf(); }
  function renderAll() { renderKpi(); renderMargin(); renderReady(); renderPos(); renderOrd(); renderAct(); renderSig(); renderEq(); renderMkt(); renderClosed(); renderPerf(); }

  // -------------------------------------------------------------- events
  document.addEventListener('DOMContentLoaded', function () {
    $('btnBot').addEventListener('click', toggleBot);
    $('btnCloseAll').addEventListener('click', closeAll);
    $('actMore').addEventListener('click', function () { S.actAll = !S.actAll; renderAct(); });
    document.querySelectorAll('.ve-seg [data-range]').forEach(function (b) {
      b.addEventListener('click', function () {
        S.range = Number(b.getAttribute('data-range'));
        document.querySelectorAll('.ve-seg [data-range]').forEach(function (o) { o.setAttribute('aria-pressed', String(o === b)); });
        renderEq();
      });
    });
    $('posRows').addEventListener('click', function (e) {
      var tr = e.target.closest('[data-pos]');
      var p = tr && (openPositions() || [])[Number(tr.getAttribute('data-pos'))];
      if (p) openRef(p.pair);
    });
    $('posCards').addEventListener('click', function (e) {
      var b = e.target.closest('[data-pos-card]');
      if (b) openPosSheet(Number(b.getAttribute('data-pos-card')));
    });
    document.addEventListener('click', function (e) {
      var b = e.target.closest('[data-open-ref]');
      if (b) { VE.sheet.close('posSheet'); openRef(b.getAttribute('data-open-ref')); }
    });
    $('refDetails').addEventListener('toggle', function () { if ($('refDetails').open) mountTV(); });
    // Performance starts collapsed on small screens.
    if (!LG.matches) $('perfDetails').open = false;

    renderAll();
    VE.status.on(onStatus);
    polls.bot = VE.poll(loadBot, 30000);
    polls.core = VE.poll(loadCore, 15000);
    polls.ord = VE.poll(loadOrders, 30000);
    polls.margin = VE.poll(loadMargin, 60000);
    polls.sig = VE.poll(loadSignals, 30000);
    polls.daily = VE.poll(loadDaily, 120000);
    polls.perf = VE.poll(loadPerf, 300000);
    polls.ticker = VE.poll(loadTicker, 60000);
    // Ages ("3h 12m", "scan 12s") keep moving between polls.
    setInterval(function () { if (!document.hidden) { renderPos(); renderOrd(); renderMktScan(); } }, 30000);
  });
})();
