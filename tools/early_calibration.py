"""How well does the damage model rate the early rounds (6-39), and where is it wrong?

tools/late_calibration.py asks one question of the late rounds: does the
margin of a round separate the rounds a one-life game held from the ones it
lost. This tool asks it of every early round of every Impoppable and CHIMPS
journal, and adds what the late tool has no need of:

  * the observed depth: how far along its route the deepest bloon of the round
    got (journal round events, "depth": the screen watch, bloonwatch.py).
    Every round has one, held or leaked, so it is a continuous target where the
    leaks (about 160 early rounds in 460 games) are a handful;
  * the model's own prediction of it (dps_model.RoundResult.deepest, one play at
    full strength) and of the layers each tower pops (RoundResult.pops), which
    the scheduled pop reads (journal "pop_deltas", towers[4]) can be held to;
  * what leaked (the leak event's bloon groups), the map, lane count, hero,
    the board's towers, so the errors can be cut by any of them;
  * a fold per game (fold_of), so that anything fitted on some games is judged
    on others, never on other rounds of the same game.

Everything is rated with the model as this checkout has it, the way the live
forecast does (forecast.RoundForecast on the main checkout's learned map,
status effects as live). Ratings are cached per variant (settings and the
model's code) under ~/.btd6bot_cache/early_calibration.

Run:  python tools/early_calibration.py rate   [--set M.NAME=VALUE ...] [--workers N] [--affects KIND ...]
      python tools/early_calibration.py report [--set ...]            # AUC tables of the variant
      python tools/early_calibration.py errors [--set ...]            # error analysis by tower kind, map, round, bloon
      python tools/early_calibration.py compare --set ... [--set ...] # variant against the base, per band and fold
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
import os
import sys
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import late_calibration as L  # noqa: E402

CACHE = Path.home() / ".btd6bot_cache" / "early_calibration"
EARLY = (6, 39)                 # the rounds this tool is about
FOLDS = 5                       # games are dealt into this many folds (fold_of)
GUARD_BANDS = ((40, 74), (75, 100))   # later rounds, sampled as late_calibration does, so a fix can be shown not to hurt them
MODES = L.MODES


# -- the dataset -------------------------------------------------------------
def fold_of(journal):
    """The fold (0..FOLDS-1) of a game, from its journal's name: stable as
    games are added, and the same for every round of the game."""
    name = Path(journal).stem
    return int(hashlib.sha1(name.encode()).hexdigest(), 16) % FOLDS


def game_rows(path):
    """[row] of one journal: L.rounds_of's rows plus, for each, the observed
    depth of the round (the next round event's "depth", when that event is
    the next round), the bloon groups of its leak, the pops read of the
    board's towers and the game's fold."""
    ev = L._events(path)
    base = {L._row_key(r): r for r in L.rounds_of(path)}
    rows = []
    for i, e in enumerate(ev):
        if e.get("ev") != "round" or e.get("reset") or not isinstance(e.get("rnd"), int):
            continue
        row = base.get(L._row_key({"journal": str(path), "rnd": e["rnd"]}))
        if row is None:
            continue
        depth, groups, uncovered = None, None, None
        for e2 in ev[i + 1:]:
            if e2.get("ev") == "leak" and groups is None:
                groups, uncovered = e2.get("groups"), e2.get("uncovered")
            elif e2.get("ev") == "round" and not e2.get("reset"):
                if e2.get("rnd") == e["rnd"] + 1:
                    depth = e2.get("depth")
                break
            elif e2.get("ev") == "game_end":
                break
        row = dict(row)
        row.update(depth=depth, groups=groups, uncovered=uncovered, fold=fold_of(path),
                   game=Path(path).stem, setup=bool(e.get("setup")), cash=e.get("cash"),
                   pops={t[0]: t[4] for t in e.get("towers") or [] if len(t) > 4 and t[4] is not None})
        rows.append(row)
    return rows


def dataset(first=EARLY[0], last=EARLY[1]):
    """Every rated round `first`..`last` of every one-life journal, plus the
    late_calibration sample of later rounds (the guard: the same rounds
    late_calibration rates, so a change is measured on rounds it should not
    move too)."""
    rows = [r for p in L.journals() for r in game_rows(p)]
    frozen = L.CACHE / f"sample_all_{400}.json"
    keep = set(json.loads(frozen.read_text())) if frozen.exists() else set()
    out = []
    for r in rows:
        if first <= r["rnd"] <= last or L._row_key(r) in keep:
            out.append(r)
    return out


# -- rating -------------------------------------------------------------------
def _model_version():
    """A fingerprint of the model's code in this checkout (the contents of
    btd6bot/*.py), so a cached rating is never read back under other code."""
    h = hashlib.sha1()
    for f in sorted((ROOT / "btd6bot").glob("*.py")):
        h.update(f.name.encode())
        h.update(f.read_bytes())
    for f in sorted((ROOT / "data" / "game_model").glob("*.json")):
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:10]


RATING_REV = 2      # bumped when the way rows are rated here changes (2: status effects as live per mode)


def variant_key(settings):
    return hashlib.sha1(json.dumps([RATING_REV, _model_version(), sorted(map(str, settings))]).encode()).hexdigest()[:12]


def _rate_game(args):
    """Worker: {row key: {"margin", "deepest", "pops"}} for one game's rows,
    margin by the live forecast, the other two from one play at full strength."""
    rows, settings = args
    L._below_normal()
    import impoppable_builds as IB
    from btd6bot import dps_model as D
    from btd6bot import mapgeom as G
    from btd6bot import maplearn as ML
    from btd6bot.forecast import RoundForecast
    from btd6bot.layout import LAYOUTS
    first = rows[0]
    D.STATUS_RATING = D.live_status_rating(first["mode"])     # as the live bot sets it for the game's mode (runner.py)
    IB.use_live_maps()
    L._apply(settings)
    try:
        m = ML.MapModel.load(first["map"], LAYOUTS["16:10"]["playfield"])
        G.apply(m, G.load(first["map"]))
    except Exception as exc:
        return {L._row_key(r): None for r in rows}, f"{first['map']}: {exc}"
    fc = RoundForecast(first["map"], first["mode"], getattr(m, "sight", None),
                       (getattr(m, "sight_height", None), getattr(m, "ground_height", None)),
                       hero=first["hero"])
    out = {}
    for r in rows:
        towers = [SimpleNamespace(tid=tid, kind=kind, tiers=tuple(int(c) for c in cross.split("-")),
                                  x=x, y=y, placed_round=pr)
                  for tid, kind, cross, x, y, pr in r["board"]]
        try:
            margin = fc.margin(towers, r["rnd"])
            fc._ready()
            stations = fc.stations_in(towers, r["rnd"])
            res = D.simulate_round(stations, fc.mode, r["rnd"], fc.track, strength=1.0) if stations else None
            out[L._row_key(r)] = {"margin": margin,
                                  "deepest": None if res is None else round(res.deepest, 4),
                                  "lives": None if res is None else round(res.lives_lost, 3),
                                  "pops": {} if res is None else {k: round(v, 2) for k, v in res.pops.items()}}
        except Exception as exc:
            out[L._row_key(r)] = None
    return out, None


def rate(rows, settings, workers, only=None):
    """{row key: rating dict or None} for `rows` under `settings`; cached.
    only: a set of row keys to rate (the rest are not asked for)."""
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{variant_key(settings)}.json"
    done = json.loads(path.read_text()) if path.exists() else {}
    todo = defaultdict(list)
    for r in rows:
        k = L._row_key(r)
        if k not in done and (only is None or k in only):
            todo[r["journal"]].append(r)
    if todo:
        from concurrent.futures import ProcessPoolExecutor, as_completed
        jobs = sorted(todo.values(), key=len, reverse=True)
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_rate_game, (g, settings)) for g in jobs]
            for n, f in enumerate(as_completed(futs), 1):
                res, err = f.result()
                done.update(res)
                if err:
                    print("  skipped", err, file=sys.stderr)
                if n % 20 == 0 or n == len(futs):
                    path.write_text(json.dumps(done))
                    print(f"  rated {n}/{len(futs)} games", file=sys.stderr, flush=True)
    return {L._row_key(r): done.get(L._row_key(r)) for r in rows}


def ratings(rows, settings, workers, affects=()):
    """rate(), with --affects: only the rows whose board has one of the kinds
    are rated under `settings`, the rest keep the base ratings (the variant
    cannot change them)."""
    if not (affects and settings):
        return rate(rows, settings, workers)
    base = rate(rows, [], workers)
    hit = [r for r in rows if any(t[1] in affects for t in r["board"])]
    print(f"re-rating the {len(hit)} boards with {list(affects)}", file=sys.stderr, flush=True)
    return {**base, **rate(hit, settings, workers)}


# -- measures ---------------------------------------------------------------
auc = L.auc


def margin_of(rt):
    return None if not rt else rt.get("margin")


def auc_of(rows, rts, lo, hi, mode=None, folds=None):
    """(AUC of margin for held vs leaked, leaked, held) over the rows of
    rounds lo..hi (mode, folds optional)."""
    lk, hd = [], []
    for r in rows:
        if not lo <= r["rnd"] <= hi or (mode and r["mode"] != mode) or (folds is not None and r["fold"] not in folds):
            continue
        m = margin_of(rts.get(L._row_key(r)))
        if m is None:
            continue
        (lk if r["leaked"] else hd).append(m)
    return auc(hd, lk), len(lk), len(hd)


def within_round_auc(rows, rts, lo, hi, mode=None, folds=None):
    """AUC counting only pairs of a leaked and a held round of the same round
    number (and mode): the choice between boards for one round - what an
    opening search makes - with the rounds' own difficulty out of it."""
    conc = pairs = 0.0
    by = defaultdict(lambda: ([], []))
    for r in rows:
        if not lo <= r["rnd"] <= hi or (mode and r["mode"] != mode) or (folds is not None and r["fold"] not in folds):
            continue
        m = margin_of(rts.get(L._row_key(r)))
        if m is None:
            continue
        by[(r["mode"], r["rnd"])][0 if r["leaked"] else 1].append(m)
    for lk, hd in by.values():
        if lk and hd:
            a = auc(hd, lk)
            conc += a * len(lk) * len(hd)
            pairs += len(lk) * len(hd)
    return conc / pairs if pairs else None


def fmt(a):
    return "  -  " if a is None else f"{a:.3f}"


def report(rows, rts, title=""):
    """Print AUC by band and mode, with the held-out folds apart."""
    print(f"== {title}")
    print(f"{'rounds':8s} {'mode':11s} {'leaked':>6s} {'held':>6s} {'AUC':>6s}   per fold AUC")
    for lo, hi in ((6, 10), (6, 20), (21, 39), (6, 39), (40, 74), (75, 100)):
        for mode in (None, "chimps", "impoppable"):
            a, nl, nh = auc_of(rows, rts, lo, hi, mode)
            if not nl:
                continue
            per = [auc_of(rows, rts, lo, hi, mode, {f})[0] for f in range(FOLDS)]
            print(f"{lo:>3d}-{hi:<4d} {mode or 'both':11s} {nl:6d} {nh:6d} {fmt(a):>6s}   "
                  + " ".join(fmt(x) for x in per))


# -- depth ------------------------------------------------------------------
def depth_pairs(rows, rts, lo=EARLY[0], hi=EARLY[1]):
    """[(row, model depth, observed depth)] of the rounds that have both."""
    out = []
    for r in rows:
        rt = rts.get(L._row_key(r))
        if rt and rt.get("deepest") is not None and r.get("depth") is not None and lo <= r["rnd"] <= hi:
            out.append((r, rt["deepest"], r["depth"]))
    return out


def corr(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    return None if sx * sy == 0 else sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy)


def depth_report(rows, rts):
    """Model depth against observed depth: correlation, mean error and the
    rank correlation, overall and by mode."""
    print("== depth: model's deepest pop against the screen watch's deepest bloon (rounds 6-39)")
    for mode in (None, "chimps", "impoppable"):
        pr = [p for p in depth_pairs(rows, rts) if mode is None or p[0]["mode"] == mode]
        if len(pr) < 10:
            continue
        xs, ys = [p[1] for p in pr], [p[2] for p in pr]
        print(f"{mode or 'both':11s} n={len(pr):5d} corr={corr(xs, ys):.3f} mean model {sum(xs) / len(xs):.3f} "
              f"mean observed {sum(ys) / len(ys):.3f}")


# -- fitting credits ------------------------------------------------------------
# Rounds that share a fitted offset. The fit found the first rounds apart from
# the rest and little among the rest (cross-validated AUC 0.829 with rounds
# 6-9 apart, 0.825 with seven bands), so the last band is every later round
# and is the reference the credits are read against.
ROUND_BANDS = ((6, 6), (7, 7), (8, 8), (9, 9), (10, 39))
MIN_KIND_ROWS = 25              # a kind on fewer boards than this is not given a credit of its own


def kind_of(row, tid, kind):
    """The model's name of a board tower: the hero as "hero:<id>"."""
    return f"hero:{row['hero']}" if kind == "hero" else kind


def shares(row, rt, by="pops"):
    """{model kind: share of the board's weight}, the weight of a tower being
    the layers the model has it pop in the round at full strength (by="pops";
    towers of one kind add up) or the cash in it (by="spent")."""
    w = defaultdict(float)
    for tid, kind, *_ in row["board"]:
        k = kind_of(row, tid, kind)
        w[k] += float((rt.get("pops") or {}).get(tid, 0.0)) if by == "pops" else float(row["spent"].get(tid) or 0.0)
    tot = sum(w.values())
    if tot <= 0:
        return {}
    return {k: v / tot for k, v in w.items()}


def band_index(rnd):
    """Index of the round's band in ROUND_BANDS; rounds before the first band's
    start have none. Rounds past the last band count with it (the fit is
    on rounds 6-39; later ones are not fitted)."""
    return next((i for i, (a, b) in enumerate(ROUND_BANDS) if a <= rnd <= b), None)


def design(rows, rts, kinds, by="pops", with_rounds=True):
    """(X, y, w, rows kept): X = [log margin | share per kind | round band
    dummies], y = leaked, w = 1 / (rows with the same map, round and board)."""
    import numpy as np
    keep, X, y = [], [], []
    sig = defaultdict(int)

    def key(r):
        return (r["map"], r["rnd"], tuple(sorted((t[1], t[2]) for t in r["board"])), r["leaked"])
    for r in rows:
        sig[key(r)] += 1
    ki = {k: i for i, k in enumerate(kinds)}
    for r in rows:
        rt = rts.get(L._row_key(r))
        m = margin_of(rt)
        if m is None or band_index(r["rnd"]) is None:
            continue
        f = [math.log(min(max(m, 1 / 16), 16.0))] + [0.0] * len(kinds) + [0.0] * (len(ROUND_BANDS) if with_rounds else 0)
        for k, v in shares(r, rt, by).items():
            if k in ki:
                f[1 + ki[k]] = v
        if with_rounds:
            f[1 + len(kinds) + band_index(r["rnd"])] = 1.0
        keep.append(r)
        X.append(f)
        y.append(1.0 if r["leaked"] else 0.0)
    w = np.array([1.0 / sig[key(r)] for r in keep])
    return np.array(X), np.array(y), w, keep


def logistic(X, y, w, l2, free=1):
    """Ridge logistic fit; the intercept and the first `free` columns (the
    log margin) are not shrunk. Returns the coefficients (intercept first)."""
    import numpy as np
    Xb = np.hstack([np.ones((len(X), 1)), X])
    pen = np.ones(Xb.shape[1]) * l2
    pen[:1 + free] = 1e-6
    beta = np.zeros(Xb.shape[1])
    for _ in range(60):
        p = 1 / (1 + np.exp(-Xb @ beta))
        grad = Xb.T @ (w * (p - y)) + pen * beta
        hess = (Xb * (w * p * (1 - p))[:, None]).T @ Xb + np.diag(pen)
        step = np.linalg.solve(hess, grad)
        beta -= step
        if np.abs(step).max() < 1e-7:
            break
    return beta


def adjusted(beta, X, kinds):
    """Log margin of each row after the fitted credits: log m + sum share x
    gamma (+ the round offset), gamma = coefficient / log-margin slope."""
    import numpy as np
    b = beta[1]
    gamma = beta[2:] / b
    return X[:, 0] + X[:, 1:] @ gamma


def split_of(row, by):
    """Fold of a row: "game" (fold_of) or "map" (a stable hash of the map)."""
    if by == "map":
        return int(hashlib.sha1(row["map"].encode()).hexdigest(), 16) % FOLDS
    return row["fold"]


def cv_fit(rows, rts, kinds, l2, by="pops", split="map", with_rounds=True):
    """Cross-validated AUC of the credited margins: fit on the other folds,
    adjust the held-out fold's margins with that fit, pool. Returns (AUC of
    the credited margins, AUC of the plain margins) over the same rows."""
    import numpy as np
    X, y, w, keep = design(rows, rts, kinds, by, with_rounds)
    f = np.array([split_of(r, split) for r in keep])
    adj = np.zeros(len(keep))
    for k in range(FOLDS):
        tr = f != k
        beta = logistic(X[tr], y[tr], w[tr], l2)
        adj[~tr] = adjusted(beta, X[~tr], kinds)
    plain = X[:, 0]
    lk, hd = y > 0, y == 0
    return auc(list(adj[hd]), list(adj[lk])), auc(list(plain[hd]), list(plain[lk]))


def fit_report(rows, rts, l2=3.0, by="pops", boot=200, seed=7, mode=None):
    """Print the fitted credits per kind with bootstrap intervals (games are
    resampled whole), and the cross-validated AUC of the fit by game and by map."""
    import numpy as np
    sel = [r for r in rows if EARLY[0] <= r["rnd"] <= EARLY[1] and margin_of(rts.get(L._row_key(r)))
           and (mode is None or r["mode"] == mode)]
    count = defaultdict(int)
    for r in sel:
        for k in {kind_of(r, t[0], t[1]) for t in r["board"]}:
            count[k] += 1
    kinds = sorted(k for k, n in count.items() if n >= MIN_KIND_ROWS)
    print(f"== credits fitted on {len(sel)} early rounds, {len(kinds)} kinds, weights by {by}, ridge {l2}")
    for split in ("game", "map"):
        for rounds in (False, True):
            a, base = cv_fit(sel, rts, kinds, l2, by, split, rounds)
            print(f"  held out by {split:4s}, round offsets {'on ' if rounds else 'off'}: AUC {a:.3f} (plain margin {base:.3f})")
    X, y, w, keep = design(sel, rts, kinds, by, True)
    beta = logistic(X, y, w, l2)
    games = sorted({r["game"] for r in keep})
    gi = {g: [i for i, r in enumerate(keep) if r["game"] == g] for g in games}
    rng = np.random.default_rng(seed)
    draws = []
    for _ in range(boot):
        pick = rng.choice(len(games), len(games))
        idx = np.concatenate([gi[games[i]] for i in pick])
        b = logistic(X[idx], y[idx], w[idx], l2)
        draws.append(b[2:] / b[1])
    draws = np.array(draws)
    gamma = beta[2:] / beta[1]
    print(f"log-margin slope {beta[1]:.2f}; credit = exp(gamma): below 1 = the model over-credits the kind")
    print(f"{'kind':16s} {'rounds':>6s} {'credit':>7s}   95% interval")
    for i, k in enumerate(kinds):
        lo, hi = np.percentile(draws[:, i], [2.5, 97.5])
        flag = "  *" if lo > 0 or hi < 0 else ""
        print(f"{k:16s} {count[k]:6d} {math.exp(gamma[i]):7.2f}   {math.exp(lo):5.2f} .. {math.exp(hi):5.2f}{flag}")
    off = len(kinds)
    for j, (a, b) in enumerate(ROUND_BANDS):
        lo, hi = np.percentile(draws[:, off + j], [2.5, 97.5])
        flag = "  *" if lo > 0 or hi < 0 else ""
        print(f"round {a:>2d}-{b:<3d}       {'':6s} {math.exp(gamma[off + j]):7.2f}   {math.exp(lo):5.2f} .. {math.exp(hi):5.2f}{flag}")


# -- credits as model settings ---------------------------------------------------
def fit_credits(rows, rts, l2=1.0, by="pops", boot=100, seed=3, kinds_on=True, supported_only=True):
    """The settings (dps_model.EARLY_KIND_CREDIT, EARLY_ROUND_CREDIT) the first-
    order fit gives, from the CHIMPS early rounds among `rows`.

    The fit leaves the level of the credits open (kind credits enter as a
    share-weighted sum, round offsets as a constant: add one to every kind,
    take it from the offsets), so the level is fixed here: the last round
    band (ROUND_BANDS[-1], rounds 10-39) is the reference and its rounds
    average a credit of 1 - those rounds are rated as before, the first
    rounds and the kinds are rated against them.

    kinds_on False fits the round offsets alone. With supported_only a kind
    keeps its credit only when the bootstrap interval (games resampled whole)
    of its log credit leaves 0; the others stay at 1."""
    import numpy as np
    sel = [r for r in rows if EARLY[0] <= r["rnd"] <= EARLY[1] and r["mode"] == "chimps"
           and margin_of(rts.get(L._row_key(r)))]
    count = defaultdict(int)
    for r in sel:
        for k in {kind_of(r, t[0], t[1]) for t in r["board"]}:
            count[k] += 1
    kinds = sorted(k for k, n in count.items() if n >= MIN_KIND_ROWS) if kinds_on else []
    nk = len(kinds)
    X, y, w, keep = design(sel, rts, kinds, by, True)
    beta = logistic(X, y, w, l2)
    gamma = beta[2:] / beta[1]
    keepk = np.ones(nk, bool)
    if supported_only and nk:
        games = sorted({r["game"] for r in keep})
        gi = {g: [i for i, r in enumerate(keep) if r["game"] == g] for g in games}
        rng = np.random.default_rng(seed)
        draws = []
        for _ in range(boot):
            idx = np.concatenate([gi[games[i]] for i in rng.choice(len(games), len(games))])
            b = logistic(X[idx], y[idx], w[idx], l2)
            draws.append(b[2:2 + nk] / b[1])
        lo, hi = np.percentile(np.array(draws), [2.5, 97.5], axis=0)
        keepk = (lo > 0) | (hi < 0)
    kind_g = np.where(keepk, gamma[:nk], 0.0)
    round_g = gamma[nk:] - gamma[-1]                      # the reference band's offset is 0
    # rounds of the reference band average a credit of 1: take what the kinds give there off the offsets
    in_ref = np.array([band_index(r["rnd"]) == len(ROUND_BANDS) - 1 for r in keep])
    if nk and in_ref.any():
        round_g = round_g - float(np.average(X[in_ref, 1:1 + nk] @ kind_g, weights=w[in_ref]))
    kind_credit = {k: round(math.exp(kind_g[i]), 2) for i, k in enumerate(kinds) if keepk[i]}
    round_credit = {}
    for j, (a, b) in enumerate(ROUND_BANDS):
        if a > EARLY[0] or b < EARLY[1]:                  # the last band is the reference: no entry needed when it is 1
            for rnd in range(a, b + 1):
                round_credit[rnd] = round(math.exp(round_g[j]), 2)
        elif abs(round_g[j]) > 0.005:
            for rnd in range(a, b + 1):
                round_credit[rnd] = round(math.exp(round_g[j]), 2)
    return {"dps_model.EARLY_KIND_CREDIT": kind_credit, "dps_model.EARLY_ROUND_CREDIT": round_credit}


def as_settings(credits):
    """fit_credits' answer as the settings list rate() takes."""
    return [(k, v) for k, v in credits.items() if v]


def credit_cv(rows, base_rts, workers, split="game", l2=1.0, kinds_on=True):
    """Held-out check of the whole procedure: for each fold, fit the credits
    on the CHIMPS rounds of the other folds, rate the fold's early rounds with
    the credits set in the model, and pool. Returns {row key: rating} (rounds
    after EARLY_LAST and the other modes keep the base ratings: the credits
    do not touch them)."""
    out = dict(base_rts)
    for k in range(FOLDS):
        train = [r for r in rows if split_of(r, split) != k]
        test = [r for r in rows if split_of(r, split) == k and r["mode"] == "chimps" and r["rnd"] <= EARLY[1]]
        credits = fit_credits(train, base_rts, l2, kinds_on=kinds_on)
        print(f"fold {k}: kinds {credits['dps_model.EARLY_KIND_CREDIT']} rounds "
              f"{ {r: c for r, c in credits['dps_model.EARLY_ROUND_CREDIT'].items() if r <= 10} }", file=sys.stderr, flush=True)
        out.update(rate(test, as_settings(credits), workers))
    return out


# -- pops: what a tower really popped against what the model has it pop -------------
def pop_intervals(rows, rts):
    """[(game, kind, tid, first round, last round, observed pops, model pops)]:
    for each tower, the pops between two reads of its counter (the journal's
    towers[4], fresh when it changed; the read at a round event counts the
    rounds before it) and what the model has it pop over the same rounds,
    each round rated on its own board at full strength (RoundResult.pops).
    Only stretches over which the tower's crosspath did not change, every
    round of them rated, and the model had the tower pop something."""
    by_game = defaultdict(dict)
    for r in rows:
        by_game[r["game"]][r["rnd"]] = r
    out = []
    for game, byr in by_game.items():
        last = {}
        for rnd in sorted(byr):
            r = byr[rnd]
            for tid, pops in r["pops"].items():
                if tid in last and last[tid][1] != pops:
                    a, before = last[tid]
                    tiers, kinds, model, ok = set(), set(), 0.0, True
                    for k in range(a, rnd):
                        rk = byr.get(k)
                        rt = rts.get(L._row_key(rk)) if rk else None
                        tower = [t for t in rk["board"] if t[0] == tid] if rk else []
                        if not rt or not tower:
                            ok = False
                            break
                        tiers.add(tower[0][2])
                        kinds.add(kind_of(rk, tid, tower[0][1]))
                        model += (rt.get("pops") or {}).get(tid, 0.0)
                    if ok and len(tiers) == 1 and model > 0 and pops > before:
                        out.append((game, kinds.pop(), tid, a, rnd - 1, pops - before, model))
                if tid not in last or last[tid][1] != pops:
                    last[tid] = (rnd, pops)
    return out


def pop_report(rows, rts, boot=400, seed=11):
    """Observed pops over the model's, per tower kind, with a bootstrap
    interval over games (a game's intervals stay together). The ratio is
    sum(observed) / sum(model) over a kind's intervals: long stretches
    weigh more, as they hold more pops."""
    import numpy as np
    iv = pop_intervals(rows, rts)
    print(f"== pops: {len(iv)} counter intervals over {len({i[0] for i in iv})} games (observed / model)")
    rng = np.random.default_rng(seed)
    print(f"{'kind':14s} {'intervals':>9s} {'games':>5s} {'observed':>8s} {'model':>8s} {'ratio':>6s}   95% interval")
    for kind in sorted({i[1] for i in iv}):
        rs = [i for i in iv if i[1] == kind]
        games = sorted({i[0] for i in rs})
        obs, mod = sum(i[5] for i in rs), sum(i[6] for i in rs)
        draws = []
        by = {g: [i for i in rs if i[0] == g] for g in games}
        for _ in range(boot):
            pick = [games[j] for j in rng.choice(len(games), len(games))]
            o = sum(i[5] for g in pick for i in by[g])
            m = sum(i[6] for g in pick for i in by[g])
            draws.append(o / m)
        lo, hi = np.percentile(draws, [2.5, 97.5])
        star = "  *" if (lo > 1 or hi < 1) and len(rs) >= 5 and len(games) >= 3 else ""
        print(f"{kind:14s} {len(rs):9d} {len(games):5d} {obs:8.0f} {mod:8.0f} {obs / mod:6.2f}   {lo:5.2f} .. {hi:5.2f}{star}")


# -- where is the margin wrong? ---------------------------------------------------
def expected_leaks(rows, rts):
    """{row key: the chance the pooled margin-only fit gives a round of that
    margin of leaking}: a logistic fit of leaked on log margin over `rows`
    (no kinds, no rounds), so that groups of rounds can be told apart by how
    many leaks the margin alone would predict for them."""
    import numpy as np
    keep = [r for r in rows if margin_of(rts.get(L._row_key(r))) is not None]
    X = np.array([[math.log(min(max(margin_of(rts[L._row_key(r)]), 1 / 16), 16.0))] for r in keep])
    y = np.array([1.0 if r["leaked"] else 0.0 for r in keep])
    beta = logistic(X, y, np.ones(len(keep)), 1e-3)
    p = 1 / (1 + np.exp(-(beta[0] + beta[1] * X[:, 0])))
    return {L._row_key(r): float(pi) for r, pi in zip(keep, p)}, beta


def group_table(title, rows, rts, exp, key, min_rows=40):
    """Leaked against expected leaks by `key(row)` (None skips the row): where
    the margin alone misses the leaks. z = (leaked - expected) / sqrt(variance)."""
    groups = defaultdict(list)
    for r in rows:
        k = key(r)
        if k is not None and L._row_key(r) in exp:
            groups[k].append(r)
    print(f"-- {title}")
    print(f"{'':24s} {'rounds':>6s} {'leaked':>6s} {'expected':>8s} {'z':>6s} {'AUC':>6s}")
    for k, rs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        if len(rs) < min_rows:
            continue
        e = sum(exp[L._row_key(r)] for r in rs)
        v = sum(exp[L._row_key(r)] * (1 - exp[L._row_key(r)]) for r in rs)
        n = sum(r["leaked"] for r in rs)
        a = auc([margin_of(rts[L._row_key(r)]) for r in rs if not r["leaked"]],
                [margin_of(rts[L._row_key(r)]) for r in rs if r["leaked"]])
        print(f"{str(k):24s} {len(rs):6d} {n:6d} {e:8.1f} {(n - e) / math.sqrt(max(v, 1e-9)):+6.1f} {fmt(a):>6s}")


def bloon_class(groups):
    """What the leaked round was made of, from its leak event's top groups:
    the properties of the largest group ("camo", "lead" ...)."""
    if not groups:
        return None
    top = max(groups, key=lambda g: g.get("share") or 0)
    name = top["bloon"]
    tags = [t for t, on in (("camo", top.get("camo")), ("regrow", top.get("regrow")), ("fortified", top.get("fortified"))) if on]
    return "+".join([name] + tags)


def routes_of(map_name):
    """Number of routes bloons take on a map (its lanes), 0 when unknown."""
    try:
        from btd6bot import dps_model as D
        return len(D.Track(map_name).paths)
    except Exception:
        return 0


def errors(rows, rts):
    """The error analysis of the margin over the early rounds: leaked against
    expected by tower kind, hero, map, number of lanes, round and bloon."""
    early = [r for r in rows if EARLY[0] <= r["rnd"] <= EARLY[1]]
    for mode in MODES:
        sel = [r for r in early if r["mode"] == mode]
        exp, beta = expected_leaks(sel, rts)
        print(f"==== {mode}: margin-only fit P(leak) = sigmoid({beta[0]:.2f} + {beta[1]:.2f} log margin), {len(sel)} rounds")
        group_table("by round", sel, rts, exp, lambda r: f"{r['rnd']:02d}" if r["rnd"] <= 14 else ("15-19" if r["rnd"] < 20 else
                    ("20-29" if r["rnd"] < 30 else "30-39")), min_rows=10)
        group_table("by tower kind on the board", sel, rts, exp, lambda r: None, min_rows=1)
        kinds = defaultdict(list)
        for r in sel:
            for k in {kind_of(r, t[0], t[1]) for t in r["board"]}:
                kinds[k].append(r)
        print("-- by tower kind on the board (a round counts under every kind on it)")
        print(f"{'':24s} {'rounds':>6s} {'leaked':>6s} {'expected':>8s} {'z':>6s}")
        for k, rs in sorted(kinds.items(), key=lambda kv: -len(kv[1])):
            if len(rs) < 40 or not any(r["leaked"] for r in rs):
                continue
            e = sum(exp[L._row_key(r)] for r in rs if L._row_key(r) in exp)
            v = sum(exp[L._row_key(r)] * (1 - exp[L._row_key(r)]) for r in rs if L._row_key(r) in exp)
            n = sum(r["leaked"] for r in rs)
            print(f"{k:24s} {len(rs):6d} {n:6d} {e:8.1f} {(n - e) / math.sqrt(max(v, 1e-9)):+6.1f}")
        group_table("by map", sel, rts, exp, lambda r: r["map"], min_rows=60)
        lanes = {m: routes_of(m) for m in {r["map"] for r in sel}}
        group_table("by number of routes", sel, rts, exp, lambda r: f"{lanes.get(r['map'], 0)} routes", min_rows=40)
        group_table("by towers on the board", sel, rts, exp,
                    lambda r: f"{min(len([t for t in r['board'] if t[1] != 'hero']), 6)} towers", min_rows=40)
        leaked = [r for r in sel if r["leaked"]]
        cls = defaultdict(list)
        for r in leaked:
            cls[bloon_class(r["groups"])].append(margin_of(rts.get(L._row_key(r))))
        print("-- leaked rounds by the largest bloon group of the round")
        for k, v in sorted(cls.items(), key=lambda kv: -len(kv[1])):
            v = sorted(x for x in v if x is not None)
            if v:
                print(f"{str(k):24s} {len(v):6d} leaked, median margin {v[len(v) // 2]:.2f}, rated >= 1: {sum(x >= 1 for x in v)}")


# -- scanning settings ------------------------------------------------------------
def parse_variant(text):
    """"M.A=1;M.B=2" -> [("M.A", 1), ("M.B", 2)] (values are Python literals)."""
    out = []
    for part in text.split(";"):
        if part.strip():
            name, value = part.split("=", 1)
            out.append((name.strip(), ast.literal_eval(value)))
    return out


def scan(rows, variants, workers, scope):
    """One line of AUCs per variant of settings, over the rows in `scope`
    ("chimps_early": the CHIMPS rounds 6-39 only; "all": every row), the
    base variant first."""
    if scope == "chimps_early":
        rows = [r for r in rows if r["mode"] == "chimps" and r["rnd"] <= EARLY[1]]
    print(f"{'variant':60s} {'6-39':>6s} {'6-10':>6s} {'11-39':>6s} {'imp 6-39':>8s} {'40-100':>6s} {'w/in rnd 6-9':>12s} {'w/in 6-39':>9s}  per-fold 6-39")
    for text in [""] + variants:
        settings = parse_variant(text)
        rts = rate(rows, settings, workers)
        cells = [auc_of(rows, rts, 6, 39, "chimps")[0], auc_of(rows, rts, 6, 10, "chimps")[0],
                 auc_of(rows, rts, 11, 39, "chimps")[0], auc_of(rows, rts, 6, 39, "impoppable")[0],
                 auc_of(rows, rts, 40, 100)[0]]
        per = [auc_of(rows, rts, 6, 39, "chimps", {f})[0] for f in range(FOLDS)]
        within = [within_round_auc(rows, rts, 6, 9, "chimps"), within_round_auc(rows, rts, 6, 39, "chimps")]
        print(f"{text or 'base':60s} " + " ".join(f"{fmt(c):>6s}" for c in cells) + f" {fmt(within[0]):>12s} {fmt(within[1]):>9s}  "
              + " ".join(fmt(x) for x in per), flush=True)


# -- comparing two variants ----------------------------------------------------
def compare(rows, base, other, boot=300, seed=5):
    """AUC of `other` against `base` (rating dicts) over the early rounds and
    the later guard rounds: overall, by held-out fold, and a bootstrap
    interval of the difference with whole games resampled. Rows of one game
    stay together; a change is called a gain only when its interval clears 0."""
    import numpy as np
    games = defaultdict(list)
    for r in rows:
        games[r["game"]].append(r)
    names = sorted(games)
    for lo, hi in ((6, 9), (6, 39)):
        w0, w1 = within_round_auc(rows, base, lo, hi, "chimps"), within_round_auc(rows, other, lo, hi, "chimps")
        print(f"within-round AUC, chimps {lo}-{hi}: {fmt(w0)} -> {fmt(w1)}")
    bands = {"6-39 chimps": (6, 39, "chimps"), "6-10 chimps": (6, 10, "chimps"), "11-39 chimps": (11, 39, "chimps"),
             "6-39 impoppable": (6, 39, "impoppable"), "40-100 chimps": (40, 100, "chimps"),
             "40-100 impoppable": (40, 100, "impoppable")}
    print(f"{'rounds':14s} {'base':>6s} {'variant':>7s} {'delta':>7s}   {'95% interval of delta':>22s}   per fold delta")
    rng = np.random.default_rng(seed)
    picks = [rng.choice(len(names), len(names)) for _ in range(boot)]
    for label, (lo, hi, mode) in bands.items():
        a0 = auc_of(rows, base, lo, hi, mode)[0]
        a1 = auc_of(rows, other, lo, hi, mode)[0]
        deltas = []
        for pick in picks:
            sample = [r for i in pick for r in games[names[i]]]
            x0, x1 = auc_of(sample, base, lo, hi, mode)[0], auc_of(sample, other, lo, hi, mode)[0]
            if x0 is not None and x1 is not None:
                deltas.append(x1 - x0)
        ci = np.percentile(deltas, [2.5, 97.5]) if deltas else (float("nan"),) * 2
        per = []
        for f in range(FOLDS):
            f0, f1 = auc_of(rows, base, lo, hi, mode, {f})[0], auc_of(rows, other, lo, hi, mode, {f})[0]
            per.append("  -  " if f0 is None or f1 is None else f"{f1 - f0:+.3f}")
        print(f"{label:14s} {fmt(a0):>6s} {fmt(a1):>7s} {(a1 - a0) if a0 is not None and a1 is not None else float('nan'):+7.3f}"
              f"   {ci[0]:+8.3f} .. {ci[1]:+8.3f}   {' '.join(per)}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("rate", "report", "fit", "pops", "errors", "compare", "credits", "scan"))
    ap.add_argument("--set", action="append", default=[], help="module.NAME=VALUE (Python literal)")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 3))
    ap.add_argument("--affects", action="append", default=[], help="tower kind the variant changes")
    ap.add_argument("--mode", choices=MODES, help="fit: only this mode's rounds (impoppable games have Monkey Knowledge, CHIMPS none)")
    ap.add_argument("--variant", action="append", default=[], help='scan: "M.A=1;M.B=2" (repeatable)')
    ap.add_argument("--scope", choices=("chimps_early", "all"), default="chimps_early", help="scan: the rows rated")
    ap.add_argument("--no-kinds", action="store_true", help="credits: fit the round offsets alone")
    ap.add_argument("--l2", type=float, default=3.0, help="fit: ridge on the credits")
    ap.add_argument("--base-set", action="append", default=[], help="compare: settings of the reference variant")
    args = ap.parse_args(argv)
    settings = []
    for s in args.set:
        name, value = s.split("=", 1)
        settings.append((name, ast.literal_eval(value)))
    rows = dataset()
    if args.cmd == "scan":
        scan(rows, args.variant, args.workers, args.scope)
        return
    print(f"{len(rows)} rounds in {len({r['journal'] for r in rows})} games; variant {variant_key(settings)} {settings}",
          file=sys.stderr, flush=True)
    rts = ratings(rows, settings, args.workers, args.affects)
    if args.cmd == "rate":
        return
    if args.cmd == "fit":
        fit_report(rows, rts, l2=args.l2, mode=args.mode)
        return
    if args.cmd == "credits":
        # the fitted credits, checked on held-out folds (game, then map), then fitted on everything
        kinds_on = not args.no_kinds
        for split in ("game", "map"):
            cv = credit_cv(rows, rts, args.workers, split, args.l2, kinds_on)
            print(f"== credits fitted on {FOLDS - 1} folds by {split}, rated on the fifth (CHIMPS rounds):", flush=True)
            compare(rows, rts, cv)
        credits = fit_credits(rows, rts, args.l2, kinds_on=kinds_on)
        print("== fitted on all games:", json.dumps(credits), flush=True)
        final = rate([r for r in rows if r["mode"] == "chimps" and r["rnd"] <= EARLY[1]], as_settings(credits), args.workers)
        compare(rows, rts, {**rts, **{k: v for k, v in final.items() if v}})
        return
    if args.cmd == "errors":
        errors(rows, rts)
        return
    if args.cmd == "compare":
        base_settings = [(n, ast.literal_eval(v)) for n, v in (x.split("=", 1) for x in args.base_set)]
        compare(rows, ratings(rows, base_settings, args.workers, args.affects), rts)
        return
    if args.cmd == "pops":
        pop_report(rows, rts)
        return
    report(rows, rts, f"variant {settings or 'base'}")
    depth_report(rows, rts)


if __name__ == "__main__":
    main()
