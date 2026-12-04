# Undervisited Radar — analysis and model design

Competition: `u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4`
("Undervisited Radar: Rank the Next Roblox Breakout", $500, 15 paid places,
deadline 6 Dec 2026 20:00 UTC, no entry fee).

## 1. Brief summary (from the kit, read in full)

- The program runs once per test: it reads one snapshot JSON from
  `/input/<id>.in` and writes its answer to `/output/<id>.out`
  (stdin/stdout are not used). Time cap 2 s per test including interpreter
  start, 1 CPU, 1024 MB, no network, and two runs must produce identical
  bytes (deterministic).
- A snapshot is `{"snapshot_date": ..., "games": [...]}` with 240–340 games.
  Each game has `id` ("g"+digits), `name`, `creator`, `visits` (total),
  `favorites` (<= visits), `avg_session_min` (<= 1 decimal),
  `days_since_release` (>= 1) and `daily_visits` (exactly 14 integers,
  oldest first; leading zeros before release for games younger than 14 days,
  whose `visits` is the sum of the 14).
- A game is **eligible** when `visits < 25,000`. It **breaks out** when it is
  eligible and `visits + (visits in the next 30 days) >= 100,000`.
- The answer is `{"ranked": [...]}` or a bare list: at most 10 ids, unique,
  eligible only, likeliest first. Any invalid id, repeat, ineligible id or
  >10 picks fails the whole test. An empty list is a valid answer.
- Score: a pick at rank i (1-based) earns `1/log2(i+1)` if it broke out,
  else 0. Score = earned / sum of `1/log2(i+1)` for i = 1..max(#picks,
  min(#breakouts, 10)). If nothing broke out, empty = 1 and any pick = 0;
  if something broke out, empty = 0.
- Hidden final: 17 tests. 15 breakout weeks (6 quiet with 2–4 breakouts,
  3 normal with 4–8, 6 viral with 11–18), each worth 6 points and passed at
  a bar of 0.2, 0.4 or 0.6 (five tests per bar, kinds spread evenly);
  2 nothing-weeks worth 5 points each, passed only by an empty list.
  Highest total wins; ties go to the smaller compressed repo size, then the
  earlier entry. At least one hidden test must be passed to win.
- Dev: 13 public examples — ex1 (7 daily counts, no creator; only
  `["g114"]` scores 1, 4 points) plus 12 practice snapshots
  (3 quiet, 3 normal, 3 viral, 3 nothing), each passed at score >= 0.4
  (8 points). The kit's `examples/reference/` holds each practice snapshot's
  breakouts and every game's end-of-30-days visits, plus the official
  checker `node examples/reference/checker/pack/main.ts <input> <reference>
  <answer>`.
- Simulation structure (from the rules): the week kind shows in the data —
  viral weeks drift up platform-wide (established games included) and
  growers grow faster; normal weeks are flat; quiet weeks drift down with
  slower growth; nothing-weeks are slower and weaker still. The simulation
  kept a week only when its breakout count fell in its kind's range, so the
  kind is *conditioned* on the breakout count. Games differ in growth rate
  and duration: new launches, steady growers, one-day spikes that fade
  within days, fading-after-launch, flat. Staying power shows noisily in
  favorites share (`favorites/visits`) and `avg_session_min`. A few games
  are flat at the snapshot and rise only later (unpredictable). Names,
  creators, ids and dates carry no signal. Day-to-day noise exists; full
  marks are not expected.
- The rules explicitly list naive programs that fail hidden tests (empty
  every week, top-10 by last-day visits, top-10 by total visits, ...), so a
  fitted forecaster is required.

## 2. EDA on the 12 practice snapshots

2,325 eligible games, 68 breakouts. Practice kinds: p01–p03 quiet (2,2,3
breakouts), p04 normal (5), p05 quiet (4), p06 normal (7), p07–p09 viral
(15,14,16), p10–p12 nothing (0).

### Platform drift identifies the week kind

Median log-linear daily slope of established games (visits >= 25,000),
robust fit per game:

| kind | snapshots | median established slope |
|---|---|---|
| viral | p07–p09 | +0.0258, +0.0265, +0.0272 |
| normal | p04, p06 | +0.0008, +0.0032 |
| quiet | p01–p03, p05 | −0.0102, −0.0031, −0.0118, −0.0002 |
| nothing | p10–p12 | −0.0218, −0.0231, −0.0246 |

The nothing/quiet boundary sits near −0.017 with a clean gap
(−0.0130 vs −0.0218 in practice). Aggregate second-half/first-half drift is
much noisier (established games include their own growers and spikes), so
the per-game median slope is the drift estimator.

### What breakouts look like

Medians, breakouts vs non-breakouts (eligible only):

| feature | breakout | non-breakout |
|---|---|---|
| visits | 4,692 | 3,637 |
| favorites/visits | 0.069 | 0.046 |
| avg_session_min | 17.1 | 12.9 |
| age (days) | 22.5 | 33 |
| last-day visits | 829 | 115 |
| last-3 mean | 600 | 115 |
| last-7 mean | 415 | 109 |
| log-linear slope /day | +0.152 | 0.000 |
| max-day share of 14d sum | 0.186 | 0.119 (p99 = 1.0) |

Breakouts' future daily visits average 5–60x their last-7 mean (median
14.6x): growth compounds. A breakout needs roughly 2,500–3,300 visits/day
sustained for 30 days, so the current daily level plus its growth rate and
persistence decide everything.

### Spikes are unambiguous — and never break out

Spike games show a flat baseline (~50–300/day), a single day jumping
10–40x, then a geometric decay (~0.55x/day) back to baseline. Every
spike-shaped game in practice (max day >= 35% of the 14-day sum, age >= 8)
failed to break out; their future daily visits return to the pre-spike
baseline. A spike on the very last day looks identical before the decay.
Detection rule used: a day more than 3x the previous nonzero day starts a
spike region; that day and following days above 1.8x the pre-spike baseline
median are excluded from trend fitting. Genuine growers rise at most
~1.4x/day, so the 3x threshold separates cleanly.

### Growth persistence and staying power

For clean growers (robust slope 0.06–0.35/day, age >= 10), the growth
time-constant tau implied by actual future visits (growth rate decaying
exponentially toward platform drift) has median ~4 days with a long right
tail (p75 = 13, p90 = 23): many apparent growers stop almost immediately
(short bursts), while a minority persist for weeks. Spearman correlation
of implied tau: favorites ratio +0.32, session length +0.23, age −0.37.
Staying power therefore scales persistence in the model.

### New launches and late risers

- Age <= 3 with >= 100 visits (n=211): outcome correlates with day-1 volume
  (Spearman +0.62), session (+0.34) and favorites ratio (+0.31). 12 of the
  68 breakouts are age <= 3. A 1–2 point "slope" is noise; launch level and
  staying power carry the signal. A declining first 3 days can still break
  out (launch fade, then growth).
- Age 4–7: robust slope > 0.1/day -> 6/25 break out; slope < 0 -> 0/99.
- Flat games (slope < 0.03, age >= 8, level >= 60): 9/690 break out.
  Breakout rate rises with session tercile (0.4% -> 2.6%) and favorites
  tercile (0.9% -> 2.2%). In viral weeks their future/level ratio has a
  fat tail (p99 = 63x): late risers exist but are only weakly predictable
  from staying power. Several flat breakouts (level 67–306, ordinary
  favorites/session) are effectively unpredictable and cap the achievable
  score, exactly as the rules warn.
- Daily noise around a log-linear trend: median |log residual| = 0.135,
  p90 = 0.37.

## 3. Model

### Per-game projection (the ranking engine)

1. **Spike-cleaned robust trend.** Remove spike regions (above), then fit
   log(daily visits) vs day by least squares with one 0.6-log trimming
   pass. Outputs: fitted level at the last day `lvl`, slope `r`, and the
   number of points used. `r` is shrunk by `n/(n+2.5)` so 2-point slopes
   count for little.
2. **Staying power.** `stay = (favorites/visits − 0.05)/0.03 +
   (avg_session_min − 13)/7` (reference scales from the EDA medians).
3. **Persistence.** Growth decays exponentially toward platform drift with
   time constant `tau = 45 * exp(0.6 * stay)` days (clipped to [1.5, 120]).
4. **Young games (age <= 5).** The fitted slope is blended with a prior
   `r_prior = 0.015 * stay + drift` with weight `age/10` on the fit, and
   the level is `max(fitted level, 0.8 * mean nonzero daily)`.
5. **Projection.** Simulate 30 days: each day's growth rate is
   `drift + (r_eff − drift) * exp(−(t−0.5)/tau)`; daily visits compound
   from `lvl`. Projected total = `visits + sum of 30 projected days`.
6. **Probability.** `P = sigmoid(0.5 + 1.5 * log(projected_total/100000))`,
   plus a small late-riser mixture term
   `+ (1−P) * sigmoid(−6 + 0.5 * (stay + 0.7*log(lvl/300) + 18*drift))`
   so flat high-staying-power games keep a small breakout chance,
   especially in viral weeks.
7. **Drift** is the median robust slope of established games in the same
   snapshot.

Parameters (tau base 45, stay coefficient 0.6, young prior, calibration,
late-riser) were chosen by coordinate search maximizing leave-one-
snapshot-out (LOSO) mean score; a nested check (re-tune on 11 snapshots,
test on the held-out one) returned essentially the same parameters and a
LOSO mean of 0.766 vs 0.777 for the global tuning, so overfitting is mild.

### Pick-count policy (derived from the score formula)

The score formula makes extra picks costly once the list is longer than
the breakout count (they enlarge the denominator), and an empty list is
worth 5 points exactly when the week is a nothing-week. The policy
maximizes expected hidden points directly:

1. **Kind posterior from drift** (soft thresholds at the EDA boundaries):
   `P(nothing) = sigmoid((−0.0174 − drift)/0.0025)` (boosted if the best
   raw candidate probability is < 0.10), `P(viral) =
   sigmoid((drift − 0.012)/0.003)`, remainder split between quiet/normal
   by `sigmoid((drift + 0.001)/0.003)`.
2. **Renormalize probabilities** so they sum to the kind-conditional
   expected breakout count (quiet 3, normal 6, viral 14.5, nothing 0) —
   this uses the simulation's conditioning of kind on breakout count,
   which an independence model would miss.
3. **Choose list length k (0..10)** maximizing exact expected points:
   breakout weeks pay `2 * (1[score>=0.2] + 1[score>=0.4] +
   1[score>=0.6])` (6 points at an evenly mixed bar), nothing-weeks pay 5
   for k = 0. The expectation is computed exactly over all subsets of the
   top-k picks (hit patterns) crossed with the kind-mixture distribution
   of the total breakout count T (uniform on each kind's range), with
   `T = max(T, hits)`. In viral weeks this always picks 10 (the
   denominator is capped); in quiet weeks it typically picks 2–4; in
   nothing-weeks it picks 0.

### Alternatives compared (LOSO mean score, same pick policy)

| model | LOSO mean | quiet | normal | viral | nothing |
|---|---|---|---|---|---|
| naive top-10 by last-7 visits | 0.048 | — | — | — | — |
| logistic regression (32 features) | 0.618 | 0.447 | 0.215 | 0.728 | 1.000 |
| hybrid logit + projection features | 0.681 | 0.474 | 0.464 | 0.784 | 1.000 |
| gradient boosting (60 trees, depth 3) | 0.746 | 0.657 | 0.479 | 0.787 | 1.000 |
| projection + logit ensemble | 0.706 | 0.542 | 0.456 | 0.798 | 1.000 |
| **projection model (chosen)** | **0.780** | **0.585** | **0.717** | **0.863** | **1.000** |

The projection model wins because it encodes the generative structure
(compounding growth with staying-power persistence and spike removal)
instead of learning 68 positives' worth of feature weights. Mixture
variants (young-game grower/flat mixture, two-tau persistence mixture)
and structural variants (level caps, sustained-slope blending, policy
temperature) were tested and did not beat the chosen form.

## 4. Validation

Per-practice-snapshot scores of the final program (official checker) and
dev points are in README.md. Leave-one-snapshot-out cross-validation
(nested re-tuning) gives mean 0.766: quiet 0.585, normal 0.680,
viral 0.832, nothing 1.000 — every practice snapshot passes its 0.4 bar
in LOSO (minimum LOSO score 0.469). Expected hidden outcome:
most breakout tests pass the 0.2 and 0.4 bars; the 0.6-bar tests are the
risk, mainly quiet weeks where one missed breakout among 2–3 costs most
of the score, and viral weeks where flat late-risers and age-1 launches
compete for the last slots. Nothing-weeks are the most reliable part
(drift separation is wide).

## 5. 5W1H decisions

- **What**: a deterministic Python 3.13 stdlib program (`main.py`) that
  ranks eligible games by projected 30-day total and chooses the list
  length by exact expected-points maximization.
- **Why**: the score rewards correct picks placed high and punishes
  dilution; the simulation's structure (compounding growth, spikes,
  drift-conditioned week kinds) is directly exploitable.
- **How**: spike-cleaned robust log-linear trend -> decaying-growth
  30-day projection with staying-power persistence -> calibrated
  probability + late-riser mixture -> kind posterior from established-
  game drift -> probability renormalization to the kind's expected
  breakout count -> exact expected-points list-length choice.
- **When/where**: reads every `/input/*.in` (one case is mounted per run)
  and writes the matching `/output/<id>.out`; also accepts a file path
  argument for local testing.
- **Who**: no names/creators/ids are used as signal (the rules state they
  carry none); ex1's `g114` is found by the model (only eligible game,
  steep sustained growth), not hardcoded.

## 6. Robustness

- Handles 7-day records (ex1) and missing fields defensively; parses
  UTF-8 with optional BOM; never emits ineligible, duplicate or >10 ids.
- Deterministic: no randomness; ties broken by id for stable bytes.
- Runtime is a few milliseconds per snapshot (340 games max), far inside
  the 2 s cap. Memory trivial.
- Degenerate inputs (no eligible games, all-zero daily series, missing
  `/input`) produce an empty list rather than a crash.

## 7. Recorded-session rebuild (addendum)

The shipped `main.py` was rebuilt independently in a recorded session
from this analysis, the kit brief and the practice data, without reading
the previous program. My own EDA re-confirmed the load-bearing facts:
median established-game slope separates the kinds (viral +0.026,
normal +0.001..+0.003, quiet -0.012..0.000, nothing -0.024), every
game with a >3x day jump at age >= 8 failed to break out (0/240), and
staying power separates breakouts (median +1.44 vs -0.02).

A faithful reimplementation of the design above reproduced all 12
practice scores exactly (mean 0.780). I then compared three variants
under nested leave-one-snapshot-out CV (re-tune on 11 snapshots, score
the held-out one; tuning objective = mean score - 0.05 * game-level
log-loss, which breaks the score's plateaus):

| variant | in-sample mean | nested LOSO mean | quiet LOSO | min LOSO |
|---|---|---|---|---|
| A: design above (logit calibration) | 0.780 | ~0.766 (prior build) | 0.585 | 0.469 |
| B: + probit calibration, recent-level blend | 0.786 | — | 0.585 | — |
| C: B + aggressive young-game retuning | 0.793 | ~0.758 | 0.565 | 0.387 |
| **D: regularized probit + young slope floor (shipped)** | **0.780** | **0.769** | **0.585** | **0.469** |

Variant C's in-sample gain (quiet 0.621, p01 0.613) did not survive
nested CV: tuned without p01 it scored 0.387 there, below the 0.4 bar,
and its expected hidden points (from LOSO bar-pass rates) were lower
than D's (~91 vs ~94 of 100). D keeps C's structural ideas at
regularized strength and is the shipped model. Differences from the
design in sections 3-4:

- **Logit-shift conditioning** instead of multiplicative
  renormalization: candidate probabilities are shifted in logit space
  so they sum to the kind's expected breakout count. Multiplicative
  scaling crushes top candidates when mid-tier raw probabilities sum
  too high (it emptied the p03 list); the logit shift preserves
  top-candidate confidence while fixing the base rate.
- **Probit calibration** `P = Phi((log(total/100k) - 0.487)/sigma)`
  with sigma 0.668 plus 0.106 for games aged <= 5, replacing the logit
  form; the wider young-game sigma demotes noisy launch projections
  relative to established growers.
- **Young slope floor**: for age <= 5 the effective slope is floored
  at `drift + 0.0168*stay - 0.0187`, so a launch that fades over its
  first days (a pattern that can still break out) is not extrapolated
  downward. The young level floor is 0.655 * mean nonzero daily.
- Tuned constants moved modestly (slope shrink 2.86, session
  coefficient 0.164, tau stay-scaling 0.651, late-riser drift
  coefficient 15.2, nothing threshold -0.0180, expected counts
  quiet 2.58 / normal 5.59 / viral 13.97). Recent-slope blending,
  age-scaled tau, launch-peak prior and stay shrinkage by visits were
  tested and not kept (no nested-CV gain).

Final verification (official checker): ex1 1.0000; p01 0.4693,
p02 0.4693, p03 0.7654, p04 0.6992, p05 0.6367, p06 0.7349,
p07 0.7479, p08 0.9364, p09 0.9052, p10-p12 1.0000 — 100/100 dev
points, byte-identical on repeated runs, ~0.1 s CPU per snapshot.
Nested LOSO by kind: quiet 0.585, normal 0.679, viral 0.844,
nothing 1.000. The weakest dimension remains quiet weeks at the 0.6
bar: with 2-4 breakouts, one missed top pick (typically a declining
young launch or a flat late riser, both only weakly identifiable)
drops the score to ~0.47, and no variant tested improved quiet-week
top-pick precision out of sample.

## 8. Second recorded-session rebuild (addendum)

The previous build could not be sealed (its recording hung), so the
entry was rebuilt again in a new recorded session, from this
analysis, the kit brief and the practice data, without reading the
previous program. My own EDA re-confirmed the load-bearing facts
again: median established-game slope separates the kinds (viral
+0.023..+0.026, normal ~0.000, quiet -0.013..-0.000, nothing
-0.025..-0.026), every spike-shaped game at age >= 8 failed to break
out (0/240), no old game has a zero daily count, and staying power
separates breakouts (median +1.44 vs -0.02).

A faithful reimplementation of the variant-D design reproduced the
section-7 scores almost exactly (in-sample mean 0.779; only p04
differed, 0.684 vs 0.699). Tuning then split two ways:

| tuning procedure | in-sample mean | nested LOSO mean | quiet | normal | viral | min |
|---|---|---|---|---|---|---|
| aggressive (large steps, any gain accepted) | 0.784 | 0.737 | 0.542 | 0.571 | 0.844 | 0.296 |
| **regularized (small steps, gain > 0.002, shipped)** | **0.782** | **0.771** | **0.585** | **0.661** | **0.863** | **0.469** |

The aggressive search raised the in-sample mean by moving the
late-riser drift coefficient (15.2 -> 40.2), the young-game sigma
(0.106 -> 0.356) and the young slope floor, but nested CV exposed
the overfit: tuned without p02 it scored 0.296 there, below the 0.4
bar, and without p06 it scored 0.531 against an in-sample 0.771.
The regularized search (objective = mean score - 0.1 * game-level
log-loss, single small steps, moves accepted only above a 0.002
margin) moved exactly one constant from the design - the young
slope-floor staying-power coefficient, 0.0168 -> 0.0208 - kept the
p06 gain (0.735 -> 0.771 in sample) without the p04 loss, and
reached nested LOSO 0.771, above the previous build's 0.769. A
medium-regularization probe tied the nested score (0.771, identical
fold scores) with a higher in-sample mean (0.785); the
stronger-regularized parameters ship because their fold-level gains
are the same with fewer moved constants, the same lesson variant C
taught in section 7. Failure analysis of the remaining misses
confirms the ceiling: p01's missed breakout is a declining age-3
launch (slope -0.19/day, ranked 30th), p04's is a flat late riser
at level 67/day (ranked 67th), and two of p06's breakouts have
negative staying power - the weakly identifiable cases the rules
warn about.

Final verification (official checker): ex1 1.0000; p01 0.4693,
p02 0.4693, p03 0.7654, p04 0.6844, p05 0.6367, p06 0.7709,
p07 0.7479, p08 0.9364, p09 0.9052, p10-p12 1.0000 — 100/100 dev
points, byte-identical on repeated runs, ~0.1 s CPU per snapshot,
degenerate inputs (empty games list, all-zero daily series, BOM)
yield an empty list. `main.py` is 10,719 bytes.
