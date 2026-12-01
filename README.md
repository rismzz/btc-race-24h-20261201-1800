# BTC Race Bot — Trend Rider Core + Mean-Reversion Swing Lots

[![make.fun · btc-race-24h-20261201-1800](https://make.fun/badge/btc-race-24h-20261201-1800.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)
[![rank](https://make.fun/badge/btc-race-24h-20261201-1800/rismzz/btc-race-24h-20261201-1800/rank.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)
[![reward](https://make.fun/badge/btc-race-24h-20261201-1800/rismzz/btc-race-24h-20261201-1800/reward.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)

A bot that trades Coinbase Wrapped BTC (cbBTC) against USDC minute by minute
on 1-minute on-chain prices, starting with $1,000 of paper money, for the
[Race a BTC trading bot live for 24 hours](https://make.fun/bounty/btc-race-24h-20261201-1800?ref=aa4mcy45)
bounty on make.fun.

## Strategy

Two legs, covering both market regimes (diagnosed on the dev window
30 Nov 18:00 → 1 Dec 18:00 UTC: a steady +287 bps uptrend with 130–220 bps
pullbacks per 4-hour block):

- **Core rider (60% of equity):** buys one big lot when the close pushes at
  least 40 bps above its trailing 60-bar mean, and rides it until the close
  falls 48 bps back below the mean, or +300 bps take-profit, or −150 bps
  stop, or a 150 bps trailing stop from the highest close since entry. The
  40/48 bps hysteresis band keeps it out of the chop on a flat day.
- **Swing lots ($300 each, at most 3):** buy when the close sits at least
  40 bps below the 60-bar mean, sell when it is back 70 bps above the mean,
  or +110/−110 bps from the lot's entry close, or after 600 bars. At most
  one lot per 3 bars; no new lots after bar 1380.

Every order caps slippage at 200 bps. Deterministic: only closed bars and
reported fills; no clock, no environment, no randomness, no files.
Standard library only (`main.py` + the kit's `vendor/makefun_bars.py` shim).

## Verified results (local simulator + kit `grade-local --driver process`)

Local simulator ports the harness's exact integer fill math and reproduces
the kit grader byte for byte on buy-and-hold on this window
(+$25.255323, 1 trade, max drawdown 0.019393424).

| Window | Net PnL | Trades | Max drawdown |
|---|---|---|---|
| 30 Nov 2026 (flat, +15 bps) | +$24.30 | 16 | 1.59% |
| 30 Nov 10:00 (uptrend, +290 bps) | +$30.37 | 10 | 2.74% |
| 1 Dec 2026 (this race's dev window, +287 bps) | +$27.15 | 19 | 1.93% |

All three windows positive (worst +$24.30); at 2x fees the dev window still
scores +$24.14. Pure mean-reversion scores only +$1.70 on this dev window,
buy-and-hold +$25.26 but bleeds on a falling day, and EMA 8/21 trend
following loses −$107 — the two-leg design beats each leg alone.

## Run

```sh
node cli/makefun.mjs grade-local --kit <kit> --bot . --driver process
```

---

Built for the [make.fun](https://make.fun/?ref=aa4mcy45) bounty
`btc-race-24h-20261201-1800`. Enter with referral code `aa4mcy45`:
https://make.fun/bounty/btc-race-24h-20261201-1800?ref=aa4mcy45
