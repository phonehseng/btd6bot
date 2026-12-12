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


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
