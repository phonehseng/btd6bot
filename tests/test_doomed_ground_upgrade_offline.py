"""No upgrade is bought for a tower whose ground the map is about to destroy.

Erosion Impoppable (2026-12-12, loss case 20261212_070129_Erosion_impoppable):
wiz507 at (0.115, 0.112) went 1-2-0 -> 3-2-0 for $2,280 in rounds 51-52, and
the melt that came with round 53 took it (with bom508, dar501 and spi35).
Executor._ground_doomed now tells the upgrade step to pass such a tower over
when its ground goes within DOOMED_WITHIN rounds; a tower on ground that
lasts, or a map whose ground never changes, is upgraded as before.

Run: python tests/test_doomed_ground_upgrade_offline.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from test_pinned_ground_wait_offline import _executor, _model  # noqa: E402


def _tower(tid, kind, x, y):
    """A stand-in for a placed tower: only what _ground_doomed reads."""
    return type("P", (), {"tid": tid, "kind": kind, "x": x, "y": y, "tiers": [1, 2, 0]})()


def _melt_round(m, p, rounds=range(2, 100)):
    """The first round whose melt destroys the ground under tower p."""
    from btd6bot import mapgeom as G
    geom = G.load(m.name)
    cx, cy = m.frac_to_cell(p.x, p.y)
    for r in rounds:
        lost = G.lost_ground(m, geom, r - 1, r)
        if lost is not None and lost[cy, cx]:
            return r
    return None


def test_the_lost_wizard_is_not_upgraded_just_before_the_melt():
    m = _model("Erosion")
    if m is None:
        return
    ex = _executor(m, {"do": "upgrade", "id": "wiz507", "to": "3-2-0"})
    wiz = _tower("wiz507", "wizard", 0.115, 0.112)
    melt = _melt_round(m, wiz)
    assert melt is not None, "the loss case's wizard stood on ice that melts"
    assert ex._ground_doomed(wiz, melt - 1)
    assert ex._ground_doomed(wiz, melt - ex.DOOMED_WITHIN)
    # well before the melt the tower has rounds to serve: upgraded as usual
    assert not ex._ground_doomed(wiz, melt - ex.DOOMED_WITHIN - 3)


def test_a_melt_that_already_came_does_not_doom_the_new_phase():
    """Erosion Impoppable (2026-12-13, loss case 20261213_185134): the ice
    goes ground_lead (2) rounds before its trigger round. buc32 stood at
    (0.248, 0.419), on the water a melt had just made; at HUD round 36 that
    melt (trigger 37, gone at HUD 35) was still counted as coming, and the
    boat was never upgraded. With the lead, only melts still ahead count."""
    m = _model("Erosion")
    if m is None:
        return
    ex = _executor(m, {"do": "upgrade", "id": "buc32", "to": "0-3-1"})
    boat = _tower("buc32", "buccaneer", 0.248, 0.419)
    melt = _melt_round(m, boat)
    assert melt is not None, "the loss case's boat cell is ground a melt changes"
    ex.ground_lead = 0
    assert ex._ground_doomed(boat, melt - 1), "without the lead the old reading stands"
    ex.ground_lead = 2
    # the melt came at HUD melt - 2: from then on it is behind, not ahead
    assert not ex._ground_doomed(boat, melt - 2)
    assert not ex._ground_doomed(boat, melt - 1)
    # before it came, the tower is still passed over as before
    assert ex._ground_doomed(boat, melt - 3)


def test_ground_that_never_changes_is_never_doomed():
    m = _model("Monkey Meadow")
    if m is None:
        return
    ex = _executor(m, {"do": "upgrade", "id": "d1", "to": "2-0-0"})
    assert not ex._ground_doomed(_tower("d1", "dart", 0.5, 0.5), 30)
    assert not ex._ground_doomed(_tower("d1", "dart", 0.5, 0.5), None)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
