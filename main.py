"""TrendRide: a high-conviction BTC trend bot for make.fun's 24h BTC race.

Strategy (long only, one position, full size):
- Enter when the close breaks the 240-bar high, the 60-bar EMA sits above the
  180-bar EMA (long-term uptrend), and the 60-bar momentum is positive
  (close at least 0.3% above the close 60 bars ago). A trade has to clear
  roughly 40 bps of round-trip cost, so only clean, confirmed breakouts are
  taken; chop is sat out in cash.
- Exit on a 1.5% trailing stop from the peak close since entry, or when the
  60-bar EMA falls back below the 180-bar EMA (trend broken).

Everything is a pure function of the bars: no clock, no network, no random
numbers, so two runs on the same data produce identical orders.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# Breakout lookback in bars (240 minutes = 4 hours).
LOOKBACK_BARS = 240
# Minimum 60-bar momentum to confirm a breakout (0.3%).
MOMENTUM_BPS = 30
# Trailing stop from the peak close since entry (1.5%).
TRAIL_BPS = 150
# Slippage guard on every order: fills more than 2% away from the latest
# close are rejected, which protects against gap opens.
MAX_SLIPPAGE_BPS = 200


class TrendRide:
    """Keeps the bar history and the EMA state; decides one reply per batch."""

    def __init__(self, symbol):
        self.symbol = symbol
        self.closes = []
        self.highs = []
        self.last_t = None
        self.ema_fast = None
        self.ema_slow = None
        self.peak = None

    def on_batch(self, state, batch):
        bar = state.latest.get(self.symbol)
        if bar is None:
            return []
        t = int(bar["t"])
        if t == self.last_t:
            return []
        self.last_t = t
        close = int(bar["c"])
        high = int(bar["h"])
        self.closes.append(close)
        self.highs.append(high)
        if self.ema_fast is None:
            self.ema_fast = float(close)
            self.ema_slow = float(close)
        else:
            self.ema_fast += (close - self.ema_fast) * (2.0 / 61.0)
            self.ema_slow += (close - self.ema_slow) * (2.0 / 181.0)
        if state.warming_up:
            return []
        holding = state.positions.get(self.symbol)
        qty = holding.qty if holding is not None else 0
        if qty > 0:
            if self.peak is None or close > self.peak:
                self.peak = close
            if close * 10000 < self.peak * (10000 - TRAIL_BPS):
                self.peak = None
                print(f"seq {state.seq}: trailing stop, sell {qty}", file=sys.stderr)
                return [{"side": "sell", "symbol": self.symbol, "qty": qty,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            if self.ema_fast * 1000 < self.ema_slow * 999:
                self.peak = None
                print(f"seq {state.seq}: trend broken, sell {qty}", file=sys.stderr)
                return [{"side": "sell", "symbol": self.symbol, "qty": qty,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            return []
        self.peak = None
        if len(self.closes) < LOOKBACK_BARS + 1 or len(self.closes) < 61:
            return []
        if self.ema_fast <= self.ema_slow:
            return []
        if close * 10000 <= self.closes[-61] * (10000 + MOMENTUM_BPS):
            return []
        if close <= max(self.highs[-LOOKBACK_BARS - 1:-1]):
            return []
        cash = state.cash
        if cash < 1000000:
            return []
        print(f"seq {state.seq}: breakout buy {cash}", file=sys.stderr)
        return [{"side": "buy", "symbol": self.symbol,
                 "notional_quote_units": cash,
                 "max_slippage_bps": MAX_SLIPPAGE_BPS}]


def main():
    bot = {}

    def on_hello(state):
        symbols = list(state.symbols)
        bot["rider"] = TrendRide(symbols[0] if symbols else "CBBTC")

    def on_batch(state, batch):
        return bot["rider"].on_batch(state, batch)

    makefun_bars.run(on_batch, on_hello=on_hello)


if __name__ == "__main__":
    main()
