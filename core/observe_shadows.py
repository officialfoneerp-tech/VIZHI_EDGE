import logging
import pandas as pd
from datetime import datetime, timezone
from database.db_handler import DBHandler

logger = logging.getLogger(__name__)

TAKER_FEE = 0.0004  # 0.04%

def _is_ambiguous(row, entry, tp, sl, current_status):
    """
    Checks if a candle is ambiguous given the current status.
    If OBSERVING_ENTRY, it's ambiguous if the candle hits ENTRY and either TP or SL.
    If OBSERVING_EXIT, it's ambiguous if the candle hits both TP and SL.
    """
    if current_status == 'OBSERVING_ENTRY':
        hits_entry = (row['low'] <= entry <= row['high'])
        hits_tp = (row['low'] <= tp <= row['high'])
        hits_sl = (row['low'] <= sl <= row['high'])
        return hits_entry and (hits_tp or hits_sl)
    elif current_status == 'OBSERVING_EXIT':
        hits_tp = (row['low'] <= tp <= row['high'])
        hits_sl = (row['low'] <= sl <= row['high'])
        return hits_tp and hits_sl
    return False

def process_shadow_with_candles(shadow, df: pd.DataFrame, db: DBHandler):
    """
    Deterministically evaluates a single ShadowSignal against a forward-only DataFrame.
    """
    # 1. Forward-only filter
    start_time = shadow.last_evaluated_candle or shadow.generation_candle_timestamp
    if start_time.tzinfo is None:
        start_time = start_time.replace(tzinfo=timezone.utc)
    
    if 'timestamp' in df.columns:
        eval_df = df[df['timestamp'] > start_time].sort_values('timestamp')
    else:
        eval_df = df[df.index > start_time].sort_index()

    if eval_df.empty:
        return

    update_data = {}
    current_status = shadow.status
    
    for idx, row in eval_df.iterrows():
        ts = row['timestamp'] if 'timestamp' in row else idx
        high = row['high']
        low = row['low']
        
        # Invalidation check (if we haven't entered yet, and it hits TP)
        if current_status == 'OBSERVING_ENTRY':
            hits_tp = (low <= shadow.take_profit <= high)
            hits_entry = (low <= shadow.entry_price <= high) if shadow.side == 'LONG' else (high >= shadow.entry_price >= low)
            
            if hits_tp and not hits_entry:
                update_data['status'] = 'INVALIDATED'
                update_data['evaluation_end_time'] = ts
                break
                
            if hits_entry:
                current_status = 'OBSERVING_EXIT'
                update_data['status'] = 'OBSERVING_EXIT'
                update_data['entry_time'] = ts
                
                if _is_ambiguous(row, shadow.entry_price, shadow.take_profit, shadow.stop_loss, 'OBSERVING_ENTRY'):
                    update_data['outcome_confidence'] = 'AMBIGUOUS'
                else:
                    update_data['outcome_confidence'] = update_data.get('outcome_confidence', 'DETERMINISTIC')

                # Even if we entered, we might exit in the exact same candle
                # We do not break, we immediately check exit logic in this same iteration

        if current_status == 'OBSERVING_EXIT':
            hits_tp = (low <= shadow.take_profit <= high)
            hits_sl = (low <= shadow.stop_loss <= high)
            
            if hits_tp or hits_sl:
                # Same-candle collision resolution
                if hits_tp and hits_sl:
                    update_data['status'] = 'STOP_LOSS' # Conservative assumption
                    update_data['outcome_confidence'] = 'AMBIGUOUS'
                elif hits_sl:
                    update_data['status'] = 'STOP_LOSS'
                else:
                    update_data['status'] = 'TAKE_PROFIT'
                    
                if 'outcome_confidence' not in update_data:
                    update_data['outcome_confidence'] = 'DETERMINISTIC'
                    
                update_data['exit_time'] = ts
                update_data['evaluation_end_time'] = ts
                
                # Calculate hypotheticals
                exit_price = shadow.stop_loss if update_data['status'] == 'STOP_LOSS' else shadow.take_profit
                direction = 1.0 if shadow.side == 'LONG' else -1.0
                
                risk_unit = abs(shadow.entry_price - shadow.stop_loss)
                amount = 1.0 # Default relative unit
                if risk_unit > 0:
                    gross_pnl = (exit_price - shadow.entry_price) * amount * direction
                    fees = (shadow.entry_price + exit_price) * amount * TAKER_FEE
                    net_pnl = gross_pnl - fees
                    
                    update_data['gross_pnl'] = gross_pnl
                    update_data['hypothetical_fees'] = fees
                    update_data['net_pnl'] = net_pnl
                    update_data['gross_r'] = gross_pnl / (risk_unit * amount)
                    update_data['net_r'] = net_pnl / (risk_unit * amount)
                break

    # Idempotency Update
    update_data['last_evaluated_candle'] = eval_df.index[-1] if 'timestamp' not in eval_df.columns else eval_df.iloc[-1]['timestamp']
    
    if update_data:
        db.update_shadow_signal(shadow.id, update_data)

