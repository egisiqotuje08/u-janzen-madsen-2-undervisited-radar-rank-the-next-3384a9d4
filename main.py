#!/usr/bin/env python3
"""Undervisited Radar forecaster.

Reads one snapshot of game records and writes a ranked shortlist of the
eligible games (visits < 25,000) most likely to pass 100,000 visits within
30 days.

Method:
  1. Per game, remove one-day spike regions (a day jumping >3x the previous
     nonzero day, plus following days still >1.8x the pre-spike baseline),
     then fit a robust log-linear trend to daily visits (least squares with
     one 0.6-log trimming pass). The slope is shrunk by n/(n+2.86).
  2. Project 30 days forward with the growth rate decaying exponentially
     toward the platform drift; the decay time constant scales with the
     game's staying power (favorites share and session length). Games aged
     <=5 days blend their noisy slope with a staying-power prior and their
     effective slope is floored near that prior, so a fading launch is not
     extrapolated downward. The projected total becomes a breakout
     probability through a probit calibration whose sigma grows for young
     games, plus a small late-riser mixture term for flat games with high
     staying power.
  3. The week kind (quiet / normal / viral / nothing) is inferred from the
     median trend slope of established games (>=25,000 visits); candidate
     probabilities are conditioned on that kind by a logit shift so they
     sum to the kind's expected breakout count.
  4. The list length (0-10) maximizes exact expected hidden points under
     the scoring formula: 6 points at bars 0.2/0.4/0.6 on breakout weeks,
     5 points for an empty list on nothing-weeks, computed over all hit
     patterns of the top picks crossed with the kind-conditional
     breakout-count distribution.

Parameters were tuned by leave-one-snapshot-out cross-validation on the 12
public practice snapshots. Deterministic, Python 3.13 standard library
only. Grader mode reads /input/<id>.in and writes /output/<id>.out; local
mode: main.py <input> <output>.
"""

import bisect
import json
import math
import os
import statistics
import sys

# Tuned constants (regularized search validated by nested
# leave-one-snapshot-out CV on the practice snapshots; see ANALISIS.md).
SHRINK = 2.864359          # slope shrink n/(n+SHRINK)
WL = 0.0                   # weight of recent-3-days level in the level blend
CF = 33.333                # staying power: favorites-share coefficient
CS = 0.163729              # staying power: session-length coefficient
TAU0 = 45.0                # base growth-persistence time constant (days)
CT = 0.651014              # staying-power scaling of tau
YOUNG_AGE = 5              # games this young use the launch prior blend
YOUNG_DIV = 10.0           # fit weight = age/YOUNG_DIV for young games
CP = 0.016844              # prior growth per unit staying power
YOUNG_LVL = 0.654936       # young level floor = YOUNG_LVL * mean nonzero daily
CL = 0.0                   # launch-peak term in the young prior
YFLOOR = 0.018708          # young slope floor slack below the prior
MU = 0.487460              # probit calibration centre (log total ratio)
S0 = 0.668411              # probit base sigma
S1 = 0.0                   # probit sigma term 1/sqrt(n)
SY = 0.106064              # extra probit sigma for young games
L0, L1, L2, L3 = -6.0, 0.612362, 0.35, 15.204358  # late-riser term
TN, SN = -0.018035, 0.0025     # nothing-week drift threshold / softness
TV, SV = 0.012, 0.003          # viral-week drift threshold / softness
TQN, SQN = -0.001, 0.003       # quiet/normal drift split
EQ, EN, EV = 2.584842, 5.592368, 13.973732  # expected breakouts per kind
BOOST_T, BOOST_V = 0.10, 0.85               # nothing boost when all weak
RCLIP = 0.45                   # growth-rate clip

W = [0.0]
for _i in range(1, 11):
    W.append(W[-1] + 1.0 / math.log2(_i + 1))
WT = [0.0] + [1.0 / math.log2(i + 1) for i in range(1, 11)]


def _earn_by_h(k):
    byh = {}
    for mask in range(1 << k):
        e = 0.0
        h = 0
        for i in range(k):
            if mask >> i & 1:
                e += WT[i + 1]
                h += 1
        byh.setdefault(h, []).append((e, mask))
    out = {}
    for h, lst in byh.items():
        lst.sort()
        out[h] = ([e for e, _ in lst], [m for _, m in lst])
    return out


EARN_BY_H = {k: _earn_by_h(k) for k in range(11)}


def sigmoid(x):
    if x < -30.0:
        return 0.0
    if x > 30.0:
        return 1.0
    return 1.0 / (1.0 + math.exp(-x))


def phi(z):
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def ols(pts):
    n = len(pts)
    if n == 0:
        return 0.0, 0.0
    if n == 1:
        return pts[0][1], 0.0
    sx = sy = sxx = sxy = 0.0
    for x, y in pts:
        sx += x
        sy += y
        sxx += x * x
        sxy += x * y
    den = n * sxx - sx * sx
    b = (n * sxy - sx * sy) / den if den else 0.0
    return (sy - b * sx) / n, b


def clean_points(daily, age):
    """Log daily visits with spike regions removed."""
    idxs = [i for i, v in enumerate(daily) if v > 0]
    excl = set()
    if age >= 6 and len(idxs) >= 6:
        k = 1
        while k < len(idxs):
            i, j = idxs[k], idxs[k - 1]
            if daily[i] > 3.0 * daily[j]:
                prior = [daily[t] for t in idxs[:k] if t not in excl]
                if len(prior) >= 3:
                    base = statistics.median(prior)
                    m = k
                    while m < len(idxs) and daily[idxs[m]] > 1.8 * base:
                        excl.add(idxs[m])
                        m += 1
                    k = m
                    continue
            k += 1
    return [(i, math.log(daily[i])) for i in idxs if i not in excl]


def robust_fit(pts):
    if not pts:
        return 0.0, 0.0, 0
    a, b = ols(pts)
    keep = [p for p in pts if abs(p[1] - (a + b * p[0])) <= 0.6]
    if len(keep) >= 2:
        a, b = ols(keep)
        return a, b, len(keep)
    return a, b, len(pts)


def game_features(g):
    daily = g.get("daily_visits") or []
    daily = [int(v) if isinstance(v, (int, float)) else 0 for v in daily]
    age = int(g.get("days_since_release") or 1)
    t_last = max(len(daily) - 1, 0)
    pts = clean_points(daily, age)
    a, b, n = robust_fit(pts)
    lvl_fit = math.exp(a + b * t_last) if pts else 0.0
    if pts:
        last3 = pts[-3:]
        lvl_rec = math.exp(sum(y + b * (t_last - x) for x, y in last3) / len(last3))
    else:
        lvl_rec = 0.0
    nz = [v for v in daily if v > 0]
    mean_nz = sum(nz) / len(nz) if nz else 0.0
    peak_nz = max(nz) if nz else 0.0
    visits = int(g.get("visits") or 0)
    favr = (g.get("favorites") or 0) / max(visits, 1)
    sess = float(g.get("avg_session_min") or 0.0)
    return (g.get("id"), visits, age, b, n, lvl_fit, lvl_rec, mean_nz,
            peak_nz, favr, sess)


def game_prob(feat, drift):
    _gid, visits, age, slope, n, lvl_fit, lvl_rec, mean_nz, peak_nz, favr, sess = feat
    stay = CF * (favr - 0.05) + CS * (sess - 13.0)
    stay = max(-4.0, min(5.0, stay))
    r_base = slope * n / (n + SHRINK) if n else 0.0
    lvl = lvl_fit
    if lvl_rec > 0 and lvl > 0:
        lvl = math.exp((1.0 - WL) * math.log(lvl) + WL * math.log(lvl_rec))
    if age <= YOUNG_AGE:
        w = min(1.0, age / YOUNG_DIV)
        lt = max(-1.5, min(1.5, math.log(max(peak_nz, 1.0) / 300.0)))
        r_prior = CP * stay + drift + CL * lt
        r_eff = w * r_base + (1.0 - w) * r_prior
        r_eff = max(r_eff, drift + CP * stay - YFLOOR)
        lvl = max(lvl, YOUNG_LVL * mean_nz)
    else:
        r_eff = r_base
    r_eff = max(-0.35, min(RCLIP, r_eff))
    tau = TAU0 * math.exp(CT * stay)
    tau = max(1.5, min(120.0, tau))
    cur = lvl
    total = float(visits)
    for t in range(1, 31):
        g = drift + (r_eff - drift) * math.exp(-(t - 0.5) / tau)
        cur *= math.exp(g)
        total += cur
    x = math.log(max(total, 1.0) / 100000.0)
    sigma = S0 + S1 / math.sqrt(max(n, 1)) + (SY if age <= 5 else 0.0)
    p = phi((x - MU) / max(sigma, 0.05))
    late = sigmoid(L0 + L1 * stay + L2 * math.log(max(lvl, 1.0) / 300.0) + L3 * drift)
    p = p + (1.0 - p) * late
    return max(0.0005, min(0.98, p)), total


def kind_posterior(drift, maxp):
    pn = sigmoid((TN - drift) / SN)
    if maxp < BOOST_T:
        pn = max(pn, BOOST_V)
    pv = sigmoid((drift - TV) / SV)
    rem = max(0.0, 1.0 - pn - pv)
    share_n = sigmoid((drift - TQN) / SQN)
    pnorm = rem * share_n
    pq = rem * (1.0 - share_n)
    s = pn + pv + pnorm + pq
    return pq / s, pnorm / s, pv / s, pn / s


def renormalize(probs, target):
    """Logit-shift conditioning: shift so probabilities sum to target."""
    if not probs:
        return probs
    logits = [math.log(p / (1.0 - p)) for p in probs]
    lo, hi = -20.0, 20.0
    for _ in range(36):
        mid = (lo + hi) / 2.0
        s = sum(sigmoid(l + mid) for l in logits)
        if s < target:
            lo = mid
        else:
            hi = mid
    shift = (lo + hi) / 2.0
    return [min(sigmoid(l + shift), 0.97) for l in logits]


def expected_points(k, probs, kinds):
    pq, pnorm, pv, pn = kinds
    if k == 0:
        return 5.0 * pn
    pp = [1.0]
    for i in range(k):
        p = probs[i]
        pp = [q * (1.0 - p) for q in pp] + [q * p for q in pp]
    cum = {}
    for h, (es, ms) in EARN_BY_H[k].items():
        c = []
        run = 0.0
        for m in ms:
            run += pp[m]
            c.append(run)
        cum[h] = (es, c, run)
    total = 0.0
    for kp, trange in ((pq, range(2, 5)), (pnorm, range(4, 9)), (pv, range(11, 19))):
        if kp <= 1e-9:
            continue
        acc = 0.0
        for T in trange:
            s = 0.0
            for h, (es, c, tot) in cum.items():
                den = W[max(k, min(max(T, h), 10))]
                for bar in (0.2, 0.4, 0.6):
                    idx = bisect.bisect_left(es, bar * den - 1e-12)
                    below = c[idx - 1] if idx > 0 else 0.0
                    s += tot - below
            acc += 2.0 * s / len(trange)
        total += kp * acc
    return total


def predict(games):
    est_slopes = []
    for g in games:
        if (g.get("visits") or 0) >= 25000:
            pts = clean_points(g.get("daily_visits") or [],
                               int(g.get("days_since_release") or 1))
            _a, b, n = robust_fit(pts)
            if n >= 4:
                est_slopes.append(b)
    drift = statistics.median(est_slopes) if est_slopes else 0.0
    scored = []
    seen = set()
    for g in games:
        gid = g.get("id")
        if not isinstance(gid, str) or gid in seen:
            continue
        if (g.get("visits") or 0) >= 25000:
            continue
        seen.add(gid)
        p, total = game_prob(game_features(g), drift)
        scored.append((p, total, gid))
    scored.sort(key=lambda t: (-t[0], -t[1], t[2]))
    probs = [s[0] for s in scored]
    maxp = probs[0] if probs else 0.0
    kinds = kind_posterior(drift, maxp)
    target = EQ * kinds[0] + EN * kinds[1] + EV * kinds[2]
    rp = renormalize(probs, target)
    best_k, best_v = 0, expected_points(0, rp, kinds)
    for k in range(1, min(10, len(scored)) + 1):
        v = expected_points(k, rp, kinds)
        if v > best_v + 1e-12:
            best_v, best_k = v, k
    return [scored[i][2] for i in range(best_k)]


def solve_file(in_path, out_path):
    try:
        with open(in_path, "rb") as fh:
            data = json.loads(fh.read().decode("utf-8-sig"))
        games = data.get("games") or []
        ranked = predict(games)
    except Exception:
        ranked = []
    parent = os.path.dirname(out_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"ranked": ranked}, separators=(",", ":")) + "\n")


def main(argv):
    if len(argv) >= 3:
        solve_file(argv[1], argv[2])
        return 0
    in_dir = "/input"
    out_dir = "/output"
    try:
        names = sorted(os.listdir(in_dir))
    except OSError:
        return 0
    for name in names:
        if name.endswith(".in"):
            solve_file(os.path.join(in_dir, name),
                       os.path.join(out_dir, name[:-3] + ".out"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
