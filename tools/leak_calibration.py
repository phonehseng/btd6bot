"""How often does a round the damage model rates safe really leak - in every
journal, every mode, split every way that might show where the model is
optimistic?

tools/late_calibration.py and tools/early_calibration.py measure the margin's
ranking (AUC) on the one-life modes. This tool asks the plainer question the
bot lives by: of the rounds rated at or above 1.0 ("safe"), how many leaked?
It takes every journal in the main checkout's logs/journal (every mode but
Apopalypse, whose rounds are random, and Sandbox), rebuilds the board standing
as each round started (late_calibration.rounds_of: the round event's towers,
the place events' spots) and rates it with the model as this checkout has it,
the way the live forecast does (early_calibration's worker: the learned map,
status effects as live for the mode). Each rating is paired with the live
result: held, or leaked and which bloon groups the leak event named.

Report: P(leak | rating bucket) overall, and the leak rate of rounds rated
>= 1.0 split by tower kind present on the board, round type (blimp, ceramic
burst, camo, lead, fortified, plain), map, mode and the map's lane count
(scenarios the round is played in: the margin is the worst lane's, so a
many-lane map shows whether one weak lane is rated right).

Ratings are cached per model version (early_calibration.variant_key) under
~/.btd6bot_cache/leak_calibration.

Run:  python tools/leak_calibration.py rate   [--workers N] [--set M.NAME=VALUE ...]
      python tools/leak_calibration.py report [--set ...] [--min N]
"""
from __future__ import annotations

import argparse
import ast
import json
import sys
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import early_calibration as E  # noqa: E402
import late_calibration as L  # noqa: E402

CACHE = Path.home() / ".btd6bot_cache" / "leak_calibration"
SKIP_MODES = ("apopalypse", "sandbox")
BUCKETS = (0.0, 0.5, 0.8, 1.0, 1.25, 1.5, 2.0, 3.0, 5.0, 1e9)
SAFE = 1.0                      # the rating the bot treats as a held round
CERAMIC_BURST = 30              # ceramics in a round that make it a "ceramic burst" round
BLIMPS = ("moab", "bfb", "zomg", "ddt", "bad")


# -- the dataset -------------------------------------------------------------
def journals():
    """[path] of every journal in the main checkout but the SKIP_MODES ones."""
    out = []
    for p in sorted((L._main_checkout() / "logs" / "journal").glob("*.jsonl")):
        try:
            with open(p, encoding="utf-8") as f:
                start = json.loads(f.readline())
        except (OSError, ValueError):
            continue
        if start.get("ev") == "game_start" and start.get("mode") not in SKIP_MODES:
            out.append(p)
    return out


def leak_groups(path):
    """{round: [bloon ids of the leak event's groups]} of one journal."""
    out = {}
    for e in L._events(path):
        if e.get("ev") == "leak" and isinstance(e.get("rnd"), int) and e["rnd"] not in out:
            out[e["rnd"]] = sorted({g.get("bloon") for g in e.get("groups") or () if g.get("bloon")})
    return out


def dataset():
    """Every rated-able round of every journal (late_calibration.rounds_of
    rows), each with the leak's bloons when it leaked."""
    rows = []
    for p in journals():
        where = leak_groups(p)
        for r in L.rounds_of(p):
            r["where"] = where.get(r["rnd"], [])
            rows.append(r)
    return rows


def round_types(mode, rnd):
    """The kinds of threat in round `rnd` of the mode's round set: a subset of
    blimp, ceramic burst, camo, lead, fortified; ("plain",) when none."""
    from btd6bot import dps_model as D
    set_name = "abr" if mode == "abr" else "standard"
    try:
        groups = D._round_groups(set_name, rnd)
    except Exception:
        return ("unknown",)
    kinds = set()
    ceramics = 0
    for g in groups:
        b = g["bloon"]
        if b in BLIMPS:
            kinds.add("blimp")
        if b == "ceramic":
            ceramics += g["count"]
        if b == "lead":
            kinds.add("lead")
        if g.get("camo"):
            kinds.add("camo")
        if g.get("fortified"):
            kinds.add("fortified")
    if ceramics >= CERAMIC_BURST:
        kinds.add("ceramic burst")
    return tuple(sorted(kinds)) or ("plain",)


# -- rating ------------------------------------------------------------------
def _rate_game(args):
    """Worker: {row key: {"margin", "lanes"} or None} for one game's rows."""
    rows, settings = args
    L._below_normal()
    import impoppable_builds as IB
    from btd6bot import dps_model as D
    from btd6bot import mapgeom as G
    from btd6bot import maplearn as ML
    from btd6bot.forecast import RoundForecast
    from btd6bot.layout import LAYOUTS
    first = rows[0]
    D.STATUS_RATING = D.live_status_rating(first["mode"])
    IB.use_live_maps()
    L._apply(settings)
    try:
        m = ML.MapModel.load(first["map"], LAYOUTS["16:10"]["playfield"])
        G.apply(m, G.load(first["map"]))
        fc = RoundForecast(first["map"], first["mode"], getattr(m, "sight", None),
                           (getattr(m, "sight_height", None), getattr(m, "ground_height", None)),
                           hero=first["hero"])
    except Exception as exc:
        return {L._row_key(r): None for r in rows}, f"{first['map']}: {exc}"
    out = {}
    for r in rows:
        towers = [SimpleNamespace(tid=tid, kind=kind, tiers=tuple(int(c) for c in cross.split("-")),
                                  x=x, y=y, placed_round=pr)
                  for tid, kind, cross, x, y, pr in r["board"]]
        try:
            margin = fc.margin(towers, r["rnd"])
            lanes = len(fc.track.scenarios_in(r["rnd"])) if fc._ready() else None
            out[L._row_key(r)] = {"margin": margin, "lanes": lanes}
        except Exception:
            out[L._row_key(r)] = None
    return out, None


def rate(rows, settings, workers):
    """{row key: rating} for `rows`, cached per model version and settings."""
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{E.variant_key(settings)}.json"
    done = json.loads(path.read_text()) if path.exists() else {}
    todo = defaultdict(list)
    for r in rows:
        if L._row_key(r) not in done:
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
                if n % 25 == 0 or n == len(futs):
                    path.write_text(json.dumps(done))
                    print(f"  rated {n}/{len(futs)} games", file=sys.stderr, flush=True)
    return {L._row_key(r): done.get(L._row_key(r)) for r in rows}


# -- report ------------------------------------------------------------------
def rated(rows, rts):
    """[(row, margin, lanes)] of the rows with a rating."""
    out = []
    for r in rows:
        rt = rts.get(L._row_key(r))
        if rt and rt.get("margin") is not None:
            out.append((r, rt["margin"], rt.get("lanes")))
    return out


def bucket_table(items):
    """Lines: P(leak) per rating bucket."""
    lines = [f"{'rating':>12s} {'rounds':>7s} {'leaked':>7s} {'P(leak)':>8s}"]
    for lo, hi in zip(BUCKETS, BUCKETS[1:]):
        sel = [r for r, m, _ in items if lo <= m < hi]
        if sel:
            lk = sum(r["leaked"] for r in sel)
            lines.append(f"{lo:5.2f}-{min(hi, 99):<6.2f} {len(sel):7d} {lk:7d} {100 * lk / len(sel):7.2f}%")
    return lines


def safe_split(items, key, min_n):
    """Lines: leak rate of rounds rated >= SAFE, per value of key(row, lanes)
    (a list of values: a row counts under each), sorted by leaks, worst first."""
    by = defaultdict(lambda: [0, 0])
    for r, m, lanes in items:
        if m < SAFE:
            continue
        for k in key(r, lanes):
            by[k][0] += 1
            by[k][1] += r["leaked"]
    lines = []
    for k, (n, lk) in sorted(by.items(), key=lambda kv: (-kv[1][1], -kv[1][0])):
        if n >= min_n:
            lines.append(f"  {str(k):28s} {n:6d} rounds, {lk:4d} leaked = {100 * lk / n:5.2f}%")
    return lines


def report(rows, rts, min_n):
    items = rated(rows, rts)
    safe = [(r, m) for r, m, _ in items if m >= SAFE]
    lk = sum(r["leaked"] for r, _ in safe)
    print(f"{len(items)} rated rounds of {len({r['journal'] for r in rows})} games; "
          f"rated >= {SAFE}: {len(safe)}, leaked {lk} = {100 * lk / max(len(safe), 1):.2f}%")
    print("\n".join(bucket_table(items)))
    splits = {
        "tower kind present": lambda r, _: sorted({t[1] for t in r["board"]}),
        "round type": lambda r, _: round_types(r["mode"], r["rnd"]),
        "mode": lambda r, _: [r["mode"]],
        "lanes (scenarios)": lambda r, lanes: [lanes],
        "round band": lambda r, _: [f"{(r['rnd'] - 1) // 10 * 10 + 1}-{(r['rnd'] - 1) // 10 * 10 + 10}"],
        "map": lambda r, _: [r["map"]],
        "leaked bloon (leaks only)": lambda r, _: r["where"] or ["?"],
    }
    for name, key in splits.items():
        print(f"\nrated >= {SAFE}, by {name}:")
        print("\n".join(safe_split(items, key, min_n)))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=("rate", "report"))
    ap.add_argument("--set", action="append", default=[], help="M.NAME=VALUE model setting")
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--min", type=int, default=40, help="smallest group reported in a split")
    args = ap.parse_args()
    settings = [(k, ast.literal_eval(v)) for k, v in (s.split("=", 1) for s in args.set)]
    rows = dataset()
    rts = rate(rows, settings, args.workers)
    if args.command == "report":
        report(rows, rts, args.min)


if __name__ == "__main__":
    main()
