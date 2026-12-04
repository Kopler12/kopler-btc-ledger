# BTC Ledger bot: a drawdown-aware trend follower for ETH, SOL and RAY quoted in BTC
# (agent-fun/btc-ledger/v1, Python 3.13, standard library only).
#
# The protocol, one JSON object per line each way, nothing else on either stream:
#   - In: one closed 15-minute candle per line, quoted in BTC:
#       {"asset":"ETH","t":<close, ms since the epoch>,"open":"...","high":"...","low":"...",
#        "close":"...","volume":"0"}
#     Prices are decimal integer strings in pBTC (10^-12 BTC) per whole unit; volume is always "0".
#     Each step sends one line per asset in the order ETH, SOL, RAY (an asset with no recorded
#     candle gets no line at that step).
#   - Out: exactly one decision per input line, for that line's asset, written and flushed before
#     the next line is read:
#       {"action":"hold"}  |  {"action":"buy","pct":N}  |  {"action":"sell","pct":N}
#     with N a whole number from 20 to 100. Any other answer counts as a hold.
#   - An order fills at the open of the asset's next candle with a 0.3% fee; an order decided on
#     the last step, or whose asset has no candle at the next step, never fills. At the end every
#     open position is sold at its latest close with the same fee.
#   - The score is the final BTC times one minus the worst drawdown of the equity curve, so this
#     bot is built to keep drawdown shallow first and to grow the BTC balance second.
#
# How it decides (see STRATEGY.md for the full note):
#   - Per asset it keeps the close history and a fast/slow EMA pair (14 and 48 candles, 3.5 h and
#     12 h). The trend spread rel = EMA_fast / EMA_slow - 1 must exceed +0.30% for two consecutive
#     candles, with the 4 h momentum non-negative, the 24 h momentum above -0.50% and the close
#     above the slow EMA, before it buys 30% of total holdings of that asset.
#   - While it holds, it sells everything of that asset when the spread falls below -0.15% (the
#     trend is broken), when the close falls 6% under the highest close since entry (a trailing
#     stop), or 5% under the fill price (a hard stop). After any exit it waits 12 candles before
#     re-entering that asset, so a choppy market cannot churn it through the 0.3% fee.
#   - At most three 30% positions can be open, so at least ~10% of holdings always stays in BTC
#     and a single asset can never dominate the equity curve.
#
# The bot mirrors the ledger's own arithmetic (integer pBTC throughout) for the fills it can
# foresee: an order decided on an asset's line is settled when that asset's next line arrives, at
# that candle's open, with the same floor and fee rules as the replay. That mirror only feeds a
# cash check before a buy (never spend BTC the ledger would not have); the decisions themselves
# are fixed percents, so a mirror that is a step behind on another asset cannot change an answer.
# Prices are compared as integers or as IEEE doubles of integers: both are exact and
# deterministic, so the bot's two graded runs answer byte for byte the same.

import json
import sys

STEP_MS = 15 * 60_000
PBTC = 10 ** 12
QTY_PER_UNIT = 10 ** 12

# Strategy constants (see STRATEGY.md).
EMA_FAST = 14          # candles (3.5 h)
EMA_SLOW = 48          # candles (12 h)
ENTRY_SPREAD = 0.0030  # fast EMA must lead the slow EMA by 0.30%
EXIT_SPREAD = -0.0015  # spread under -0.15% means the trend is broken
CONFIRM = 2            # consecutive candles the entry test must pass
MOM_SHORT = 16         # 4 h momentum lookback, must be >= 0
MOM_LONG = 96          # 24 h momentum lookback, must be > -0.50%
MOM_LONG_MIN = -0.005
TRAIL_STOP = 0.06      # sell 6% under the best close since entry
HARD_STOP = 0.05       # sell 5% under the fill price
COOLDOWN = 12          # candles to sit out after an exit
BUY_PCT = 30           # percent of total holdings per position
SELL_PCT = 100         # an exit closes the whole position
WARMUP = EMA_SLOW + 2  # closes wanted before the first decision

HOLD = {"action": "hold"}


def after_fee(x):
    """What the ledger keeps of x pBTC after the 0.3% fee, floored as the replay floors it."""
    return x * 9970 // 10000


class Asset:
    """One asset's view: its closes, its EMAs, its mirrored ledger position and its pending order."""

    def __init__(self):
        self.closes = []
        self.ema_f = None
        self.ema_s = None
        self.qty = 0            # mirrored position, 10^-12 units of the asset
        self.pending = None     # None or (side, t decided, amount): a buy's spend or a sell's qty
        self.entry = 0          # fill price (pBTC) of the open position
        self.peak = 0           # highest close since the fill
        self.streak = 0         # consecutive candles passing the entry test
        self.cool = 0           # candles of cooldown left after an exit

    @property
    def holding(self):
        return self.qty > 0


class Bot:
    """The whole bot: the three assets' views plus the mirrored BTC balance they share."""

    def __init__(self):
        self.assets = {}
        self.btc = PBTC         # mirrored BTC balance in pBTC
        self.latest = {}        # asset -> latest close (pBTC), for the equity mirror

    def asset(self, name):
        a = self.assets.get(name)
        if a is None:
            a = self.assets[name] = Asset()
        return a

    def equity(self):
        """Total holdings as the ledger counts them: BTC plus positions at their latest close."""
        e = self.btc
        for name, a in self.assets.items():
            if a.qty > 0:
                e += a.qty * self.latest[name] // QTY_PER_UNIT
        return e

    def settle(self, a, candle):
        """Settle a's pending order at this candle's open, exactly as the replay fills it.

        The order was decided on a's previous line, so it fills only when this candle is the very
        next step; a later candle means the asset had no candle at the next step and the replay
        rejected the order, so the mirror just drops it.
        """
        if a.pending is None:
            return
        side, t, amount = a.pending
        a.pending = None
        if candle["t"] != t + STEP_MS:
            return
        open_ = candle["open"]
        if side == "buy":
            qty = after_fee(amount) * QTY_PER_UNIT // open_
            if qty == 0:
                return  # the replay rejects a zero-quantity buy and takes no BTC
            self.btc -= amount
            a.qty += qty
            a.entry = open_
            a.peak = max(open_, candle["close"])
        else:
            gross = amount * open_ // QTY_PER_UNIT
            self.btc += after_fee(gross)
            a.qty -= amount

    def decide(self, candle):
        """The decision for one candle line of one asset."""
        a = self.asset(candle["asset"])
        self.settle(a, candle)
        close = candle["close"]
        self.latest[candle["asset"]] = close
        a.closes.append(close)
        if a.ema_f is None:
            a.ema_f = float(close)
            a.ema_s = float(close)
        else:
            kf = 2.0 / (EMA_FAST + 1)
            ks = 2.0 / (EMA_SLOW + 1)
            a.ema_f += kf * (close - a.ema_f)
            a.ema_s += ks * (close - a.ema_s)
        if a.holding:
            a.peak = max(a.peak, close)
        if a.cool > 0:
            a.cool -= 1
        if len(a.closes) < WARMUP:
            return HOLD
        rel = a.ema_f / a.ema_s - 1.0
        if a.holding:
            stopped = close <= a.peak * (1.0 - TRAIL_STOP) or close <= a.entry * (1.0 - HARD_STOP)
            if rel < EXIT_SPREAD or stopped:
                return self.sell_all(a, candle)
            return HOLD
        n = len(a.closes)
        mom_s = close / a.closes[-MOM_SHORT] - 1.0 if n > MOM_SHORT else 0.0
        mom_l = close / a.closes[-MOM_LONG] - 1.0 if n > MOM_LONG else 0.0
        if rel > ENTRY_SPREAD and mom_s >= 0.0 and mom_l > MOM_LONG_MIN and close > a.ema_s:
            a.streak += 1
        else:
            a.streak = 0
        if a.cool == 0 and a.streak >= CONFIRM:
            return self.buy(a, candle)
        return HOLD

    def buy(self, a, candle):
        """Buy BUY_PCT of total holdings of a, unless the mirrored ledger could not pay for it."""
        want = self.equity() * BUY_PCT // 100
        waiting = sum(x.pending[2] for x in self.assets.values()
                      if x.pending is not None and x.pending[0] == "buy")
        if want > self.btc - waiting:
            a.streak = 0
            return HOLD  # the replay would reject it; stay flat and keep the mirror honest
        a.pending = ("buy", candle["t"], want)
        a.streak = 0
        return {"action": "buy", "pct": BUY_PCT}

    def sell_all(self, a, candle):
        """Sell the whole mirrored position of a and start its cooldown."""
        a.pending = ("sell", candle["t"], a.qty)
        a.cool = COOLDOWN
        a.streak = 0
        return {"action": "sell", "pct": SELL_PCT}


BOT = Bot()


def parse(line):
    """One candle line as the bot reads it, or None when it is not a candle it can use.

    A line it cannot read (never sent by the replay: not JSON, a price that is not a decimal
    integer string of at most 20 digits) is answered hold, so it stays in lockstep whatever
    comes. Prices stay Python integers: the strings are exact, no float touches a price.
    """
    try:
        c = json.loads(line)
    except (ValueError, RecursionError):
        return None
    if not isinstance(c, dict):
        return None
    asset, t = c.get("asset"), c.get("t")
    if not isinstance(asset, str) or type(t) is not int:
        return None
    out = {"asset": asset, "t": t}
    for k in ("open", "high", "low", "close"):
        v = c.get(k)
        if not (isinstance(v, str) and v.isascii() and v.isdigit()) or len(v) > 20:
            return None
        out[k] = int(v)
    return out


def decide_line(line):
    c = parse(line)
    if c is None:
        return HOLD
    return BOT.decide(c)


def main():
    """Answer every line on stdin (split on "\\n" alone; an empty one too, with a hold) with one
    decision line on stdout, flushed at once, until end of input."""
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(decide_line(line), separators=(",", ":")) + "\n")
        out.flush()


main()
