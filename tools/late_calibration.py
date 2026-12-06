"""How well does the damage model separate the rounds one-life games held from
the rounds they lost - by mode and by round band, late rounds above all?

Every Impoppable and CHIMPS journal (the main checkout's logs/journal and the
loss cases' journal.jsonl in ~/.btd6bot_cache/losses, one copy of each game)
gives, per round event, the board standing as the round started (the round
event's crosspaths, the place events' spots and rounds) and whether the round
leaked (the next event is a leak, or the game ended in defeat; as
tools/opening_rule.journal_rounds). Each board is re-rated with the model as it
is in this checkout, the way the live forecast rates it (forecast.RoundForecast
on the main checkout's learned map, status effects as live), so a model change
can be measured on the same rounds before and after.

Report, per mode and round band (6-39, 40-74, 75+): rounds leaked / held, the
AUC of the margin (the chance a held round rates above a leaked one), the leak
rate of rounds rated at or above 1.0 and 1.5, and how many held rounds rate
under 1. Held rounds are sampled (a fixed seed) so a run takes minutes per
variant, not hours; every leaked round is kept.

--kinds: which tower kinds' share of the board's spend makes a round leak more
than its margin says - a logistic fit of leaked on log(margin) and the kinds'
shares, late rounds only; a positive coefficient is a kind the model credits
more than it delivers.

Variants: --set dps_model.NAME=VALUE (repeatable) switches a model setting
before rating (e.g. --set dps_model.PURSUIT_RATING=True); results are cached
per variant under ~/.btd6bot_cache/calibration, so a variant re-rates only once.

Run: python tools/late_calibration.py [--set M.NAME=VALUE ...] [--affects KIND ...] [--workers N]
     [--kinds] [--held-per-band N] [--bands late|all]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

MODES = ("impoppable", "chimps")
BANDS = ((6, 39), (40, 74), (75, 100))
CACHE = Path.home() / ".btd6bot_cache" / "calibration"
SEED = 1206


def _main_checkout() -> Path:
    """The main checkout (where the live bot writes its journals)."""
    try:
        common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
        return Path(common).parent
    except (OSError, subprocess.CalledProcessError):
        return ROOT


def band_of(rnd):
    """The round band (first, last) `rnd` falls in, or None."""
    return next((b for b in BANDS if b[0] <= rnd <= b[1]), None)


def _events(path):
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def journals():
    """[path] of every one-life journal, one copy per game (a loss case's
    journal is the same game as the live journal of the same start)."""
    paths = sorted((_main_checkout() / "logs" / "journal").glob("*.jsonl"))
    paths += sorted((Path.home() / ".btd6bot_cache" / "losses").glob("*/journal.jsonl"))
    seen, out = set(), []
    for p in paths:
        try:
            with open(p, encoding="utf-8") as f:
                start = json.loads(f.readline())
        except (OSError, ValueError):
            continue
        if start.get("ev") != "game_start" or start.get("mode") not in MODES:
            continue
        key = (start["mode"], start.get("map"), int(start.get("t", 0)))
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def rounds_of(path):
    """[row] for every round of one journal with a known outcome: the game's
    map, mode, hero, the round, the live margin logged, whether it leaked, and
    the board (tid, kind, crosspath, x, y, placement round)."""
    ev = _events(path)
    start = ev[0]
    placed = {}                     # tid -> (x, y, round), the latest placement
    rows = []
    for i, e in enumerate(ev):
        if e.get("ev") == "place" and e.get("tid"):
            placed[e["tid"]] = (e.get("x"), e.get("y"), e.get("rnd"))
            continue
        if e.get("ev") != "round" or e.get("reset") or not isinstance(e.get("rnd"), int):
            continue
        leaked = None
        for e2 in ev[i + 1:]:
            if e2.get("ev") == "leak":
                leaked = True
            elif e2.get("ev") == "round":
                leaked = False
            elif e2.get("ev") == "game_end":
                leaked = e2.get("outcome") == "defeat"
            else:
                continue
            break
        if leaked is None:
            continue
        board = []
        for tid, kind, cross, *_ in e.get("towers") or []:
            if tid not in placed or placed[tid][0] is None:
                continue
            x, y, r = placed[tid]
            board.append((tid, kind, cross, x, y, r))
        if not board:
            continue
        rows.append({"journal": str(path), "map": start["map"], "mode": start["mode"],
                     "hero": start.get("hero"), "rnd": e["rnd"], "live": e.get("margin"),
                     "leaked": leaked, "board": board,
                     "spent": {t[0]: t[3] for t in e.get("towers") or [] if len(t) > 3}})
    return rows


def sample(rows, held_per_band, bands):
    """Every leaked row and up to `held_per_band` held rows per (mode, band)."""
    rng = random.Random(SEED)
    keep = [r for r in rows if r["leaked"] and band_of(r["rnd"]) in bands]
    by = defaultdict(list)
    for r in rows:
        if not r["leaked"] and band_of(r["rnd"]) in bands:
            by[(r["mode"], band_of(r["rnd"]))].append(r)
    for group in by.values():
        rng.shuffle(group)
        keep += group[:held_per_band]
    return keep


def _code_version():
    """The committed tree of btd6bot/ (git), so ratings cached under one
    model are never read back under another; with uncommitted changes in
    btd6bot/ the cache is not trusted at all (a fresh key every run)."""
    try:
        tree = subprocess.run(["git", "rev-parse", "HEAD:btd6bot"], cwd=ROOT, capture_output=True,
                              text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "btd6bot"], cwd=ROOT, capture_output=True,
                               text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return tree[:10] + (f"-dirty{random.random():.6f}" if dirty else "")


def _variant_key(settings):
    """The cache file name of a variant: the model's code version and the settings."""
    return hashlib.sha1(json.dumps([_code_version(), sorted(settings)]).encode()).hexdigest()[:12]


def _row_key(r):
    return f"{Path(r['journal']).parent.name}/{Path(r['journal']).stem}#{r['rnd']}"


def _apply(settings):
    """Set module attributes: [("dps_model.NAME", value)]."""
    import importlib
    for name, value in settings:
        mod, attr = name.rsplit(".", 1)
        setattr(importlib.import_module(f"btd6bot.{mod}"), attr, value)


def _below_normal():
    """Run this process at below-normal CPU priority (Windows): the live bot
    and the game come first, as in tools/check.py."""
    if os.name == "nt":
        import ctypes
        BELOW_NORMAL_PRIORITY_CLASS = 0x4000
        kernel = ctypes.windll.kernel32
        kernel.SetPriorityClass(kernel.GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS)


def _rate_game(args):
    """Worker: the margins of one game's rows {row key: margin or None}."""
    rows, settings = args
    _below_normal()
    import impoppable_builds as IB
    from btd6bot import dps_model as D
    from btd6bot import mapgeom as G
    from btd6bot import maplearn as ML
    from btd6bot.forecast import RoundForecast
    from btd6bot.layout import LAYOUTS
    D.STATUS_RATING = D.LIVE_STATUS_RATING
    IB.use_live_maps()
    _apply(settings)
    first = rows[0]
    try:
        m = ML.MapModel.load(first["map"], LAYOUTS["16:10"]["playfield"])
        G.apply(m, G.load(first["map"]))
    except Exception as exc:                    # a map without a learned model or geometry
        return {_row_key(r): None for r in rows}, f"{first['map']}: {exc}"
    fc = RoundForecast(first["map"], first["mode"], getattr(m, "sight", None),
                       (getattr(m, "sight_height", None), getattr(m, "ground_height", None)),
                       hero=first["hero"])
    out = {}
    for r in rows:
        towers = [SimpleNamespace(tid=tid, kind=kind, tiers=tuple(int(c) for c in cross.split("-")),
                                  x=x, y=y, placed_round=pr)
                  for tid, kind, cross, x, y, pr in r["board"]]
        try:
            out[_row_key(r)] = fc.margin(towers, r["rnd"])
        except Exception as exc:
            out[_row_key(r)] = None
    return out, None


def rate(rows, settings, workers):
    """{row key: margin} for `rows` under `settings`, from the cache where
    rated before; the rest rated game by game in `workers` processes."""
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{_variant_key(settings)}.json"
    done = json.loads(path.read_text()) if path.exists() else {}
    todo = defaultdict(list)
    for r in rows:
        if _row_key(r) not in done:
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
                if n % 10 == 0 or n == len(futs):
                    path.write_text(json.dumps(done))
                    print(f"  rated {n}/{len(futs)} games", file=sys.stderr, flush=True)
    return {k: done.get(k) for k in map(_row_key, rows)}


def auc(held, leaked):
    """P(a held round rates above a leaked one), ties half."""
    if not held or not leaked:
        return None
    hs = sorted(held)
    import bisect
    total = 0.0
    for x in leaked:
        lo, hi = bisect.bisect_left(hs, x), bisect.bisect_right(hs, x)
        total += (len(hs) - hi) + 0.5 * (hi - lo)
    return total / (len(hs) * len(leaked))


def table(rows, margins, held_total):
    """Lines of the calibration table. held_total: {(mode, band): held rounds
    in all the journals} - leak rates are weighted back to the whole by it."""
    lines = [f"{'mode':11s} {'rounds':7s} {'leaked':>6s} {'held':>5s} {'AUC':>5s}  "
             f"{'leak rate >=1.0':>15s} {'>=1.5':>7s}  {'held <1':>7s}  {'leaked >=1':>10s}"]
    for mode in MODES + ("both",):
        for band in BANDS:
            sel = [r for r in rows if band_of(r["rnd"]) == band and (mode == "both" or r["mode"] == mode)
                   and margins.get(_row_key(r)) is not None]
            lk = [margins[_row_key(r)] for r in sel if r["leaked"]]
            hd = [margins[_row_key(r)] for r in sel if not r["leaked"]]
            if not sel:
                continue
            tot = sum(v for (m, b), v in held_total.items() if b == band and (mode == "both" or m == mode))
            w = tot / max(len(hd), 1)           # each sampled held round stands for w rounds

            def rate_at(t):
                lo, ho = sum(x >= t for x in lk), sum(x >= t for x in hd) * w
                return f"{100 * lo / (lo + ho):5.1f}%" if lo + ho else "   - "
            a = auc(hd, lk)
            lines.append(f"{mode:11s} {band[0]:>2d}-{band[1]:<4d} {len(lk):6d} {len(hd):5d} "
                         f"{'  -  ' if a is None else f'{a:.3f}'}  {rate_at(1.0):>15s} {rate_at(1.5):>7s}  "
                         f"{(100 * sum(x < 1 for x in hd) / len(hd)) if hd else 0:6.1f}%  "
                         f"{sum(x >= 1 for x in lk):4d}/{len(lk):<4d}")
    return lines


def kind_fit(rows, margins, first_round=75):
    """[(kind, coefficient, rounds with it, leaked with it)] of a logistic fit
    of leaked on log(margin) and each kind's share of the board's spend, over
    the rated rounds from `first_round`; sorted by coefficient, highest (most
    over-credited) first."""
    import numpy as np
    sel = [r for r in rows if r["rnd"] >= first_round and margins.get(_row_key(r))]
    kinds = sorted({k for r in sel for _, k, *_ in r["board"] if k != "hero"})
    X, y = [], []
    for r in sel:
        spent = defaultdict(float)
        for tid, kind, *_ in r["board"]:
            if kind != "hero":
                spent[kind] += float(r["spent"].get(tid) or 0.0)
        total = sum(spent.values()) or 1.0
        X.append([math.log(max(margins[_row_key(r)], 1e-3))] + [spent[k] / total for k in kinds])
        y.append(1.0 if r["leaked"] else 0.0)
    X = np.array(X)
    y = np.array(y)
    Xb = np.hstack([np.ones((len(X), 1)), X])
    w = np.zeros(Xb.shape[1])
    for _ in range(500):                        # Newton steps with a little ridge
        p = 1 / (1 + np.exp(-Xb @ w))
        grad = Xb.T @ (p - y) + 0.5 * w
        hess = (Xb * (p * (1 - p))[:, None]).T @ Xb + 0.5 * np.eye(len(w))
        step = np.linalg.solve(hess, grad)
        w -= step
        if np.abs(step).max() < 1e-6:
            break
    out = []
    for i, k in enumerate(kinds):
        has = X[:, 1 + i] > 0.05
        out.append((k, float(w[2 + i]), int(has.sum()), int((has & (y > 0)).sum())))
    out.sort(key=lambda t: -t[1])
    return float(w[1]), out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--set", action="append", default=[], help="module.NAME=VALUE (Python literal)")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 4))
    ap.add_argument("--held-per-band", type=int, default=400)
    ap.add_argument("--bands", choices=("late", "all"), default="all")
    ap.add_argument("--kinds", action="store_true")
    ap.add_argument("--resample", action="store_true", help="draw a new sample of rounds (see the sample file)")
    ap.add_argument("--affects", action="append", default=[],
                    help="a tower kind the variant changes: only boards with one are re-rated, the rest "
                         "keep the base ratings (identical by construction)")
    args = ap.parse_args(argv)
    import ast
    settings = []
    for s in args.set:
        name, value = s.split("=", 1)
        settings.append((name, ast.literal_eval(value)))
    bands = BANDS[-1:] if args.bands == "late" else BANDS
    rows = [r for p in journals() for r in rounds_of(p)]
    held_total = defaultdict(int)
    for r in rows:
        if not r["leaked"] and band_of(r["rnd"]):
            held_total[(r["mode"], band_of(r["rnd"]))] += 1
    # The live bot keeps writing journals: the rounds rated are frozen in a
    # sample file on the first run, so every variant is measured on the same
    # rounds (--resample starts a new one).
    frozen = CACHE / f"sample_{args.bands}_{args.held_per_band}.json"
    if frozen.exists() and not args.resample:
        keys = set(json.loads(frozen.read_text()))
        picked = [r for r in rows if _row_key(r) in keys]
    else:
        picked = sample(rows, args.held_per_band, bands)
        CACHE.mkdir(parents=True, exist_ok=True)
        frozen.write_text(json.dumps(sorted(_row_key(r) for r in picked)))
    print(f"{len(rows)} rounds in {len({r['journal'] for r in rows})} games; rating {len(picked)} "
          f"({sum(r['leaked'] for r in picked)} leaked), variant {_variant_key(settings)} {settings}",
          file=sys.stderr, flush=True)
    if args.affects and settings:
        hit = [r for r in picked if any(t[1] in args.affects for t in r["board"])]
        print(f"re-rating the {len(hit)} boards with {args.affects}; the rest from the base",
              file=sys.stderr, flush=True)
        margins = {**rate(picked, [], args.workers), **rate(hit, settings, args.workers)}
    else:
        margins = rate(picked, settings, args.workers)
    print("\n".join(table(picked, margins, held_total)))
    if args.kinds:
        slope, fit = kind_fit(picked, margins)
        print(f"\nlate rounds: log(margin) coefficient {slope:.2f} (negative: a higher margin leaks less)")
        print(f"{'kind':12s} {'coef':>6s} {'rounds':>6s} {'leaked':>6s}  (share of spend > 5%)")
        for k, c, n, nl in fit:
            print(f"{k:12s} {c:6.2f} {n:6d} {nl:6d}")


if __name__ == "__main__":
    main()
