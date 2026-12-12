"""Bloody Puddles Impoppable round 63, the 20th loss: bramble pierce, the pace of a bloon's tree, the heli.

Loss case 20261212_120755 (journal 20261212_114653): bloodypuddles_impoppable
lost round 63 again with s6's Full Auto (0-2-4) bought in round 62; the live
forecast rated the round 1.83. last_minutes.mp4 shows the first 40-ceramic
burst broken by the snipers at the top of the middle lane and a snake of
Pinks running down it to the exit, no bramble piles on that lane; a Yellow
(-4) leaked 4 s into the round.

What the model got wrong (dps_model):
  * PATCH_PASSAGE_RATING: a Druid of the Jungle's bramble (30 pierce every
    0.2 s for 12 s) was credited its whole-life pierce on every layer of a
    ceramic's tree separately, so the brambles alone lifted the death board
    from 0.31 to 1.85. A packed group crosses a patch once, and the layers
    popped on it share its pierce.
  * _Rates.pace: a small bloon's tree (a Rainbow's, a Lead's) was worked to
    its top layer's deadline although most of its layers are faster (a
    Lead's Pinks run at 3.5x its speed).

The build: no tower at one spot lifts the board (every lane rates alike), a
map-wide Apache Dartship does; it comes before dr7's Jungle upgrade.

The retry rule (retry.DeathRoundCheck.bar_for): a build that lost a round
REPLAY_MISS_LIMIT times in a row while the replay rated it held there needs
DISTRUSTED_DEATH_BAR before it is picked again, unless data/replay_overrides
.json lets it back in.

Run: python tests/test_bp_r63_pink_stream_offline.py"""
import json
import logging
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from btd6bot import dps_model as D          # noqa: E402
from btd6bot import retry                   # noqa: E402
from btd6bot.forecast import RoundForecast  # noqa: E402

MAP = "Bloody Puddles"
MODE = "impoppable"
SID = "bloodypuddles_impoppable"
BUILD = ROOT / "strategies" / "maps" / "bloodypuddles_impoppable.yaml"

# The board standing when round 63 began (journal 20261212_114653, its
# "round" event of round 63); spots from the build, which placed them all.
DEATH_TIERS = {
    "sb1": (2, 0, 3), "dr": (0, 0, 2), "sb2": (2, 0, 1), "hero": (0, 0, 0),
    "s1": (4, 2, 0), "s2": (4, 2, 0), "s3": (4, 2, 0), "s4": (1, 2, 0),
    "dr1": (0, 4, 1), "dr2": (0, 4, 1), "s5": (0, 3, 2), "dr3": (0, 4, 1), "dr4": (1, 4, 0),
    "s6": (0, 2, 4), "s7": (0, 2, 2), "dr5": (1, 4, 0), "dr6": (2, 4, 0), "dr7": (0, 4, 1),
    "dr8": (0, 2, 0),
}
# Round 62's board in the same game (held, rated 0.92 live): s6 0-2-3, no dr8.
HELD_62 = {**{k: v for k, v in DEATH_TIERS.items() if k != "dr8"}, "s6": (0, 2, 3)}


def _plan():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))["plan"]


def _board(tiers):
    spots = {s["id"]: (s["kind"], s["at"]) for s in _plan() if s["do"] == "place"}
    return [SimpleNamespace(tid=tid, kind=spots[tid][0], tiers=t, x=spots[tid][1][0], y=spots[tid][1][1])
            for tid, t in tiers.items()]


def _forecast():
    D.STATUS_RATING = True
    f = RoundForecast(MAP, MODE)
    assert f._ready(), "the damage model is not available for Bloody Puddles"
    return f


def _margin(f, tiers, rnd):
    return D.round_margin(f.stations(_board(tiers)), MODE, rnd, f.track)


def test_bramble_layers_share_the_pierce_of_one_crossing():
    """A Pink in a packed ceramic burst's tree gets its share of a bramble's
    pierce while the group crosses it, not the patch's whole-life pierce."""
    bramble = next(s for s in D.profile("druid", (0, 4, 1)).sources if s.refresh and s.life > 0)
    pink = D.layer("Pink")
    rho, group = 0.25 * 16, 40.0 * 16                    # 16 Pinks in each of 40 ceramics
    shared = D._patch_hits(bramble, pink, rho, group)
    whole_life = bramble.pierce * bramble.life / bramble.refresh
    assert shared <= whole_life * pink.hp / D.rbe("Pink") + 1e-9
    try:
        D.PATCH_PASSAGE_RATING = False
        assert D._patch_hits(bramble, pink, rho, group) > 2 * shared
    finally:
        D.PATCH_PASSAGE_RATING = True


def test_a_blacks_tree_runs_faster_than_the_black():
    """A Black (45 units a second) holds Pinks (87.5) and Yellows (80): a dart
    working its tree has it cross the zone ~1.2x as fast as the Black; a Red's
    tree is the Red alone."""
    dart = SimpleNamespace(tid="d", kind="dart", tiers=(0, 0, 0), x=0.318, y=0.624)
    rates = D._Rates(_forecast().stations([dart])[0])
    black = rates.pace("Black", 1.0, 0.1, 1, 0.0)
    assert 1.15 < black < 1.25, black
    assert rates.pace("Red", 1.0, 0.1, 1, 0.0) == 1.0


def test_the_death_board_now_rates_round_63_lost_and_round_62_held():
    f = _forecast()
    died = _margin(f, DEATH_TIERS, 63)
    held = _margin(f, HELD_62, 62)
    assert died < 1.0, died
    assert held >= 1.0, held


def test_the_brambles_no_longer_carry_the_board():
    f = _forecast()
    stations = f.stations(_board(DEATH_TIERS))
    with_brambles = D.round_margin(stations, MODE, 63, f.track)
    for s in stations:
        if s.kind == "druid":
            s.sources = [x for x in s.sources if not (x.refresh and x.life > 0)]
    without = D.round_margin(stations, MODE, 63, f.track)
    assert with_brambles < 3.0 * without, (with_brambles, without)


def test_the_build_buys_the_apache_before_the_jungle_upgrades_and_replays_round_63_held():
    steps = [(s["do"], s["id"], s.get("to")) for s in _plan()]
    assert steps.index(("upgrade", "h1", "4-0-2")) < steps.index(("upgrade", "dr7", "0-4-1"))
    assert steps.index(("upgrade", "dr4", "1-4-0")) > steps.index(("upgrade", "s10", "4-2-0"))
    strat = yaml.safe_load(BUILD.read_text(encoding="utf-8"))
    import impoppable_builds as IB                     # replays as the executor buys, Double Cash
    margins = IB.rate(strat, {63, 64})
    assert all(margins.get(r, 0.0) >= 1.0 for r in (63, 64)), margins


# --- the retry rule --------------------------------------------------------

KEY = (MAP, MODE, SID)


def _row(rnd, version, outcome="defeat"):
    return {"map": MAP, "mode": MODE, "strategy": SID, "outcome": outcome, "round": rnd,
            "version": version, "lives_lost": 1}


def _check(rows, cache, overrides=None):
    d = Path(tempfile.mkdtemp())
    (d / "ratings.json").write_text(json.dumps(cache), encoding="utf-8")
    (d / "overrides.json").write_text(json.dumps(overrides or {}), encoding="utf-8")
    return retry.DeathRoundCheck({SID: {"id": SID}}, lambda sid: "now.code", rows=rows,
                                 path=d / "ratings.json", rate=lambda *a: 1.4,
                                 overrides=d / "overrides.json")


def _rated(version, margin, rnd=63):
    return {f"{MAP}|{MODE}|{SID}|{version}|{rnd}": margin}


def test_three_losses_the_replay_called_held_raise_the_bar():
    rows = [_row(63, "a.c"), _row(63, "b.c"), _row(63, "c.c")]
    cache = {**_rated("a.c", 4.51), **_rated("b.c", 1.81), **_rated("c.c", 1.07)}
    check = _check(rows, cache)
    bar, why = check.bar_for(MAP, MODE, SID, 63)
    assert bar == retry.DISTRUSTED_DEATH_BAR and "3 times" in why
    assert check.blocks(*KEY), "a 1.4 replay is under the raised bar"


def test_losses_the_replay_called_lost_or_a_win_keep_the_normal_bar():
    cache = {**_rated("a.c", 0.6), **_rated("b.c", 1.81), **_rated("c.c", 1.07)}
    check = _check([_row(63, "a.c"), _row(63, "b.c"), _row(63, "c.c")], cache)
    assert check.bar_for(MAP, MODE, SID, 63)[0] == retry.DEATH_ROUND_BAR       # two misses
    cache = {**_rated("a.c", 4.51), **_rated("b.c", 1.81), **_rated("c.c", 1.07)}
    rows = [_row(63, "a.c"), _row(63, "b.c"), _row(0, "b.c", "victory"), _row(63, "c.c")]
    assert _check(rows, cache).bar_for(MAP, MODE, SID, 63)[0] == retry.DEATH_ROUND_BAR
    rows = [_row(63, "a.c"), _row(63, "b.c"), _row(30, "x.c"), _row(63, "c.c")]
    assert _check(rows, cache).bar_for(MAP, MODE, SID, 63)[0] == retry.DEATH_ROUND_BAR
    check = _check([_row(63, "a.c"), _row(63, "b.c"), _row(63, "c.c")], cache)
    assert not check.blocks(*KEY) or check.bar_for(*KEY, 63)[0] > 1.4


def test_an_override_lets_the_build_back_until_it_misses_again():
    cache = {**_rated("a.c", 4.51), **_rated("b.c", 1.81), **_rated("c.c", 1.07)}
    rows = [_row(63, "a.c"), _row(63, "b.c"), _row(63, "c.c")]
    over = {f"{MAP}|{MODE}|{SID}": {"misses": 3, "why": "model fixed, see the loss case"}}
    check = _check(rows, cache, over)
    assert check.bar_for(MAP, MODE, SID, 63)[0] == retry.DEATH_ROUND_BAR
    assert not check.blocks(*KEY)
    rows.append(_row(63, "d.c"))
    check = _check(rows, {**cache, **_rated("d.c", 1.4)}, over)
    assert check.bar_for(MAP, MODE, SID, 63)[0] == retry.DISTRUSTED_DEATH_BAR


def test_the_long_record_rule_uses_the_raised_bar():
    record = [_row(63, "a.c"), _row(63, "b.c"), _row(63, "c.c")]
    assert retry.record_blocks(record, "new", lambda rnd: 1.4) is None
    why = retry.record_blocks(record, "new", lambda rnd: 1.4, lambda rnd: retry.DISTRUSTED_DEATH_BAR)
    assert why and "under 2.0" in why


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
