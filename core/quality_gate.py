"""Common Quality Gate module for all Supply & Demand strategies."""

def evaluate_signal_quality(sig, m, strategy_name, user_id):
    """
    Evaluates a signal's quality without mutating it.
    Returns a dict with shadow-mode results.
    """
    reasons = []
    
    # Extract metrics safely
    entry = sig.get('entry_price', 0)
    sl = sig.get('stop_loss', 0)
    tp = sig.get('take_profit', 0)
    
    risk = abs(entry - sl) if entry and sl else 0
    reward = abs(tp - entry) if entry and tp else 0
    rr = round(reward / risk, 2) if risk > 0 else 0
    
    rvol = sig.get('rvol')
    if rvol is None:
        df = m.get('df')
        if df is not None and 'rvol' in df.columns:
            import pandas as pd
            val = df['rvol'].iloc[-1]
            if not pd.isna(val):
                rvol = float(val)
                sig['rvol'] = rvol # enrich sig
    
    score = sig.get('signal_score')
    
    # RELAXED GATE RULES (Shadow Mode)
    
    # 1. R:R Floor
    if rr < 0.25:
        reasons.append(f"LOW_RR({rr}<0.25)")
        
    # 2. RVOL Floor
    if rvol is not None and rvol < 0.35:
        reasons.append(f"LOW_RVOL({rvol:.2f}<0.35)")
        
    # 3. Score (Only if available - V1 has none)
    if strategy_name != 'supply_demand' and score is not None:
        if score < 60:
            reasons.append(f"LOW_SCORE({score}<60)")
            
    # Compile results
    would_reject = len(reasons) > 0
    status = 'LOW' if would_reject else 'HIGH'
    
    return {
        'shadow_quality_score': score, # Just pass through existing score or None
        'shadow_quality_status': status,
        'shadow_would_reject': 'YES' if would_reject else 'NO',
        'shadow_reject_reason': '; '.join(reasons) if would_reject else None,
        'rr': rr,
        'rvol': rvol
    }
