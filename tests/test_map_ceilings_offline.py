"""tools/map_ceilings.py: the Impoppable ceilings come from each map's own build, and only rise.

data/model_ceiling.json capped the Impoppable maps whose general builds kept
losing at 0.06 (planner.ceiling_cap), so the map builds written for them
since 2026-12-06 sat at p ~0.01. map_ceilings rates each map's own build
with its own replay and writes its worst round from round 21 as the ceiling.
A ceiling on record only rises (the file is the best any build reached), and
a map with none on record gets none (it is not capped now).

Run: python tests/test_map_ceilings_offline.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import map_ceilings as M  # noqa: E402


def test_a_ceiling_on_record_only_rises():
    out = M.merged({"Mesa|impoppable": 0.06, "Balance|impoppable": 0.9},
                   [("Mesa", 0.41, 34), ("Balance", 0.53, 65)])
    assert out == {"Mesa|impoppable": 0.41, "Balance|impoppable": 0.9}


def test_a_map_with_no_ceiling_gets_none():
    assert M.merged({}, [("Last Resort", 0.1, 100)]) == {}


def test_the_map_builds_are_the_ones_measured():
    builds = M.map_builds()
    assert builds and all(f.stem.endswith("_impoppable") for f in builds.values())
    assert "Mesa" in builds


def test_the_file_holds_the_measured_impoppable_ceilings():
    c = json.loads(M.CEILING_FILE.read_text(encoding="utf-8"))["ceilings"]
    # measured 2026-12-06 from the map builds (rounds 21-100, status effects on)
    assert c["Mesa|impoppable"] >= 0.41 and c["Cargo|impoppable"] >= 0.78
    assert "Last Resort|impoppable" not in c


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
