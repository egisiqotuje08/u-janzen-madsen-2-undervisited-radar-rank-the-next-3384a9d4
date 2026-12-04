"""Undervisited Radar: rank the games under 25,000 visits most likely to
pass 100,000 visits within 30 days of a snapshot.

Method (see ANALISIS.md for the full derivation):
  1. Remove one-day spike regions, then fit a robust log-linear trend to
     each game's daily visits (level + growth rate, slope shrunk by the
     number of usable points).
  2. Project daily visits 30 days forward with growth decaying
     exponentially toward the platform drift; the decay time constant
     grows with the game's staying power (favorites share + session
     length). Young games (age <= 5) blend their noisy fitted slope with
     a staying-power prior.
  3. Convert the projected 30-day total into a breakout probability,
     with a small late-riser mixture term for flat high-staying-power
     games.
  4. Estimate the week kind (quiet / normal / viral / nothing) from the
     median trend slope of established games, renormalize the
     probabilities to that kind's expected breakout count, and choose
     the list length that maximizes exact expected hidden points
     (6 points at bars 0.2/0.4/0.6 on breakout weeks, 5 points for an
     empty list on nothing-weeks).

Reads /input/<id>.in and writes /output/<id>.out for each case found
(the grader mounts one case at a time). A file path argument switches to
local mode: main.py <input> <output>. Standard library only,
deterministic.
"""

import json
import math
import os
import sys

W = [1.0 / math.log2(i + 2) for i in range(10)]  # rank weights
D = [sum(W[:m]) for m in range(11)]  # score denominators

# Fitted parameters (leave-one-snapshot-out tuning on the 12 practice
# snapshots; see ANALISIS.md).
TAU0 = 45.0        # base growth-persistence time constant (days)
B_STAY = 0.6       # staying-power scaling of tau
YOUNG_C1 = 0.015   # young-game prior growth per unit of staying power
ALPHA = 0.5        # probability calibration intercept
BETA = 1.5         # probability calibration slope
LATE_A = -6.0      # late-riser mixture intercept
LATE_B = 0.5       # late-riser mixture slope


def sigmoid(z):
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def median(vs):
    vs = sorted(vs)
    n = len(vs)
    return vs[n // 2] if n % 2 else 0.5 * (vs[n // 2 - 1] + vs[n // 2])


def fit_pts(pts):
    """Least-squares fit of log-visits vs day for (day, log v) points."""
    n = len(pts)
    if n == 0:
        return 0.0, 0.0
    if n == 1:
        return pts[0][1], 0.0
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    den = sum((p[0] - mx) ** 2 for p in pts)
    sl = sum((p[0] - mx) * (p[1] - my) for p in pts) / den if den else 0.0
    return my - sl * mx, sl


def clean_points(daily):
    """Drop spike regions: a day above 3x the previous nonzero day starts
    a spike; it and following days above 1.8x the pre-spike baseline
    median are excluded. Returns (day, value) points kept."""
    pts = [(i, v) for i, v in enumerate(daily) if v > 0]
    if len(pts) < 3:
        return pts
    keep = []
    i = 0
    while i < len(pts):
        if i > 0 and pts[i][0] == pts[i - 1][0] + 1 and pts[i][1] > 3.0 * pts[i - 1][1]:
            base = median([v for _, v in keep]) if keep else pts[i - 1][1]
            while i < len(pts) and pts[i][1] > 1.8 * base:
                i += 1
            continue
        keep.append(pts[i])
        i += 1
    return keep if len(keep) >= 2 else pts


def robust_fit(daily):
    """Spike-cleaned log-linear fit with one trimming pass.
    Returns (intercept, slope, points used)."""
    pts = clean_points(daily)
    lp = [(i, math.log(v)) for i, v in pts]
    a, sl = fit_pts(lp)
    if len(lp) >= 5:
        keep = [p for p in lp if abs(p[1] - (a + sl * p[0])) <= 0.6]
        if len(keep) >= 3:
            a, sl = fit_pts(keep)
            lp = keep
    return a, sl, len(lp)


def snapshot_drift(games):
    """Platform drift: median trend slope of established games."""
    slopes = []
    for g in games:
        if g["visits"] >= 25000:
            _, sl, kept = robust_fit(g["daily_visits"])
            if kept >= 5:
                slopes.append(sl)
    return median(slopes) if slopes else 0.0


def proj30(level, r, tau, drift):
    """Projected visits over the next 30 days: growth r decays
    exponentially toward drift with time constant tau."""
    total = 0.0
    cum = 0.0
    for t in range(1, 31):
        cum += drift + (r - drift) * math.exp(-(t - 0.5) / tau)
        total += level * math.exp(cum)
    return total


def game_prob(g, drift):
    """Breakout probability for one eligible game."""
    daily = g["daily_visits"]
    n = len(daily)
    a, r, kept = robust_fit(daily)
    level = math.exp(a + r * (n - 1)) if kept else 0.0
    npts = len(clean_points(daily))
    r_shrunk = r * npts / (npts + 2.5)
    visits = g["visits"]
    favr = g["favorites"] / max(visits, 1)
    stay = (favr - 0.05) / 0.03 + (g["avg_session_min"] - 13.0) / 7.0
    tau = min(max(TAU0 * math.exp(B_STAY * stay), 1.5), 120.0)
    if g["days_since_release"] <= 5:
        r_prior = YOUNG_C1 * stay + drift
        w = g["days_since_release"] / 10.0
        r_eff = w * r_shrunk + (1 - w) * r_prior
        nz = [v for v in daily if v > 0]
        young_level = (sum(nz) / len(nz)) if nz else 0.0
        level = max(level, young_level * 0.8)
    else:
        r_eff = r_shrunk
    r_eff = min(max(r_eff, -0.06), 0.38)
    total = visits + proj30(level, r_eff, tau, drift)
    p = sigmoid(ALPHA + BETA * math.log(max(total, 1.0) / 100000.0))
    zl = LATE_A + LATE_B * (stay + 0.7 * math.log(max(level, 1.0) / 300.0)
                            + 18.0 * drift)
    if level <= 0.0:
        return 0.0  # no observed visits: cannot reach 100,000 from zero
    return p + (1 - p) * sigmoid(zl)


def kind_posterior(drift, top_raw_p):
    p_not = sigmoid((-0.0174 - drift) / 0.0025)
    if top_raw_p < 0.10:
        p_not = min(max(p_not, 1e-9), 1 - 1e-9)
        p_not = sigmoid(math.log(p_not / (1 - p_not)) + 1.2)
    p_vir = sigmoid((drift - 0.012) / 0.003)
    rest = max(1.0 - p_not - p_vir, 0.0)
    p_norm_share = sigmoid((drift + 0.001) / 0.003)
    return {
        "nothing": p_not,
        "viral": p_vir,
        "normal": rest * p_norm_share,
        "quiet": rest * (1 - p_norm_share),
    }


def renormalize(ps, target):
    """Scale odds by a constant so the probabilities sum to target."""
    if target <= 0.01:
        return [p * 0.02 for p in ps]
    lo, hi = 1e-4, 1e4
    for _ in range(60):
        c = math.sqrt(lo * hi)
        s = sum(min(0.97, (p * c) / (1 - p + p * c)) for p in ps)
        if s < target:
            lo = c
        else:
            hi = c
    c = math.sqrt(lo * hi)
    return [min(0.97, (p * c) / (1 - p + p * c)) for p in ps]


def choose_picks(ranked, drift):
    """ranked: [(id, prob)] sorted by prob desc. Returns the pick list
    whose length maximizes exact expected hidden points."""
    if not ranked:
        return []
    ps_raw = [p for _, p in ranked]
    kp = kind_posterior(drift, ps_raw[0])
    target = kp["quiet"] * 3.0 + kp["normal"] * 6.0 + kp["viral"] * 14.5
    ps = renormalize(ps_raw, target)
    top = ps[:10]
    tdist = {}
    for t in range(2, 5):
        tdist[t] = tdist.get(t, 0.0) + kp["quiet"] / 3
    for t in range(4, 9):
        tdist[t] = tdist.get(t, 0.0) + kp["normal"] / 5
    for t in range(11, 19):
        tdist[t] = tdist.get(t, 0.0) + kp["viral"] / 8

    def points(k, gain, total_breakouts):
        if total_breakouts == 0:
            return 5.0 if k == 0 else 0.0
        if k == 0:
            return 0.0
        s = gain / D[max(k, min(total_breakouts, 10))]
        return 2.0 * ((s >= 0.2) + (s >= 0.4) + (s >= 0.6))

    best_k, best_v = 0, 5.0 * kp["nothing"]
    for k in range(1, len(top) + 1):
        v = 0.0
        for mask in range(1 << k):
            pr = 1.0
            gain = 0.0
            hits = 0
            for i in range(k):
                if mask >> i & 1:
                    pr *= top[i]
                    gain += W[i]
                    hits += 1
                else:
                    pr *= 1 - top[i]
            if pr < 1e-12:
                continue
            for t, vt in tdist.items():
                v += pr * vt * points(k, gain, max(t, hits))
        if v > best_v:
            best_v, best_k = v, k
    return [ranked[i][0] for i in range(best_k)]


def solve(snapshot):
    games = snapshot.get("games", [])
    drift = snapshot_drift(games)
    ranked = []
    for g in games:
        try:
            if int(g["visits"]) >= 25000:
                continue
            ranked.append((str(g["id"]), game_prob(g, drift)))
        except (KeyError, TypeError, ValueError):
            continue
    ranked = [t for t in ranked if t[1] > 0.0]
    ranked.sort(key=lambda t: (-t[1], t[0]))
    return choose_picks(ranked, drift)


def read_snapshot(path):
    with open(path, "rb") as fh:
        text = fh.read().decode("utf-8-sig")
    return json.loads(text)


def write_answer(path, picks):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"ranked": picks}) + "\n")


def main(argv):
    if len(argv) >= 3:  # local mode: main.py <input> <output>
        write_answer(argv[2], solve(read_snapshot(argv[1])))
        return 0
    in_dir = "/input"
    out_dir = "/output"
    try:
        names = sorted(os.listdir(in_dir))
    except OSError:
        names = []
    cases = [n for n in names if n.endswith(".in")]
    if not cases:
        return 0
    os.makedirs(out_dir, exist_ok=True)
    for name in cases:
        cid = name[:-3]
        try:
            picks = solve(read_snapshot(os.path.join(in_dir, name)))
        except Exception:
            picks = []
        write_answer(os.path.join(out_dir, cid + ".out"), picks)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
