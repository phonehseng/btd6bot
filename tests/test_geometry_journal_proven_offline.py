"""The map geometry never calls a spot illegal where the live game placed a tower.

Every "place" event in logs/journal (the main checkout's) is a tower the game
accepted. tools/proven_spots.py asks placement.valid_spots about each one the
most lenient way the bot could have met it (obstacles bought or not, the
round it was bought in, Covered Garden's pane open), with the spots listed in
data/proven_spots.json counted as legal. A spot rejected here means the
geometry or the placement code turned stricter than the game: find out why
before re-pinning builds off it. If the map file is simply a few units off
the game there, `python tools/proven_spots.py --write` records the spot.

Run directly (python tests/test_geometry_journal_proven_offline.py); no game.
"""
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import proven_spots  # noqa: E402


def test_no_journal_placement_is_illegal():
    folder = proven_spots.journal_dir()
    if not any(folder.glob("*.jsonl")):
        print("no journals: skipped")
        return
    logging.disable(logging.CRITICAL)
    try:
        bad = proven_spots.rejected(folder)
    finally:
        logging.disable(logging.NOTSET)
    assert not bad, f"{len(bad)} placements the game accepted are illegal on the geometry: {bad[:10]}"


def test_midnight_mansion_n4_needs_the_drawer_bought():
    """Midnight Mansion's n4 spot (0.692, 0.138) lies on the right drawer
    (RemovableRight): the game took a ninja there only after the bot bought
    it (bot.log 2026-12-10 17:21:53). The geometry must say exactly that."""
    from btd6bot import mapgeom as G
    from btd6bot import placement as PL
    checker = proven_spots.Checker()
    m = checker.model("Midnight Mansion")
    cx, cy = m.frac_to_cell(0.692, 0.138)
    assert not PL.valid_spots(m, "ninja")[cy, cx]
    drawer = [r["id"] for r in G.removables("Midnight Mansion") if r["name"] == "RemovableRight"]
    assert drawer and PL.valid_spots(m, "ninja", removed=tuple(drawer))[cy, cx]


if __name__ == "__main__":
    test_midnight_mansion_n4_needs_the_drawer_bought()
    test_no_journal_placement_is_illegal()
    print("ok")
