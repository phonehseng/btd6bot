"""Round-stuck builds (btd6bot/retry.py stuck_rounds): a (map, mode,
strategy) whose last ROUND_STUCK_LOSSES losses on its current build hash all
died within ROUND_STUCK_SPREAD rounds is left out of every pick - fallbacks
included - until its build changes or it wins. Play-code edits do not lift it.

Why: 2026-12-10 to 12-12, Ravine and #Ouch Half Cash lost about 45 times at
round 36-40 and Dark Dungeons Impoppable at round 6, each play-code edit
making the build "fresh" for two more identical losses.

Offline: temporary results files and fake planner candidates.
Run: python tests/test_round_stuck_offline.py"""
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import retry   # noqa: E402

KEY = ("Ravine", "half_cash", "ravine_half_cash")


def row(rnd, version, outcome="defeat"):
    return {"t": 1000, "map": KEY[0], "mode": KEY[1], "strategy": KEY[2],
            "outcome": outcome, "round": rnd, "version": version}


def test_same_round_on_one_build_across_code_edits_is_stuck():
    rows = [row(40, "b1.c1"), row(39, "b1.c2"), row(40, "b1.c3")]
    assert retry.stuck_rounds(rows, "b1") == [40, 39, 40]


def test_scattered_rounds_are_not_stuck():
    rows = [row(26, "b1.c1"), row(40, "b1.c2"), row(47, "b1.c3")]
    assert retry.stuck_rounds(rows, "b1") is None


def test_a_build_edit_or_a_win_lifts_it():
    rows = [row(40, "b0.c1"), row(40, "b1.c1"), row(40, "b1.c2")]
    assert retry.stuck_rounds(rows, "b1") is None          # only two on b1
    rows = [row(40, "b1.c1"), row(40, "b1.c1"), row(0, "b1.c1", "victory"), row(40, "b1.c2")]
    assert retry.stuck_rounds(rows, "b1") is None
    rows = [row(40, "b1.c1")] * 3
    assert retry.stuck_rounds(rows, "b2") is None          # the build changed since


def test_rows_that_say_nothing_are_skipped():
    rows = [row(40, "b1.c1"), row(40, "b1.c1"), dict(row(12, "b1.c1"), outside_cause="crash"),
            row(40, "b1.c2")]
    assert retry.stuck_rounds(rows, "b1") == [40, 40, 40]


def test_split_leaves_stuck_builds_out_of_fresh_and_stale():
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "results.jsonl"
        rows = [row(40, "b1.c1"), row(40, "b1.c2"), row(38, "b1.c3"),
                {**row(12, "x.c3"), "strategy": "other"}]
        path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
        check = retry.StaleCheck({}, results=path)
        check.version = lambda sid: "b1.now" if sid == KEY[2] else "x.now"
        cands = [SimpleNamespace(map=KEY[0], mode=KEY[1], s=SimpleNamespace(id=sid))
                 for sid in (KEY[2], "other")]
        fresh, stale, _ = check.split(cands)
        assert [c.s.id for c in fresh + stale] == ["other"]
        assert check.stuck == {KEY: [38, 40, 40]}


def stale_check(rows, build="b2"):
    """A StaleCheck over `rows` whose current build of KEY is `build`."""
    d = tempfile.mkdtemp()
    path = Path(d) / "results.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    check = retry.StaleCheck({}, results=path)
    check.version = lambda sid: f"{build}.now"
    return check


class FakeDeath:
    """DeathRoundCheck stand-in: a fixed margin per round, calls counted."""

    def __init__(self, margins):
        self.margins, self.asked = margins, []

    def rating_at(self, map_name, mode, sid, version, rnd, strat, fresh=False):
        self.asked.append((version, rnd))
        return self.margins.get(rnd)


# Ravine Half Cash on 2026-12-12: five round-40 losses on build 18efba9d, a
# re-pin made build 7ae34440, which lost round 40 twice more and was picked
# again at 06:01 as a fallback (two losses on the new hash, under three).
RAVINE_0601 = [row(40, "18efba9d.c1"), row(40, "18efba9d.c2"), row(40, "18efba9d.c3"),
               row(40, "7ae34440.c3"), row(40, "7ae34440.c4")]


def test_long_record_survives_a_build_edit_that_lost_again():
    check = stale_check(RAVINE_0601, build="7ae34440")
    check.death = FakeDeath({40: 2.0})
    assert retry.stuck_rounds(RAVINE_0601, "7ae34440") is None     # the old rule let it through
    assert check.round_stuck(KEY) == [40] * 5
    assert "has not changed" in check.record_why[KEY]
    assert check.death.asked == []          # an unchanged build is not even replayed


def test_an_edited_build_needs_the_replay_to_hold_the_death_round():
    check = stale_check(RAVINE_0601, build="fresh")
    check.death = FakeDeath({40: 0.6})
    assert check.round_stuck(KEY) is not None
    assert "0.60" in check.record_why[KEY]
    check = stale_check(RAVINE_0601, build="fresh")
    check.death = FakeDeath({40: 1.3})
    assert check.round_stuck(KEY) is None
    assert check.death.asked == [("fresh.now", 40)]


def test_an_edited_build_the_replay_cannot_rate_stays_out():
    check = stale_check(RAVINE_0601, build="fresh")
    check.death = FakeDeath({})
    assert check.round_stuck(KEY) is not None
    check = stale_check(RAVINE_0601, build="fresh")           # no replay at all
    assert check.round_stuck(KEY) is not None


def test_solo_ace_scattered_round_40s_on_one_build_are_a_record():
    # solo_ace, Ravine Half Cash, one build: rounds 43, 47, 63, 40, 43
    rows = [row(r, "e444.c") for r in (43, 47, 63, 40, 43)]
    record = retry.losing_record(rows)
    assert sorted(int(r["round"]) for r in record) == [40, 43, 43]
    check = stale_check(rows, build="e444")
    assert check.round_stuck(KEY) is not None


def test_a_build_that_moved_past_its_wall_has_no_record():
    # #Ouch Half Cash: three round-40 losses, then a fix and two at round 60
    rows = [row(40, "a.c"), row(40, "a.c"), row(40, "a.c"), row(60, "b.c"), row(60, "b.c")]
    assert retry.losing_record(rows) is None
    rows = [row(40, "a.c")] * 4 + [row(0, "a.c", "victory"), row(40, "a.c")]
    assert retry.losing_record(rows) is None                     # a win ends it


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
