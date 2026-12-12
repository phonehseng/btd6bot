"""Refusals with provenance, and successes that outweigh them (no game needed).

The 2026-12-12 audit (tools/proven_spots.py) found 128 journal placements on
cells the map files marked refused, nearly all inside the 3x3 square of a
refusal centred one cell away, and none of the refusals carried a time or a
geometry stamp, so nothing could ever expire them. MapModel now:
  * logs every refusal with time, geometry stamp, reason, kind and round;
  * never lets a refusal cover a cell a tower of that layer stood on;
  * keeps a lone click refusal out of the grid until a second one agrees;
  * expires refusals by age and by geometry stamp, legacy ones included;
  * migrates once: old refusals become legacy, journal placements clear theirs.
Run: python tests/test_refusal_provenance_offline.py"""
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import maplearn  # noqa: E402
from btd6bot.maplearn import REFUSAL_MAX_AGE_S, MapModel  # noqa: E402

PF = (0.0, 0.0, 1.0, 1.0)


def test_refusal_is_logged_with_provenance():
    m = MapModel("unit", PF)
    m.geometry_bundle = "b1#v3"
    assert m.refuse("land", 20, 20, reason="probe", kind="dart", rnd=12) == 9
    rec = m.refusal_log["land"][-1]
    assert rec["c"] == [20, 20] and rec["bundle"] == "b1#v3" and rec["reason"] == "probe"
    assert rec["kind"] == "dart" and rec["rnd"] == 12 and rec["t"] > 0 and rec["state"] is None
    print("ok a refusal carries time, bundle, reason, kind and round")


def test_success_outweighs_neighbouring_refusal():
    m = MapModel("unit", PF)
    m.unrefuse("land", 20, 20)                     # a tower stood centred here
    m.refuse("land", 21, 20, reason="probe")       # refused next door later
    assert not m.refused_mask("land")[20, 20], "the proven cell stays free"
    assert m.refused_mask("land")[20, 21]
    assert m.refuse("land", 20, 20, reason="probe") == 0
    assert m.refusal_log["land"][-1]["state"] == "outweighed"
    assert not m.refused_mask("land")[20, 20]
    print("ok a cell a tower stood on is never refused again")


def test_success_clears_and_proves_every_layer_of_the_tower():
    m = MapModel("unit", PF)
    m.refuse("land@super", 30, 30, reason="probe")
    m.refuse("land", 30, 30, reason="probe")
    assert m.learn_placed("super", None, 30, 30) == 18
    assert m.proven_mask("land@super")[30, 30] and m.proven_mask("land")[30, 30]
    assert not m.refusal_log["land@super"]
    # a small tower's success says nothing about a big tower's footprint
    m.refuse("land@super", 50, 50, reason="probe")
    m.learn_placed("dart", None, 50, 50)
    assert m.refused_mask("land@super")[50, 50]
    print("ok a success clears and proves the tower's own layers only")


def test_lone_click_refusal_waits_for_agreement():
    m = MapModel("unit", PF)
    assert m.refuse("land", 40, 40, reason="click") == 0
    assert not m.refused_mask("land").any()
    assert m.refusal_log["land"][-1]["state"] == "pending"
    assert m.refuse("land", 41, 40, reason="click") > 0      # a second one agrees
    assert m.refused_mask("land")[40, 39] and m.refused_mask("land")[40, 42]
    assert all(e["state"] is None for e in m.refusal_log["land"])
    print("ok one click refusal is logged; two nearby ones are learned")


def test_expiry_by_age_and_bundle():
    m = MapModel("unit", PF)
    m.geometry_bundle = "old#v1"
    now = time.time()
    m.refuse("land", 10, 10, reason="probe", now=now - REFUSAL_MAX_AGE_S - 5)   # too old
    m.refuse("land", 60, 60, reason="probe", now=now)                            # old bundle
    m.geometry_bundle = "new#v1"
    m.refuse("land", 61, 60, reason="probe", now=now)                            # current
    assert m.expire_refusals("new#v1", now=now) == 9 + 3
    grid = m.refused_mask("land")
    assert not grid[10, 10] and not grid[60, 59], "stale squares go"
    assert grid[60, 60] and grid[60, 62], "a cell a live record covers stays"
    assert [e["c"] for e in m.refusal_log["land"]] == [[61, 60]]
    print("ok refusals expire by age and by geometry stamp")


def _journal(folder, name, map_name, places, hero="quincy"):
    lines = [{"ev": "game_start", "map": map_name, "hero": hero}]
    lines += [{"ev": "place", "kind": k, "x": x, "y": y} for k, x, y in places]
    (folder / name).write_text("\n".join(json.dumps(e) for e in lines) + "\n", encoding="utf-8")


def test_migration_makes_legacy_and_clears_journal_placements():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        m = MapModel("Unit Map", PF)
        m.geometry_bundle = "b#v1"
        cx, cy = 80, 50
        fx, fy = m.cell_to_frac(cx, cy)
        _journal(folder, "a.jsonl", "Unit Map reverse", [("dart", fx, fy), ("hero", fx, fy)])
        _journal(folder, "b.jsonl", "Other Map", [("dart", 0.1, 0.1)])
        m.refused = {"land": __import__("numpy").zeros(m.heat.shape, bool)}
        m.refused["land"][cy - 1:cy + 2, cx:cx + 3] = True      # a halo over the dart's cell
        m.refused["land"][5, 5] = True                          # nothing contradicts this one
        assert m.migrate_refusals(folder) == 6
        assert not m.refused_mask("land")[cy - 1:cy + 2, cx - 1:cx + 2].any()
        assert m.refused_mask("land")[5, 5] and m.refused_legacy["land"][5, 5]
        assert m.proven_mask("land")[cy, cx]
        assert m.refusal_provenance == maplearn.REFUSAL_PROVENANCE
        # the legacy cells go once the geometry changes
        assert m.expire_refusals("b#v2") == 4 and not m.refused_mask("land").any()
        # without journals (a worktree) nothing is stamped
        fresh = MapModel("Unit Map", PF)
        assert fresh.migrate_refusals(folder / "missing") == 0 and fresh.refusal_provenance == 0
    print("ok migration keeps old refusals as legacy and clears journal-proven cells")


def test_provenance_survives_save_and_load():
    with tempfile.TemporaryDirectory() as tmp:
        old_data, old_j = maplearn.DATA, maplearn.JOURNALS
        maplearn.DATA, maplearn.JOURNALS = Path(tmp), Path(tmp) / "journal"
        (Path(tmp) / "journal").mkdir()
        try:
            m = MapModel("unit", PF)
            m.refusal_provenance = maplearn.REFUSAL_PROVENANCE
            m.refuse("land", 20, 20, reason="probe", kind="ninja")
            m.unrefuse("land", 70, 70)
            m.save()
            back = MapModel.load("unit", PF)
            assert back.refused_mask("land").sum() == 9
            assert back.refusal_log["land"][0]["kind"] == "ninja"
            assert back.proven_mask("land")[70, 70]
        finally:
            maplearn.DATA, maplearn.JOURNALS = old_data, old_j
    print("ok log, proven cells and stamps are saved with the model")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
