import logging
import threading
import time
from datetime import datetime, timezone, timedelta
from google import genai
from google.genai import types

from core import config_writer as cw

logger = logging.getLogger(__name__)

AI_REPORT_ATTEMPTS = 4          # the first try plus three retries
AI_REPORT_RETRY_S = 1800        # 30 minutes between them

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
            # The Privacy Policy promises no email addresses or keys reach Google.
            from core.notifier import scrub_for_ai
            context['recent_logs'] = (scrub_for_ai("\n".join(issues[-20:])) if issues
                                      else "No recent errors in log.")
    except Exception:
        context['recent_logs'] = "Log file not available."

    return context

def call_gemini_with_retry(client, model_name, prompt, max_retries=3):
    """Wrapper to call Gemini API with exponential backoff for 429/503/timeout."""
    import time
    for attempt in range(max_retries):
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.2)
            )
            return response.text
        except Exception as e:
            err_str = str(e).lower()
            if any(x in err_str for x in ['429', '503', 'timeout', 'exhausted', 'unavailable']):
                if attempt < max_retries - 1:
                    wait_time = 2 ** attempt
                    logger.warning(f"Gemini API {err_str[:30]}... Retrying in {wait_time}s (Attempt {attempt+1}/{max_retries})")
                    time.sleep(wait_time)
                    continue
            raise e
            
def get_gemini_model(db, default_model='gemini-2.5-flash'):
    """Fetch preferred model from DB, or fallback to default."""
    try:
        model = db.get_meta('gemini_model')
        if model:
            return model
    except Exception:
        pass
    return default_model

def generate_insights(db):
    """Runs the Gemini analysis and returns the markdown report. 
    Raises exceptions on failure for the caller to handle."""
    enc_key = db.get_meta('gemini_api_key')
    if not enc_key:
        raise ValueError("API key missing: Gemini API key not configured in database.")
        
    cw_inst = cw.ConfigWriter()
    api_key = cw_inst.decrypt_secret(enc_key)
    if not api_key:
        raise ValueError("API key invalid: Could not decrypt the configured Gemini API key.")
        
    client = genai.Client(api_key=api_key)
    model_name = get_gemini_model(db, 'gemini-2.5-flash')
    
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
    return call_gemini_with_retry(client, model_name, prompt)

def trigger_ai_report_background(db, notifier):
    """Runs generation in a background thread and sends via Telegram."""
    def run():
        logger.info("Starting background AI analysis...")
        # Gemini's free tier answers 503 "high demand" for minutes at a time;
        # one attempt at midnight lost the report on 3 of 7 days. Try again
        # later before telling the admin it failed.
        for attempt in range(1, AI_REPORT_ATTEMPTS + 1):
            try:
                report = generate_insights(db)
                if report and notifier:
                    # Format nicely for Telegram
                    msg = f"🤖 **Gemini AI Insights**\n\n{report}"
                    notifier.send_message(msg)
                    logger.info("AI Insights sent to admin.")
                return
            except Exception as e:
                if attempt < AI_REPORT_ATTEMPTS:
                    logger.warning(f"Background AI Report attempt {attempt}/{AI_REPORT_ATTEMPTS} failed: {e} "
                                   f"- retrying in {AI_REPORT_RETRY_S // 60} min")
                    time.sleep(AI_REPORT_RETRY_S)
                    continue
                logger.error(f"Background AI Report failed: {e}")
                if notifier:
                    notifier.send_message(f"🚨 Background AI Report failed:\n\n{str(e)}")
    
    threading.Thread(target=run, daemon=True).start()


