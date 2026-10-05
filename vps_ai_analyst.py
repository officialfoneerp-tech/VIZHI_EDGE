import logging
import threading
import time
from datetime import datetime, timezone, timedelta
from google import genai
from google.genai import types

from core import config_writer as cw

logger = logging.getLogger(__name__)

def gather_system_context(db, limit_trades=50):
    """Gathers comprehensive trading data, system stats, and recent errors for the AI."""
    context = {}
    
    # Open Trades
    open_trades = db.get_open_trades(include_paper=True)
    open_summary = []
    for t in open_trades:
        paper_tag = "[PAPER]" if getattr(t, 'is_paper', False) else "[LIVE]"
        open_summary.append(
            f"Open {paper_tag} [{t.strategy}] User {t.user_id}: {t.pair} {t.side} | "
            f"Entry: {t.entry_price} | PnL: {t.pnl or 0:.2f}"
        )
    context['open_trades'] = "\n".join(open_summary) if open_summary else "No open positions."

    # Recent Trades
    recent = db.get_recent_trades(limit=limit_trades)
    trades_summary = []
    for t in recent:
        pnl = t.pnl or 0
        paper_tag = "[PAPER]" if getattr(t, 'is_paper', False) else "[LIVE]"
        trades_summary.append(
            f"Trade {t.id} {paper_tag} [{t.strategy}] User {t.user_id}: {t.pair} {t.side} | "
            f"Entry: {t.entry_price} | Exit: {t.exit_price or 'OPEN'} | PnL: {pnl:.2f} | "
            f"Reason: {t.exit_reason or '-'}"
        )
    context['recent_trades'] = "\n".join(trades_summary) if trades_summary else "No recent trades."
    
    # Performance Report
    report = db.get_full_report()
    if report:
        total_trades = report.get('total_trades', 0)
        wins = report.get('wins', 0)
        win_rate = (wins / total_trades * 100) if total_trades > 0 else 0
        context['performance'] = (
            f"Total PnL: {report.get('total_pnl') or 0:.2f} | Win Rate: {win_rate:.2f}% | "
            f"Total Trades: {total_trades} | Winners: {wins} | "
            f"Avg Win: {report.get('avg_win') or 0:.2f} | Avg Loss: {report.get('avg_loss') or 0:.2f}"
        )
    else:
        context['performance'] = "Performance report not available."
    
    # Bot Status
    context['bot_state'] = db.get_bot_state()
    
    # Read last 300 lines of bot.log for errors and rejections
    try:
        with open("logs/bot.log", "r") as f:
            lines = f.readlines()
            issues = [l.strip() for l in lines[-300:] if "ERROR" in l or "WARNING" in l or "reject" in l]
            context['recent_logs'] = "\n".join(issues[-40:]) if issues else "No recent errors or warnings in log."
    except Exception:
        context['recent_logs'] = "Log file not available."

    return context

def generate_insights(db):
    """Runs the Gemini analysis and returns the markdown report."""
    enc_key = db.get_meta('gemini_api_key')
    if not enc_key:
        logger.info("Gemini API key not configured. Skipping AI analysis.")
        return None
        
    cw_inst = cw.ConfigWriter()
    api_key = cw_inst.decrypt_secret(enc_key)
    if not api_key:
        return None
        
    try:
        client = genai.Client(api_key=api_key)
        ctx = gather_system_context(db)
        
        prompt = f"""
You are the elite Principal Quant & Chief AI Risk Officer for the VIZHI EDGE algorithmic trading engine.
Analyze the following live production data from the bot and provide a high-level, high-impact tactical report.

Your analysis must cover:
1. **Performance & Exposure**: Evaluate current open positions, recent trade history, and overall win rate. Are we over-exposed? Are certain pairs bleeding PnL?
2. **Strategy Edge & Anomalies**: What strategy (e.g. S&D V1, V2, PRO) is performing best? Are limit orders frequently missed or stopped out prematurely?
3. **System Integrity & Logs**: Identify critical bugs, API rate limits, or logical failures from the recent logs.
4. **Actionable Alpha**: Concrete, tactical recommendations for the admin (e.g., "Tighten SL on XYZ", "Pause Strategy V2", "Fix API key issue").

### Overall Performance Snapshot
{ctx.get('performance', 'N/A')}

### Current Open Positions
{ctx.get('open_trades', 'N/A')}

### Recent Closed Trades
{ctx.get('recent_trades', 'N/A')}

### System Logs (Issues/Rejections)
{ctx.get('recent_logs', 'N/A')}

### Engine State
{ctx.get('bot_state', 'N/A')}

Respond in a highly readable, concise Markdown format. Use emojis appropriately. Be ruthlessly objective and professional.
"""
        response = client.models.generate_content(
            model='gemini-2.5-pro',
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.3
            )
        )
        return response.text
    except Exception as e:
        logger.error(f"Gemini API error: {e}")
        return None

def trigger_ai_report_background(db, notifier):
    """Runs generation in a background thread and sends via Telegram."""
    def run():
        logger.info("Starting background AI analysis...")
        report = generate_insights(db)
        if report and notifier:
            # Format nicely for Telegram
            msg = f"🤖 **Gemini AI Insights**\n\n{report}"
            notifier.send_message(msg)
            logger.info("AI Insights sent to admin.")
    
    threading.Thread(target=run, daemon=True).start()


