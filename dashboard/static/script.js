let currentState = 'paused';
let chartInstance = null;

// DOM text cache for minimal DOM updates and flash animations
const DOM_CACHE = {};
function updateWithFlash(el, newValue, newClass) {
  if (!el) return;
  const id = el.id || 'no_id';
  
  if (DOM_CACHE[id] !== newValue) {
    el.textContent = newValue;
    DOM_CACHE[id] = newValue;
    
    // Always apply the base classes
    if (newClass) el.className = newClass;
    
    // Only flash if it's an interactive element that should pulse on change (remove skeletons)
    el.classList.remove('skeleton-text');
    
    // Flash animation trigger
    if (newClass && (newClass.includes('pos') || newClass.includes('neg'))) {
      const flashClass = newClass.includes('pos') ? 'flash-pos' : 'flash-neg';
      el.classList.remove('flash-pos', 'flash-neg');
      // trigger reflow
      void el.offsetWidth;
      el.classList.add(flashClass);
    }
  }
}
// Server stores UTC timestamps without a timezone suffix -- force UTC parse
function parseUTC(s) {
  if (!s) return null;
  if (!s.endsWith('Z') && !s.includes('+')) s += 'Z';
  return new Date(s);
}

function fmtDuration(ms) {
  if (ms == null || isNaN(ms) || ms < 0) return '--';
  const m = Math.floor(ms / 60000);
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  return h < 24 ? `${h}h ${m % 60}m` : `${Math.floor(h / 24)}d ${h % 24}h`;
}

function showToast(msg, kind) {
  let holder = document.getElementById('toastHolder');
  if (!holder) {
    holder = document.createElement('div');
    holder.id = 'toastHolder';
    document.body.appendChild(holder);
  }
  const t = document.createElement('div');
  t.className = `toast ${kind || ''}`;
  t.textContent = msg;
  holder.appendChild(t);
  setTimeout(() => t.classList.add('show'), 20);
  setTimeout(() => { t.classList.remove('show'); setTimeout(() => t.remove(), 350); }, 4200);
}

// LIVE ticker -- real prices from Binance Futures public API (was hardcoded demo data)
const TICKER_PAIRS = ['BTC/USDT','ETH/USDT','SOL/USDT','BNB/USDT','XRP/USDT','ADA/USDT','DOGE/USDT','AVAX/USDT'];

async function initTickerTape() {
  const tickerContainer = document.getElementById('tickerTape');
  if (!tickerContainer) return;
  try {
    const results = await Promise.all(TICKER_PAIRS.map(async (pair) => {
      const symbol = pair.replace('/', '');
      const res = await fetch(`https://fapi.binance.com/fapi/v1/ticker/24hr?symbol=${symbol}`);
      const d = await res.json();
      const price = parseFloat(d.lastPrice);
      const pct = parseFloat(d.priceChangePercent);
      return {
        s: pair,
        p: price >= 100 ? price.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2})
                        : price.toPrecision(4),
        d: (pct >= 0 ? '+' : '') + pct.toFixed(2) + '%',
        up: pct >= 0
      };
    }));
    const tapeHTML = results.map(t =>
      `<span class="tick ${t.up?'up':'down'}"><b>${t.s}</b>$${t.p} ${t.d}</span>`
    ).join('');
    tickerContainer.innerHTML = tapeHTML + tapeHTML;
  } catch (e) {
    console.error('Ticker fetch failed', e);
    tickerContainer.innerHTML = '';
  }
}

async function fetchStatus(signal) {
  try {
    const response = await fetch('/api/status', { signal });
    const data = await response.json();

    currentState = data.status || 'paused';
    // Live risk-config values (were hardcoded demo text in the HTML)
    window.maxOpenTrades = data.max_open_trades || window.maxOpenTrades || 5;
    const rrEl = document.getElementById('riskRewardVal');
    if (rrEl && data.risk_reward) rrEl.textContent = `1 : ${data.risk_reward}`;
    const ddEl = document.getElementById('drawdownLimitVal');
    if (ddEl && data.daily_loss_limit_percent) {
      ddEl.innerHTML = `${Number(data.daily_loss_limit_percent).toFixed(1)}% <span style="color:var(--text-muted)">max</span>`;
    }
    const trailEl = document.getElementById('trailingDesc');
    if (trailEl) {
      trailEl.textContent = data.use_trailing_stop
        ? `Enabled - trails ${data.trailing_stop_distance_atr}x ATR behind price`
        : 'Disabled';
    }
    window.slAtrMult = data.stop_loss_atr_multiplier || 1.5;

    // Heartbeat: how long since the bot finished a scan cycle
    const hbEls = [document.getElementById('hbDot'), document.getElementById('hbDotM')];
    const scanEls = [document.getElementById('lastScanText'), document.getElementById('lastScanTextM')];
    const lc = parseUTC(data.last_cycle);
    let scanLabel = 'Scan --', hbClass = 'hb-dot';
    if (lc) {
      const ageS = Math.max(0, Math.round((Date.now() - lc.getTime()) / 1000));
      scanLabel = ageS < 60 ? `Scan ${ageS}s ago` : `Scan ${Math.floor(ageS/60)}m ago`;
      if (ageS > 180) { hbClass = 'hb-dot stale'; scanLabel += ' !'; }
    }
    hbEls.forEach(el => { if (el) el.className = hbClass; });
    scanEls.forEach(el => { if (el) el.textContent = scanLabel; });
    const pulseDot = document.getElementById('pulseDot');
    const statusText = document.getElementById('statusText');
    const pauseBtn = document.getElementById('pauseBtn');

    // Mirrors: desktop topbar + mobile status strip + drawer button
    const pulseDotM = document.getElementById('pulseDotM');
    const statusTextM = document.getElementById('statusTextM');
    const pulseDotMTop = document.getElementById('pulseDotMTop');
    const statusTextMTop = document.getElementById('statusTextMTop');
    const pauseBtnM = document.getElementById('pauseBtnM');
    const running = currentState === 'running';

    let dotClass = 'pulse-dot offline';
    let label = 'Bot offline';
    if (currentState === 'running') {
      dotClass = 'pulse-dot running';
      label = 'Bot running';
    } else if (currentState === 'paused') {
      dotClass = 'pulse-dot paused';
      label = 'Bot paused';
    } else if (currentState === 'error') {
      dotClass = 'pulse-dot error';
      label = 'System error';
    } else if (currentState === 'offline') {
      dotClass = 'pulse-dot offline';
      label = 'Bot offline';
    } else {
      dotClass = 'pulse-dot paused'; // fallback
      label = 'Bot stopped';
    }

    if (pulseDot) pulseDot.className = dotClass;
    if (pulseDotM) pulseDotM.className = dotClass;
    if (pulseDotMTop) pulseDotMTop.className = dotClass;
    if (statusText) statusText.textContent = label;
    if (statusTextM) statusTextM.textContent = label;
    if (statusTextMTop) statusTextMTop.textContent = label;
    if (pauseBtn) {
      pauseBtn.textContent = running ? 'Pause' : 'Resume';
      pauseBtn.className = 'btn btn-ghost';
    }
    if (pauseBtnM) {
      pauseBtnM.innerHTML = running
        ? '<span class="nav-ico nav-ico-pause"></span> Pause bot'
        : '<span class="nav-ico nav-ico-play"></span> Resume bot';
    }

    const pnlEl = document.getElementById('dailyPnl');
    const pnlDelta = document.getElementById('pnlDelta');
    const pnl = data.daily_pnl || 0;
    
    if (pnlEl) {
      const formattedPnl = (pnl >= 0 ? '+' : '-') + '$' + Math.abs(pnl).toFixed(2);
      updateWithFlash(pnlEl, formattedPnl, `hero-value ${pnl >= 0 ? 'pos' : 'neg'}`);
      // Phase 4.3 update collapsed PnL
      const cPnl = document.getElementById('collapsedPnl');
      if (cPnl) {
        cPnl.textContent = formattedPnl;
        cPnl.className = `collapsed-pnl ${pnl >= 0 ? 'pos' : 'neg'}`;
      }
    }
    
    try {
      const balRes = await fetch('/api/wallet_balance');
      const balData = await balRes.json();
      const balanceSub = document.getElementById('balanceSub');
      if (!balData.success) {
        if (balanceSub) {
          const balText = balData.connected === false
            ? 'No exchange connected -- set it up in My Bot'
            : 'Balance unavailable -- check your API key in My Bot';
          updateWithFlash(balanceSub, balText);
        }
      } else {
        const bal = parseFloat(balData.balance);
        if (balanceSub) {
          updateWithFlash(balanceSub, `Balance $${bal.toFixed(2)} - Auto-updating`);
        }
        // PnL % against the REAL wallet balance (was hardcoded $10,000 demo)
        const startOfDay = bal - pnl;
        if (pnlDelta && startOfDay > 0) {
          const deltaPct = (pnl / startOfDay * 100).toFixed(1);
          updateWithFlash(pnlDelta, (pnl >= 0 ? 'Up ' : 'Down ') + Math.abs(deltaPct) + '%', `hero-delta ${pnl >= 0 ? 'pos' : 'neg'}`);
        }
      }
    } catch(err) {
      if (err.name !== 'AbortError') console.debug("Failed to fetch balance", err);
    }

  } catch (e) {
    if (e.name !== 'AbortError') console.debug("Failed to fetch status (suppressed)", e);
  }
}

async function fetchTrades(signal) {
  const tbody = document.getElementById('tradeRows');
  if (tbody && tbody.innerHTML.trim() === '') {
    tbody.innerHTML = `<tr><td colspan="7" style="text-align:center; padding:24px; color:var(--text-muted); font-size:13px;">Loading data...</td></tr>`;
  }
  try {
    const response = await fetch('/api/trades', { signal });
    const trades = await response.json();

    let pnlData = [0];
    let labels = ['Start'];
    let cumulativePnl = 0;
    let realizedPnl = 0;
    let unrealizedPnl = 0;
    let winCount = 0;
    let closedCount = 0;
    let openCount = 0;

    const chartTrades = [...trades].reverse();

    chartTrades.forEach((t) => {
      if (t.status === 'CLOSED') {
        closedCount++;
        const pnl = t.pnl || 0;
        if (pnl > 0) winCount++;
        realizedPnl += pnl;
        cumulativePnl += pnl;
        pnlData.push(cumulativePnl);
        labels.push(`#${t.id}`);
      } else if (t.status === 'OPEN') {
        openCount++;
        unrealizedPnl += (t.pnl || 0);
      }
    });

    const totalTrades = trades.length;
    const winRate = closedCount > 0 ? ((winCount / closedCount) * 100).toFixed(1) : '0.0';

    const winRateVal = document.getElementById('winRateVal');
    const winRateBar = document.getElementById('winRateBar');
    const totalTradesVal = document.getElementById('totalTradesVal');
    const openTradesRatio = document.getElementById('openTradesRatio');
    const realizedPnlEl = document.getElementById('realizedPnl');
    const unrealizedPnlEl = document.getElementById('unrealizedPnl');

    if (winRateVal) updateWithFlash(winRateVal, `${winRate}%`);
    if (winRateBar) winRateBar.style.width = `${Math.min(winRate, 100)}%`;
    if (totalTradesVal) updateWithFlash(totalTradesVal, totalTrades);
    if (openTradesRatio) updateWithFlash(openTradesRatio, `${openCount} / ${window.maxOpenTrades || 5}`);

    if (realizedPnlEl) {
      const rpTxt = (realizedPnl >= 0 ? '+' : '-') + '$' + Math.abs(realizedPnl).toFixed(2);
      updateWithFlash(realizedPnlEl, rpTxt, `v ${realizedPnl >= 0 ? 'pos' : 'neg'}`);
    }

    if (unrealizedPnlEl) {
      const upTxt = (unrealizedPnl >= 0 ? '+' : '-') + '$' + Math.abs(unrealizedPnl).toFixed(2);
      updateWithFlash(unrealizedPnlEl, upTxt, `v ${unrealizedPnl >= 0 ? 'pos' : 'neg'}`);
    }

    renderOpenPositions(trades.filter(t => t.status === 'OPEN'));

    if (tbody) {
      tbody.innerHTML = '';
      trades.filter(t => t.status === 'CLOSED').forEach(t => {
        const tr = document.createElement('tr');
        const pnlVal = t.pnl !== null && t.pnl !== undefined ? t.pnl : 0;
        const pnlStr = t.pnl !== null && t.pnl !== undefined
          ? (pnlVal >= 0 ? '+' : '-') + '$' + Math.abs(pnlVal).toFixed(2)
          : '--';
        const pnlClass = t.pnl !== null && t.pnl !== undefined ? (pnlVal >= 0 ? 'pos' : 'neg') : '';
        const fmtP = (p) => p ? `$${Number(p).toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 4})}` : '--';
        const sideLower = (t.side || 'LONG').toLowerCase();

        // R multiple: PnL vs the dollar risk taken at entry (entry_atr x SL mult x size)
        let rStr = '--';
        if (t.entry_atr && t.amount) {
          const riskDollars = t.entry_atr * (window.slAtrMult || 1.5) * t.amount;
          if (riskDollars > 0) {
            const r = pnlVal / riskDollars;
            rStr = `<span class="${r >= 0 ? 'pos' : 'neg'}">${r >= 0 ? '+' : ''}${r.toFixed(2)}R</span>`;
          }
        }

        const et = parseUTC(t.entry_time), xt = parseUTC(t.exit_time);
        const durStr = (et && xt) ? fmtDuration(xt - et) : '--';
        const reason = t.exit_reason || '--';
        const reasonClass = /profit|trailing/i.test(reason) ? 'win' : (/stop/i.test(reason) ? 'lose' : '');

        tr.onclick = () => {
          if (window.innerWidth <= 620) openPositionSheet(t, false);
        };

        tr.innerHTML = `
          <td class="pair-cell">
            <div><b>${t.pair}</b> <span class="side-tag ${sideLower}">${t.side}</span></div>
            <div class="mob-identifier">${reason} &bull; ${durStr}</div>
          </td>
          <td data-label="P&L" class="pnl-cell ${pnlClass}">${pnlStr}</td>
          <td data-label="R multiple">${rStr}</td>
          <td data-label="Entry">${fmtP(t.entry_price)}</td>
          <td data-label="Exit">${fmtP(t.exit_price)}</td>
          <td data-label="Duration">${durStr}</td>
          <td data-label="Exit reason"><span class="reason-badge ${reasonClass}">${reason}</span></td>
        `;
        tbody.appendChild(tr);
      });
    }

    updateChart(labels, pnlData, cumulativePnl);

  } catch (e) {
    if (e.name !== 'AbortError') console.debug("Failed to fetch trades (suppressed)", e);
    const tbody = document.getElementById('tradeRows');
    if (tbody) {
      tbody.innerHTML = `<tr><td colspan="7" style="text-align:center; padding: 24px;">
        <div style="color:var(--loss); margin-bottom:8px; font-size:13px;">Unable to load trading data</div>
        <button class="btn btn-ghost" onclick="fetchTrades()" style="font-size:12px; padding:6px 12px; border-radius:4px;">Retry</button>
      </td></tr>`;
    }
  }
}

function renderOpenPositions(openTrades) {
  const card = document.getElementById('openPositionsCard');
  const tbody = document.getElementById('openPositionRows');
  if (!card || !tbody) return;
  if (!openTrades.length) { card.style.display = 'none'; return; }
  card.style.display = '';
  tbody.innerHTML = '';
  openTrades.forEach(t => {
    const tr = document.createElement('tr');
    const fmtP = (p) => p ? `$${Number(p).toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 4})}` : '--';
    const pnlVal = t.pnl || 0;
    const pnlStr = (pnlVal >= 0 ? '+' : '-') + '$' + Math.abs(pnlVal).toFixed(2);
    const sideLower = (t.side || 'LONG').toLowerCase();
    const age = fmtDuration(Date.now() - (parseUTC(t.entry_time)?.getTime() || Date.now()));

    // Where is price between SL and TP? (0% = at stop, 100% = at target)
    let progHTML = '--';
    if (t.stop_loss && t.take_profit && t.current_price) {
      const sl = t.stop_loss, tp = t.take_profit, now = t.current_price, entry = t.entry_price;
      const span = t.side === 'LONG' ? (tp - sl) : (sl - tp);
      const pos = t.side === 'LONG' ? (now - sl) : (sl - now);
      const entryPos = t.side === 'LONG' ? (entry - sl) : (sl - entry);
      if (span > 0) {
        const pct = Math.max(0, Math.min(100, pos / span * 100));
        const ePct = Math.max(0, Math.min(100, entryPos / span * 100));
        progHTML = `<div class="sl-tp-bar" title="SL ${fmtP(sl)} -> TP ${fmtP(tp)}">
          <div class="sl-tp-fill ${pnlVal >= 0 ? '' : 'neg'}" style="width:${pct.toFixed(1)}%"></div>
          <div class="sl-tp-entry" style="left:${ePct.toFixed(1)}%"></div>
        </div>`;
      }
    }

    // Phase 4.4 Swipe to Close logic
    let swipeStartX = 0;
    let swipeStartY = 0;
    let swipeCurrentX = 0;
    let isSwiping = false;
    let isVertical = false;

    tr.addEventListener('touchstart', (e) => {
      if (window.innerWidth > 620) return;
      if (window.activeSwipeRow && window.activeSwipeRow !== tr) {
        window.activeSwipeRow.style.transform = 'translateX(0)';
        window.activeSwipeRow = null;
        document.getElementById('swipeCloseBtn').style.display = 'none';
      }
      swipeStartX = e.touches[0].clientX;
      swipeStartY = e.touches[0].clientY;
      isSwiping = true;
      isVertical = false;
      swipeCurrentX = 0;
      tr.style.transition = 'none';
    }, { passive: true });

    tr.addEventListener('touchmove', (e) => {
      if (!isSwiping || window.innerWidth > 620) return;
      const dx = e.touches[0].clientX - swipeStartX;
      const dy = e.touches[0].clientY - swipeStartY;
      
      if (Math.abs(dy) > 10 && Math.abs(dy) > Math.abs(dx) && swipeCurrentX === 0) {
        isSwiping = false;
        isVertical = true;
        return;
      }
      
      if (dx > 0 && swipeCurrentX === 0) return;
      
      if (dx < -10 && !isVertical) {
        window.isSwipingCard = true;
        swipeCurrentX = dx;
        
        const btn = document.getElementById('swipeCloseBtn');
        if (btn.style.display !== 'flex') {
          const rect = tr.getBoundingClientRect();
          btn.style.display = 'flex';
          btn.style.top = (rect.top + window.scrollY) + 'px';
          btn.style.left = (rect.right + window.scrollX - 80) + 'px';
          btn.style.height = rect.height + 'px';
          btn.onclick = () => {
            // Phase 4.4 Final: No backend API exists for single-close yet.
            // Do not pretend it works. Show an explicit unsupported message.
            showToast('Single-position close is currently unavailable. Use Close All.', 'warn');
            
            // Snap back the card after tap
            btn.style.display = 'none';
            tr.style.transform = 'translateX(0)';
            window.activeSwipeRow = null;
          };
        }
        
        tr.style.position = 'relative';
        tr.style.zIndex = '100';
        tr.style.transform = `translateX(${Math.max(dx, -90)}px)`;
      }
    }, { passive: true });

    tr.addEventListener('touchend', (e) => {
      if (!isSwiping) return;
      isSwiping = false;
      tr.style.transition = 'transform 0.2s cubic-bezier(0.4, 0, 0.2, 1)';
      
      if (swipeCurrentX < -50) {
        tr.style.transform = 'translateX(-80px)';
        window.activeSwipeRow = tr;
      } else {
        tr.style.transform = 'translateX(0)';
        document.getElementById('swipeCloseBtn').style.display = 'none';
        window.activeSwipeRow = null;
      }
      
      setTimeout(() => { window.isSwipingCard = false; }, 50);
    });

    tr.onclick = () => {
      if (window.isSwipingCard) return;
      if (window.innerWidth <= 620) openPositionSheet(t, true);
    };

    tr.innerHTML = `
      <td class="pair-cell">
        <div><b>${t.pair}</b> <span class="side-tag ${sideLower}">${t.side}</span></div>
        <div class="mob-identifier">${age}</div>
      </td>
      <td data-label="Unrealized P&L" class="pnl-cell ${pnlVal >= 0 ? 'pos' : 'neg'}">${pnlStr}</td>
      <td data-label="Entry">${fmtP(t.entry_price)}</td>
      <td data-label="Now">${fmtP(t.current_price)}</td>
      <td data-label="SL -> TP" style="min-width:140px;">${progHTML}</td>
      <td data-label="Age">${age}</td>
    `;
    tbody.appendChild(tr);
  });
}

async function fetchWeekStrip() {
  try {
    const res = await fetch('/api/daily_report');
    const days = await res.json();
    const strip = document.getElementById('weekStrip');
    if (!strip) return;
    const last7 = days.slice(0, 7).reverse();
    if (!last7.length) { strip.innerHTML = '<span class="ws-empty">No closed trades yet</span>'; return; }
    const maxAbs = Math.max(...last7.map(d => Math.abs(d.daily_pnl)), 0.01);
    strip.innerHTML = last7.map(d => {
      const h = Math.max(8, Math.abs(d.daily_pnl) / maxAbs * 46);
      const up = d.daily_pnl >= 0;
      const dt = new Date(d.date + 'T00:00:00Z');
      const label = dt.toLocaleDateString(undefined, {weekday: 'short', timeZone: 'UTC'});
      return `<div class="ws-day" title="${d.date}: ${up ? '+' : ''}$${d.daily_pnl} - ${d.wins}W/${d.losses}L (${d.win_rate}%)">
        <div class="ws-val ${up ? 'pos' : 'neg'}">${up ? '+' : '-'}$${Math.abs(d.daily_pnl).toFixed(2)}</div>
        <div class="ws-bar ${up ? 'up' : 'down'}" style="height:${h.toFixed(0)}px"></div>
        <div class="ws-label">${label}</div>
      </div>`;
    }).join('');
  } catch (e) { console.debug('Week strip poll failed (suppressed)', e); }
}

async function fetchPairBreakdown() {
  try {
    const res = await fetch('/api/pair_breakdown');
    const pairs = await res.json();
    const best = document.getElementById('bestPairs');
    const worst = document.getElementById('worstPairs');
    if (!best || !worst || !pairs.length) return;
    const row = (p) => `<div class="stat-row"><span class="l">${p.pair} <span style="color:var(--text-faint)">x${p.trades}</span></span>
      <span class="v ${p.total_pnl >= 0 ? 'pos' : 'neg'}">${p.total_pnl >= 0 ? '+' : '-'}$${Math.abs(p.total_pnl).toFixed(2)}</span></div>`;
    best.innerHTML = pairs.filter(p => p.total_pnl > 0).slice(0, 4).map(row).join('') || '<div class="stat-row"><span class="l">No winners yet</span></div>';
    worst.innerHTML = pairs.filter(p => p.total_pnl < 0).slice(-4).reverse().map(row).join('') || '<div class="stat-row"><span class="l">No losers 🎉</span></div>';
  } catch (e) { console.debug('Pair breakdown poll failed (suppressed)', e); }
}

function updateChart(labels, data, finalPnl) {
  const chartCanvas = document.getElementById('equityChart');
  if (!chartCanvas) return;
  const ctx = chartCanvas.getContext('2d');

  if (!data || data.length === 0 || (data.length === 1 && data[0] === 0 && labels.length <= 1)) {
    if (chartInstance) { chartInstance.destroy(); chartInstance = null; }
    ctx.clearRect(0,0,chartCanvas.width,chartCanvas.height);
    ctx.font = '13px Inter';
    ctx.fillStyle = '#9CA3AF'; // var(--text-muted)
    ctx.textAlign = 'center';
    ctx.fillText('Awaiting first closed trade...', chartCanvas.width/2, chartCanvas.height/2);
    return;
  }

  const isProfitable = finalPnl >= 0;
  const strokeColor = isProfitable ? '#10B981' : '#EF4444'; // Using Phase 1 Premium Colors
  
  const gradient = ctx.createLinearGradient(0, 0, 0, 220);
  if (isProfitable) {
    gradient.addColorStop(0, 'rgba(16, 185, 129, 0.28)');
    gradient.addColorStop(1, 'rgba(16, 185, 129, 0)');
  } else {
    gradient.addColorStop(0, 'rgba(239, 68, 68, 0.28)');
    gradient.addColorStop(1, 'rgba(239, 68, 68, 0)');
  }

  if (chartInstance) {
    chartInstance.data.labels = labels;
    chartInstance.data.datasets[0].data = data;
    chartInstance.data.datasets[0].borderColor = strokeColor;
    chartInstance.data.datasets[0].backgroundColor = gradient;
    chartInstance.update('none');
    return;
  }

  chartInstance = new Chart(ctx, {
    type: 'line',
    data: {
      labels: labels,
      datasets: [{
        data: data,
        borderColor: strokeColor,
        backgroundColor: gradient,
        borderWidth: 2,
        pointRadius: 0,
        pointHoverRadius: 4,
        pointHoverBackgroundColor: strokeColor,
        tension: 0.4, // Smoother premium curve
        fill: true,
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: {
        mode: 'index',
        intersect: false,
      },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: '#111827',
          borderColor: '#374151',
          borderWidth: 1,
          titleFont: { family: 'JetBrains Mono', size: 11 },
          bodyFont: { family: 'JetBrains Mono', size: 12 },
          padding: 10,
          displayColors: false,
          callbacks: {
            label: (c) => 'PnL: ' + (c.parsed.y >= 0 ? '+' : '') + '$' + c.parsed.y.toFixed(2)
          }
        }
      },
      scales: {
        x: { display: false },
        y: { display: false }
      }
    }
  });
}

let actionPending = false;

async function toggleBot() {
  if (actionPending) return;
  actionPending = true;

  const btn = document.getElementById('pauseBtn');
  const btnM = document.getElementById('pauseBtnM');
  const originalText = btn ? btn.textContent : '';
  const originalMText = btnM ? btnM.innerHTML : '';
  
  if (btn) btn.textContent = 'Loading...';
  if (btnM) btnM.innerHTML = '<span class="nav-ico"></span> Loading...';

  const newState = currentState === 'running' ? 'paused' : 'running';
  try {
    await fetch('/api/control', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: newState })
    });
    await fetchStatus();
    showToast(`Bot successfully ${newState}.`, 'success');
  } catch (e) {
    console.error("Failed to toggle bot", e);
    showToast(`Failed to ${newState} bot.`, 'error');
    if (btn) btn.textContent = originalText;
    if (btnM) btnM.innerHTML = originalMText;
  } finally {
    actionPending = false;
  }
}

function showConfirmModal(title, body, confirmText, onConfirm) {
  const backdrop = document.getElementById('globalModalBackdrop');
  const modal = document.getElementById('globalModal');
  const titleEl = document.getElementById('globalModalTitle');
  const bodyEl = document.getElementById('globalModalBody');
  const cancelBtn = document.getElementById('globalModalCancel');
  const confirmBtn = document.getElementById('globalModalConfirm');

  titleEl.textContent = title;
  bodyEl.innerHTML = body;
  confirmBtn.textContent = confirmText;

  const hide = () => {
    backdrop.style.display = 'none';
    modal.style.display = 'none';
  };

  cancelBtn.onclick = hide;
  backdrop.onclick = hide;
  
  confirmBtn.onclick = () => {
    hide();
    onConfirm();
  };

  backdrop.style.display = 'block';
  modal.style.display = 'block';
}

function closeAllPositions() {
  if (actionPending) return;
  const btn = document.getElementById('closeAllBtn');
  const initialText = btn ? btn.textContent : '';

  showConfirmModal(
    '🚨 Close All Positions',
    'Are you sure you want to close ALL open positions on Binance and PAUSE the bot? This action cannot be undone.',
    'Close All & Pause',
    async () => {
      actionPending = true;
      if (btn) btn.textContent = 'Closing...';
      try {
        const res = await fetch('/api/close_all', { method: 'POST' });
        const data = await res.json();
        if (data.success) {
          showToast(`🚨 Closed ${data.closed_count} position(s). Bot PAUSED.`, 'warn');
          currentState = 'paused';
          fetchStatus();
          fetchTrades();
        } else {
          showToast("Emergency close failed: " + (data.message || "Unknown error"), 'error');
        }
      } catch (e) {
        showToast("Emergency close request error: " + e, 'error');
      } finally {
        actionPending = false;
        if (btn) btn.textContent = initialText;
      }
    }
  );
}

// ===== PHASE 4: BOTTOM SHEET =====
const posBottomSheet = document.getElementById('posBottomSheet');
const posSheetContent = document.getElementById('posSheetContent');
const posSheetHeader = document.getElementById('posSheetHeader');

if (posBottomSheet) {
  posBottomSheet.addEventListener('click', (e) => {
    if (e.target === posBottomSheet) closeBottomSheet();
  });
  
  // Swipe down to dismiss
  let startY = 0;
  let currentY = 0;
  const sheet = document.getElementById('posSheet');
  
  sheet.addEventListener('touchstart', (e) => {
    if (e.target.closest('.bs-content')) return; // let inner content scroll
    startY = e.touches[0].clientY;
  }, { passive: true });
  
  sheet.addEventListener('touchmove', (e) => {
    if (e.target.closest('.bs-content')) return;
    currentY = e.touches[0].clientY;
    const dy = currentY - startY;
    if (dy > 0) {
      sheet.style.transform = `translateY(${dy}px)`;
    }
  }, { passive: true });
  
  sheet.addEventListener('touchend', () => {
    if (currentY - startY > 100) {
      closeBottomSheet();
    } else {
      sheet.style.transform = '';
    }
    startY = 0;
    currentY = 0;
  });
}

function closeBottomSheet() {
  if (posBottomSheet) posBottomSheet.classList.remove('active');
  setTimeout(() => {
    if (document.getElementById('posSheet')) {
      document.getElementById('posSheet').style.transform = '';
    }
  }, 300);
}

function openPositionSheet(t, isOpen) {
  if (!posBottomSheet || !posSheetContent || !posSheetHeader) return;
  
  const fmtP = (p) => p ? `$${Number(p).toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 4})}` : '--';
  const sideLower = (t.side || 'LONG').toLowerCase();
  const pnlVal = t.pnl || 0;
  const pnlStr = (pnlVal >= 0 ? '+' : '-') + '$' + Math.abs(pnlVal).toFixed(2);
  const pnlClass = pnlVal >= 0 ? 'pos' : 'neg';
  
  posSheetHeader.innerHTML = `
    <div><b>${t.pair}</b> <span class="side-tag ${sideLower}">${t.side}</span></div>
    <div class="v ${pnlClass}">${pnlStr}</div>
  `;
  
  let html = '';
  
  if (isOpen) {
    const age = fmtDuration(Date.now() - (parseUTC(t.entry_time)?.getTime() || Date.now()));
    let progHTML = '--';
    if (t.stop_loss && t.take_profit && t.current_price) {
      const sl = t.stop_loss, tp = t.take_profit, now = t.current_price, entry = t.entry_price;
      const span = t.side === 'LONG' ? (tp - sl) : (sl - tp);
      const pos = t.side === 'LONG' ? (now - sl) : (sl - now);
      const entryPos = t.side === 'LONG' ? (entry - sl) : (sl - entry);
      if (span > 0) {
        const pct = Math.max(0, Math.min(100, pos / span * 100));
        const ePct = Math.max(0, Math.min(100, entryPos / span * 100));
        progHTML = `<div class="sl-tp-bar" style="margin-top:4px;" title="SL ${fmtP(sl)} -> TP ${fmtP(tp)}">
          <div class="sl-tp-fill ${pnlVal >= 0 ? '' : 'neg'}" style="width:${pct.toFixed(1)}%"></div>
          <div class="sl-tp-entry" style="left:${ePct.toFixed(1)}%"></div>
        </div>`;
      }
    }
    
    html = `
      <div class="split-row"><div class="l">Entry Price</div><div class="v">${fmtP(t.entry_price)}</div></div>
      <div class="split-row"><div class="l">Current Price</div><div class="v">${fmtP(t.current_price)}</div></div>
      <div class="split-row"><div class="l">Position Age</div><div class="v">${age}</div></div>
      <div style="margin-top: 16px; margin-bottom: 8px;" class="l">SL -> TP Progress</div>
      <div>${progHTML}</div>
      <div class="split-row" style="margin-top: 8px; font-size: 11px; color: var(--text-muted);">
        <div>SL: ${fmtP(t.stop_loss)}</div>
        <div>TP: ${fmtP(t.take_profit)}</div>
      </div>
    `;
  } else {
    let rStr = '--';
    if (t.entry_atr && t.amount) {
      const riskDollars = t.entry_atr * (window.slAtrMult || 1.5) * t.amount;
      if (riskDollars > 0) {
        const r = pnlVal / riskDollars;
        rStr = `<span class="${r >= 0 ? 'pos' : 'neg'}">${r >= 0 ? '+' : ''}${r.toFixed(2)}R</span>`;
      }
    }
    const et = parseUTC(t.entry_time), xt = parseUTC(t.exit_time);
    const durStr = (et && xt) ? fmtDuration(xt - et) : '--';
    const reason = t.exit_reason || '--';
    const reasonClass = /profit|trailing/i.test(reason) ? 'win' : (/stop/i.test(reason) ? 'lose' : '');
    
    html = `
      <div class="split-row"><div class="l">R Multiple</div><div class="v">${rStr}</div></div>
      <div class="split-row"><div class="l">Entry Price</div><div class="v">${fmtP(t.entry_price)}</div></div>
      <div class="split-row"><div class="l">Exit Price</div><div class="v">${fmtP(t.exit_price)}</div></div>
      <div class="split-row"><div class="l">Duration</div><div class="v">${durStr}</div></div>
      <div class="split-row"><div class="l">Exit Reason</div><div class="v"><span class="reason-badge ${reasonClass}">${reason}</span></div></div>
    `;
  }
  
  posSheetContent.innerHTML = html;
  posBottomSheet.classList.add('active');
};

let statusAbortController = null;
async function pollCore() {
  if (statusAbortController) statusAbortController.abort();
  statusAbortController = new AbortController();
  const signal = statusAbortController.signal;
  
  try {
    const timeoutId = setTimeout(() => statusAbortController.abort(), 8000); // 8s timeout
    await Promise.all([
      fetchStatus(signal),
      fetchTrades(signal)
    ]);
    clearTimeout(timeoutId);
  } catch (e) {
    if (e.name !== 'AbortError') console.debug("Core poll failed (suppressed network error)", e);
  } finally {
    setTimeout(pollCore, 10000);
  }
}

async function pollTicker() {
  try { await initTickerTape(); } catch (e) { console.debug("Ticker poll failed", e); }
  finally { setTimeout(pollTicker, 30000); }
}

async function pollStats() {
  try { await fetchWeekStrip(); await fetchPairBreakdown(); } catch (e) { console.debug("Stats poll failed", e); }
  finally { setTimeout(pollStats, 60000); }
}

// Kick off polling cycles
pollCore();
pollTicker();
pollStats();

// ===== PHASE 4.2: PULL TO REFRESH =====
const ptrIndicator = document.getElementById('ptr-indicator');
let ptrStartY = 0;
let ptrCurrentY = 0;
let isPulling = false;
let isRefreshing = false;
let ptrDistance = 0;

if (ptrIndicator && window.innerWidth <= 620) {
  document.addEventListener('touchstart', (e) => {
    // Only trigger if at the very top and not currently refreshing
    if (window.scrollY <= 0 && !isRefreshing) {
      ptrStartY = e.touches[0].clientY;
      isPulling = true;
    }
  }, { passive: true });

  document.addEventListener('touchmove', (e) => {
    if (!isPulling) return;
    
    // If scrolled down natively, cancel pull
    if (window.scrollY > 0) {
      isPulling = false;
      return;
    }
    
    ptrCurrentY = e.touches[0].clientY;
    const dy = ptrCurrentY - ptrStartY;
    
    if (dy > 0) {
      // User is pulling down
      ptrDistance = dy * 0.4; // Friction factor
      const maxPull = 80;
      const pullPercent = Math.min(ptrDistance / maxPull, 1);
      
      ptrIndicator.classList.add('pulling');
      ptrIndicator.style.opacity = Math.min(pullPercent * 2, 1).toString();
      ptrIndicator.style.transform = `translateX(-50%) translateY(${Math.min(ptrDistance, maxPull)}px) scale(${0.5 + pullPercent * 0.5}) rotate(${pullPercent * 180}deg)`;
    } else {
      ptrDistance = 0;
    }
  }, { passive: true });

  document.addEventListener('touchend', () => {
    if (!isPulling) return;
    isPulling = false;
    ptrIndicator.classList.remove('pulling');
    
    if (ptrDistance > 60) {
      // Deliberate threshold reached -> Trigger Refresh
      isRefreshing = true;
      ptrIndicator.style.transform = ''; // clear inline style to let CSS handle refreshing position
      ptrIndicator.classList.add('refreshing');
      
      // Reuse existing pollCore logic
      pollCore().finally(() => {
        // Enforce a minimum delay so the spinner is visible to the user
        setTimeout(() => {
          isRefreshing = false;
          ptrIndicator.classList.remove('refreshing');
        }, 500);
      });
    } else {
      // Threshold not met -> Reset
      ptrIndicator.style.opacity = '0';
      ptrIndicator.style.transform = '';
    }
    ptrDistance = 0;
  });
}

// ===== PHASE 4.3: MOBILE SCROLL COLLAPSE HEADER =====
const topbar = document.querySelector('.topbar');
let ticking = false;

window.addEventListener('scroll', () => {
  if (window.innerWidth > 620 || !topbar) return;
  
  if (!ticking) {
    window.requestAnimationFrame(() => {
      // Phase 4.4 Snap back open row on scroll
      if (window.activeSwipeRow) {
        window.activeSwipeRow.style.transform = 'translateX(0)';
        const btn = document.getElementById('swipeCloseBtn');
        if (btn) btn.style.display = 'none';
        window.activeSwipeRow = null;
      }

      if (window.scrollY > 60) {
        if (!topbar.classList.contains('collapsed')) {
          topbar.classList.add('collapsed');
        }
      } else {
        if (topbar.classList.contains('collapsed')) {
          topbar.classList.remove('collapsed');
        }
      }
      ticking = false;
    });
    ticking = true;
  }
}, { passive: true });

// Share PnL Card Image Generation
async function sharePnL(cardId) {
  const card = document.getElementById(cardId);
  if (!card) return;
  if (typeof html2canvas === 'undefined') {
    showToast('Image generation library not loaded yet.', 'error');
    return;
  }
  
  // Customizations for screenshot
  const watermark = card.querySelector('.pnl-watermark');
  const shareBtn = card.querySelector('.share-btn');
  if (watermark) watermark.style.display = 'block';
  if (shareBtn) shareBtn.style.display = 'none';

  try {
    const canvas = await html2canvas(card, {
      scale: 2,
      useCORS: true,
      logging: false,
      backgroundColor: getComputedStyle(card).backgroundColor || '#121212'
    });
    
    // Revert customizations
    if (watermark) watermark.style.display = 'none';
    if (shareBtn) shareBtn.style.display = 'block';

    const dataUrl = canvas.toDataURL('image/png');
    
    // Try to use native Web Share API
    if (navigator.share && navigator.canShare) {
      canvas.toBlob(async (blob) => {
        const file = new File([blob], 'SignalDeck-PnL.png', { type: 'image/png' });
        if (navigator.canShare({ files: [file] })) {
          try {
            await navigator.share({
              files: [file],
              title: 'My SignalDeck P&L',
              text: 'Check out my latest P&L from SignalDeck!'
            });
            showToast('Shared successfully!', 'success');
            return;
          } catch (e) {
            console.log('Share canceled or failed', e);
            // Fallback to download if user cancels or it fails
          }
        } else {
            downloadImage(dataUrl);
        }
      });
    } else {
      // Fallback for desktop / unsupported browsers
      downloadImage(dataUrl);
    }
  } catch (err) {
    console.error('Error generating PnL image:', err);
    showToast('Failed to generate image.', 'error');
    if (watermark) watermark.style.display = 'none';
    if (shareBtn) shareBtn.style.display = 'block';
  }
}

function downloadImage(dataUrl) {
  const a = document.createElement('a');
  a.href = dataUrl;
  a.download = 'SignalDeck-PnL.png';
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  showToast('Image downloaded!', 'success');
}
