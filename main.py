#!/usr/bin/env python3
"""Undervisited Radar: rank the games most likely to break out.

Reads one snapshot JSON from /input/<id>.in and writes {"ranked": [...]}
to /output/<id>.out. With two path arguments it reads and writes those
files instead (local testing).

Model (see ANALISIS.md for the derivation):
  1. Spike-cleaned robust log-linear trend per game -> current level and
     growth rate (shrunk by the number of usable points).
  2. A 30-day projection whose growth rate decays exponentially toward
     the platform drift; the decay time constant scales with the game's
     staying power (favorites share + session length). Games aged <= 5
     days blend their noisy slope with a staying-power prior, floored
     near that prior so a fading launch is not extrapolated downward.
  3. The projected total becomes a breakout probability through a probit
     calibration (wider sigma for young games) plus a small late-riser
     mixture term for flat high-staying-power games.
  4. The median trend slope of established games (>= 25,000 visits)
     identifies the week kind (quiet / normal / viral / nothing);
     probabilities are conditioned on that kind by a logit shift so
     they sum to its expected breakout count.
  5. The list length (0-10) maximizes exact expected hidden points
     under the scoring formula, over all hit patterns of the top picks
     crossed with the kind-conditional breakout-count distribution.

Python 3.13, standard library only, deterministic.
"""
import json
import math
import os
import statistics
import sys

# Tuned constants (leave-one-snapshot-out coordinate search; ANALISIS.md).
SHRINK = 2.86        # slope shrink denominator: r * n / (n + SHRINK)
SESS_C = 0.164       # session-length coefficient in staying power
TAU0 = 45.0          # base growth-persistence time constant (days)
TAU_STAY = 0.651     # staying-power scaling of tau
YP_STAY = 0.015      # young-game slope prior: YP_STAY * stay + drift
YF_STAY = 0.0208     # young-game slope floor: drift + YF_STAY * stay + YF_C
YF_C = -0.0187
YLVL = 0.655         # young-game level floor: YLVL * mean nonzero daily
MU = 0.487           # probit center on log(total / 100000)
SIGMA = 0.668        # probit sigma
SIGMA_Y = 0.106      # extra sigma for games aged <= 5
LR_A = -6.0          # late-riser mixture: sigmoid(LR_A + LR_B * (...))
LR_B = 0.5
LR_LVL = 0.7
LR_DRIFT = 15.2
NTHR = -0.0180       # nothing-week drift threshold
EXP_QUIET = 2.58     # expected breakout counts per week kind
EXP_NORMAL = 5.59
EXP_VIRAL = 13.97

W = [1.0 / math.log2(i + 2) for i in range(10)]  # rank weights 1/log2(i+1)
WP = [0.0]  # prefix sums of W: WP[n] = sum of the first n rank weights
for _w in W:
    WP.append(WP[-1] + _w)


def clean(daily):
    """Drop one-day spike regions from a daily-visits series.

    A day more than 3x the previous nonzero day starts a spike region;
    that day and following days above 1.8x the pre-spike baseline
    median are excluded. Genuine growers rise at most ~1.4x/day, so
    the 3x threshold separates spikes cleanly.
    """
    pts = [(i, v) for i, v in enumerate(daily) if v > 0]
    keep = []
    base = None
    in_spike = False
    for idx, (t, v) in enumerate(pts):
        if not in_spike:
            if idx > 0 and v > 3 * pts[idx - 1][1]:
                base = statistics.median([x[1] for x in pts[:idx]])
                if v > 1.8 * base:
                    in_spike = True
                    continue
                keep.append((t, v))
            else:
                keep.append((t, v))
        else:
            if v > 1.8 * base:
                continue
            in_spike = False
            keep.append((t, v))
    return keep


def fit(pts):
    """Robust log-linear fit; returns (level at last point, slope, n)."""
    if not pts:
        return 0.0, 0.0, 0
    if len(pts) == 1:
        return float(pts[0][1]), 0.0, 1

    def lsq(p):
        n = len(p)
        mx = sum(x for x, _ in p) / n
        my = sum(math.log(y) for _, y in p) / n
        sxx = sum((x - mx) ** 2 for x, _ in p)
        sxy = sum((x - mx) * (math.log(y) - my) for x, y in p)
        b = sxy / sxx if sxx > 0 else 0.0
        return my - b * mx, b

    a, b = lsq(pts)
    p2 = [(x, y) for x, y in pts if abs(math.log(y) - (a + b * x)) <= 0.6]
    if len(p2) >= 2:
        a, b = lsq(p2)
        pts = p2
    return math.exp(a + b * pts[-1][0]), b, len(pts)


def phi(z):
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def sig(z):
    return 1.0 / (1.0 + math.exp(-z)) if z > -60 else 0.0


def game_prob(feat, drift):
    """Raw breakout probability for one eligible game."""
    stay = (feat["fr"] - 0.05) / 0.03 + SESS_C * (feat["sess"] - 13.0)
    n = feat["n"]
    r = feat["r"] * n / (n + SHRINK) if n > 0 else 0.0
    lvl = feat["lvl"]
    if feat["age"] <= 5:
        w = feat["age"] / 10.0
        r = w * r + (1 - w) * (YP_STAY * stay + drift)
        r = max(r, drift + YF_STAY * stay + YF_C)
        lvl = max(lvl, YLVL * feat["nzmean"])
    tau = min(120.0, max(1.5, TAU0 * math.exp(TAU_STAY * stay)))
    total = float(feat["visits"])
    cur = lvl
    for t in range(1, 31):
        cur *= math.exp(drift + (r - drift) * math.exp(-(t - 0.5) / tau))
        total += cur
    sigma = SIGMA + (SIGMA_Y if feat["age"] <= 5 else 0.0)
    p = phi((math.log(max(total, 1.0) / 100000.0) - MU) / sigma)
    late = sig(LR_A + LR_B * (stay + LR_LVL * math.log(max(lvl, 1.0) / 300.0)
                              + LR_DRIFT * drift))
    p = p + (1 - p) * late
    return min(max(p, 1e-9), 1 - 1e-9)


def kind_probs(drift, best):
    """Posterior over (nothing, quiet, normal, viral) from drift."""
    p_nothing = sig((NTHR - drift) / 0.0025)
    if best < 0.10:
        p_nothing = max(p_nothing, 0.85)
    rem = 1.0 - p_nothing
    p_viral = rem * sig((drift - 0.012) / 0.003)
    rem2 = rem - p_viral
    p_normal = rem2 * sig((drift + 0.001) / 0.003)
    return p_nothing, rem2 - p_normal, p_normal, p_viral


def condition(ps, target):
    """Logit-shift probabilities so they sum to the target count."""
    if not ps:
        return ps
    lg = [math.log(p / (1 - p)) for p in ps]
    lo, hi = -30.0, 30.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if sum(sig(x + mid) for x in lg) < target:
            lo = mid
        else:
            hi = mid
    s = (lo + hi) / 2
    return [sig(x + s) for x in lg]


def pick_count(cp, kp):
    """List length maximizing exact expected hidden points."""
    p_nothing, p_quiet, p_normal, p_viral = kp
    ranges = [(p_quiet, range(2, 5)), (p_normal, range(4, 9)),
              (p_viral, range(11, 19))]
    best_k, best_v = 0, -1.0
    for k in range(0, min(10, len(cp)) + 1):
        top = cp[:k]
        pats = []
        for m in range(1 << k):
            pr, gain, hits = 1.0, 0.0, 0
            for i in range(k):
                if (m >> i) & 1:
                    pr *= top[i]
                    gain += W[i]
                    hits += 1
                else:
                    pr *= (1 - top[i])
            pats.append((pr, gain, hits))
        ev = p_nothing * (5.0 if k == 0 else 0.0)
        for pk, tr in ranges:
            if pk <= 0:
                continue
            sub = 0.0
            for total_t in tr:
                for pr, gain, hits in pats:
                    tt = max(total_t, hits)
                    den = WP[max(k, min(tt, 10))]
                    sc = gain / den if den > 0 else 0.0
                    sub += pr * 2.0 * ((sc >= 0.2) + (sc >= 0.4) + (sc >= 0.6))
            ev += pk * sub / len(list(tr))
        if ev > best_v + 1e-9:
            best_v, best_k = ev, k
    return best_k


def predict(games):
    """Ranked breakout picks for one snapshot's game list."""
    est_slopes = []
    feats = []
    for g in games:
        try:
            visits = int(g.get("visits", 0) or 0)
        except (TypeError, ValueError):
            continue
        daily = g.get("daily_visits") or []
        daily = [int(x) if isinstance(x, (int, float)) and x > 0 else 0
                 for x in daily]
        if visits >= 25000:
            est_slopes.append(fit(clean(daily))[1])
            continue
        lvl, r, n = fit(clean(daily))
        nz = [x for x in daily if x > 0]
        try:
            age = int(g.get("days_since_release", 99) or 99)
        except (TypeError, ValueError):
            age = 99
        try:
            sess = float(g.get("avg_session_min", 0) or 0)
        except (TypeError, ValueError):
            sess = 0.0
        try:
            favs = float(g.get("favorites", 0) or 0)
        except (TypeError, ValueError):
            favs = 0.0
        feats.append({
            "id": str(g.get("id", "")),
            "visits": visits,
            "fr": favs / visits if visits > 0 else 0.0,
            "sess": sess,
            "age": age,
            "lvl": lvl,
            "r": r,
            "n": n,
            "nzmean": sum(nz) / len(nz) if nz else 0.0,
        })
    if not feats:
        return []
    drift = statistics.median(est_slopes) if est_slopes else 0.0
    ps = [game_prob(f, drift) for f in feats]
    order = sorted(range(len(feats)), key=lambda i: (-ps[i], feats[i]["id"]))
    kp = kind_probs(drift, ps[order[0]])
    target = EXP_QUIET * kp[1] + EXP_NORMAL * kp[2] + EXP_VIRAL * kp[3]
    cp_all = condition(ps, target)
    cp = [cp_all[i] for i in order]
    k = pick_count(cp, kp)
    return [feats[i]["id"] for i in order[:k]]


def solve_file(in_path, out_path):
    try:
        with open(in_path, "rb") as fh:
            snap = json.loads(fh.read().decode("utf-8-sig"))
        games = snap.get("games", []) if isinstance(snap, dict) else []
    except Exception:
        games = []
    picks = predict(games)
    # Final guard: unique, eligible, at most 10.
    eligible = {str(g.get("id", "")) for g in games
                if isinstance(g, dict) and (g.get("visits", 0) or 0) < 25000}
    seen = set()
    clean_picks = []
    for pid in picks:
        if pid in eligible and pid not in seen:
            seen.add(pid)
            clean_picks.append(pid)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"ranked": clean_picks[:10]}) + "\n")


def main(argv):
    if len(argv) >= 3:
        solve_file(argv[1], argv[2])
        return
    in_dir, out_dir = "/input", "/output"
    try:
        names = sorted(os.listdir(in_dir))
    except OSError:
        names = []
    os.makedirs(out_dir, exist_ok=True)
    for name in names:
        if name.endswith(".in"):
            solve_file(os.path.join(in_dir, name),
                       os.path.join(out_dir, name[:-3] + ".out"))


if __name__ == "__main__":
    main(sys.argv)
