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

Auto-checks: every 15 mins whenever the market is open
(Sun 17:00 ET to Fri 17:00 ET). NO daily limit — James wants
every signal for every pair, no missed signals because of a cap.
A signal is sent once per setup (not re-sent every 15 mins while
the same setup is still live); a new setup after it clears sends again.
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
ACTIVE_TRADES_FILE = os.path.join(os.path.dirname(__file__), "active_trades.json")
LAST_SIGNALS_FILE = os.path.join(os.path.dirname(__file__), "last_signals.json")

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
# Trades James tapped "Took it" on — bot watches these every 15 mins
# and alerts on entry trigger, TP hit, and SL hit.
active_trades = load_json(ACTIVE_TRADES_FILE, [])
last_signals = load_json(LAST_SIGNALS_FILE, {})
# In-memory, per-setup dedup (NOT a daily limit): a pair's signal is
# sent once when it first fires, and again only after the setup
# clears and a new one fires. Same for pullback alerts.
pair_signal_active = {}
pair_pullback_active = {}

def save_last_signal(symbol, result):
    """Remember the last signal/pullback for a pair, so a 'Took it'
    tap can turn it into a watched trade with the right entry/TP/SL."""
    if not result.get("signal") and not result.get("pullback_ok"):
        return
    direction = result.get("signal") or ("BUY" if result.get("trend") == "UP" else "SELL")
    if result.get("signal"):
        entry, sl, tp, kind = result["entry"], result["sl"], result["tp"], "market"
    else:
        entry, sl, tp, kind = result["pb_entry"], result["pb_sl"], result["pb_tp"], "pullback"
    last_signals[symbol] = {
        "symbol": symbol, "direction": direction, "kind": kind,
        "entry": entry, "sl": sl, "tp": tp,
        "lot": result.get("lot"), "risk_dollars": result.get("risk_dollars"),
        "sl_pips": result.get("sl_pips"),
    }
    save_json(LAST_SIGNALS_FILE, last_signals)

def is_outdated(result):
    """True if a signal's move already happened — price has already
    hit or passed its TP or SL, so the entry/TP figures are stale
    and must be disregarded, not sent as a tradeable signal."""
    if not result.get("signal"):
        return False
    price, tp, sl = result.get("price"), result.get("tp"), result.get("sl")
    if price is None or tp is None or sl is None:
        return False
    if result["signal"] == "BUY":
        return price >= tp or price <= sl
    return price <= tp or price >= sl

def pullback_outdated(result):
    """True if a pullback limit order's move already failed — price
    already blew through its pullback stop. Price sitting above the
    pullback take profit is NOT outdated: the entry hasn't triggered
    yet, the trade hasn't happened, and the TP is a level for after
    the entry fills. (The old check wrongly counted that as outdated
    and suppressed pullback alerts for 10 pairs on Dec 8.)"""
    if not result.get("pullback_ok"):
        return False
    price, sl = result.get("price"), result.get("pb_sl")
    if price is None or sl is None:
        return False
    direction = "BUY" if result.get("trend") == "UP" else "SELL"
    if direction == "BUY":
        return price <= sl
    return price >= sl

async def check_active_trades(context):
    """Every 15 mins: check every trade James took, alert on
    pullback entry trigger, TP hit, and SL hit. Returns nothing."""
    global active_trades
    if not active_trades or not subscribers:
        return
    still_open = []
    for trade in list(active_trades):
        symbol = trade["symbol"]
        try:
            result = check_signal(symbol)
        except Exception as e:
            logger.warning("TP check %s failed: %s", symbol, e)
            still_open.append(trade)
            continue
        price = result.get("price")
        if price is None:
            still_open.append(trade)
            continue
        dec = 3 if symbol == "USDJPY" else 2 if "XAU" in symbol else 5
        direction, entry, sl, tp = trade["direction"], trade["entry"], trade["sl"], trade["tp"]
        # Pullback pending order: alert when price reaches the limit entry.
        if not trade.get("triggered"):
            hit_entry = (price <= entry) if direction == "BUY" else (price >= entry)
            if hit_entry:
                trade["triggered"] = True
                msg = (f"🎯 ENTRY TRIGGERED — {symbol} {direction}\n"
                       f"Pullback hit {entry:.{dec}f}\n"
                       f"TP: {tp:.{dec}f} | SL: {sl:.{dec}f}\n"
                       f"Now watching for TP / SL — I'll alert you when it hits.")
                for chat_id in list(subscribers):
                    try:
                        await context.bot.send_message(chat_id=chat_id, text=msg)
                    except Exception as e:
                        logger.warning("send entry alert failed: %s", e)
            still_open.append(trade)
            continue
        # Live trade: TP or SL hit?
        tp_hit = (price >= tp) if direction == "BUY" else (price <= tp)
        sl_hit = (price <= sl) if direction == "BUY" else (price >= sl)
        if tp_hit:
            profit = (trade.get("risk_dollars") or 0) * 2
            msg = (f"🎉 TAKE PROFIT HIT — {symbol} {direction}\n"
                   f"Entry: {entry:.{dec}f} → TP: {tp:.{dec}f}\n"
                   f"Profit: +${profit:.2f} (2R, lot {trade.get('lot')})\n"
                   f"Move done — that trade is closed.")
            for chat_id in list(subscribers):
                try:
                    await context.bot.send_message(chat_id=chat_id, text=msg)
                except Exception as e:
                    logger.warning("send TP alert failed: %s", e)
            continue  # trade closed, do not keep it
        if sl_hit:
            loss = trade.get("risk_dollars") or 0
            msg = (f"🛑 STOP LOSS HIT — {symbol} {direction}\n"
                   f"Entry: {entry:.{dec}f} → SL: {sl:.{dec}f}\n"
                   f"Loss: -${loss:.2f} (lot {trade.get('lot')})\n"
                   f"Move done — that trade is closed.")
            for chat_id in list(subscribers):
                try:
                    await context.bot.send_message(chat_id=chat_id, text=msg)
                except Exception as e:
                    logger.warning("send SL alert failed: %s", e)
            continue
        still_open.append(trade)
    if len(still_open) != len(active_trades):
        active_trades = still_open
        save_json(ACTIVE_TRADES_FILE, active_trades)

def reset_day_if_needed():
    global signals_today
    today = str(date.today())
    if signals_today.get("date") != today:
        signals_today = {"date": today, "count": 0, "pairs": [], "pullback_alerts": []}
        save_json(SIGNALS_TODAY_FILE, signals_today)
    signals_today.setdefault("pullback_alerts", [])

def market_open(now=None):
    """Forex market hours: opens Sun 17:00 ET, closes Fri 17:00 ET.
    Sat is closed, and Sun before 17:00 is closed."""
    now = now or datetime.now(ET)
    wd = now.weekday()  # Mon=0 ... Sun=6
    if wd == 5:  # Saturday
        return False
    if wd == 6:  # Sunday
        return now.hour >= 17
    if wd == 4:  # Friday
        return now.hour < 17
    return True  # Mon-Thu

def in_session(now=None):
    """Entries whenever the market is open — James wants signals
    as soon as the first market opens Sun 17:00 ET, not just
    Mon-Fri 08:00-16:00. Auto-checks run on market hours."""
    return market_open(now)

WELCOME = (
    "👋 Hey James — your Forex bot is live.\n\n"
    "Same strategy as your MT4 EA:\n"
    "• M15 • EMA 200 trend • RSI 14 cross 50\n"
    "• Stochastic cross out of overbought/oversold\n"
    "• SL = swing, 10-40 pips • TP = 2R\n"
    "• $100 account • 1% risk • 0.01-0.02 lot\n"
    "• NO daily limit — every signal, every pair, while market is open\n"
    "• Entries whenever the market is open\n"
    "  (Sun 17:00 ET to Fri 17:00 ET)\n\n"
    "I send SIGNALS only — I don't place trades.\n"
    "You confirm in MT4 mobile, then trade.\n"
    "Tap ✅ Took it on a signal and I'll watch it for you —\n"
    "alerts when the pullback entry triggers, and when TP or SL hits.\n\n"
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
    "Auto-checks run every 15 mins whenever the market is open\n"
    "(Sun 17:00 ET to Fri 17:00 ET).\n"
    "No daily limit — every signal for every pair."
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
    market = "🟢 OPEN — Sun 17:00 ET to Fri 17:00 ET" if market_open(now) else "🔴 CLOSED — opens Sun 17:00 ET"
    session = "🟢 OPEN — entries whenever market is open" if in_session(now) else "🔴 CLOSED — no new entries (market closed)"
    await update.message.reply_text(
        f"📈 Forex Bot Status\n"
        f"Time ET: {now.strftime('%a %H:%M')}\n"
        f"Market: {market}\n"
        f"Entry session: {session}\n"
        f"Signals today: {signals_today['count']} (no daily limit)\n"
        f"Watching: {len(active_trades)} trade(s) — alerts on entry, TP hit and SL hit\n"
        f"Account: ${ACCOUNT_BALANCE:.0f} • Risk 1% (${ACCOUNT_BALANCE*0.01:.2f}) • Max 2%\n"
        f"Lot: 0.01 min / 0.02 max\n"
        f"Entries: market hours (Sun 17:00 ET to Fri 17:00 ET)"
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
        global active_trades
        sig = last_signals.get(symbol)
        note = "good luck, confirm it in MT4."
        if sig:
            # Replace any older watched trade for this pair.
            active_trades = [t for t in active_trades if t["symbol"] != symbol]
            active_trades.append({
                "symbol": symbol, "direction": sig["direction"], "kind": sig["kind"],
                "entry": sig["entry"], "sl": sig["sl"], "tp": sig["tp"],
                "lot": sig.get("lot"), "risk_dollars": sig.get("risk_dollars"),
                "triggered": sig["kind"] == "market",
            })
            save_json(ACTIVE_TRADES_FILE, active_trades)
            if sig["kind"] == "pullback":
                note = f"watching your pullback order @ {sig['entry']} — I'll alert you when it triggers, then when TP / SL hits."
            else:
                note = "I'm watching it now — I'll alert you when TP or SL hits."
        await query.edit_message_text(
            query.message.text + f"\n\n✅ You took {symbol} — {note}",
            reply_markup=None,
        )
    elif action == "pass":
        await query.edit_message_text(
            query.message.text + f"\n\n❌ You passed on {symbol}.",
            reply_markup=None,
        )
    elif action == "check":
        result = check_signal(symbol)
        save_last_signal(symbol, result)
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
        if is_outdated(result):
            # Move already hit/passed — disregard, don't show stale figures.
            await update.message.reply_text(f"⚠️ {symbol}: that signal already hit/passed — disregarded, no trade.")
            continue
        save_last_signal(symbol, result)
        await update.message.reply_text(format_signal(result), reply_markup=signal_keyboard(symbol))
        if result.get("signal"):
            signals_today["count"] += 1
            save_json(SIGNALS_TODAY_FILE, signals_today)

async def auto_check(context: ContextTypes.DEFAULT_TYPE):
    """JobQueue: every 15 mins, whenever the market is open.
    NO daily limit - every signal for every pair in the watch list.
    Each setup is sent once when it first fires; it is sent again
    only after the setup clears and a new one fires, so James
    doesn't get the same signal spammed every 15 mins, and doesn't
    miss any new one because of a cap."""
    reset_day_if_needed()
    # Always watch trades James took first - TP / SL alerts
    # fire regardless, and even out of session.
    await check_active_trades(context)
    now = datetime.now(ET)
    if not in_session(now):
        return
    if not subscribers:
        return

    for symbol in PAIRS.keys():
        result = check_signal(symbol)
        if is_outdated(result):
            # Move already hit/passed — disregard, don't send stale figures.
            logger.info("skipping outdated signal %s: price %s already past TP/SL", symbol, result.get("price"))
            pair_signal_active[symbol] = False
            continue
        save_last_signal(symbol, result)
        if result.get("signal"):
            pair_pullback_active[symbol] = False
            direction = result["signal"]
            if pair_signal_active.get(symbol) == direction:
                continue  # same setup still live - already sent
            pair_signal_active[symbol] = direction
            signals_today["count"] += 1
            save_json(SIGNALS_TODAY_FILE, signals_today)
            msg = "🚨 AUTO SIGNAL\n\n" + format_signal(result)
            for chat_id in list(subscribers):
                try:
                    await context.bot.send_message(chat_id=chat_id, text=msg, reply_markup=signal_keyboard(symbol))
                except Exception as e:
                    logger.warning("send to %s failed: %s", chat_id, e)
        else:
            pair_signal_active[symbol] = False
            if pullback_outdated(result):
                # Pullback move already hit/passed — disregard.
                pair_pullback_active[symbol] = False
                continue
            if result.get("pullback_ok"):
                # Pullback in progress, no full signal yet - alert
                # once per pullback episode, so James can set the
                # pullback limit order early. A new pullback later
                # alerts again (no daily cap on these either).
                if pair_pullback_active.get(symbol):
                    continue
                pair_pullback_active[symbol] = True
                msg = "📉 PULLBACK ALERT — set it now, don't miss it\n\n" + format_signal(result)
                for chat_id in list(subscribers):
                    try:
                        await context.bot.send_message(chat_id=chat_id, text=msg, reply_markup=signal_keyboard(symbol))
                    except Exception as e:
                        logger.warning("send pullback to %s failed: %s", e)
            else:
                pair_pullback_active[symbol] = False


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
