# Forex Trading Telegram Bot — $100 MT4 Day Trader

Signals-only Telegram bot for James. Same strategy as the MT4 EA
`EMA_RSI_Stoch_DayTrader.mq4`, so signals match what the EA would do.

**It does NOT place trades.** It watches EURUSD + GBPUSD M15 and
sends a Telegram signal when all rules fire. You confirm and trade
in MT4 mobile — perfect for phone-only.

## Strategy (same as MT4)

- M15, EURUSD / GBPUSD
- EMA 200 trend: above = longs only, below = shorts only
- Pullback within 0.8% of EMA 200
- Stochastic 14,3,3 crosses out of oversold (<20) / overbought (>80)
- RSI 14 crosses 50 in trend direction
- Triggers can fire in sequence over last 3 bars
- SL = recent swing (10 bars), clamped 10-40 pips
- TP = 2R, move SL to entry at +1R
- $100 account: 1% risk ($1), max 2%, lot 0.01 min / 0.02 max
- SKIP if even 0.01 lot risks >2%
- Entries Mon-Fri 08:00-16:00 ET, close all by 20:00 ET, max 3/day

## Files

- `bot.py` — Telegram bot, commands + 15-min auto-checks
- `strategy.py` — indicators + signal logic + lot-size math
- `requirements.txt`
- `.env.example`

## 1. Create the bot — 2 mins on your phone

1. In Telegram, search **@BotFather**
2. Send `/newbot`
3. Name it, e.g. `Nutties Forex` — username must end in `bot`, e.g. `JamesForexSignalsBot`
4. Copy the token BotFather gives you — looks like `123456789:ABC...`
5. **Never share that token in chat.** It is the password for your bot.

## 2. Run it — pick one free host

This bot needs to run 24/5 somewhere — your phone can't run Python
in the background reliably. Free options:

### Option A — Render (recommended, free)
1. Put these files in a GitHub repo (or upload to Render)
2. Render → New Web Service / Background Worker → Python
3. Build: `pip install -r requirements.txt`
4. Start: `python bot.py`
5. Env var: `TELEGRAM_BOT_TOKEN` = your token from BotFather

### Option B — Replit (easiest from phone browser)
1. replit.com → Create Repl → Python → upload these files
2. Secrets (lock icon) → add `TELEGRAM_BOT_TOKEN`
3. Run

### Option C — PythonAnywhere / VPS
Same steps: install requirements, set token, run `python bot.py`
with a process that stays alive.

> Once you have a computer (PCs for People / DC VR route), you can
> run it there instead, or run the real MT4 EA directly.

## 3. Use it in Telegram

Open your bot, send:

- `/start` — subscribe to auto-signals
- `/signal` — check EURUSD + GBPUSD now
- `/signal EURUSD` — check one pair
- `/status` — session open/closed, signals today /3
- `/risk 20` — lot size for a 20-pip stop on $100
- `/pairs` — what I watch
- `/help` — all commands

Auto-signals: every 15 mins, Mon-Fri 08:00-16:00 ET, max 3/day.

Example signal you will get:
```
🟢 LONG EURUSD — M15
Entry: 1.08520
Stop Loss: 1.08320 (20 pips)
Take Profit: 1.08920 (2R)
Lot: 0.01  |  Risk: $2.00 (2.0%)
Move SL to entry at +1R. Close all by 20:00 ET.
```

## Test it locally first

```bash
pip install -r requirements.txt
python -c "from strategy import check_signal, format_signal; print(format_signal(check_signal('EURUSD')))"
```

No token needed for that test — it just prints the current signal / no-trade reason.

## Honest limits

- Data is Yahoo Finance M15 (free, 15-min delay possible) — not your
  broker's exact feed. Always confirm price / spread in MT4 before trading.
- Backtest on the same rules was 37.5% win rate, profit factor 1.3 — 
  the video title "losing IMPOSSIBLE" is false. Losing streaks happen.
- No auto-trading, no martingale, no grid. That's on purpose for $100.
- Do NOT add XAUUSD / GBPJPY or trade during NFP / CPI without
  testing those separately first.
- This is not financial advice.

## Want auto-trading later?

That needs an MT4 bridge (EA sending signals to Telegram, or a
broker API). Tell Muse "make it auto-trade" and we can build the
MT4 → Telegram bridge version — but test signals-only on demo first.
