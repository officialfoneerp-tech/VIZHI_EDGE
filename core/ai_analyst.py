import logging
import threading
import time
from datetime import datetime, timezone, timedelta
from google import genai
from google.genai import types

from core import config_writer as cw

logger = logging.getLogger(__name__)

def gather_system_context(db, limit_trades=50):
    """Gathers trades, system stats, and recent errors for the AI."""
    context = {}
    
    # Recent Trades
    recent = db.get_recent_trades(limit=limit_trades)
    trades_summary = []
    for t in recent:
        pnl = t.pnl or 0
        trades_summary.append(
            f"Trade {t.id} [{t.strategy}]: {t.pair} {t.side} | Entry: {t.entry_price} | "
            f"Exit: {t.exit_price or 'OPEN'} | PnL: {pnl:.2f} | Reason: {t.exit_reason or '-'}"
        )
    context['recent_trades'] = "\n".join(trades_summary) if trades_summary else "No recent trades."
    
    # Bot Status
    context['bot_state'] = db.get_bot_state()
    
    # Read last 100 lines of bot.log for errors
    try:
        with open("logs/bot.log", "r") as f:
            lines = f.readlines()
            # filter for warnings and errors
            issues = [l.strip() for l in lines[-200:] if "ERROR" in l or "WARNING" in l]
            context['recent_logs'] = "\n".join(issues[-20:]) if issues else "No recent errors in log."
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
You are an expert crypto trading AI and bug finder for the VIZHI EDGE trading bot.
Review the following recent system data and provide a concise report covering:
1. Signal Improvements & Strategy Analysis (What's working, what's failing).
2. Bug Finder (Identify any issues from the logs or trade patterns).
3. Recommended Updates (Actionable advice for the admin).

### Recent Logs (Errors & Warnings)
{ctx['recent_logs']}

### Recent Trades
{ctx['recent_trades']}

### Bot State
{ctx['bot_state']}

Respond in a clear, concise Markdown format. 
Keep it practical and focus on system health, risk, and edge.
"""
        response = client.models.generate_content(
            model='gemini-3.1-pro-preview',
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.2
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


