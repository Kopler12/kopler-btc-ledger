# BTC Ledger — Drawdown-Aware Trend Bot

[![make.fun bounty](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/Kopler12/kopler-btc-ledger/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/Kopler12/kopler-btc-ledger/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A trading bot for the make.fun **BTC Ledger** competition
([bounty page](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)):
it starts with 1.0 BTC of paper money and trades ETH, SOL and RAY against BTC on
15-minute candles, paying a 0.3% fee on every trade, and is scored on the BTC it
finishes with multiplied by one minus its worst drawdown.

## Approach

Drawdown-first trend following, in one file (`main.py`, Python 3.13, standard library
only — the grader runs `python3 -P -s /bot/main.py`):

- Per asset, a fast/slow EMA pair (14 / 48 candles) plus 4 h and 24 h momentum gates
  decide entries: the fast EMA must lead the slow EMA by more than 0.30% for two
  consecutive candles before the bot buys 30% of total holdings.
- Exits are decisive and complete: a broken trend spread (−0.15%), a 6% trailing stop
  from the best close since entry, or a 5% hard stop under the fill price closes the
  whole position, followed by a 12-candle cooldown against fee churn.
- At most three 30% positions can be open, so ~10% of holdings always stays in BTC and
  no single asset can dominate the equity curve.
- The bot mirrors the ledger's exact integer arithmetic for its own fills, so the BTC
  balance it sizes against is the balance the replay will actually have — it never sends
  an order the replay would reject, and it is fully deterministic (the two graded runs
  agree byte for byte).

The full reasoning, parameters and test scenarios are in [STRATEGY.md](STRATEGY.md).

## Practice-window result

Graded locally with the kit's own `grade-local` on the practice window (288 steps,
2026-12-01 → 2026-12-04): **score 1.027529 BTC** (final BTC 1.046179, worst drawdown
1.7826%, 7 trades, 0 rejected decisions), reproduced byte for byte on regrade.

## Layout

- `main.py` — the bot (entrypoint).
- `STRATEGY.md` — how the bot decides, in full.
- `LICENSE` — MIT.
- `.makefun/owner.json` — the entrant wallet that claims any prize.

## License

MIT — see [LICENSE](LICENSE).
