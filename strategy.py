"""
EMA-RSI-Stochastic Day Trader — Signal Engine
Same rules as your MT4 EA: EMA_RSI_Stoch_DayTrader.mq4

- M15, EURUSD / GBPUSD first
- EMA 200 trend filter
- Pullback within 0.8% of EMA 200
- Stochastic 14,3,3 cross out of oversold (<20) / overbought (>80)
- RSI 14 cross of 50 in trend direction
  Triggers can fire in sequence over last 3 bars, not all on same candle.
- SL = recent swing (10 bars), clamped 10-40 pips
- TP = 2R, Break-even at +1R (for manual trading, move SL to entry at +1R)
- $100 account: 1% risk ($1), max 2%, lot 0.01 min / 0.02 max
  SKIP if even 0.01 lot would risk > 2%

Data: yfinance, free, no API key. EURUSD=X, GBPUSD=X, XAUUSD via GC=F is
NOT recommended — gold moves much faster, test separately.
"""

import pandas as pd
import numpy as np

# --- Config matching MT4 preset ---
EMA_PERIOD = 200
RSI_PERIOD = 14
STOCH_K = 14
STOCH_D = 3
PULLBACK_PCT = 0.008  # 0.8%
SWING_LOOKBACK = 10
MIN_SL_PIPS = 10
MAX_SL_PIPS = 40
RISK_REWARD = 2.0
ACCOUNT_BALANCE = 100.0
RISK_PERCENT = 1.0
MAX_RISK_PERCENT = 2.0
MAX_LOT = 0.02
MIN_LOT = 0.01

# Whole Forex market, at James's request Dec 8, 2026 — all liquid
# majors and minors, not just the original four. Same strict rules
# on every pair, one trade per pair. Gold stays in the list for
# signals only (OVER-RISK, skipped by the auto-trader).
PAIRS = {
    # Majors
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "USDJPY": "USDJPY=X",
    "USDCHF": "USDCHF=X",
    "USDCAD": "USDCAD=X",
    "AUDUSD": "AUDUSD=X",
    "NZDUSD": "NZDUSD=X",
    # Minors — EUR crosses
    "EURGBP": "EURGBP=X",
    "EURJPY": "EURJPY=X",
    "EURCHF": "EURCHF=X",
    "EURCAD": "EURCAD=X",
    "EURAUD": "EURAUD=X",
    "EURNZD": "EURNZD=X",
    # Minors — GBP crosses
    "GBPJPY": "GBPJPY=X",
    "GBPCHF": "GBPCHF=X",
    "GBPCAD": "GBPCAD=X",
    "GBPAUD": "GBPAUD=X",
    "GBPNZD": "GBPNZD=X",
    # Minors — AUD / NZD / CHF / CAD crosses
    "AUDJPY": "AUDJPY=X",
    "AUDCHF": "AUDCHF=X",
    "AUDCAD": "AUDCAD=X",
    "AUDNZD": "AUDNZD=X",
    "CHFJPY": "CHFJPY=X",
    "CADJPY": "CADJPY=X",
    "NZDJPY": "NZDJPY=X",
    "NZDCAD": "NZDCAD=X",
    "NZDCHF": "NZDCHF=X",
    "XAUUSD": "GC=F",  # gold futures proxy for spot XAUUSD — confirm price in MT4
    # WARNING: gold on a $100 account — 0.01 lot risks $1 per $1 move,
    # so a usable $5-10 stop risks 5-10%, over the 2% max. Added at
    # James's request Dec 6. Signals carry an OVER-RISK warning and
    # are for demo / bigger account only, not for a $100 live trade.
}

# Pip size per symbol — JPY pairs use 0.01, everything else 0.0001
# (gold 0.10). pip_for() defaults to 0.0001 for anything not listed.
JPY_PAIRS = {"USDJPY", "EURJPY", "GBPJPY", "AUDJPY", "CHFJPY", "CADJPY", "NZDJPY"}
PIP_BY_SYMBOL = {
    "EURUSD": 0.0001,
    "GBPUSD": 0.0001,
    "USDJPY": 0.01,
    "XAUUSD": 0.10,
}
for _p in JPY_PAIRS:
    PIP_BY_SYMBOL.setdefault(_p, 0.01)
# SL clamp in pips per symbol — gold needs $3-10, i.e. 30-100 pips at $0.10/pip
SL_PIPS_BY_SYMBOL = {
    "EURUSD": (10, 40),
    "GBPUSD": (10, 40),
    "USDJPY": (10, 40),
    "XAUUSD": (30, 100),
}
PIP = 0.0001  # default, EURUSD / GBPUSD


def pip_for(symbol: str) -> float:
    return PIP_BY_SYMBOL.get(symbol.upper(), 0.0001)


# --- Pip value per pair, done properly for the whole market ---
# 0.01 lot = 1,000 units. $ per pip = 1,000 x pip x (USD value of
# 1 unit of the quote currency). Quote USD = 1.0, quote JPY = 1/USD-JPY,
# quote GBP = GBP-USD, and so on. Rates are fetched from Yahoo once
# and cached for an hour; on any fetch failure it falls back to 1.0,
# i.e. the old flat $0.10/pip estimate, so sizing never blocks.
_RATE_CACHE = {"rates": {}, "ts": 0.0}


def _quote_usd_rate(quote: str) -> float:
    import time as _time
    if quote == "USD":
        return 1.0
    now = _time.time()
    if now - _RATE_CACHE["ts"] > 3600:
        _RATE_CACHE["rates"] = {}
        _RATE_CACHE["ts"] = now
    if quote in _RATE_CACHE["rates"]:
        return _RATE_CACHE["rates"][quote]
    ticker = {"JPY": "USDJPY=X", "GBP": "GBPUSD=X", "AUD": "AUDUSD=X",
              "NZD": "NZDUSD=X", "CHF": "USDCHF=X", "CAD": "USDCAD=X",
              "EUR": "EURUSD=X"}.get(quote)
    if not ticker:
        return 1.0
    try:
        import yfinance as _yf
        df = _yf.download(ticker, period="1d", interval="1d",
                          progress=False, auto_adjust=False)
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        last_close = df["Close"].iloc[-1]
        price = float(last_close.iloc[0]) if hasattr(last_close, "iloc") else float(last_close)
        # USDJPY / USDCHF / USDCAD are quote-per-USD, so invert.
        rate = 1.0 / price if quote in ("JPY", "CHF", "CAD") else price
        _RATE_CACHE["rates"][quote] = rate
        return rate
    except Exception:
        return 1.0


def pip_value_001_lot(symbol: str, price: float) -> float:
    """$ risk per pip on a 0.01 lot. EURUSD/GBPUSD: $0.10. USDJPY:
    ~$0.06 at 160. EURGBP: ~$0.13 at GBPUSD 1.30. Gold: $0.10."""
    if symbol.upper() == "XAUUSD":
        return 0.10  # 0.01 lot gold = 1 oz, $0.10 per $0.10 move
    quote = symbol.upper()[3:]
    return 1000 * pip_for(symbol) * _quote_usd_rate(quote)


def fetch_data(symbol: str, period: str = "5d", interval: str = "15m"):
    """Fetch M15 candles from Yahoo Finance. Returns DataFrame or None."""
    try:
        import yfinance as yf
    except ImportError:
        return None

    ticker = PAIRS.get(symbol.upper(), symbol)
    try:
        df = yf.download(ticker, period=period, interval=interval, progress=False, auto_adjust=False)
        if df is None or df.empty:
            return None
        # yfinance can return MultiIndex columns — flatten
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        df = df.rename(columns=str.title)  # Open High Low Close Volume
        df = df.dropna()
        return df
    except Exception:
        return None


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()

    # EMA 200
    df["EMA200"] = df["Close"].ewm(span=EMA_PERIOD, adjust=False).mean()

    # RSI 14 (Wilder)
    delta = df["Close"].diff()
    gain = delta.where(delta > 0, 0.0)
    loss = -delta.where(delta < 0, 0.0)
    avg_gain = gain.ewm(alpha=1 / RSI_PERIOD, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / RSI_PERIOD, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    df["RSI"] = 100 - (100 / (1 + rs))
    df["RSI"] = df["RSI"].fillna(50)

    # Stochastic 14,3,3
    low_min = df["Low"].rolling(window=STOCH_K).min()
    high_max = df["High"].rolling(window=STOCH_K).max()
    df["StochK_raw"] = 100 * (df["Close"] - low_min) / (high_max - low_min).replace(0, np.nan)
    df["StochK"] = df["StochK_raw"].rolling(window=3).mean()
    df["StochD"] = df["StochK"].rolling(window=STOCH_D).mean()
    df["StochK"] = df["StochK"].fillna(50)
    df["StochD"] = df["StochD"].fillna(50)

    return df


def _crossed_up(series_a, series_b, lookback=3):
    """Did A cross above B in last `lookback` bars?"""
    for i in range(1, lookback + 1):
        if len(series_a) <= i:
            return False
        if series_a.iloc[-i] > series_b.iloc[-i] and series_a.iloc[-i - 1] <= series_b.iloc[-i - 1]:
            return True
    return False


def _crossed_down(series_a, series_b, lookback=3):
    for i in range(1, lookback + 1):
        if len(series_a) <= i:
            return False
        if series_a.iloc[-i] < series_b.iloc[-i] and series_a.iloc[-i - 1] >= series_b.iloc[-i - 1]:
            return True
    return False


def _rsi_crossed_50(df, direction, lookback=3):
    rsi = df["RSI"]
    for i in range(1, lookback + 1):
        if len(rsi) <= i:
            return False
        if direction == "BUY":
            if rsi.iloc[-i] > 50 and rsi.iloc[-i - 1] <= 50:
                return True
        else:
            if rsi.iloc[-i] < 50 and rsi.iloc[-i - 1] >= 50:
                return True
    return False


def _stoch_cross_out(df, direction, lookback=3):
    """Stochastic crossed out of oversold (<20) for BUY, overbought (>80) for SELL."""
    k = df["StochK"]
    d = df["StochD"]
    for i in range(1, lookback + 1):
        if len(k) <= i:
            return False
        if direction == "BUY":
            # %K crosses above %D, and it was oversold recently
            if k.iloc[-i] > d.iloc[-i] and k.iloc[-i - 1] <= d.iloc[-i - 1]:
                # was below 20 in last 3 bars before cross
                window = k.iloc[max(0, len(k)-i-3):len(k)-i+1]
                if (window < 20).any() or k.iloc[-i - 1] < 20:
                    return True
        else:
            if k.iloc[-i] < d.iloc[-i] and k.iloc[-i - 1] >= d.iloc[-i - 1]:
                window = k.iloc[max(0, len(k)-i-3):len(k)-i+1]
                if (window > 80).any() or k.iloc[-i - 1] > 80:
                    return True
    return False


def lot_size_for_risk(sl_pips, balance=ACCOUNT_BALANCE, risk_pct=RISK_PERCENT, symbol="EURUSD", price=None):
    """
    Returns (lot, actual_risk_dollars, actual_risk_pct, skip_reason)
    1.0 lot EURUSD/GBPUSD = $10 / pip, so 0.01 lot = $0.10 / pip.
    USDJPY: 0.01 lot = ~$0.06 / pip at 160.
    lot = risk_dollars / (sl_pips * pip_value_per_lot)
    """
    per_lot_pip_value = pip_value_001_lot(symbol, price or 0) / 0.01 if symbol else 10.0
    risk_dollars = balance * risk_pct / 100.0
    raw_lot = risk_dollars / (sl_pips * per_lot_pip_value) if sl_pips > 0 else 0
    lot = max(MIN_LOT, round(raw_lot, 2))
    lot = min(lot, MAX_LOT)
    # Round to 0.01 steps
    lot = round(lot / 0.01) * 0.01
    actual_risk = lot * sl_pips * per_lot_pip_value
    actual_pct = actual_risk / balance * 100.0 if balance else 0

    if actual_pct > MAX_RISK_PERCENT:
        return lot, actual_risk, actual_pct, f"SKIP — even 0.01 lot risks ${actual_risk:.2f} ({actual_pct:.1f}%), over 2% max"
    return lot, actual_risk, actual_pct, None


def check_signal(symbol: str, df=None):
    """
    Check one pair. Returns dict with signal or None + debug info.
    Pass df for testing, otherwise fetches live data.
    """
    if df is None:
        df = fetch_data(symbol)
        if df is None or len(df) < 210:
            return {"symbol": symbol, "signal": None, "reason": "No data / not enough candles (need 210+ M15 bars)", "price": None}

    df = compute_indicators(df)
    last = df.iloc[-1]
    price = float(last["Close"])
    ema = float(last["EMA200"])
    rsi = float(last["RSI"])
    stoch_k = float(last["StochK"])
    stoch_d = float(last["StochD"])

    # Trend
    if price > ema:
        direction = "BUY"
    elif price < ema:
        direction = "SELL"
    else:
        direction = None

    debug = {
        "symbol": symbol,
        "signal": None,
        "price": price,
        "ema200": ema,
        "rsi": rsi,
        "stoch_k": stoch_k,
        "stoch_d": stoch_d,
        "trend": "UP" if direction == "BUY" else "DOWN" if direction == "SELL" else "FLAT",
        "pullback_pct": abs(price - ema) / ema * 100 if ema else 0,
        "reason": "",
    }

    if direction is None:
        debug["reason"] = "Price exactly on EMA 200 — no trend"
        return debug

    # Pullback: price within 0.8% of EMA 200
    pullback_ok = abs(price - ema) / ema <= PULLBACK_PCT
    debug["pullback_ok"] = pullback_ok
    if not pullback_ok:
        debug["reason"] = f"No pullback — price {debug['pullback_pct']:.2f}% from EMA 200 (need ≤0.80%)"
        return debug

    # SL / pullback levels are worked out BEFORE the triggers, so a
    # pullback in progress already has a set-and-forget limit order
    # ready — James does not want to miss the pullback while waiting
    # for RSI / Stochastic to cross. SL from recent swing, clamped.
    pip = pip_for(symbol)
    recent = df.iloc[-SWING_LOOKBACK - 1:-1]  # last 10 completed bars
    if direction == "BUY":
        swing = float(recent["Low"].min())
        sl_pips_raw = (price - swing) / pip
    else:
        swing = float(recent["High"].max())
        sl_pips_raw = (swing - price) / pip

    min_sl, max_sl = SL_PIPS_BY_SYMBOL.get(symbol.upper(), (MIN_SL_PIPS, MAX_SL_PIPS))
    sl_pips = int(max(min_sl, min(max_sl, round(sl_pips_raw))))

    if direction == "BUY":
        sl_price = price - sl_pips * pip
        tp_price = price + sl_pips * RISK_REWARD * pip
        pb_entry = ema
        pb_sl = ema - sl_pips * pip
        pb_tp = ema + sl_pips * RISK_REWARD * pip
    else:
        sl_price = price + sl_pips * pip
        tp_price = price - sl_pips * RISK_REWARD * pip
        pb_entry = ema
        pb_sl = ema + sl_pips * pip
        pb_tp = ema - sl_pips * RISK_REWARD * pip

    lot, risk_dollars, risk_pct, skip_reason = lot_size_for_risk(sl_pips, symbol=symbol, price=price)

    debug.update({
        "sl_pips": sl_pips,
        "sl": sl_price,
        "tp": tp_price,
        "pb_entry": pb_entry,
        "pb_sl": pb_sl,
        "pb_tp": pb_tp,
        "lot": lot,
        "risk_dollars": risk_dollars,
        "risk_pct": risk_pct,
        "skip_reason": skip_reason,
    })

    # Triggers in last 3 bars
    stoch_ok = _stoch_cross_out(df, direction, lookback=3)
    rsi_ok = _rsi_crossed_50(df, direction, lookback=3)

    if not stoch_ok:
        debug["reason"] = "Pullback in progress — Stochastic has not crossed out of oversold/overbought in last 3 bars"
        return debug
    if not rsi_ok:
        debug["reason"] = "Pullback in progress — RSI 14 has not crossed 50 in trend direction in last 3 bars"
        return debug

    debug.update({
        "signal": direction,
        "entry": price,
        "reason": "ALL CHECKS PASSED" if not skip_reason else skip_reason,
    })

    # If even min lot over-risks, it's a SKIP, not a signal —
    # except gold, added at James's request: keep the signal but
    # flag it OVER-RISK so he can decide (demo / bigger account only).
    if skip_reason and symbol.upper() != "XAUUSD":
        debug["signal"] = None
    if skip_reason and symbol.upper() == "XAUUSD":
        debug["reason"] = f"OVER-RISK for $100: {skip_reason} — demo / bigger account only"

    return debug


def _fmt(v, decimals=5):
    return f"{v:.{decimals}f}" if v is not None else "—"


def format_signal(result: dict) -> str:
    """Telegram-friendly signal message."""
    dec = 3 if result.get("symbol", "").upper() == "USDJPY" else 2 if "XAU" in result.get("symbol", "").upper() else 5
    if not result.get("signal"):
        # No-data case: price/indicators may be None
        if result.get("price") is None:
            return (
                f"📊 {result['symbol']} — No trade\n"
                f"Reason: {result.get('reason')}\n"
                f"Try again in a few minutes — Yahoo data can be slow."
            )
        # Pullback in progress: no full signal yet, but give the
        # pullback limit order now so James can set it and make
        # money on the pullback itself, instead of missing it.
        if result.get("pullback_ok") and result.get("pb_entry") is not None:
            direction = "BUY" if result.get("trend") == "UP" else "SELL"
            limit_word = "BUY LIMIT" if direction == "BUY" else "SELL LIMIT"
            return (
                f"📊 {result['symbol']} — Pullback in progress\n"
                f"Price: {_fmt(result.get('price'), dec)}\n"
                f"EMA 200: {_fmt(result.get('ema200'), dec)} | Pullback: {result.get('pullback_pct', 0):.2f}%\n"
                f"RSI: {_fmt(result.get('rsi'), 1)} | Stoch: {_fmt(result.get('stoch_k'), 1)}/{_fmt(result.get('stoch_d'), 1)}\n"
                f"Reason: {result.get('reason')}\n"
                f"━━━━━━━━━━━━━━\n"
                f"📌 GET THE PULLBACK — set this now:\n"
                f"{limit_word} @ {result['pb_entry']:.{dec}f} (EMA 200)\n"
                f"Stop Loss: {result['pb_sl']:.{dec}f} ({result['sl_pips']} pips)\n"
                f"Take Profit: {result['pb_tp']:.{dec}f} (2R)\n"
                f"Lot: {result['lot']:.2f}  |  Risk: ${result['risk_dollars']:.2f} ({result['risk_pct']:.1f}%)\n"
                f"Set it in MT4 and leave it — it triggers on the pullback."
            )
        return (
            f"📊 {result['symbol']} — No trade\n"
            f"Price: {_fmt(result.get('price'), dec)}\n"
            f"EMA 200: {_fmt(result.get('ema200'), dec)}\n"
            f"RSI: {_fmt(result.get('rsi'), 1)} | Stoch: {_fmt(result.get('stoch_k'), 1)}/{_fmt(result.get('stoch_d'), 1)}\n"
            f"Reason: {result.get('reason')}"
        )

    emoji = "🟢 LONG" if result["signal"] == "BUY" else "🔴 SHORT"
    limit_word = "BUY LIMIT" if result["signal"] == "BUY" else "SELL LIMIT"
    over_risk = "⚠️ OVER-RISK for $100 — do NOT take on $100 live. Demo / bigger account only.\n" if result.get("skip_reason") else ""
    return (
        f"{emoji} {result['symbol']} — M15\n"
        f"━━━━━━━━━━━━━━\n"
        f"Entry (now): {result['entry']:.{dec}f}\n"
        f"Stop Loss: {result['sl']:.{dec}f} ({result['sl_pips']} pips)\n"
        f"Take Profit: {result['tp']:.{dec}f} (2R)\n"
        f"Lot: {result['lot']:.2f}  |  Risk: ${result['risk_dollars']:.2f} ({result['risk_pct']:.1f}%)\n"
        f"━━━━━━━━━━━━━━\n"
        f"📌 SET-AND-FORGET — pullback pending order:\n"
        f"{limit_word} @ {result['pb_entry']:.{dec}f} (EMA 200)\n"
        f"Stop Loss: {result['pb_sl']:.{dec}f}\n"
        f"Take Profit: {result['pb_tp']:.{dec}f} (2R)\n"
        f"Set it in MT4 as a pending order and leave it —\n"
        f"it triggers only if price pulls back to EMA 200.\n"
        f"━━━━━━━━━━━━━━\n"
        f"RSI: {result['rsi']:.1f} | Stoch: {result['stoch_k']:.1f}/{result['stoch_d']:.1f}\n"
        f"EMA 200: {result['ema200']:.{dec}f} | Pullback: {result['pullback_pct']:.2f}%\n"
        f"{over_risk}"
        f"Move SL to entry at +1R.\n"
        f"Max 3 trades/day, 1 at a time.\n"
        f"⚠️ Not financial advice — $100 account, test on demo first."
    )
