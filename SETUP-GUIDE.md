# Setup Guide — Phone Walkthrough

## Step 1 — BotFather (2 mins, in Telegram)

1. Open Telegram on your phone
2. Search `@BotFather` — tap the one with the blue verified check
3. Tap START if you haven't before
4. Send: `/newbot`
5. BotFather asks for a name — send:
   `James Forex Signals`
6. It asks for a username — must end in `bot`, no spaces, must be unique.
   Try in order:
   - `JamesForexSignalsBot`
   - `JamesForexBot`
   - `NuttiesForexBot`
   If it says taken, try the next one.
7. BotFather replies with a token like:
   `123456789:ABCdefGHIjklMNOpqrsTUVwxyz-1234567890`
   **Copy it. Do NOT paste it in chat, do NOT share it.**
   That's the password for your bot.
8. Optional, same chat — set the commands so Telegram shows them:
   Send `/setcommands`, pick your bot, then paste this exactly:
   ```
   start - Subscribe to signals
   signal - Check EURUSD + GBPUSD now
   status - Session, trades today, rules
   risk - Lot size for $100, e.g. /risk 20
   pairs - Pairs I watch
   help - All commands
   ```
9. Tap the link BotFather gives you, like `t.me/JamesForexSignalsBot`
   Tap START. It will say nothing yet — that's normal, it only wakes up once it's hosted.

✅ Done with Step 1 when: you have the token copied somewhere safe.

## Step 2 — Hosting (pick one)

### A) Replit — easiest from your phone
1. In Chrome on your phone, go to replit.com, sign in / make free account
2. Create Repl → Python → name it `forex-telegram-bot`
3. Upload the zip `forex-telegram-bot.zip` (or upload bot.py, strategy.py, requirements.txt one by one)
4. Tap Secrets (lock icon) → New Secret
   Key: `TELEGRAM_BOT_TOKEN`
   Value: paste your BotFather token
5. Tap Run
6. Go back to Telegram, open your bot, send `/start` — you should get the welcome message. Then `/signal`.

Note: Replit free can sleep when idle. If it stops replying, open Replit and tap Run again.

### B) Render — stays on better, needs GitHub
1. Put the files in a GitHub repo (GitHub app on your phone works)
2. render.com → New → Background Worker → connect that repo
3. Build Command: `pip install -r requirements.txt`
4. Start Command: `python bot.py`
5. Environment → Add: `TELEGRAM_BOT_TOKEN` = your token
6. Deploy, then in Telegram send `/start` and `/signal`.

## Step 3 — Test it
In Telegram, open your bot:
- `/start` → welcome + subscribed
- `/status` → should say session, signals today 0/3
- `/signal` → live check for EURUSD + GBPUSD
- `/risk 20` → should say Lot 0.01, Risk $2.00 (2.0%)

If `/signal` says "No trade", that's normal — it only fires when all rules line up.

## If it doesn't reply
1. Check hosting is still Running
2. Check the token is exactly right, no extra space
3. Check you tapped START in your bot
4. Tell Muse the exact error from Replit/Render logs
