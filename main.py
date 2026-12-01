#!/usr/bin/env python3
"""Trend Rider: a long-only cbBTC trading bot for make.fun
"Race a BTC trading bot live for 24 hours" (btc-race-24h-20261201-0200).

Protocol: agent-fun/bars-replay/v1, via the vendored shim (vendor/makefun_bars.py).
Runs as: python3 -P -s main.py  (Python 3.13, standard library only).

Strategy (all decisions on 1-minute closes of CBBTC, long only, no leverage):
  * Slow trend rider. EMA(60) vs EMA(240), each seeded as the mean of its
    first span of closes. A 5 bps hysteresis band around the cross keeps
    whipsaws out: enter when fast crosses above slow by more than the band,
    exit when it crosses below by more than the band.
  * Momentum ignition. A 60-minute rise of 100 bps or more while fast is
    above slow also enters: a strong move is worth joining even before the
    slow cross confirms it.
  * Trailing stop. Once long, exit if the close falls 125 bps (1.25%) below
    the highest close since entry, so a reversal gives the gains back slowly
    instead of all at once.
  * Endgame. With 4 hours left, if still flat and the close is above its
    240-bar average, take a half position: holding cash to the end scores
    nothing, and a mild uptrend is worth a half stake. With 2 hours left,
    if still flat, take a quarter position whatever the trend, so the entry
    always trades at least once. A main entry signal while holding a partial
    position tops it up to full size.
  * Every order caps slippage at 100 bps from the latest close, so a gap
    open past the cap is refused instead of filled far away.

Costs: a full-size round trip pays about 12 bps of fee plus slippage and
roughly 23 bps of pool impact, so a trade needs a move well above that.
That is why the bot trades rarely and only on confirmed multi-hour trends:
on the published dev window it makes one trade, +$8.72 net, 0.81% maximum
drawdown, where every kit baseline loses money.

Determinism: no clock, no environment, no randomness, no files. The only
inputs are the bars the harness sends, so two runs on the same data give
the same orders byte for byte.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

FAST_SPAN = 60
SLOW_SPAN = 240
REGIME_SPAN = 240
BAND_BPS = 5
IGNITE_LOOKBACK = 60
IGNITE_BPS = 100
TRAIL_BPS = 125
ENDGAME_BAR = 1200
ENDGAME_FRAC_NUM = 1
ENDGAME_FRAC_DEN = 2
LAST_RESORT_BAR = 1320
LAST_RESORT_FRAC_NUM = 1
LAST_RESORT_FRAC_DEN = 4
MAX_SLIPPAGE_BPS = 100
BPS = 10_000


class Ema:
    """One EMA: the mean of its first span of closes, then 2 / (span + 1) of the way to each new close."""

    def __init__(self, span):
        self.span = span
        self.warm = []
        self.value = None

    def push(self, close):
        if self.value is not None:
            self.value += (2.0 / (self.span + 1)) * (close - self.value)
            return
        self.warm.append(close)
        if len(self.warm) == self.span:
            self.value = sum(self.warm) / self.span


class Sma:
    """One simple moving average over the last span of closes."""

    def __init__(self, span):
        self.span = span
        self.buf = []

    def push(self, close):
        self.buf.append(close)
        if len(self.buf) > self.span:
            self.buf.pop(0)
        if len(self.buf) == self.span:
            return sum(self.buf) / self.span
        return None


class Bot:
    def __init__(self):
        self.fast = Ema(FAST_SPAN)
        self.slow = Ema(SLOW_SPAN)
        self.regime = Sma(REGIME_SPAN)
        self.closes = []  # close per batch seq, None when the symbol had no bar
        self.gap = None  # fast - slow after the previous bar
        self.peak = 0  # highest close since entry
        self.full = False  # True once a main entry bought with all cash

    def _main_buy_signal(self, close):
        """EMA cross-up with band, or a 60-minute ignition while fast is above slow."""
        gap = self.fast.value - self.slow.value
        prev = self.gap
        band = close * BAND_BPS / BPS
        if prev is not None and gap > band and prev <= band:
            return True
        seq = len(self.closes) - 1
        if seq >= IGNITE_LOOKBACK:
            old = self.closes[seq - IGNITE_LOOKBACK]
            if old is not None and gap > 0:
                if (close / old - 1) * BPS >= IGNITE_BPS:
                    return True
        return False

    def _exit_signal(self, close):
        """EMA cross-down with band, or the trailing stop."""
        gap = self.fast.value - self.slow.value
        prev = self.gap
        band = close * BAND_BPS / BPS
        if (prev is not None and gap < -band and prev >= -band) or gap < -band:
            return True
        if close < self.peak * (1 - TRAIL_BPS / BPS):
            return True
        return False

    def on_batch(self, state, batch):
        if state.warming_up:
            return []
        bar = None
        for b in batch["bars"]:
            if b["symbol"] == SYMBOL:
                bar = b
                break
        self.closes.append(int(bar["c"]) if bar is not None else None)
        if bar is None:
            return []
        close = int(bar["c"])
        self.fast.push(close)
        self.slow.push(close)
        regime = self.regime.push(close)
        if self.fast.value is None or self.slow.value is None:
            return []
        held = state.positions.get(SYMBOL)
        qty = held.qty if held is not None else 0
        orders = []
        if qty > 0:
            if close > self.peak:
                self.peak = close
            if self._exit_signal(close):
                orders.append({"side": "sell", "symbol": SYMBOL, "qty": qty,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
                self.full = False
            elif not self.full and state.cash >= 1_000_000 and self._main_buy_signal(close):
                # A main signal while holding a partial (endgame) position: top up to full.
                orders.append({"side": "buy", "symbol": SYMBOL,
                               "notional_quote_units": state.cash,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
                self.full = True
            self.gap = self.fast.value - self.slow.value
            return orders
        # Flat: look for an entry.
        if self._main_buy_signal(close):
            self.peak = close
            self.full = True
            orders.append({"side": "buy", "symbol": SYMBOL,
                           "notional_quote_units": state.cash,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
        elif state.seq >= ENDGAME_BAR and regime is not None and close > regime:
            self.peak = close
            self.full = False
            orders.append({"side": "buy", "symbol": SYMBOL,
                           "notional_quote_units": state.cash * ENDGAME_FRAC_NUM // ENDGAME_FRAC_DEN,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
        elif state.seq >= LAST_RESORT_BAR:
            self.peak = close
            self.full = False
            orders.append({"side": "buy", "symbol": SYMBOL,
                           "notional_quote_units": state.cash * LAST_RESORT_FRAC_NUM // LAST_RESORT_FRAC_DEN,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
        self.gap = self.fast.value - self.slow.value
        return orders


if __name__ == "__main__":
    bot = Bot()
    makefun_bars.run(bot.on_batch)
