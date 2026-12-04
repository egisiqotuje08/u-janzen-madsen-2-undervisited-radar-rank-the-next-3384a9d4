# Undervisited Radar: Rank the Next Roblox Breakout

[![make.fun · u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/egisiqotuje08/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/egisiqotuje08/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

A forecaster that reads one snapshot of game records and ranks the games
under 25,000 visits most likely to pass 100,000 visits within 30 days.

## Approach

1. **Spike-cleaned robust trend.** One-day spikes (a day >3x the previous
   day, decaying back to baseline) are removed, then a log-linear trend
   is fitted to each game's daily visits, giving a current level and a
   growth rate shrunk by the number of usable points.
2. **30-day projection.** Daily visits are projected forward with growth
   decaying exponentially toward the platform drift; the decay time
   constant scales with the game's staying power (favorites share +
   session length). Games aged <= 5 days blend their noisy slope with a
   staying-power prior. The projected total becomes a breakout
   probability, with a small late-riser mixture term for flat
   high-staying-power games.
3. **Week-kind detection.** The median trend slope of established games
   (>= 25,000 visits) identifies quiet / normal / viral / nothing weeks;
   probabilities are renormalized to that kind's expected breakout
   count.
4. **Pick-count policy.** The list length (0–10) maximizes exact
   expected hidden points under the scoring formula — 6 points at bars
   0.2/0.4/0.6 on breakout weeks, 5 points for an empty list on
   nothing-weeks — computed over all hit patterns of the top picks
   crossed with the kind-conditional breakout-count distribution.

Parameters were tuned by leave-one-snapshot-out cross-validation on the
12 practice snapshots (nested re-tuning confirms stability). Full
derivation, EDA numbers and model comparisons are in
[ANALISIS.md](ANALISIS.md).

## Dev scores (official checker)

| case | kind | score | bar | result | picks |
|---|---|---|---|---|---|
| ex1 | example | 1.0000 | 1.0 | pass | 1 |
| p01 | quiet | 0.4693 | 0.4 | pass | 3 |
| p02 | quiet | 0.4693 | 0.4 | pass | 3 |
| p03 | quiet | 0.7654 | 0.4 | pass | 3 |
| p04 | normal | 0.6992 | 0.4 | pass | 5 |
| p05 | quiet | 0.6367 | 0.4 | pass | 4 |
| p06 | normal | 0.7349 | 0.4 | pass | 6 |
| p07 | viral | 0.7479 | 0.4 | pass | 10 |
| p08 | viral | 0.9364 | 0.4 | pass | 10 |
| p09 | viral | 0.9052 | 0.4 | pass | 10 |
| p10 | nothing | 1.0000 | 0.4 | pass | 0 |
| p11 | nothing | 1.0000 | 0.4 | pass | 0 |
| p12 | nothing | 1.0000 | 0.4 | pass | 0 |

Dev total: **100/100 points**. Leave-one-snapshot-out cross-validation
mean score 0.780 (quiet 0.585, normal 0.717, viral 0.863, nothing
1.000); nested re-tuning gives 0.766.

## How to run

Grader mode (reads `/input/<id>.in`, writes `/output/<id>.out`):

```
python3 main.py
```

Local mode:

```
python3 main.py <input.in> <output.out>
```

Python 3.13, standard library only, deterministic (identical bytes on
repeated runs), ~0.2 s per snapshot including interpreter start (cap is
2 s). Degenerate inputs (no eligible games, all-zero daily series)
yield an empty list instead of a crash, and the program never emits
ineligible, duplicate or more than 10 ids.

## License

MIT — see [LICENSE](LICENSE).
