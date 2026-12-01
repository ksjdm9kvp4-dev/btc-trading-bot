# Trend Rider — a cbBTC trading bot

Entry for the make.fun bounty **"Race a BTC trading bot live for 24 hours"**
(`btc-race-24h-20261201-0200`): a bot that trades Coinbase Wrapped BTC
(cbBTC) against USDC, minute by minute, on 1-minute on-chain prices from
its Orca Whirlpool, starting with $1,000 of paper money.

## How it works

Long only, no leverage, no shorts. All decisions use the 1-minute closes
the harness sends; nothing else is read (no clock, no network, no files).

* **Slow trend rider.** EMA(60) vs EMA(240), each seeded as the mean of
  its first span of closes. A 5 bps hysteresis band around the cross keeps
  whipsaws out: enter when fast crosses above slow by more than the band,
  exit when it crosses below by more than the band.
* **Momentum ignition.** A 60-minute rise of 100 bps or more while fast is
  above slow also enters: a strong move is worth joining even before the
  slow cross confirms it.
* **Trailing stop.** Once long, exit if the close falls 125 bps (1.25%)
  below the highest close since entry.
* **Endgame.** With 4 hours left, if still flat and the close is above its
  240-bar average, take a half position; with 2 hours left, if still flat,
  take a quarter position whatever the trend, so the entry always trades
  at least once. A main entry signal while holding a partial position tops
  it up to full size.
* Every order caps slippage at 100 bps from the latest close.

## Why this shape

A full-size round trip pays about 12 bps of fee plus slippage and roughly
23 bps of pool impact, so a trade needs a move well above that. One-minute
noise (about 7 bps standard deviation on the dev window) is far smaller
than the cost, so the bot trades rarely and only on confirmed multi-hour
trends. On the published dev window it makes one trade, **+$8.72 net**,
0.81% maximum drawdown, where every kit baseline loses money
(EMA-cross −$73.42, ADX-momentum −$71.33, RSI-Bollinger −$35.11,
momentum −$13.13, buy-and-hold −$11.56).

## Files

* `main.py` — the bot (Python 3.13, standard library only).
* `vendor/makefun_bars.py` — a byte-identical copy of the kit's
  `bars-replay/v1` Python shim, kept under `vendor/` as the kit directs.

## Run it locally

```text
node <kit>/cli/makefun.mjs grade-local --kit <kit> --bot . --driver process
```

The kit is the bounty kit from
`https://make.fun/c/btc-race-24h-20261201-0200/kit`.
