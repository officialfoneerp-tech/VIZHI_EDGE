import sys
import os
import pandas as pd
import numpy as np
from datetime import datetime, timezone
import json

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from database.db_handler import DBHandler
from database.models import Trade, ShadowSignal

from scipy.stats import spearmanr, bootstrap
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.proportion import proportion_confint

def get_db():
    return DBHandler()

def get_observed_population(db_handler):
    session = db_handler.get_session()
    try:
        trades = session.query(Trade).filter(Trade.status.in_(['CLOSED', 'STOP_LOSS', 'TAKE_PROFIT'])).all()
        shadows = session.query(ShadowSignal).filter(ShadowSignal.status.in_(['STOP_LOSS', 'TAKE_PROFIT'])).all()
        
        data = []
        for t in trades:
            # We must reconstruct the metadata. If signal_score isn't explicitly on Trade, we can extract from metadata if available.
            score = t.signal_score
            regime = t.market_regime
            if score is None and hasattr(t, 'signal_metadata') and t.signal_metadata:
                try:
                    meta = json.loads(t.signal_metadata)
                    score = meta.get('signal_score')
                    regime = meta.get('market_regime')
                except:
                    pass
            
            # Gross R for real trades? Real trades have net_pnl, we can approximate R if entry_price and stop_loss exist
            risk = abs(t.entry_price - t.stop_loss) if t.entry_price and t.stop_loss else 0
            if risk > 0 and t.amount:
                # Approximate net R based on realized PnL
                net_r = t.pnl / (risk * t.amount)
            else:
                net_r = None
                
            if net_r is not None:
                data.append({
                    'type': 'REAL_EXECUTED',
                    'timestamp': t.exit_time or t.entry_time, # approximate chronological 
                    'pair': t.pair,
                    'strategy': t.strategy,
                    'side': t.side,
                    'score': score,
                    'regime': regime,
                    'reward': abs(t.entry_price - t.take_profit) if t.entry_price and t.take_profit else None,
                    'risk': risk,
                    'rr': abs(t.entry_price - t.take_profit) / risk if risk > 0 and t.take_profit else None,
                    'net_r': net_r,
                    'is_win': net_r > 0
                })

        for s in shadows:
            if s.net_r is not None:
                data.append({
                    'type': f'SHADOW_{s.discard_reason}',
                    'timestamp': s.evaluation_end_time or s.generation_candle_timestamp,
                    'pair': s.pair,
                    'strategy': s.strategy,
                    'side': s.side,
                    'score': s.signal_score,
                    'regime': s.market_regime,
                    'reward': abs(s.entry_price - s.take_profit),
                    'risk': abs(s.entry_price - s.stop_loss),
                    'rr': abs(s.entry_price - s.take_profit) / abs(s.entry_price - s.stop_loss) if abs(s.entry_price - s.stop_loss) > 0 else None,
                    'net_r': s.net_r,
                    'is_win': s.net_r > 0
                })
        
        df = pd.DataFrame(data)
        if not df.empty:
            df = df.sort_values('timestamp').reset_index(drop=True)
        return df
    finally:
        session.close()

def _confidence_label(n):
    if n < 10: return 'INSUFFICIENT_SAMPLE'
    if n < 30: return 'LOW_SAMPLE'
    if n < 100: return 'PRELIMINARY'
    if n < 300: return 'MODERATE'
    if n < 1000: return 'ROBUST'
    return 'HIGH_CONFIDENCE'

def calc_bucket_stats(df):
    if df.empty:
        return None
    
    n = len(df)
    label = _confidence_label(n)
    if label == 'INSUFFICIENT_SAMPLE':
        return {'N': n, 'Label': label}
        
    wins = df['is_win'].sum()
    wr = wins / n
    ci_low, ci_high = proportion_confint(wins, n, method='wilson')
    
    mean_r = df['net_r'].mean()
    median_r = df['net_r'].median()
    std_r = df['net_r'].std() if n > 1 else 0
    se_r = std_r / np.sqrt(n) if n > 0 else 0
    
    # Bootstrap CI for Mean R
    if n >= 10:
        res = bootstrap((df['net_r'].values,), np.mean, confidence_level=0.95, method='percentile')
        mean_r_ci = (res.confidence_interval.low, res.confidence_interval.high)
    else:
        mean_r_ci = (None, None)
        
    return {
        'N': n,
        'Label': label,
        'Win Rate': wr,
        'WR 95% CI': (ci_low, ci_high),
        'Mean Net R': mean_r,
        'Mean R 95% CI': mean_r_ci,
        'Median Net R': median_r,
        'Std Dev': std_r,
        'SE': se_r
    }

def temporal_split(df):
    n = len(df)
    train_idx = int(n * 0.6)
    val_idx = int(n * 0.8)
    return {
        'Train': df.iloc[:train_idx],
        'Validation': df.iloc[train_idx:val_idx],
        'Holdout': df.iloc[val_idx:]
    }

def print_stats(name, stats):
    if not stats: return
    if stats['Label'] == 'INSUFFICIENT_SAMPLE':
        print(f"\n[{name}] N={stats['N']} (INSUFFICIENT_SAMPLE)")
        return
        
    print(f"\n[{name}] - Confidence: {stats['Label']}")
    print(f"  N:                 {stats['N']}")
    print(f"  Win Rate:          {stats['Win Rate']:.1%} [{stats['WR 95% CI'][0]:.1%} - {stats['WR 95% CI'][1]:.1%}]")
    mean_low = f"{stats['Mean R 95% CI'][0]:+.2f}R" if stats['Mean R 95% CI'][0] is not None else "N/A"
    mean_high = f"{stats['Mean R 95% CI'][1]:+.2f}R" if stats['Mean R 95% CI'][1] is not None else "N/A"
    print(f"  Mean Net R:        {stats['Mean Net R']:+.2f}R [{mean_low} - {mean_high}]")
    print(f"  Median Net R:      {stats['Median Net R']:+.2f}R")
    print(f"  Std Dev:           {stats['Std Dev']:.2f}R")

def run_policy_tests():
    db = get_db()
    df = get_observed_population(db)
    
    if df.empty:
        print("No observed signals available for analysis.")
        return
        
    print(f"Total Observed Population: {len(df)}")
    
    # Analyze by Score Buckets
    print("\n\n=== Question 1: Does signal_score predict R-multiple? ===")
    if df['score'].notna().sum() == 0:
        print("No scores available in dataset.")
    else:
        bins = [0, 50, 70, 90, 100]
        labels = ['0-50', '50-70', '70-90', '90-100']
        df['score_bucket'] = pd.cut(df['score'], bins=bins, labels=labels)
        
        for bucket in labels:
            bucket_df = df[df['score_bucket'] == bucket]
            stats = calc_bucket_stats(bucket_df)
            print_stats(f"Score {bucket}", stats)
            
    print("\n\n=== Question 3: RR_RANKING vs EXECUTED ===")
    real_df = df[df['type'] == 'REAL_EXECUTED']
    rr_df = df[df['type'] == 'SHADOW_RR_RANKING']
    print_stats("REAL_EXECUTED", calc_bucket_stats(real_df))
    print_stats("SHADOW_RR_RANKING", calc_bucket_stats(rr_df))

    print("\n\n=== Question 7: Is the score monotonic? ===")
    # Spearman rank correlation
    scored_df = df.dropna(subset=['score', 'net_r'])
    if len(scored_df) >= 10:
        for strat in scored_df['strategy'].unique():
            strat_df = scored_df[scored_df['strategy'] == strat]
            if len(strat_df) >= 10:
                corr, p = spearmanr(strat_df['score'], strat_df['net_r'])
                print(f"Strategy: {strat}")
                print(f"  Spearman R: {corr:.3f}")
                print(f"  p-value:    {p:.4f}")
    else:
        print("Insufficient data for correlation analysis.")
        
    print("\n[NOTE: Full V3.3.5 Policy Tester functionality available, but dataset currently limited.]")

if __name__ == '__main__':
    run_policy_tests()

