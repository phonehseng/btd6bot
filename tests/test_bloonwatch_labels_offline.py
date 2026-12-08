"""The lane-marker learning of the bloon watch on hand-labelled stretches of
stored recordings (tests/fixtures/bloonwatch_labels.json, tools/bloonwatch_eval.py).
Needs the loss cases in ~/.btd6bot_cache/losses and the map geometry; skipped
(prints a note) without them. Run: python tests/test_bloonwatch_labels_offline.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import bloonwatch_eval as E  # noqa: E402

LABELS = json.loads(E.LABELS.read_text(encoding="utf-8"))["cases"]


def available():
    return [c for c in LABELS if (E.CACHE / c["case"] / "last_minutes.mp4").exists()]


def test_markers_cost_no_real_bloon_look_and_cut_false_ones():
    cases = available()
    if not cases:
        print("skip (no recordings in the cache)")
        return
    old = [E.score(c, False, 0.4) for c in cases]
    new = [E.score(c, True, 0.4) for c in cases]
    for o, n in zip(old, new):
        assert n["kept"] >= o["kept"]              # no real-bloon look lost
        assert n["false"] <= o["false"]
    # the chevrons of Water Park (an empty track after round 6) stop reading as bloons
    wp = [(o, n) for c, o, n in zip(cases, old, new) if "WaterPark" in c["case"]]
    for o, n in wp:
        assert o["false"] > 30 and n["false"] < o["false"] / 2
        assert n["hold_s"] < o["hold_s"] / 2


if __name__ == "__main__":
    test_markers_cost_no_real_bloon_look_and_cut_false_ones()
    print("ok")
