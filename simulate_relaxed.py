"""
Relaxed Quality Gate Simulation - Explicitly tests the requested rules.
"""
import json, sys

# Read all data
lines = open(r"/home/ubuntu/raw_data_utf8.txt", encoding="utf-8").readlines()

trades = []
signals = []
section = None
for line in lines:
    line = line.strip()
    if line == "=== TRADES_START ===":
        section = "trades"
        continue
    elif line == "=== TRADES_END ===":
        section = None
        continue
    elif line == "=== SIGNALS_START ===":
        section = "signals"
        continue
    elif line == "=== SIGNALS_END ===":
        section = None
        continue
    elif line.startswith("COLUMNS:"):
        continue
    elif line == "EXTRACTION COMPLETE":
        continue
    
    if section == "trades" and line.startswith("{"):
        try:
            trades.append(json.loads(line))
        except:
            pass
    elif section == "signals" and line.startswith("{"):
        try:
            signals.append(json.loads(line))
        except:
            pass

# Filter: only closed paper trades
closed = [t for t in trades if t['status'] == 'CLOSED' and t['is_paper']]

# Map users to their target accounts
USER_MAP = {1: 'admin', 21: 'sk', 23: 'thasa'}

# Enrich
for t in closed:
    entry = t['entry_price'] or 0
    sl = t['stop_loss'] or 0
    tp = t['take_profit'] or 0
    t['risk'] = abs(entry - sl) if entry and sl else 0
    t['reward'] = abs(tp - entry) if entry and tp else 0
    t['rr'] = round(t['reward'] / t['risk'], 2) if t['risk'] > 0 else 0
    t['win'] = (t['pnl'] or 0) > 0
    meta = t.get('metadata') or {}
    if isinstance(meta, str):
        meta = {}
    t['rvol'] = meta.get('rvol')


def simulate_gate(trades_list, gate_fn, gate_name):
    passed = []
    rejected = []
    for t in trades_list:
        result = gate_fn(t)
        if result['pass']:
            passed.append(t)
        else:
            t['_reject_reason'] = result.get('reason', 'unknown')
            rejected.append(t)
    
    wins_passed = [t for t in passed if t['win']]
    losses_passed = [t for t in passed if not t['win']]
    wins_rejected = [t for t in rejected if t['win']]
    losses_rejected = [t for t in rejected if not t['win']]
    
    total_pnl = sum(t['pnl'] or 0 for t in passed)
    total_fees = sum(t['fees'] or 0 for t in passed)
    
    equity, peak, max_dd = 0, 0, 0
    for t in sorted(passed, key=lambda x: x['exit_time'] or ''):
        equity += (t['pnl'] or 0)
        if equity > peak: peak = equity
        if peak - equity > max_dd: max_dd = peak - equity
    
    return {
        'name': gate_name,
        'total': len(trades_list),
        'passed': len(passed),
        'rejected': len(rejected),
        'wins_passed': len(wins_passed),
        'losses_passed': len(losses_passed),
        'wins_rejected': len(wins_rejected),
        'losses_rejected': len(losses_rejected),
        'win_rate': round(len(wins_passed) / len(passed) * 100, 1) if passed else 0,
        'gross_pnl': round(total_pnl, 4),
        'fees': round(total_fees, 4),
        'net_pnl': round(total_pnl - total_fees, 4),
        'max_drawdown': round(max_dd, 4),
        'sample_size': len(passed),
        'false_rejections': wins_rejected, 
        'good_rejections': losses_rejected, 
    }


# === RELAXED GATES ===

def gate_A(t):
    # RR >= 0.25
    if t['rr'] < 0.25: return {'pass': False, 'reason': f"RR({t['rr']}<0.25)"}
    return {'pass': True}

def gate_B(t):
    # RVOL >= 0.35
    if t['rvol'] is not None and t['rvol'] < 0.35: return {'pass': False, 'reason': f"RVOL({t['rvol']:.2f}<0.35)"}
    return {'pass': True}

def gate_C(t):
    # RR >= 0.25 + RVOL >= 0.35
    res = gate_A(t)
    if not res['pass']: return res
    return gate_B(t)

def gate_D(t):
    # RR >= 0.25 + RVOL >= 0.35 + score (for V2)
    res = gate_C(t)
    if not res['pass']: return res
    score = t.get('signal_score')
    if score is not None and score < 65:
        return {'pass': False, 'reason': f"SCORE({score}<65)"}
    return {'pass': True}

def gate_E(t):
    # Same common gate but without score for V1 (basically Gate C for V1, Gate D for V2)
    if t['strategy'] == 'supply_demand':
        return gate_C(t)
    return gate_D(t)


gates = [
    (gate_A, "A. RR >= 0.25"),
    (gate_B, "B. RVOL >= 0.35"),
    (gate_C, "C. RR >= 0.25 + RVOL >= 0.35"),
    (gate_D, "D. RR >= 0.25 + RVOL >= 0.35 + score (for V2)"),
    (gate_E, "E. Common Gate (no score for V1)"),
]

output = []
output.append("================================================================================")
output.append("RELAXED QUALITY GATE SIMULATION")
output.append("================================================================================\n")

strategies = {}
for t in closed:
    strategies.setdefault(t['strategy'], []).append(t)

# Global test
output.append("--- GLOBAL PERFORMANCE (ALL STRATEGIES) ---")
for gate_fn, gate_name in gates:
    result = simulate_gate(closed, gate_fn, gate_name)
    output.append(f"\n{gate_name}")
    output.append(f"  Passed: {result['passed']}/{result['total']} | Rejected: {result['rejected']}")
    output.append(f"  Wins kept: {result['wins_passed']} | Losses kept: {result['losses_passed']} (WR: {result['win_rate']}%)")
    output.append(f"  Wins lost (false reject): {result['wins_rejected']} | Losses filtered: {result['losses_rejected']}")
    output.append(f"  Net P&L: {result['net_pnl']} | Max Drawdown: {result['max_drawdown']}")

# Per-strategy tests using Gate E
output.append("\n================================================================================")
output.append("STRATEGY BREAKDOWN (USING GATE E)")
output.append("================================================================================")
for strat in ['supply_demand', 'supply_demand_v2', 'supply_demand_pro']:
    strat_trades = strategies.get(strat, [])
    output.append(f"\n--- {strat} ---")
    if not strat_trades:
        output.append("  No historical trades.")
        continue
    
    result = simulate_gate(strat_trades, gate_E, "Gate E")
    output.append(f"  Passed: {result['passed']}/{result['total']} | Rejected: {result['rejected']}")
    output.append(f"  Wins kept: {result['wins_passed']} | Losses kept: {result['losses_passed']} (WR: {result['win_rate']}%)")
    output.append(f"  Net P&L: {result['net_pnl']} | Max Drawdown: {result['max_drawdown']}")
    
    if result['wins_rejected']:
        output.append("  ⚠️ WINNERS FILTERED:")
        for t in result['false_rejections']:
            output.append(f"    #{t['id']} {t['pair']} PnL={t['pnl']:.4f} Reason: {t['_reject_reason']}")
    if result['losses_rejected']:
        output.append("  ✅ LOSSES FILTERED:")
        for t in result['good_rejections']:
            output.append(f"    #{t['id']} {t['pair']} PnL={t['pnl']:.4f} Reason: {t['_reject_reason']}")

print("\n".join(output))
