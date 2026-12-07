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


def variant_key(settings):
    return hashlib.sha1(json.dumps([_model_version(), sorted(map(str, settings))]).encode()).hexdigest()[:12]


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
    D.STATUS_RATING = D.LIVE_STATUS_RATING
    IB.use_live_maps()
    L._apply(settings)
    first = rows[0]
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


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("rate", "report", "errors", "compare"))
    ap.add_argument("--set", action="append", default=[], help="module.NAME=VALUE (Python literal)")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 3))
    ap.add_argument("--affects", action="append", default=[], help="tower kind the variant changes")
    args = ap.parse_args(argv)
    settings = []
    for s in args.set:
        name, value = s.split("=", 1)
        settings.append((name, ast.literal_eval(value)))
    rows = dataset()
    print(f"{len(rows)} rounds in {len({r['journal'] for r in rows})} games; variant {variant_key(settings)} {settings}",
          file=sys.stderr, flush=True)
    rts = ratings(rows, settings, args.workers, args.affects)
    if args.cmd == "rate":
        return
    report(rows, rts, f"variant {settings or 'base'}")
    depth_report(rows, rts)


if __name__ == "__main__":
    main()
