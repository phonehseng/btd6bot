"""Write data/model_ceiling.json's Impoppable entries from each map's own build, replayed.

Why
---
planner.ceiling_cap caps a (map, mode) whose model ceiling is under
CEILING_PLAYABLE, whatever build plays it. The Impoppable ceilings were set
by hand from the general builds' losses (most at 0.06: "no build the model
believes in"), so the map builds written since 2026-12-06 for those maps sat
at p ~0.01 and were rarely picked, although their own replays rate far
higher. This tool measures each map's own Impoppable build
(strategies/maps/<map>_impoppable.yaml) the way the executor buys it
(tools/impoppable_builds.rate: optimize_builds.replay_plan with Double Cash,
the live map file's refusals, live sight, status effects on) and writes its
worst round as that map's ceiling.

Rounds before FIRST_ROUND are left out of the worst: the replay counts
neither the shop's free dart (Bonus Monkey knowledge; Mesa's round 6 reads
0.06 for it) nor what the hero does before its level 3, and the openings
copied from live games (tools/impoppable_builds.py opening) held those
rounds in the games they come from while the model rated them as low. The
late margins are relative evidence (on 85 Impoppable journals the model
separated held from lost late rounds with AUC ~0.64), which is why the
ceiling only moves the planner's cap band and never lets a map play above
CEILING_P_CAP before a win.

Usage:
    python tools/map_ceilings.py                 # every map build, write the file
    python tools/map_ceilings.py Mesa Quad       # only these maps
    python tools/map_ceilings.py --dry-run       # print, write nothing
    python tools/map_ceilings.py --jobs 3        # maps rated side by side
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

MODE = "impoppable"
CEILING_FILE = ROOT / "data" / "model_ceiling.json"
FIRST_ROUND = 21          # rounds 6-20 are not counted (see the module text)


def map_builds(maps=None):
    """{map display name: build file} of the Impoppable map builds."""
    out = {}
    for f in sorted((ROOT / "strategies" / "maps").glob(f"*_{MODE}.yaml")):
        d = yaml.safe_load(f.read_text(encoding="utf-8"))
        if MODE in (d.get("modes") or ()) and (not maps or d["map"] in maps):
            out[d["map"]] = f
    return out


def measure(path):
    """(map, worst margin from FIRST_ROUND on, the round it is at) of one build."""
    import impoppable_builds as IB
    from btd6bot import dps_model as D
    import optimize_builds as O
    O.lower_priority()
    IB.use_live_maps()
    D.STATUS_RATING = True
    build = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    margins = IB.rate(build, rounds=set(range(FIRST_ROUND, 101)))
    worst = min(margins, key=margins.get)
    return build["map"], round(margins[worst], 2), worst


def merged(ceilings, results):
    """{key: ceiling} after the measurements. A map whose Impoppable ceiling
    is on record keeps the higher of the two: the file holds the best margin
    any build reached. A map with none on record gets none, because there
    the planner does not cap the mode at all, and a number under
    CEILING_PLAYABLE would start capping it (Last Resort's build measures
    0.10 at round 100)."""
    out = dict(ceilings)
    for map_name, worst, _ in results:
        key = f"{map_name}|{MODE}"
        if key in out:
            out[key] = max(out[key], worst)
    return out


def write(results):
    """Put the measured ceilings into data/model_ceiling.json (merged; other keys kept)."""
    data = json.loads(CEILING_FILE.read_text(encoding="utf-8"))
    data["ceilings"] = merged(data["ceilings"], results)
    CEILING_FILE.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("maps", nargs="*")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--jobs", type=int, default=2)
    args = ap.parse_args()
    builds = map_builds(set(args.maps) or None)
    with ProcessPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        results = list(pool.map(measure, [str(p) for p in builds.values()]))
    old = json.loads(CEILING_FILE.read_text(encoding="utf-8"))["ceilings"]
    for map_name, worst, rnd in results:
        print(f"{map_name:20s} {old.get(f'{map_name}|{MODE}')} -> {worst} (round {rnd})", flush=True)
    if not args.dry_run:
        write(results)


if __name__ == "__main__":
    main()
