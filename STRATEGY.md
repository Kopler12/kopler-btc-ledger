# Strategy — BTC Ledger trend follower

The score is `final BTC × (1 − worst drawdown)`, so the bot is built drawdown-first:
it only risks BTC when several trend measures agree, it sizes every position the same
modest way, and it leaves the market quickly when the trend breaks. Doing nothing is a
real position here — a bot that never trades keeps exactly 1.0 BTC — so every trade has
to earn its fee (0.3% per side) and its drawdown risk.

## What it watches

Per asset (ETH, SOL, RAY, each quoted in BTC on 15-minute candles) the bot keeps the full
close history and two exponential moving averages of the closes:

- fast EMA over 14 candles (3.5 h) and slow EMA over 48 candles (12 h);
- the trend spread `rel = EMA_fast / EMA_slow − 1`;
- short momentum: the close against the close 16 candles (4 h) ago;
- long momentum: the close against the close 96 candles (24 h) ago.

The first 49 candles of each asset are warm-up: the bot answers hold until the slow EMA
is meaningful.

## Entry

Buy 30% of total holdings of an asset when, for **two consecutive candles**:

- `rel > +0.30%` (the fast EMA leads the slow EMA by a real margin, not a touch);
- short momentum is non-negative;
- long momentum is above −0.50% (no catching a falling knife on a one-day view);
- the close is above the slow EMA.

The two-candle confirmation and the margin are there to keep one-candle spikes — which
fill at the *next* candle's open, a full step later — from dragging the bot into trades
that have already reversed.

## Exit

Sell the whole position of an asset when any of these fires:

- `rel < −0.15%` — the trend is broken;
- the close falls 6% under the highest close since the fill (trailing stop);
- the close falls 5% under the fill price (hard stop).

After any exit the asset sits out for 12 candles (3 h) before it can be bought again, so
a sideways market cannot churn the bot through repeated 0.6% round trips.

## Sizing and risk

- Every position is the same 30% of total holdings; with three assets at most ~90% of
  holdings is ever invested, so ~10% always stays in BTC and cushions the equity curve.
- Exits are always 100% of the position: partial exits would strand sub-20% remainders
  the market rules make awkward to trade, and a clean exit keeps the mirrored book exact.
- The bot mirrors the ledger's integer arithmetic for its own pending fills (same floors,
  same 0.3% fee, fills at the next candle's open) and checks before every buy that the
  mirrored BTC balance, less the spends of buys still waiting to fill, covers the buy —
  so it never sends an order the replay would reject for lack of BTC, and its picture of
  what it holds is never a guess.
- No randomness anywhere: every answer is a pure function of the candles seen so far, so
  the two graded runs agree byte for byte.

## What it deliberately does not do

- No shorting (the market has none), no leverage, no market making: with fills one step
  late and a 0.3% fee, one-candle strategies bleed — the house momentum baseline, which
  trades almost every candle, finishes the practice window far under water.
- No pyramiding: adding to a winner at a higher spread bought the local top in testing
  and lowered the score on every scenario tried.
- No fitted per-asset parameters: one parameter set for all three assets, chosen on a
  plateau that held up on the practice window, on its two halves, on a mirrored
  (downtrend) copy of it, and on block-bootstrapped reshuffles of it — final scores
  0.95–1.06 BTC with worst drawdowns of 1.2–2.5% across all of those scenarios, against
  0.82 for buy-and-hold on the mirrored window.
