"""Pinned spots the live executor would pass over: under its reach floor.

Why
---
When a plan step pins a tower (`at`), the live executor first checks that the
pinned cell's range reaches the track: at least SELL_REACH_SHARE of what the
best legal cell for that kind reaches (Executor._at_in_reach). A pin under
that floor is passed over ("its spot ... reaches -0 track cells, under the
... - passed over") and the tower is stood wherever the spot search puts it.

Covered Garden Impoppable (2026-12-12, loss 20261212_045538): n3's ninja pin
reached no track, the executor stood it under a pane, and the offline replay
(optimize_builds.replay_plan), which put every tower on its pin, had rated
the build 0.92 at round 40 on a tower the game never stood there. A
desperado pin on the same map was passed over the same way.

This module asks the executor's own code (_reach, _legal_cells,
_reach_floor), on the map's geometry and the live game's refusals, with the
plan's earlier pinned towers standing, so the offline checks and the replay
apply the very rule the live bot does. Only kinds the executor checks are
checked: not the hero, buffers (village, alchemist), farms and spike
factories, nor towers of global range (no floor applies to them).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import simulate_threats as ST  # noqa: E402
from btd6bot import strategy as S  # noqa: E402
from btd6bot.game import Placed  # noqa: E402

# Kinds Executor.pick_spots never runs through _at_in_reach.
UNCHECKED_KINDS = set(S.Executor.BUFFERS) | {"farm", "spike", "hero"}

_CACHE = {}


def _executor(build, mode, learned):
    """An Executor on the build's map (its geometry, with the live game's
    refusals when `learned`) and an empty board, as simulate_threats builds
    one; None for a map without geometry."""
    model = ST.map_model(build["map"], learned)
    if model is None:
        return None
    hero = build.get("hero") or "quincy"
    game = ST.CashGame(S.PRICE_FAMILY.get(mode, "hard"), hero, model)
    game.round = S.rules(mode).get("start_round", 1)
    return S.Executor(game, model, build, mode, ST.full_account())


def under_floor(build, mode=None, learned=True):
    """{tower id: (reach, floor)} of the build's pinned plan towers the live
    executor would pass over, their pinned cell reaching less track than
    its floor. The plan's place steps are walked in order, each pinned
    tower standing on its pin for the steps after it (as legal ground and
    the best legal reach depend on what already stands). Steps limited to
    other `modes` are skipped. {} when the map has no geometry."""
    mode = mode or (build.get("modes") or ["impoppable"])[0]
    ex = _executor(build, mode, learned)
    if ex is None:
        return {}
    out = {}
    for st in build.get("plan") or []:
        if st.get("do") != "place" or not st.get("at") or (st.get("modes") and mode not in st["modes"]):
            continue
        kind, tid = st["kind"], st.get("id") or st["kind"]
        if kind not in UNCHECKED_KINDS:
            valid = ex._legal_cells(kind)
            floor = ex._pin_floor(kind, valid)   # the executor's own rule (lower in no-sell modes)
            if floor is not None:
                cx, cy = (int(round(v)) for v in ex.m.frac_to_cell(*st["at"]))
                reach = ex._reach(kind)
                h, w = reach.shape
                got = float(reach[cy, cx]) if 0 <= cx < w and 0 <= cy < h else 0.0
                if got < floor:
                    out[tid] = (round(got, 1), round(floor, 1))
        ex.g.towers[tid] = Placed(tid, kind, *st["at"])
    return out


def under_floor_cached(build, mode=None, learned=True):
    """under_floor, remembered per (map, mode, pinned place steps): the
    replay asks it for the same plan many times over."""
    mode = mode or (build.get("modes") or ["impoppable"])[0]
    key = (build.get("map"), mode, learned, build.get("hero"),
           tuple((st.get("id"), st.get("kind"), tuple(st["at"]), tuple(st.get("modes") or ()))
                 for st in build.get("plan") or [] if st.get("do") == "place" and st.get("at")))
    if key not in _CACHE:
        _CACHE[key] = under_floor(build, mode, learned)
    return _CACHE[key]
