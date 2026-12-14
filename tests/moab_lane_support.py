"""Shared helpers for the MOAB-lane tests: rate a board lane by lane.

A lone MOAB takes one lane whole (dps_model._undivided), so a board strong on
one lane can hide a weak other lane behind a round margin. These helpers
rebuild a board - from a build's plan as the executor buys it, or from a
game's journal - and rate a round once per lane the round's blimps can take,
with leave-one-out credit per tower so a test can say which towers the
model counts on each lane.

Used by tests/test_moab_lane_answers_1212_offline.py,
tests/test_darkdungeons_impoppable_r40_moab_lanes_offline.py and
tests/test_darkdungeons_impoppable_r40_spikes_1214_offline.py."""
import json
import logging
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import impoppable_builds as IB  # noqa: E402
import optimize_builds as O     # noqa: E402
from btd6bot import dps_model as D  # noqa: E402

JOURNALS = ROOT / "logs" / "journal"
BLIMPS = {bid for bid, b in json.loads((ROOT / "data" / "game_model" / "bloons.json").read_text(encoding="utf-8"))
          .items() if b.get("moab_class")}

logging.disable(logging.WARNING)


def load_build(path):
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def setup(map_name, mode="impoppable"):
    """The map's geometry with the live map file's refusals and the live
    forecast's sight (heights and all)."""
    IB.use_live_maps()
    s = O.MapSetup(map_name, mode)
    s.use_live_sight()
    return s


def replayed_board(build, rnd):
    """({tower id: (kind, at, tiers)} standing when round `rnd` starts, the
    hero's placement round): the plan bought in order, each step as soon as
    the cash allows, on the impoppable Double Cash economy."""
    b = dict(build)
    b["optimizer"] = {"scenario": {**IB.SCENARIO, **((build.get("optimizer") or {}).get("scenario") or {})}}
    b["modes"] = [IB.MODE]
    bought = {}
    O.replay_plan(b, rounds=set(), live_sight=True, bought=bought)
    board, hero_round = {}, None
    for i, st in enumerate(build["plan"]):
        if bought.get(i, rnd + 1) > rnd:
            continue
        if st["do"] == "place":
            board[st["id"]] = (st["kind"], tuple(st["at"]), (0, 0, 0))
            if st["kind"] == "hero":
                hero_round = bought[i]
        elif st["do"] == "upgrade" and st["id"] in board:
            kind, at, _ = board[st["id"]]
            board[st["id"]] = (kind, at, O.parse_cross(st["to"]))
        elif st["do"] == "sell":
            board.pop(st["id"], None)
    return board, hero_round


def journal_game(path):
    """(game_start event, [events]) of a journal file, or (None, []) when it
    is not there (the logs are not in git: tests built on them skip)."""
    path = Path(path)
    if not path.exists():
        return None, []
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    start = next((e for e in events if e["ev"] == "game_start"), None)
    return start, events


def journal_board(events, rnd):
    """The board standing when round `rnd` began in a journal's game (as
    replayed_board returns it)."""
    board, hero_round = {}, None
    for ev in events:
        if ev["ev"] == "round" and ev["rnd"] == rnd:
            break
        if ev["ev"] == "place":
            board[ev["tid"]] = (ev["kind"], (ev["x"], ev["y"]), (0, 0, 0))
            if ev["kind"] == "hero":
                hero_round = ev["rnd"]
        elif ev["ev"] == "upgrade" and ev["tid"] in board:
            kind, at, _ = board[ev["tid"]]
            board[ev["tid"]] = (kind, at, O.parse_cross(ev["cross_after"]))
        elif ev["ev"] == "sell":
            board.pop(ev["tid"], None)
    return board, hero_round


def lane_margins(s, board, hero_round, hero, rnd, mode="impoppable"):
    """{lane: margin of round `rnd` with its blimps all on that lane}. The
    lane is the track path's name ("Path1|Path2" when a round's spawn
    splits its blimps over two paths)."""
    ev = O.Evaluator(s, mode, hero)
    towers = []
    for tid, (kind, at, tiers) in board.items():
        spot = s.cell_spot(s.model.frac_to_cell(*at))
        if kind == "hero":
            tiers = O.hero_tiers_at(hero, s.map_name, mode, None, hero_round, rnd)
        towers.append(O.Tower(tid, kind, spot, tiers, 0))
    stations = ev.stations(towers)
    out = {}
    for lots in D._lots(mode, rnd, s.track):
        names = {s.track.geom["paths"][lot.path]["name"] for lot in lots if lot.bloon in BLIMPS}
        if names:
            out["|".join(sorted(names))] = D.lots_margin(stations, s.track, [lots], mode=mode, rnd=rnd)
    return out


def credits(s, board, hero_round, hero, rnd, mode="impoppable"):
    """{tower id: {lane: how much the lane's margin drops without it}}."""
    base = lane_margins(s, board, hero_round, hero, rnd, mode)
    out = {}
    for tid in board:
        if tid == "hero":
            continue
        rest = {k: v for k, v in board.items() if k != tid}
        less = lane_margins(s, rest, hero_round, hero, rnd, mode)
        out[tid] = {lane: base[lane] - less.get(lane, 0.0) for lane in base}
    return out
