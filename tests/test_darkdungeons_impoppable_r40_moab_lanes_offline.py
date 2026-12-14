"""Dark Dungeons Impoppable: MOAB damage on both MOAB lanes by round 40 (2026-12-12).

Loss case 20261212_051512_DarkDungeons_impoppable (journal
logs/journal/20261212_050522_DarkDungeons_impoppable.jsonl), the first game
after bf658bbf: the build held round 30 this time (no life lost from round 6
to 39), and lost round 40 to its one MOAB. The recording shows the MOAB come
up the middle corridor past bm1 (bought MOAB Mauler 0-3-2 during round 39,
with the $2,125 the game had after d4 0-2-4) and pop into ceramics a few
units short of the centre exit.

Dark Dungeons sends MOAB-class bloons down two lanes of their own,
PathMiddleMoab and PathTopMoab, and a lone MOAB takes one of them whole
(dps_model._undivided). The round's margin is the worse of the two, so a
board strong on one lane can hide a weak other lane only if both are read.
Rated lane by lane, the lost game's round-40 board held PathMiddleMoab at
1.09 and PathTopMoab at 0.96, and still leaked on the middle one: the model
overrates that lane's short run to the exit, so both lanes must clear a
margin above what the lost board had.

Changes checked here: a second Mauler (bmM) on the cell beside the exit
that sees both MOAB lanes, bought right after bm1's, with the round-35
druid dr2 and the bare ninjas n4-n6 (no MOAB damage) moved after it.
2026-12-12 08:12, the next loss: the model had let the Flash Bomb of nm
stun the MOAB (dps_model._moab_stunnable); re-rated without it the lost
board reads 0.87 / 0.86, and bmM became two MOAB Press boomerangs, one per
lane (tests/test_moab_lane_answers_1212_offline.py).
Run: python tests/test_darkdungeons_impoppable_r40_moab_lanes_offline.py"""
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

MAP, MODE, SID = "Dark Dungeons", "impoppable", "darkdungeons_impoppable"
MOAB_LANES = ("PathMiddleMoab", "PathTopMoab")
LOST_BOARD = {"PathMiddleMoab": 0.87, "PathTopMoab": 0.86}   # the round-40 board that leaked
WANT = 0.95          # each MOAB lane's round-40 margin on the replayed board (top lane 0.97 after 12-12)
# 2026-12-14: loss 20261214_010702 leaked on a board this model rates 1.33 / 1.49, so the
# margins only keep the board from sliding; the top lane may sit near the 12-12 lost board
# once the Sticky Bomb (read low by the model) takes the Kylie's place.
LIFT = 0.05
MIN_REACH = 35       # track units of a lane a tower must see to count as covering it
BLIMPS = {bid for bid, b in json.loads((ROOT / "data" / "game_model" / "bloons.json").read_text(encoding="utf-8"))
          .items() if b.get("moab_class")}


def _build():
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{SID}.yaml").read_text(encoding="utf-8"))


def _setup():
    IB.use_live_maps()
    setup = O.MapSetup(MAP, MODE)
    setup.use_live_sight()
    return setup


def _lane_index(setup, name):
    names = [p.get("name") for p in setup.track.geom["paths"]]
    return names.index(name)


def _replayed_board(build, rnd):
    """{tower id: (kind, at, tiers)} standing when round `rnd` starts, with the
    plan bought in order on rate's Double Cash economy, and the hero's
    placement round."""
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
            board[st["id"]] = (st["kind"], st["at"], (0, 0, 0))
            if st["kind"] == "hero":
                hero_round = bought[i]
        else:
            kind, at, _ = board[st["id"]]
            board[st["id"]] = (kind, at, O.parse_cross(st["to"]))
    return board, hero_round


def _journal_board(path, rnd):
    """The same, read from a game's journal: what stood when round `rnd` began."""
    board, hero_round = {}, None
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        ev = json.loads(line)
        if ev["ev"] == "round" and ev["rnd"] == rnd:
            break
        if ev["ev"] == "place":
            board[ev["tid"]] = (ev["kind"], (ev["x"], ev["y"]), (0, 0, 0))
            if ev["kind"] == "hero":
                hero_round = ev["rnd"]
        elif ev["ev"] == "upgrade":
            kind, at, _ = board[ev["tid"]]
            board[ev["tid"]] = (kind, at, O.parse_cross(ev["cross_after"]))
    return board, hero_round


def moab_lane_margins(setup, board, hero_round, rnd=40, hero="sauda"):
    """{MOAB lane: margin of round `rnd` with its MOAB whole on that lane}."""
    ev = O.Evaluator(setup, MODE, hero)
    towers = []
    for tid, (kind, at, tiers) in board.items():
        spot = setup.cell_spot(setup.model.frac_to_cell(*at))
        if kind == "hero":
            tiers = O.hero_tiers_at(hero, MAP, MODE, None, hero_round, rnd)
        towers.append(O.Tower(tid, kind, spot, tiers, 0))
    stations = ev.stations(towers)
    out = {}
    for lots in D._lots(MODE, rnd, setup.track):
        (lane,) = {setup.track.geom["paths"][lot.path]["name"] for lot in lots if lot.bloon in BLIMPS}
        out[lane] = D.lots_margin(stations, setup.track, [lots], mode=MODE, rnd=rnd)
    return out


def test_round_40_sends_its_moab_down_each_moab_lane_whole():
    setup = _setup()
    board, hero_round = _replayed_board(_build(), 40)
    assert set(moab_lane_margins(setup, board, hero_round)) == set(MOAB_LANES)


def test_each_moab_lane_holds_round_40_above_the_lost_board():
    setup = _setup()
    board, hero_round = _replayed_board(_build(), 40)
    got = moab_lane_margins(setup, board, hero_round)
    short = {lane: round(m, 2) for lane, m in got.items() if m < min(WANT, LOST_BOARD[lane] + LIFT)}
    assert not short, short


def test_a_sticky_bomb_sees_both_moab_lanes_before_round_40():
    """bmM, the second Mauler, gave way to two Kylie boomerangs (0-2-3) on
    2026-12-12, and those to nm's Sticky Bomb on 2026-12-14 (loss
    20261214_010702: the MOAB crossed the middle lane whole past both
    Kylies); see tests/test_moab_lane_answers_1212_offline.py."""
    setup, build = _setup(), _build()
    board, _ = _replayed_board(build, 40)
    kind, at, tiers = board["nm"]
    spot = setup.cell_spot(setup.model.frac_to_cell(*at))
    zones = setup.track.zones(spot.x, spot.z, D.profile(kind, tiers).range, sight=setup.sight)
    assert tiers == (2, 0, 4), board["nm"]
    for lane in MOAB_LANES:
        z = zones[_lane_index(setup, lane)]
        assert z is not None and z.length >= MIN_REACH, (lane, z)
    assert board["rgM"][2] == (0, 2, 3), board["rgM"]


def test_the_lost_board_reads_as_the_loss_did():
    """The calibration the thresholds above rest on (skipped without the journal)."""
    path = ROOT / "logs" / "journal" / "20261212_050522_DarkDungeons_impoppable.jsonl"
    if not path.exists():
        return
    board, hero_round = _journal_board(path, 40)
    got = moab_lane_margins(_setup(), board, hero_round)
    for lane, m in LOST_BOARD.items():
        assert abs(got[lane] - m) < 0.1, got


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
