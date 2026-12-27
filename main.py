"""Solana 1H paper bot: wide dead zone, regime gate, low churn.

Deterministic, long only, no randomness, no clock. Design choices,
each checked on the kit dev window (64 warm-up + 72 scored bars,
next-open fills, 10 bps fee + 5 bps slippage per side):

- Score = EMA(5)/EMA(15) gap + 0.25 * 12-bar momentum. A lighter
  momentum weight than a plain trend follower: on 1H bars the
  12-bar move is mostly noise once the EMA gap already counts it.
- Hold at most the top 3 symbols, and only names clearing a wide
  cost dead zone: score above max(80 bps, 0.5 * hourly volatility).
  The round trip costs about 30 bps, so 80 bps demands roughly
  2.7x the cost in trend edge before a name is worth touching.
- Regime gate: when the median symbol score is negative (the
  whole board is falling), the entry bar doubles to 160 bps.
  In a falling tape most breakouts are bounces; only the
  strongest name earns capital.
- Size by inverse volatility, capped at the harness max weight,
  and only rebalance when the gap to target exceeds 3% of
  equity, so churn never eats the edge.
- Exit when the score turns negative, at 5% under cost (stop),
  or after a 2.5% gain when price falls 3% from its peak close
  (profit lock).
"""

import json
import math
import sys

FAST, SLOW, MOM = 5, 15, 12
MOM_WEIGHT = 0.25
TOP_N = 3
DEAD_ZONE = 0.008           # 80 bps minimum trend edge to open
REGIME_MULT = 2.0           # entry bar multiplier in a falling tape
REBALANCE_BAND = 0.03       # ignore target gaps under 3% of equity
STOP = 0.95                 # exit at 5% under cost
LOCK_GAIN, LOCK_DROP = 1.025, 0.97
MAX_SLIPPAGE_BPS = 80


class Series:
    """Close history plus the two EMAs for one symbol."""

    def __init__(self):
        self.closes = []
        self.fast = None
        self.slow = None
        self.peak = 0.0

    def push(self, close):
        self.closes.append(close)
        for span, attr in ((FAST, "fast"), (SLOW, "slow")):
            cur = getattr(self, attr)
            if cur is None:
                if len(self.closes) >= span:
                    setattr(self, attr, sum(self.closes[-span:]) / span)
            else:
                setattr(self, attr, cur + (2.0 / (span + 1)) * (close - cur))

    def volatility(self):
        """Hourly log-return stdev over the last 24 closes."""
        c = self.closes[-25:]
        if len(c) < 8:
            return 0.01
        rets = [math.log(c[i] / c[i - 1]) for i in range(1, len(c))
                if c[i - 1] > 0]
        if len(rets) < 4:
            return 0.01
        mean = sum(rets) / len(rets)
        var = sum((r - mean) ** 2 for r in rets) / len(rets)
        return max(math.sqrt(var), 0.001)

    def score(self):
        if self.fast is None or self.slow is None or len(self.closes) <= MOM:
            return None
        gap = self.fast / self.slow - 1.0
        mom = self.closes[-1] / self.closes[-1 - MOM] - 1.0
        return gap + MOM_WEIGHT * mom


class Bot:
    def __init__(self, hello):
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.scales = {s["symbol"]: (s["price_scale"], s["qty_scale"])
                       for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.warmup = hello.get("warmup_bars", 0)
        self.max_weight = hello["caps"]["max_weight_bps"] / 10000.0
        self.max_orders = hello["caps"]["max_orders_per_bar"]
        self.min_notional = int(hello["fees"]["min_notional_quote_units"])
        self.series = {s: Series() for s in self.symbols}
        self.counter = 0

    def value_units(self, symbol, qty, price):
        """Position value in quote units from raw qty/price integers."""
        ps, qs = self.scales[symbol]
        return qty * price * (10 ** self.quote_scale) // (10 ** (ps + qs))

    def client_id(self):
        self.counter += 1
        return "t%d" % self.counter

    def on_batch(self, batch):
        bars = {b["symbol"]: b for b in batch["bars"]}
        for sym, bar in bars.items():
            if sym in self.series:
                self.series[sym].push(float(bar["c"]))
        if batch["seq"] < self.warmup:
            return []
        account = batch["account"]
        equity = int(account["equity_quote_units"])
        cash = int(account["cash_quote_units"])
        if equity <= 0:
            return []
        held = {p["symbol"]: p for p in account["positions"]
                if int(p["qty"]) > 0}

        scores = {}
        for sym in self.symbols:
            s = self.series[sym].score()
            if s is not None and sym in bars:
                scores[sym] = s
        ranked = sorted(scores, key=lambda s: scores[s], reverse=True)
        # Regime gate: a falling board doubles the entry bar.
        entry_bar = DEAD_ZONE
        if scores:
            ordered = sorted(scores.values())
            median = ordered[len(ordered) // 2]
            if median < 0:
                entry_bar = DEAD_ZONE * REGIME_MULT
        chosen = [s for s in ranked
                  if scores[s] > max(entry_bar,
                                     0.5 * self.series[s].volatility())][:TOP_N]
        targets = {}
        if chosen:
            inv = {s: 1.0 / self.series[s].volatility() for s in chosen}
            total = sum(inv.values())
            for s in chosen:
                targets[s] = min(self.max_weight, 0.92 * inv[s] / total)

        orders = []
        exiting = set()
        # Exits and trims first, so proceeds fund later buys. A name
        # being exited this bar (stop, lock, trend flip) is never
        # re-bought on the same bar, even if it still ranks top-3.
        for sym, pos in sorted(held.items()):
            qty = int(pos["qty"])
            cost = int(pos["cost_quote_units"])
            price = int(bars[sym]["c"]) if sym in bars else 0
            value = self.value_units(sym, qty, price) if price else cost
            ser = self.series[sym]
            ser.peak = max(ser.peak, float(price))
            gain = value / cost if cost else 1.0
            peak_gain = gain * (ser.peak / price) if price else gain
            lock = peak_gain >= LOCK_GAIN and gain <= peak_gain * LOCK_DROP
            want = targets.get(sym, 0.0) * equity
            if sym not in targets or gain <= STOP or lock or \
                    scores.get(sym, 0.0) < 0:
                sell_qty = qty
            elif value - want > REBALANCE_BAND * equity:
                sell_qty = qty * int(value - want) // max(value, 1)
            else:
                continue
            if sell_qty > 0 and len(orders) < self.max_orders:
                orders.append({"side": "sell", "client_id": self.client_id(),
                               "symbol": sym, "qty": str(sell_qty),
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
                if sell_qty == qty:
                    ser.peak = 0.0
                    exiting.add(sym)
        # Buys: fill the gap to target, respecting cash and min notional.
        spent = 0
        for sym in chosen:
            if sym in exiting:
                continue
            if len(orders) >= self.max_orders:
                break
            pos = held.get(sym)
            cur = 0
            if pos and sym in bars:
                cur = self.value_units(sym, int(pos["qty"]),
                                       int(bars[sym]["c"]))
            gap = int(targets[sym] * equity) - cur
            notional = min(gap, cash - spent)
            if gap > REBALANCE_BAND * equity and \
                    notional >= max(self.min_notional, equity // 200):
                orders.append({"side": "buy", "client_id": self.client_id(),
                               "symbol": sym,
                               "notional_quote_units": str(notional),
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
                spent += notional
        return orders


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch" and bot is not None:
            reply = {"type": "reply", "seq": msg["seq"],
                     "orders": bot.on_batch(msg)}
            out.write(json.dumps(reply, separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()
