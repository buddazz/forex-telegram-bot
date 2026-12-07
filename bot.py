"""
NUTTIES / James — Forex Trading Telegram Bot
Signals-only bot for your $100 MT4 day-trading strategy.

It does NOT place trades by itself. It watches EURUSD + GBPUSD M15,
and sends you a Telegram signal when your exact MT4 rules fire.
You tap the trade in MT4 mobile — phone-only friendly.

Setup (2 mins on your phone):
  1. In Telegram, open @BotFather, send /newbot, name it, copy the token
  2. Set TELEGRAM_BOT_TOKEN to that token where you host this bot
  3. Run: pip install -r requirements.txt && python bot.py
  4. In Telegram, open your bot, send /start, then /signal

Commands:
  /start   — subscribe to signals + welcome
  /signal  — check EURUSD + GBPUSD now
  /signal EURUSD — check one pair
  /pairs   — pairs watched
  /status  — session, trades today, account rules
  /risk    — $100 lot-size calculator
  /help    — all commands

Auto-checks: every 15 mins, Mon-Fri 08:00-16:00 America/New_York,
max 3 signals/day, 1 at a time logic is enforced by you in MT4.
No signals after 16:00, and a reminder to close all by 20:00.
"""

import os
import json
import logging
from datetime import datetime, date
from zoneinfo import ZoneInfo

# Fix for sandboxed hosts where NO_PROXY contains IPv6 brackets like [::1]
# which httpx (used by python-telegram-bot) mis-parses as a bad port.
# Harmless on Render / normal hosts.
os.environ["NO_PROXY"] = "localhost,127.0.0.1"
os.environ["no_proxy"] = "localhost,127.0.0.1"

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

from strategy import check_signal, format_signal, PAIRS, ACCOUNT_BALANCE

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO
)
logger = logging.getLogger("forex-telegram-bot")

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
ACCOUNT_BALANCE = float(os.getenv("ACCOUNT_BALANCE", ACCOUNT_BALANCE))
ET = ZoneInfo("America/New_York")

SUBSCRIBERS_FILE = os.path.join(os.path.dirname(__file__), "subscribers.json")
SIGNALS_TODAY_FILE = os.path.join(os.path.dirname(__file__), "signals_today.json")

# --- persistence (simple JSON, phone-host friendly) ---
def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default

def save_json(path, data):
    try:
        with open(path, "w") as f:
            json.dump(data, f)
    except Exception as e:
        logger.warning("save %s failed: %s", path, e)

subscribers = set(load_json(SUBSCRIBERS_FILE, []))
signals_today = load_json(SIGNALS_TODAY_FILE, {"date": str(date.today()), "count": 0, "pairs": []})

def reset_day_if_needed():
    global signals_today
    today = str(date.today())
    if signals_today.get("date") != today:
        signals_today = {"date": today, "count": 0, "pairs": []}
        save_json(SIGNALS_TODAY_FILE, signals_today)

def in_session(now=None):
    """Entries 08:00-16:00 ET, Mon-Fri only."""
    now = now or datetime.now(ET)
    if now.weekday() >= 5:  # Sat/Sun
        return False
    return 8 <= now.hour < 16

WELCOME = (
    "👋 Hey James — your Forex bot is live.\n\n"
    "Same strategy as your MT4 EA:\n"
    "• M15 • EMA 200 trend • RSI 14 cross 50\n"
    "• Stochastic cross out of overbought/oversold\n"
    "• SL = swing, 10-40 pips • TP = 2R\n"
    "• $100 account • 1% risk • 0.01-0.02 lot\n"
    "• Max 3 trades/day • Close all by 20:00 ET\n\n"
    "I send SIGNALS only — I don't place trades.\n"
    "You confirm in MT4 mobile, then trade.\n\n"
    "Try: /signal — check EURUSD + GBPUSD now\n"
    "Or: /status — session + trades today\n"
    "⚠️ Not financial advice. Demo-test first."
)

HELP_TEXT = (
    "/start — subscribe + welcome\n"
    "/signal — check all pairs now\n"
    "/signal EURUSD — check one pair\n"
    "/pairs — pairs I watch\n"
    "/status — session, trades today, rules\n"
    "/risk <sl_pips> — lot size for $100, e.g. /risk 20\n"
    "/help — this list\n\n"
    "Auto-checks run every 15 mins, Mon-Fri 08:00-16:00 ET.\n"
    "Max 3 signals/day."
)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    subscribers.add(chat_id)
    save_json(SUBSCRIBERS_FILE, sorted(subscribers))
    await update.message.reply_text(WELCOME)

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(HELP_TEXT)

async def pairs_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Pairs I watch (M15):\n" + "\n".join(f"• {p}" for p in PAIRS.keys()) +
        "\n\nEURUSD + GBPUSD + USDJPY + XAUUSD — same MT4 rules.\n"
        "Gold (GC=F futures, confirm price in MT4): 0.01 lot risks $1 per $1 move, a usable $3-10 stop risks 3-10% — OVER the 2% max for $100. Gold signals are demo / bigger account only."
    )

async def status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    reset_day_if_needed()
    now = datetime.now(ET)
    session = "🟢 OPEN — entries 08:00-16:00 ET" if in_session(now) else "🔴 CLOSED — no new entries"
    if now.weekday() >= 5:
        session = "🔴 WEEKEND — market closed"
    await update.message.reply_text(
        f"📈 Forex Bot Status\n"
        f"Time ET: {now.strftime('%a %H:%M')}\n"
        f"Session: {session}\n"
        f"Signals today: {signals_today['count']}/3\n"
        f"Account: ${ACCOUNT_BALANCE:.0f} • Risk 1% (${ACCOUNT_BALANCE*0.01:.2f}) • Max 2%\n"
        f"Lot: 0.01 min / 0.02 max\n"
        f"Flat close: 20:00 ET — no overnight trades"
    )

async def risk_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from strategy import lot_size_for_risk
    try:
        sl = int(context.args[0]) if context.args else 20
    except ValueError:
        await update.message.reply_text("Use: /risk 20  (SL in pips)")
        return
    sl = max(10, min(40, sl))
    lot, risk_d, risk_pct, skip = lot_size_for_risk(sl, balance=ACCOUNT_BALANCE)
    if skip:
        await update.message.reply_text(f"⛔ {sl} pip SL: {skip}")
    else:
        await update.message.reply_text(
            f"💰 $100 Risk Calculator — {sl} pip SL\n"
            f"Lot: {lot:.2f}\n"
            f"Risk: ${risk_d:.2f} ({risk_pct:.1f}%)\n"
            f"TP (2R): +{sl*2} pips = +${risk_d*2:.2f}\n"
            f"Break-even at +{sl} pips"
        )

def signal_keyboard(symbol: str):
    """One button row per signal — each signal gets its own buttons."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Took it", callback_data=f"took:{symbol}"),
         InlineKeyboardButton("❌ Passed", callback_data=f"pass:{symbol}")],
        [InlineKeyboardButton("🔁 Check again", callback_data=f"check:{symbol}")],
    ])


async def button_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle taps on a signal's buttons."""
    query = update.callback_query
    await query.answer()
    try:
        action, symbol = query.data.split(":", 1)
    except ValueError:
        return
    if action == "took":
        await query.edit_message_text(
            query.message.text + f"\n\n✅ You took {symbol} — good luck, confirm it in MT4.",
            reply_markup=None,
        )
    elif action == "pass":
        await query.edit_message_text(
            query.message.text + f"\n\n❌ You passed on {symbol}.",
            reply_markup=None,
        )
    elif action == "check":
        result = check_signal(symbol)
        await query.message.reply_text(format_signal(result), reply_markup=signal_keyboard(symbol))


async def signal_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    reset_day_if_needed()
    requested = [a.upper() for a in context.args] if context.args else list(PAIRS.keys())
    requested = [p for p in requested if p in PAIRS]
    if not requested:
        await update.message.reply_text("I watch EURUSD, GBPUSD, USDJPY and XAUUSD. Try /signal EURUSD")
        return

    await update.message.reply_text(f"🔍 Checking {', '.join(requested)} on M15…")

    for symbol in requested:
        result = check_signal(symbol)
        await update.message.reply_text(format_signal(result), reply_markup=signal_keyboard(symbol))
        if result.get("signal"):
            signals_today["count"] += 1
            signals_today["pairs"].append(symbol)
            save_json(SIGNALS_TODAY_FILE, signals_today)
            if signals_today["count"] >= 3:
                await update.message.reply_text("⚠️ That's 3 signals today — max reached. No more auto-signals today.")
                break

async def auto_check(context: ContextTypes.DEFAULT_TYPE):
    """JobQueue: every 15 mins, only in session, max 3/day."""
    reset_day_if_needed()
    now = datetime.now(ET)
    if not in_session(now):
        return
    if signals_today["count"] >= 3:
        return
    if not subscribers:
        return

    for symbol in PAIRS.keys():
        if signals_today["count"] >= 3:
            break
        result = check_signal(symbol)
        if result.get("signal"):
            signals_today["count"] += 1
            signals_today["pairs"].append(symbol)
            save_json(SIGNALS_TODAY_FILE, signals_today)
            msg = "🚨 AUTO SIGNAL\n\n" + format_signal(result)
            for chat_id in list(subscribers):
                try:
                    await context.bot.send_message(chat_id=chat_id, text=msg, reply_markup=signal_keyboard(symbol))
                except Exception as e:
                    logger.warning("send to %s failed: %s", chat_id, e)

# --- Render FREE Web Service keep-alive ---
# Render Background Workers cost $7/month — no free worker.
# So on Render we run as a FREE Web Service instead. Render gives a
# free web service a PORT and spins it down after 15 mins with no
# inbound traffic. This tiny stdlib web server answers on / and
# /health so Render's health check passes, and a free pinger
# (e.g. UptimeRobot, ping every 10 mins) keeps it awake within the
# 750 free hours/month. No extra dependency needed.
def start_keepalive_server():
    port = os.getenv("PORT")
    if not port:
        return
    try:
        from http.server import BaseHTTPRequestHandler, HTTPServer
        import threading

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-type", "text/plain")
                self.end_headers()
                self.wfile.write(b"OK - Forex Telegram Bot is running")

            def log_message(self, *args):
                pass

        server = HTTPServer(("0.0.0.0", int(port)), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        logger.info("Keep-alive web server on port %s", port)
    except Exception as e:
        logger.warning("Keep-alive server failed: %s", e)


def main():
    if not TOKEN:
        raise SystemExit(
            "Missing TELEGRAM_BOT_TOKEN.\n"
            "1) In Telegram open @BotFather → /newbot → copy token\n"
            "2) Set it: export TELEGRAM_BOT_TOKEN=123456:ABC...\n"
            "   or put it in a .env file — see .env.example\n"
            "3) Run again: python bot.py"
        )

    start_keepalive_server()

    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("pairs", pairs_cmd))
    app.add_handler(CommandHandler("status", status_cmd))
    app.add_handler(CommandHandler("risk", risk_cmd))
    app.add_handler(CommandHandler("signal", signal_cmd))
    # also allow /check as alias
    app.add_handler(CommandHandler("check", signal_cmd))
    app.add_handler(CallbackQueryHandler(button_cmd))

    # Auto-check every 15 minutes
    if app.job_queue:
        app.job_queue.run_repeating(auto_check, interval=900, first=30)
        logger.info("Auto-check scheduled: every 15 mins")

    logger.info("Bot starting — subscribers: %s", len(subscribers))
    app.run_polling()

if __name__ == "__main__":
    main()
