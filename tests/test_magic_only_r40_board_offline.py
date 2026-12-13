"""Magic Only round 40 (the first MOAB): the boards of 2026-12-13 05:44-06:10.

Why
---
After 7cfcbf64 Water Park Magic Only won (05:44) and the other four builds
lost again: Sunset Gulch r40, Muddy Puddles r40, Workshop r40, Dark Dungeons
r46 (journals logs/journal/20261213_0549..0603_*_magic_only.jsonl).

  * Water Park stood at round 40 with two Master Bombers (ninja 2-0-4), the
    Necromancer and a second wizard, every tower popping; live forecast 1.09.
  * Sunset Gulch had the same shape, but n2, w1, w2 and the extra wizard
    stood on the middle-right ledge / bottom right and read 0 pops in both
    games; the live forecast (which counts towers that pop) said 0.36 and the
    MOAB leaked whole on PathSpecial past n1 alone. The build now keeps its
    round-40 group on the left ledge (Water Park's order: Master Bomber,
    Necromancer, Master Bomber).
  * Workshop's exit pocket read 26, 22 and 0 pops; live forecast 0.17. n1's
    Master Bomber above the belt replaces the pocket's second, but no
    affordable board reaches Water Park's rating: bot_ready false.
  * Muddy Puddles (four lanes, no Master Bomber by round 40, live 0.20) and
    Dark Dungeons (live 0.29 at round 40, PathRight leaks at 43-46): bot_ready
    false.

Checked here, without the game: the boards rated by the live forecast
(forecast.RoundForecast.margins), Sunset Gulch's round-40 board from the
executor-faithful replay, and the bot_ready flags.

Run: python tests/test_magic_only_r40_board_offline.py   (about 2 minutes)
"""
from __future__ import annotations

import logging
import sys
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "tools", ROOT / "tests"):
    sys.path.insert(0, str(p))

import simulate_threats as SIM              # noqa: E402
from btd6bot import strategy as S           # noqa: E402
from btd6bot.forecast import RoundForecast  # noqa: E402

MODE = "magic_only"

# The live round-40 boards (journal "round" event of round 40 plus the place
# events' coordinates): (id, kind, tiers, x, y). Heroes left out: the model
# does not rate them.
WATERPARK_WON = [
    ("n1", "ninja", "2-0-4", 0.5103, 0.5894), ("w1", "wizard", "0-2-4", 0.612, 0.445),
    ("a1", "alchemist", "2-0-0", 0.494, 0.436), ("n2", "ninja", "2-0-4", 0.211, 0.249),
    ("w2", "wizard", "0-2-3", 0.558, 0.411)]
WORKSHOP_LOST = [
    ("n1", "ninja", "2-0-1", 0.516, 0.453), ("w1", "wizard", "0-2-2", 0.473, 0.453),
    ("d1", "druid", "1-2-0", 0.323, 0.453), ("nE", "ninja", "2-0-4", 0.836, 0.607),
    ("sE", "super", "2-0-0", 0.788, 0.624), ("nE2", "ninja", "2-0-4", 0.724, 0.692)]
# Workshop now: n1 is the second Master Bomber, nE2 is gone.
WORKSHOP_NOW = [t for t in WORKSHOP_LOST if t[0] not in ("n1", "nE2")] + [
    ("n1", "ninja", "2-0-4", 0.516, 0.453)]

# Sunset Gulch cells that read 0 pops through round 40 in both live games
# (and 2-19 pops in the Impoppable win): no round-40 tower may stand there.
SUNSET_DEAD = ((0.6, 0.4, 0.8, 0.52), (0.6, 0.2, 0.8, 0.3), (0.72, 0.76, 0.78, 0.82))


def _towers(board):
    return [SimpleNamespace(tid=t, kind=k, tiers=tuple(int(c) for c in ti.split("-")),
                            x=x, y=y, placed_round=1) for t, k, ti, x, y in board]


@lru_cache(maxsize=None)
def _forecast(map_name):
    m = SIM.map_model(map_name, learned=True)
    fc = RoundForecast(map_name, MODE, m.sight,
                       (getattr(m, "sight_height", None), getattr(m, "ground_height", None)))
    assert fc._ready()
    return fc


def _r40(map_name, towers):
    return (_forecast(map_name).margins(towers, [40]) or {}).get(40, 0.0)


def test_water_park_won_board_holds_round_40():
    assert _r40("Water Park", _towers(WATERPARK_WON)) >= 1.0


def test_sunset_gulch_round_40_board_is_on_ground_that_pops():
    import test_magic_only_builds_offline as B
    _, boards = B._replay("sunsetgulch_magic_only")
    board = boards[40]
    tiers = {t: v[1] for t, v in board.items()}
    bombers = [t for t, ti in tiers.items() if board[t][0] == "ninja" and ti[2] >= 4]
    assert len(bombers) >= 2, tiers                        # two Master Bombers by round 40
    assert any(board[t][0] == "wizard" and ti[1] >= 2 and ti[2] >= 4 for t, ti in tiers.items()), tiers
    for t, (kind, ti, x, y) in board.items():
        if kind in ("ninja", "wizard") and ti[2] >= 4:     # the Master Bombers and the Necromancer
            assert not any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in SUNSET_DEAD), (t, x, y)
    towers = [SimpleNamespace(tid=t, kind=k, tiers=ti, x=x, y=y, placed_round=1)
              for t, (k, ti, x, y) in board.items()]
    assert _r40("Sunset Gulch", towers) >= 0.85            # 0.90 (the lost board: 0.66 offline, 0.36 live)


def test_workshop_n1_bomber_beats_the_pocket():
    lost, now = _r40("Workshop", _towers(WORKSHOP_LOST)), _r40("Workshop", _towers(WORKSHOP_NOW))
    assert now > lost + 0.1, (lost, now)                    # 0.29 -> 0.51
    plan = S.load_all()["workshop_magic_only"]["plan"]
    assert not any(st.get("id") == "nE2" for st in plan)
    assert any(st.get("id") == "n1" and st.get("to") == "2-0-4" for st in plan)


def test_builds_that_cannot_hold_round_40_are_not_bot_ready():
    builds = S.load_all()
    for b in ("workshop_magic_only", "muddypuddles_magic_only", "darkdungeons_magic_only"):
        assert builds[b].get("bot_ready") is False and builds[b].get("bot_ready_reason"), b
    for b in ("waterpark_magic_only", "sunsetgulch_magic_only"):
        assert builds[b].get("bot_ready") is not False, b


if __name__ == "__main__":
    logging.basicConfig(level=logging.ERROR)
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print("ok ", t.__name__)
    print(f"{len(tests)} passed")
