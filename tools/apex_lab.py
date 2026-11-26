"""VIZHI APEX lab - offline replay and walk-forward test. READ-ONLY research.

No orders, no database, no engine state, no API keys: public candles only
(ccxt), cached as CSV under --cache-dir.

    venv/bin/python tools/apex_lab.py --exchange gate --top 30 --days 365
    venv/bin/python tools/apex_lab.py --cached ...          # reuse the CSVs
    venv/bin/python tools/apex_lab.py --selfcheck ...       # look-ahead check

What it does
------------
1. Setups. ApexStrategy._setup(frame, e) is asked about every closed 1h bar
   `e` of every pair. It reads bars 0..e only (pivots are confirmed by the
   bars to their right, the 4h trend uses 4h bars that had CLOSED by bar e's
   close, indicators are causal). --selfcheck proves this on the data: the
   setup judged on the full history equals the setup judged on a frame cut
   at bar e with every indicator recomputed.
2. Leader. BTC's 4h ADX and its 7-day direction AS OF each setup bar's close.
3. Variants. ADX floor in --floors (default off,0,20,25,30,35; full ADX
   --full-adx) x entry mode limit / market.
     limit : an order rests at the setup's level for --ttl-bars; it fills
             only if price trades THROUGH the level by --limit-through-bps
             (a touch is not a fill). Not filled -> counted, no trade.
     market: fill at the next bar's open plus --slippage-bps. If the fill is
             worse than the signal-bar close by more than --max-slip-bps,
             the trade is SKIPPED (slippage cap).
   A setup whose own bar already ran its stop is skipped (as live does).
   Stop and target on the same bar -> stop (conservative). On a limit
   fill bar only the stop is checked (the order of prices inside the bar is
   unknown). Stops exit at stop minus slippage, taker fee; targets at the
   target, maker fee. Funding is charged at --funding-bps-8h against every
   position (an assumption - real funding varies by pair and sign).
   One position or resting order per pair at a time; cooldown after exit.
4. Results in R, net of fees, slippage and funding: count, win %, profit
   factor, expectancy with a bootstrap 95 % interval, average win/loss,
   max drawdown, longest losing run, trades/day, long vs short, by regime,
   fee share, non-fills, slippage skips.
5. Walk-forward. Rolling windows: on each TRAIN window the ADX floor with
   the best expectancy (>= --min-train-trades, ties -> higher floor) is
   chosen using only trades that also EXITED inside that window; it is then
   scored on the next TEST window it never saw. Only the test windows'
   trades make the out-of-sample result.

Verdict: "candidate edge" only if the out-of-sample expectancy is > 0 with
>= 100 trades AND its bootstrap lower bound is > 0. Anything else is "no
proven edge". This is evidence for a decision, not a promise of profit.

Known limits: pairs chosen by today's volume (survivorship bias - use
--pairs for a fixed list); no portfolio-level position cap or shared
margin; funding is a flat assumption; ADX/EMA use the full history while
the engine sees 200-250 bars (small warm-up differences).
"""
from __future__ import annotations

import argparse
import collections
import math
import os
import pathlib
import sys
import time

import numpy as np
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.adaptive_strategy import _Frame, _TF_SECONDS          # noqa: E402
from core.apex_strategy import ApexStrategy, CONFIG_KEY         # noqa: E402
from core.indicators import Indicators                          # noqa: E402

STRATEGY_DEFAULTS = {
    "adx_period": 14, "atr_period": 14, "ema_long_period": 21, "ema_short_period": 9,
    "ema_trend_period": 200, "macd_fast": 12, "macd_signal": 9, "macd_slow": 26,
    "rsi_period": 14, "volume_ma_period": 20,
}


# ----------------------------------------------------------------- config
def load_config(path=None):
    import yaml
    for p in ([path] if path else [ROOT / "config.yaml", ROOT / "config.example.yaml"]):
        if p and os.path.exists(p):
            with open(p) as fh:
                cfg = yaml.safe_load(fh) or {}
            break
    else:
        cfg = {}
    cfg.setdefault("timeframe", "1h")
    cfg.setdefault("htf_timeframe", "4h")
    st = dict(STRATEGY_DEFAULTS)
    st.update(cfg.get("strategy") or {})
    cfg["strategy"] = st
    return cfg


# ------------------------------------------------------------------- data
def fetch_paged(ex, symbol, timeframe, since_ms):
    now = ex.milliseconds()
    step = ex.parse_timeframe(timeframe) * 1000
    rows, since = {}, since_ms
    while since < now:
        batch = ex.fetch_ohlcv(symbol, timeframe, since=since, limit=1000)
        if not batch:
            break
        for b in batch:
            rows[b[0]] = b
        nxt = batch[-1][0] + step
        if nxt <= since:
            break
        since = nxt
        time.sleep(ex.rateLimit / 1000)
    df = pd.DataFrame(sorted(rows.values()),
                      columns=["timestamp", "open", "high", "low", "close", "volume"])
    # The candle still forming is not a closed bar.
    if len(df) and df["timestamp"].iloc[-1] + step > now:
        df = df.iloc[:-1]
    return df


def _cache_path(cache_dir, exchange, pair, tf):
    return pathlib.Path(cache_dir) / f"{exchange}_{pair.replace('/', '-')}_{tf}.csv"


def top_pairs(ex, n):
    """Today's most traded USDT-margined perpetuals (survivorship bias!)."""
    markets = ex.load_markets()
    swaps = {s: m for s, m in markets.items()
             if m.get("swap") and m.get("linear") and m.get("quote") == "USDT" and m.get("active", True)}
    tickers = ex.fetch_tickers(list(swaps))
    ranked = sorted(swaps, key=lambda s: -(tickers.get(s, {}).get("quoteVolume") or 0))
    return [f"{swaps[s]['base']}/USDT" for s in ranked[:n]]


def load_candles(args, pairs, tf):
    out = {}
    ex = None
    since_ms = int((pd.Timestamp.utcnow() - pd.Timedelta(days=args.days + 30)).timestamp() * 1000)
    for pair in pairs:
        path = _cache_path(args.cache_dir, args.exchange, pair, tf)
        if args.cached and path.exists():
            df = pd.read_csv(path)
        else:
            if ex is None:
                import ccxt
                ex = getattr(ccxt, args.ccxt_id)({"enableRateLimit": True, "timeout": 30000,
                                                  "options": {"defaultType": "swap"}})
                ex.load_markets()
            sym = f"{pair}:USDT"
            try:
                df = fetch_paged(ex, sym, tf, since_ms)
            except Exception as e:                         # one pair must not end the run
                print(f"  ! {pair} {tf}: {type(e).__name__}: {e}")
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            df.to_csv(path, index=False)
        if df is None or df.empty:
            continue
        df = df.copy()
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms") \
            if np.issubdtype(df["timestamp"].dtype, np.number) else pd.to_datetime(df["timestamp"])
        out[pair] = df.reset_index(drop=True)
    return out


def check_integrity(df, tf_s):
    """(duplicates, gaps, bad bars) - reported, never silently fixed."""
    ts = df["timestamp"]
    dup = int(ts.duplicated().sum())
    d = ts.diff().dt.total_seconds().dropna()
    gaps = int((d > tf_s).sum())
    bad = int(((df["high"] < df[["open", "close"]].max(axis=1)) |
               (df["low"] > df[["open", "close"]].min(axis=1)) |
               (df[["open", "high", "low", "close"]] <= 0).any(axis=1)).sum())
    return dup, gaps, bad


def with_indicators(df, cfg):
    return Indicators.add_all_indicators(df.copy(), cfg["strategy"])


# ----------------------------------------------------------------- leader
def leader_series(leader_df, leader_htf, pair_df, tf_s, htf_s, adx_period=14, dir_bars=168):
    """Leader 4h ADX and 7-day direction as of each pair bar's close."""
    import ta
    adx = ta.trend.ADXIndicator(leader_htf["high"].astype(float), leader_htf["low"].astype(float),
                                leader_htf["close"].astype(float), window=adx_period).adx().to_numpy()
    h_close_t = leader_htf["timestamp"].to_numpy() + np.timedelta64(htf_s, "s")
    bar_close_t = pair_df["timestamp"].to_numpy() + np.timedelta64(tf_s, "s")
    rows = np.searchsorted(h_close_t, bar_close_t, side="right")       # closed 4h bars
    adx_at = np.where(rows > 0, adx[np.clip(rows - 1, 0, len(adx) - 1)], np.nan)

    lc = leader_df.drop_duplicates("timestamp").set_index("timestamp")["close"].astype(float)
    now = lc.reindex(pair_df["timestamp"]).to_numpy()
    then = lc.shift(dir_bars).reindex(pair_df["timestamp"]).to_numpy()
    direction = np.where(now > then, "LONG", np.where(now < then, "SHORT", None))
    direction = np.where(np.isfinite(now) & np.isfinite(then), direction, None)
    return adx_at, direction


# ----------------------------------------------------------------- setups
def find_setups(strat, df_i, htf_i, pair, funnel):
    fr = _Frame(df_i, htf_i, strat.pivot_left, strat.pivot_right, strat.trend_ema)
    strat._ctx_user = pair
    strat.funnel[pair] = funnel
    out = {}
    for e in range(strat._min_bars - 1, fr.n):
        strat._note_bar = e
        s = strat._setup(fr, e)
        if s is not None:
            out[e] = s
            funnel["setup"] += 1
    strat._note_bar = None
    return out


def lookahead_check(strat, df_raw, htf_raw, cfg, samples=40, seed=7):
    """Bars where the full-history setup differs from the cut-history one."""
    full = with_indicators(df_raw, cfg)
    htf = with_indicators(htf_raw, cfg)
    fr = _Frame(full, htf, strat.pivot_left, strat.pivot_right, strat.trend_ema)
    rng = np.random.default_rng(seed)
    lo = max(strat._min_bars + 260, 300)
    if len(full) <= lo:
        return 0, 0
    bars = sorted(set(rng.integers(lo, len(full), size=samples).tolist()))
    setups_full = {e: strat._setup(fr, e) for e in bars}
    # Make sure bars WITH a setup are checked too.
    for e in range(lo, len(full)):
        if len(bars) >= samples * 2:
            break
        if e not in setups_full:
            s = strat._setup(fr, e)
            if s is not None:
                setups_full[e] = s
                bars.append(e)
    bad = 0
    for e in bars:
        cut = with_indicators(df_raw.iloc[:e + 1].reset_index(drop=True), cfg)
        cut_close = cut["timestamp"].iloc[-1] + pd.Timedelta(seconds=_TF_SECONDS[cfg["timeframe"]])
        h_cut = htf_raw[htf_raw["timestamp"] + pd.Timedelta(seconds=_TF_SECONDS[cfg["htf_timeframe"]])
                        <= cut_close].reset_index(drop=True)
        frc = _Frame(cut, with_indicators(h_cut, cfg), strat.pivot_left, strat.pivot_right, strat.trend_ema)
        a, b = setups_full[e], strat._setup(frc, e)
        if (a is None) != (b is None):
            bad += 1
        elif a is not None and (a["side"] != b["side"] or
                                not math.isclose(a["entry_price"], b["entry_price"], rel_tol=1e-6) or
                                not math.isclose(a["stop_loss"], b["stop_loss"], rel_tol=1e-6)):
            bad += 1
    return bad, len(bars)


# -------------------------------------------------------------- simulation
def simulate_pair(pair, df_i, setups, adx_at, direction, policy, p, tf_s):
    """Trades of one pair under one variant. `policy` is an ApexStrategy
    whose leader_decision holds the variant's floor."""
    h, l = df_i["high"].to_numpy(float), df_i["low"].to_numpy(float)
    o, c = df_i["open"].to_numpy(float), df_i["close"].to_numpy(float)
    ts = df_i["timestamp"].to_numpy()
    n = len(df_i)
    stats = collections.Counter()
    trades = []
    busy_until = -1
    slip = p.slippage_bps / 1e4
    through = p.limit_through_bps / 1e4

    def reaches(j, side, price):
        return l[j] <= price if side == "LONG" else h[j] >= price

    for k in sorted(setups):
        if k >= n - 1:
            break
        s = setups[k]
        side, entry, stop, tp = s["side"], s["entry_price"], s["stop_loss"], s["take_profit"]
        d = 1.0 if side == "LONG" else -1.0
        if k <= busy_until:
            stats["pair_busy"] += 1
            continue
        a = adx_at[k]
        ok, why, score, scale = policy.leader_decision(
            side, s["signal_score"], None if not np.isfinite(a) else float(a), direction[k])
        if not ok:
            stats[why] += 1
            continue
        if reaches(k, side, stop):
            stats["stop_ran_on_setup_bar"] += 1
            continue

        if p.entry == "limit":
            level = entry * (1 - d * through)
            j = next((x for x in range(k + 1, min(n, k + 1 + p.ttl_bars))
                      if (l[x] <= level if side == "LONG" else h[x] >= level)), None)
            if j is None:
                stats["limit_not_filled"] += 1
                busy_until = k + p.ttl_bars
                continue
            fill, fee_in, tp_on_fill_bar = entry, p.maker_fee, False
        else:
            j = k + 1
            fill = o[j] * (1 + d * slip)
            adverse_bps = d * (fill - s["signal_price"]) / s["signal_price"] * 1e4
            if adverse_bps > p.max_slip_bps:
                stats["slippage_cap_skip"] += 1
                continue
            if (d * (fill - stop) <= 0) or (d * (tp - fill) <= 0):
                stats["gapped_past_stop_or_target"] += 1
                continue
            fee_in, tp_on_fill_bar = p.taker_fee, True

        exit_px, reason, b = None, None, None
        for b in range(j, n):
            if reaches(b, side, stop):
                exit_px, reason, fee_out = stop * (1 - d * slip), "SL", p.taker_fee
                break
            if (b > j or tp_on_fill_bar) and (h[b] >= tp if side == "LONG" else l[b] <= tp):
                exit_px, reason, fee_out = tp, "TP", p.maker_fee
                break
        if exit_px is None:
            b, exit_px, reason, fee_out = n - 1, c[n - 1], "open_at_end", p.taker_fee
        risk = abs(fill - stop)
        if risk <= 0:
            stats["zero_risk"] += 1
            continue
        gross = d * (exit_px - fill)
        fees = fill * fee_in + exit_px * fee_out
        hours = (b - j + 1) * tf_s / 3600.0
        funding = fill * p.funding_bps_8h / 1e4 * hours / 8.0
        r = (gross - fees - funding) / risk
        trades.append({
            "pair": pair, "side": side, "setup_time": ts[k], "fill_time": ts[j], "exit_time": ts[b],
            "R": r, "R_scaled": r * scale, "gross_R": gross / risk, "fees_R": fees / risk,
            "funding_R": funding / risk, "reason": reason, "regime": s["market_regime"],
            "mode": s["adaptive_mode"], "leader_adx": a, "score": score, "risk_scale": scale,
            "bars_held": b - j + 1,
        })
        busy_until = b + policy.cooldown_bars
    stats["trades"] += len(trades)
    return trades, stats


# ----------------------------------------------------------------- metrics
def summarize(tr, days, col="R", boot=2000, seed=11):
    if tr is None or len(tr) == 0:
        return {"n": 0}
    tr = tr.sort_values("exit_time")
    r = tr[col].to_numpy(float)
    wins, losses = r[r > 0], r[r <= 0]
    eq = np.cumsum(r)
    dd = float(np.min(eq - np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:])) if len(eq) else 0.0
    run = best = 0
    for x in r:
        run = run + 1 if x <= 0 else 0
        best = max(best, run)
    rng = np.random.default_rng(seed)
    means = rng.choice(r, size=(boot, len(r)), replace=True).mean(axis=1)
    gross = tr["gross_R"].to_numpy(float)
    return {
        "n": len(r), "win%": 100.0 * len(wins) / len(r),
        "PF": float(wins.sum() / abs(losses.sum())) if losses.sum() else float("inf"),
        "expR": float(r.mean()), "ci_lo": float(np.percentile(means, 2.5)),
        "ci_hi": float(np.percentile(means, 97.5)),
        "avgW": float(wins.mean()) if len(wins) else 0.0,
        "avgL": float(losses.mean()) if len(losses) else 0.0,
        "sumR": float(r.sum()), "maxDD_R": dd, "max_loss_run": best,
        "per_day": len(r) / max(days, 1e-9),
        "fees_R": float(tr["fees_R"].sum()), "funding_R": float(tr["funding_R"].sum()),
        "gross_sumR": float(gross.sum()),
    }


def fmt(name, s):
    if not s or s.get("n", 0) == 0:
        return f"{name:<22}     0 trades"
    return (f"{name:<22}{s['n']:>6}{s['win%']:>7.1f}{s['PF']:>7.2f}{s['expR']:>8.3f}"
            f"  [{s['ci_lo']:>6.3f},{s['ci_hi']:>6.3f}]{s['avgW']:>7.2f}{s['avgL']:>7.2f}"
            f"{s['sumR']:>8.1f}{s['maxDD_R']:>8.1f}{s['max_loss_run']:>5}{s['per_day']:>6.2f}"
            f"{s['fees_R']:>8.1f}")


HEADER = (f"{'variant':<22}{'n':>6}{'win%':>7}{'PF':>7}{'expR':>8}  {'95% CI of expR':<16}"
          f"{'avgW':>7}{'avgL':>7}{'sumR':>8}{'maxDD':>8}{'LR':>5}{'/day':>6}{'feesR':>8}")


def walk_forward(by_variant, floors, entry, start, end, train_days, test_days, min_train):
    """Out-of-sample trades: floor chosen on each train window, scored on
    the following test window."""
    oos, picks = [], []
    t0 = start
    while True:
        tr_end = t0 + pd.Timedelta(days=train_days)
        te_end = tr_end + pd.Timedelta(days=test_days)
        if te_end > end:
            break
        best, best_exp = None, None
        for f in floors:
            t = by_variant.get((f, entry))
            if t is None or t.empty:
                continue
            tr = t[(t["setup_time"] >= t0) & (t["exit_time"] < tr_end)]
            if len(tr) < min_train:
                continue
            ex = tr["R"].mean()
            if best_exp is None or ex > best_exp + 1e-12 or \
                    (abs(ex - best_exp) <= 1e-12 and _floor_rank(f) > _floor_rank(best)):
                best, best_exp = f, ex
        if best is not None:
            t = by_variant[(best, entry)]
            te = t[(t["setup_time"] >= tr_end) & (t["setup_time"] < te_end)]
            oos.append(te)
            picks.append((tr_end.date(), best, round(float(best_exp), 3), len(te)))
        else:
            picks.append((tr_end.date(), None, None, 0))
        t0 = t0 + pd.Timedelta(days=test_days)
    return (pd.concat(oos) if oos else pd.DataFrame()), picks


def _floor_rank(f):
    return -1.0 if f == "off" else float(f)


# -------------------------------------------------------------------- main
def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--exchange", default="gate", choices=["gate", "binance"])
    ap.add_argument("--pairs", default="", help="comma list, e.g. ETH/USDT,SOL/USDT")
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--config", default=None)
    ap.add_argument("--cache-dir", default="/tmp/apex_lab")
    ap.add_argument("--cached", action="store_true")
    ap.add_argument("--selfcheck", action="store_true", help="look-ahead check only")
    ap.add_argument("--floors", default="off,0,20,25,30,35")
    ap.add_argument("--full-adx", type=float, default=35.0)
    ap.add_argument("--entries", default="limit,market")
    ap.add_argument("--maker-fee", type=float, default=0.0002)
    ap.add_argument("--taker-fee", type=float, default=0.0005)
    ap.add_argument("--slippage-bps", type=float, default=5.0)
    ap.add_argument("--max-slip-bps", type=float, default=15.0)
    ap.add_argument("--limit-through-bps", type=float, default=2.0)
    ap.add_argument("--funding-bps-8h", type=float, default=1.0)
    ap.add_argument("--ttl-bars", type=int, default=24)
    ap.add_argument("--train-days", type=int, default=120)
    ap.add_argument("--test-days", type=int, default=30)
    ap.add_argument("--min-train-trades", type=int, default=30)
    ap.add_argument("--trades-csv", default=None, help="write every trade here")
    a = ap.parse_args(argv)
    a.ccxt_id = {"gate": "gateio", "binance": "binanceusdm"}[a.exchange]
    a.floors = [f.strip() if f.strip() == "off" else float(f) for f in a.floors.split(",") if f.strip()]
    a.entries = [e.strip() for e in a.entries.split(",") if e.strip()]
    return a


def policy_for(cfg, floor, full_adx):
    c = dict(cfg)
    own = dict(c.get(CONFIG_KEY) or {})
    lf = dict(own.get("leader_filter") or {})
    if floor == "off":
        lf["enabled"] = False
    else:
        lf.update({"enabled": True, "floor_adx": float(floor), "full_adx": max(float(floor), full_adx)})
    own["leader_filter"] = lf
    c[CONFIG_KEY] = own
    return ApexStrategy(c)


def main(argv=None):
    args = parse_args(argv)
    cfg = load_config(args.config)
    tf, htf = cfg["timeframe"], cfg["htf_timeframe"]
    tf_s, htf_s = _TF_SECONDS[tf], _TF_SECONDS[htf]
    leader = "BTC/USDT"

    if args.pairs:
        pairs = [p.strip() for p in args.pairs.split(",") if p.strip()]
    elif args.cached:
        pat = f"{args.exchange}_*_{tf}.csv"
        pairs = sorted(p.name[len(args.exchange) + 1:-len(f"_{tf}.csv")].replace("-", "/")
                       for p in pathlib.Path(args.cache_dir).glob(pat))
    else:
        import ccxt
        pairs = top_pairs(getattr(ccxt, args.ccxt_id)({"enableRateLimit": True}), args.top)
    if leader not in pairs:
        pairs = [leader] + pairs
    print(f"APEX lab | {args.exchange} | {len(pairs)} pairs | {tf}/{htf} | {args.days} days | "
          f"READ-ONLY")

    raw = load_candles(args, pairs, tf)
    raw_h = load_candles(args, pairs, htf)
    if leader not in raw or leader not in raw_h:
        print("Leader candles unavailable - cannot run.")
        return 2

    base = ApexStrategy(cfg)
    if args.selfcheck:
        bad = tot = 0
        for pair in [p for p in pairs if p in raw and p in raw_h][:5]:
            b, t = lookahead_check(base, raw[pair], raw_h[pair], cfg)
            print(f"  look-ahead check {pair}: {b} mismatches in {t} bars")
            bad, tot = bad + b, tot + t
        print("LOOK-AHEAD CHECK:", "PASS" if bad == 0 and tot else "FAIL")
        return 0 if bad == 0 and tot else 1

    end = max(df["timestamp"].iloc[-1] for df in raw.values())
    start = end - pd.Timedelta(days=args.days)
    days = args.days

    funnel = collections.Counter()
    integ = collections.Counter()
    prepared = {}
    for pair in pairs:
        if pair not in raw or pair not in raw_h:
            continue
        dup, gaps, bad = check_integrity(raw[pair], tf_s)
        integ.update({"duplicates": dup, "gaps": gaps, "bad_bars": bad})
        df_i = with_indicators(raw[pair].drop_duplicates("timestamp").reset_index(drop=True), cfg)
        h_i = with_indicators(raw_h[pair].drop_duplicates("timestamp").reset_index(drop=True), cfg)
        if len(df_i) < base._min_bars + 50:
            continue
        setups = find_setups(base, df_i, h_i, pair, collections.Counter())
        funnel.update(base.funnel.pop(pair, {}))
        # Only setups inside the test period (the bars before it are warm-up).
        keep = {k: v for k, v in setups.items() if df_i["timestamp"].iloc[k] >= start}
        adx_at, direction = leader_series(raw[leader], raw_h[leader], df_i, tf_s, htf_s,
                                          base.mf_adx_period, base.mf_direction_bars)
        prepared[pair] = (df_i, keep, adx_at, direction)

    print(f"\nData integrity (not fixed, only reported): {dict(integ)}")
    print("\nSetup funnel (bar-side rejections, all pairs, whole history incl. warm-up):")
    for k, v in funnel.most_common():
        print(f"  {v:>8}  {k}")

    by_variant, var_stats = {}, {}
    for floor in args.floors:
        pol = policy_for(cfg, floor, args.full_adx)
        for entry in args.entries:
            args.entry = entry
            all_t, st = [], collections.Counter()
            for pair, (df_i, keep, adx_at, direction) in prepared.items():
                t, s = simulate_pair(pair, df_i, keep, adx_at, direction, pol, args, tf_s)
                all_t += t
                st.update(s)
            by_variant[(floor, entry)] = pd.DataFrame(all_t)
            var_stats[(floor, entry)] = st

    print(f"\nFull period, net of fees/slippage/funding, in R ({days} days)")
    print(HEADER)
    for (floor, entry), t in by_variant.items():
        print(fmt(f"floor={floor} {entry}", summarize(t, days)))
    print("\nSkips per variant:")
    for key, st in var_stats.items():
        print(f"  floor={key[0]} {key[1]}: " + ", ".join(f"{k}={v}" for k, v in st.most_common()))

    print("\nSize-scaled R (risk_scale applied):")
    for (floor, entry), t in by_variant.items():
        print(fmt(f"floor={floor} {entry}", summarize(t, days, col="R_scaled")))

    for (floor, entry), t in by_variant.items():
        if t.empty:
            continue
        parts = []
        for side in ("LONG", "SHORT"):
            s = summarize(t[t["side"] == side], days)
            parts.append(f"{side} n={s.get('n', 0)} expR={s.get('expR', float('nan')):.3f}")
        for reg, g in t.groupby("regime"):
            s = summarize(g, days)
            parts.append(f"{reg} n={s['n']} expR={s['expR']:.3f}")
        print(f"  floor={floor} {entry}: " + " | ".join(parts))

    print(f"\nWalk-forward: train {args.train_days}d -> test {args.test_days}d, "
          f"floor chosen on train only (min {args.min_train_trades} trades)")
    verdicts = {}
    for entry in args.entries:
        oos, picks = walk_forward(by_variant, args.floors, entry, start, end,
                                  args.train_days, args.test_days, args.min_train_trades)
        oos_days = max(1, len(picks) * args.test_days)
        s = summarize(oos, oos_days)
        print(f"  {entry}: picks (test start, floor, train expR, test trades) = {picks}")
        print("  " + HEADER)
        print("  " + fmt(f"OOS {entry}", s))
        ok = s.get("n", 0) >= 100 and s.get("expR", 0) > 0 and s.get("ci_lo", -1) > 0
        verdicts[entry] = "CANDIDATE EDGE" if ok else "NO PROVEN EDGE"
    print("\nVERDICT (out-of-sample, net of costs; needs n>=100, expR>0, CI lower bound>0):")
    for entry, v in verdicts.items():
        print(f"  {entry}: {v}")

    if args.trades_csv:
        frames = []
        for (floor, entry), t in by_variant.items():
            if not t.empty:
                frames.append(t.assign(floor=floor, entry=entry))
        if frames:
            pd.concat(frames).to_csv(args.trades_csv, index=False)
            print(f"\ntrades written to {args.trades_csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
