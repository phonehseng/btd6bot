"""Dark Dungeons Apopalypse: Pursuit helis are one clump, so every room needs
its own ninja (loss cases 20261205_044946 to 20261206_001118, 2026-12-06).

The nine games after the update of 2026-12-04 (Fast Track on again since
4047d14) were lost on rounds 35-47 with darkdungeons_apopalypse's four 3-2-0
helis; the stills (20261206_001118 frames/end_018-024) show h1-h4 stacked
over the middle-right room while round 36's 140 pinks walked out of the
other lanes, 98 lives on a board the live forecast rated 3.22. The damage
model credited every Pursuit heli in every room at once (backlog 108(a));
dps_model._pursuit_clump now plays them as one clump that flies between the
rooms (switched on here: it is off by default until it is fitted to the
won builds it under-rates, docs/backlog.md 115(b)). The lost boards and the
groups those rounds really sent (the
journals' leak events) are kept below, so the model's verdict on them and
on the build that replaced them is checked here without the case folders:

  * the lost boards rate under 1 on the rounds they lost (they rated 1.7-2.9
    without the clump);
  * the same boards with h3 and h4 replaced by Bloonjitsu ninjas in the
    left and right rooms (the build's new mid-game, the same cash) rate over
    1 and lose no life at full strength;
  * after h1 3-2-0 the build puts a 2-0-2 ninja in each of the three rooms,
    and has no third or fourth heli.
Run: python tests/test_darkdungeons_apopalypse_rooms_offline.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import optimize_builds as O               # noqa: E402
from btd6bot import dps_model as D        # noqa: E402
from btd6bot import strategy as S         # noqa: E402

MAP, MODE = "Dark Dungeons", "apopalypse"
BUILD = "darkdungeons_apopalypse"

# the board standing when the round leaked (the journal's round event,
# hero and opener dart left out) and the round's groups from its leak
# event: (id, count, seconds spawning), laid end to end as the game sends them
_LOST_BOARD = {
    "h1": ("heli", "3-2-0", 0.067, 0.402), "nb": ("ninja", "2-0-2", 0.478, 0.93),
    "nr": ("ninja", "2-0-2", 0.729, 0.283), "h2": ("heli", "3-2-0", 0.061, 0.896),
    "dr1": ("druid", "0-3-1", 0.377, 0.598), "n1": ("ninja", "2-0-3", 0.419, 0.624),
    "h3": ("heli", "3-2-0", 0.067, 0.215), "h4": ("heli", "3-2-0", 0.542, 0.513),
}
LOST_ROUNDS = {
    # case, round: (lives lost, groups)
    ("20261206_001118", 36): (98, [("Pink", 40, 1.51), ("Pink", 40, 1.51), ("Pink", 60, 4.0),
                                   ("GreenRegrowCamo", 10, 1.35), ("GreenRegrowCamo", 10, 1.35)]),
    ("20261205_182408", 43): (150, [("Rainbow", 10, 5.14), ("Ceramic", 7, 5.71)]),
    ("20261205_070505", 41): (147, [("Black", 60, 18.77), ("Zebra", 60, 27.36)]),
}
# h4 was still 0-1-0 (Lock in Place) when round 36 came in the 00:11 game
_BOARD_OVERRIDE = {("20261206_001118", 36): {"h4": ("heli", "0-1-0", 0.542, 0.513)}}
# the build's mid-game for the same cash: no h3, h4; Bloonjitsu in the side rooms
_SIDE_NINJAS = {"nl": ("ninja", "4-0-2", 0.163, 0.726), "nr": ("ninja", "4-0-2", 0.729, 0.283)}

_SETUP = []


def _setup():
    if not _SETUP:
        _SETUP.append(O.MapSetup(MAP, MODE))
    return _SETUP[0]


def _rate(board, groups, clump=True):
    """(margin, lives lost at full strength) of a board against groups,
    with the Pursuit clump and locked helis on (dps_model.PURSUIT_RATING,
    LOCKED_HELI_RATING: off by default, docs/backlog.md 115(b)) or off."""
    saved = D.PURSUIT_RATING, D.LOCKED_HELI_RATING
    D.PURSUIT_RATING = D.LOCKED_HELI_RATING = clump
    try:
        return _rate_now(board, groups)
    finally:
        D.PURSUIT_RATING, D.LOCKED_HELI_RATING = saved


def _rate_now(board, groups):
    su = _setup()
    tr = su.track
    placed = [D.Placed(t, k, tuple(int(c) for c in ti.split("-")), *tr.frac_to_world(x, y)[:2])
              for t, (k, ti, x, y) in board.items()]
    st = D.stations_for(placed, tr, sight=su.sight)
    out, t0 = [], 0.0
    for gid, count, span in groups:
        out.append({"id": gid, "count": count, "start_s": t0, "end_s": t0 + span})
        t0 += span
    lots = [D.groups_lots(MODE, out, tr, sc) for sc in range(len(tr.scenarios))]
    lives = max(D._play(st, tr, lt, 1.0).lives_lost for lt in lots if lt)
    return D.lots_margin(st, tr, lots), lives


def _lost_board(key):
    return dict(_LOST_BOARD, **_BOARD_OVERRIDE.get(key, {}))


def test_the_lost_boards_rate_under_one_on_the_rounds_they_lost():
    for key, (lost, groups) in LOST_ROUNDS.items():
        margin, _ = _rate(_lost_board(key), groups)
        assert margin < 1.0, (key, lost, round(margin, 2))


def test_the_clump_is_what_brings_them_under_one():
    """Without the clump (every Pursuit heli in every room at once) the same
    boards rated 1.7-2.9: the over-credit the stills contradict."""
    for key, (_, groups) in LOST_ROUNDS.items():
        assert _rate(_lost_board(key), groups, clump=False)[0] > 1.5, key


def test_side_room_ninjas_instead_of_h3_h4_hold_those_rounds():
    for key, (_, groups) in LOST_ROUNDS.items():
        board = {t: v for t, v in _lost_board(key).items() if t not in ("h3", "h4")}
        board.update(_SIDE_NINJAS)
        margin, lives = _rate(board, groups)
        # 2026-12-07 (LOTS_PER_GROUP 6 -> 12): ('20261205_182408', 43) rates 1.02, it was 1.1 or more
        assert margin >= 1.0 and lives < 1.0, (key, round(margin, 2), lives)


def test_the_build_has_a_ninja_in_every_room_before_the_second_heli():
    """h1 3-2-0 first (it pops the lead groups the game may send from round
    20), then a 2-0-2 ninja in each room, the left room's (which held only
    Obyn when rounds 17-19 leaked) first; two helis in all, and both side
    room ninjas at Bloonjitsu before the first Apache tier."""
    plan = S.load_all()[BUILD]["plan"]
    assert plan[0]["id"] == "h1" and plan[1] == {"do": "upgrade", "id": "h1", "to": "3-2-0"}
    second = next(i for i, st in enumerate(plan) if st.get("kind") == "heli" and i > 0)
    ninjas = [st["id"] for st in plan[2:second] if st.get("kind") == "ninja"]
    assert ninjas[:3] == ["nl", "nb", "nr"], ninjas
    for tid in ("nl", "nb", "nr"):
        assert {"do": "upgrade", "id": tid, "to": "2-0-2"} in plan[:second], tid
    at = {st["id"]: st["at"] for st in plan if st["do"] == "place"}
    assert at["nl"][0] < 0.2 and at["nr"][0] > 0.65 and 0.4 < at["nb"][0] < 0.55
    assert sum(1 for st in plan if st.get("kind") == "heli") == 2
    first_apache = next(i for i, st in enumerate(plan) if st.get("to") == "4-2-0")
    for tid in ("nl", "nr"):
        assert {"do": "upgrade", "id": tid, "to": "4-0-2"} in plan[:first_apache], tid


if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok ", name)
            n += 1
    print(f"{n} passed")
