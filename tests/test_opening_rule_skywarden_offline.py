"""The opening rule does not take the model's word for skywarden openings.

Why
---
On 2026-12-06 five CHIMPS openings that tools/opening_rule passed on the
model's word, all of them mostly skywardens, lost in rounds 6-14: Another
Brick (five skywardens, round 6, case 20261206_190033), Water Park (four,
round 7 twice, cases 20261206_154353 and _184015), Encrypted (four and a
druid, round 7 twice, cases 20261206_155006 and _184244) and Ascent (a druid
and three, round 14, case 20261206_190920). The game's export gives the
skywarden two weapons at the same rate - a straight MainWeapon and a seeking
LongWeapon - and dps_model counts both. Live a skywarden popped about half of
what a druid did beside it (Encrypted: 52 against 102 over rounds 6-7;
Ascent: 45 against 90 a tower-round), as one weapon would (about 1.9 pops a
second against the druid's 4.5; both weapons: 3.9). Backlog 116.

What is tested
--------------
  * an opening whose damage towers are more than half skywardens fails the
    model rule (the four lost openings above, as their builds stood);
  * an opening with one skywarden among others is still judged on the
    model's numbers (the rule does not ban the tower);
  * a live-proven opening with a skywarden in it stays proven (Lost
    Crevasse's boat, dart, desperado and skywarden held to round 95).

Run: python tests/test_opening_rule_skywarden_offline.py (no game).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import opening_rule as OR  # noqa: E402


def _place(tid, kind, at):
    return {"do": "place", "id": tid, "kind": kind, "role": "dps", "at": list(at)}


def _build(map_name, plan, hero="sauda"):
    return {"id": "t", "map": map_name, "hero": hero, "modes": ["chimps"], "plan": plan}


# The openings that lost on 2026-12-06, as their builds stood (journal place events).
LOST = {
    "Another Brick": [_place("sk1", "skywarden", (0.323, 0.232)), _place("sk2", "skywarden", (0.334, 0.283)),
                      _place("sk3", "skywarden", (0.366, 0.266))],
    "Water Park": [_place("sk1", "skywarden", (0.494, 0.606)), _place("sk2", "skywarden", (0.526, 0.589)),
                   _place("sk3", "skywarden", (0.612, 0.47)), _place("sk4", "skywarden", (0.58, 0.453))],
    "Encrypted": [_place("sk1", "skywarden", (0.43, 0.419)), _place("d1", "druid", (0.12, 0.76)),
                  _place("sk2", "skywarden", (0.6, 0.3)), _place("sk3", "skywarden", (0.3, 0.6))],
    "Ascent": [_place("d1", "druid", (0.633, 0.181)), _place("sk1", "skywarden", (0.377, 0.47)),
               _place("sk2", "skywarden", (0.697, 0.47)), _place("sk3", "skywarden", (0.27, 0.232))],
}


def test_mostly_skywarden_openings_fail_the_model_rule():
    for map_name, plan in LOST.items():
        d = _build(map_name, plan)
        assert OR.double_counted_share(d) > 0.5, (map_name, OR.double_counted_share(d))
        ok, why = OR.matches_model(d)
        assert not ok and "backlog 116" in why, (map_name, why)


def test_one_skywarden_among_others_is_still_rated():
    d = _build("Encrypted", [_place("d1", "druid", (0.12, 0.76)), _place("d2", "druid", (0.2, 0.7)),
                             _place("sk1", "skywarden", (0.43, 0.419))])
    assert OR.double_counted_share(d) <= 0.5
    ok, why = OR.matches_model(d)
    assert "backlog 116" not in why, why


def test_a_proven_skywarden_opening_stays_proven():
    """lostcrevasse_chimps opens with the PROVEN boat, dart, desperado and skywarden."""
    import yaml
    d = yaml.safe_load((ROOT / "strategies" / "maps" / "lostcrevasse_chimps.yaml").read_text(encoding="utf-8"))
    assert any(st.get("kind") == "skywarden" for st in d["plan"][:6])
    src, why = OR.opening_source(d)
    assert src == "proven", why


if __name__ == "__main__":
    import inspect
    fails = 0
    for fname, fn in list(globals().items()):
        if fname.startswith("test_") and inspect.isfunction(fn):
            try:
                fn()
                print("ok  ", fname)
            except Exception as e:  # noqa: BLE001 - report every failure, then fail the run
                fails += 1
                print("FAIL", fname, repr(e)[:1500])
    print("all passed" if not fails else f"{fails} failed")
    sys.exit(1 if fails else 0)
