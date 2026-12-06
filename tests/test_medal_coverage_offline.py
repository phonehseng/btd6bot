"""The medal coverage audit (tools/medal_coverage.py): records per build,
the usual round of death, and the report's summary.
Offline: synthetic results rows. Run: python tests/test_medal_coverage_offline.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import medal_coverage as MC   # noqa: E402


def test_records_count_wins_and_defeats_only():
    rows = [{"map": "Ravine", "mode": "half_cash", "strategy": "s", "outcome": o, "round": r}
            for o, r in (("defeat", 26), ("defeat", 26), ("timeout", 70), ("victory", 100), ("defeat", 28))]
    rec = MC.records(rows)[("Ravine", "half_cash", "s")]
    assert (rec["games"], rec["wins"], rec["best"], rec["deaths"]) == (4, 1, 100, [26, 26, 28])


def test_the_usual_death_is_the_commonest_recent_round():
    assert MC.usual_death([26] * 9 + [28]) == 26
    assert MC.usual_death([40, 52, 62]) == 52          # no round repeats: the median
    assert MC.usual_death([]) is None
    # only the last RECENT_LOSSES count: an old build's deaths are forgotten
    assert MC.usual_death([13] * 20 + [40] * MC.RECENT_LOSSES) == 40


def _row(blocker, mode="impoppable", m="Ravine", builds=()):
    return {"map": m, "mode": mode, "category": "expert", "ease": 0, "locked": False, "requires": None,
            "blocker": blocker, "bar": 0.8, "best_p": 0.0, "builds": list(builds), "games": 0, "wins": 0,
            "bench": None, "watch": None, "one_life": True, "unusable": []}


def test_the_report_sums_up_the_blockers():
    build = {"id": "b", "own": True, "p": 0.01, "n": 3, "games": 3, "wins": 0, "best": 63, "deaths": [63] * 3,
             "usual": 63, "weak": (28, 0.56, "j.jsonl"), "stale": 3}
    text = MC.markdown([_row("no-build"), _row("map-build-loses", m="Quad", builds=[build]),
                        _row("general-only", mode="chimps")], "UID", 155, "2026-12-06 01:00")
    assert "**3 open single-player medals.** 2 have no credible build" in text
    assert "1 (map, mode, build) combinations are stale" in text
    assert "b* p=0.01 0-3 (best r63, dies r63, model weakest r28 (0.56), STALE 3x)" in text
    # most basic blocker first
    assert text.index("| no-build | Ravine") < text.index("| general-only | Ravine") \
        < text.index("| map-build-loses | Quad")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
