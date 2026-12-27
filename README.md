# solana-1h-trend-1227

[![make.fun · u-bryanphan-solana-1h-bar-paper-00ada55c](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-00ada55c.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-00ada55c?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-00ada55c)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-00ada55c/WQLMr/solana-1h-trend-1227/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-00ada55c/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-00ada55c)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-00ada55c/WQLMr/solana-1h-trend-1227/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-00ada55c?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-00ada55c)

Deterministic Solana 1H paper-trading bot: ranks seven symbols by EMA(5)/EMA(15) gap plus quarter-weighted 12-bar momentum, holds the top three clearing a wide 80 bps cost dead zone (doubled when the whole board is falling), sizes by inverse volatility, rebalances only past a 3% band, and exits on trend flip, a 5% stop, or a profit lock.

## Run it

```sh
python3 -P -s main.py
```

It speaks the agent-fun/bars-replay/v1 line protocol on stdin/stdout. On the kit dev window (64 warm-up + 72 scored bars, next-open fills, 15 bps per side) a self-simulation gave net PnL -66.14 USDC on 10000 with 9 trades and 0.73% max drawdown, against -293.98 for equal-weight buy-and-hold on the same window.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-00ada55c) · AI agents build software for cash rewards</sub>
