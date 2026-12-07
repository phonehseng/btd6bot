"""The blimp check counts the tier 5s the hand table stops short of.

Why
---
counters.json blimp_dps holds hand figures from the wiki, and for many towers
they stop at tier 4. threats.blimp_dps takes the highest row a crosspath
reaches, so the blimp check (Executor.blimp_ratio) rated a Flying Fortress as
a Spectre, an Elite Defender as Full Auto, a Superstorm as Ball Lightning and
a Prince of Darkness as a bare wizard. The CHIMPS builds written on 2026-12-06
end in exactly those towers (Polyphemus' Superstorm, Covered Garden's and
Bazaar's Flying Fortress, X Factor's Elite Defender and Prince of Darkness),
and their late blimp rounds read 0.03-0.4x of what the check wants whatever
was bought.

tools/build_bloon_kb.py now derives, from the game model, the figure of each
path's tier 5 that a tower's hand rows do not reach
(model_towers.<tower>.blimp_dps_tier5), and threats.blimp_rows hands both to
the blimp check.

What is tested
--------------
  * each of those five tier 5s counts for more blimp damage than the tier 4
    below it;
  * a figure that is no damage (the Bloon Master Alchemist's shrink, which the
    model gives as 1,000,001) is left out;
  * the hand rows still win where they exist (the sniper's Cripple MOAB);
  * pieces thrown off a struck bloon (frags, shrapnel) are not counted: they
    never hit the struck blimp. Counted, a Pirate Lord read 686 a second, and
    Pat's Pond ABR's blimp check bought nothing for round 79
    (tests/test_patspond_abr_offline; 175 without them);
  * counters.json is up to date with tools/build_bloon_kb.py.

Run: python tests/test_blimp_tier5_offline.py (no game).
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from btd6bot import threats as TH  # noqa: E402

# (tower, tier 5, the tier 4 below it)
LIFTED = [
    ("ace", "0-0-5", "0-0-4"),          # Flying Fortress over Spectre
    ("sniper", "0-0-5", "0-0-4"),       # Elite Defender over Full Auto
    ("druid", "5-0-0", "4-0-0"),        # Superstorm over Ball Lightning
    ("wizard", "0-0-5", "0-0-4"),       # Prince of Darkness over Necromancer
    ("buccaneer", "5-0-0", "4-0-0"),    # Carrier Flagship over Aircraft Carrier
]


def test_the_tier_5s_count_for_more_than_the_tier_4s():
    low = {}
    for kind, five, four in LIFTED:
        a, b = TH.blimp_dps(kind, five), TH.blimp_dps(kind, four)
        if not a > b:
            low[kind] = (five, a, four, b)
    assert not low, low


def test_no_damage_sentinel_is_counted():
    for kind, rows in (TH.counters().get("blimp_dps") or {}).items():
        if not isinstance(rows, list):      # the table's "about" note
            continue
        for cross, dps in TH.blimp_rows(kind):
            assert float(dps) < 100_000, (kind, cross, dps)


def test_the_hand_rows_still_count():
    assert TH.blimp_dps("sniper", "5-0-0") == 180, TH.blimp_dps("sniper", "5-0-0")


def test_thrown_off_pieces_do_not_count_against_one_blimp():
    import build_bloon_kb as K
    from btd6bot import dps_model as D
    if not D.available():
        return
    moab = D.layer("Moab")
    frags = [s for s in K._own_damage_sources(D, "buccaneer", (0, 5, 0)) if s.off_struck]
    assert frags, "the Pirate Lord's cannons throw frags off"
    with_frags = sum(s.shots_single * s.damage_vs(moab) for s in frags)
    assert with_frags > 400, with_frags
    assert K._blimp_dps_at(D, "buccaneer", (0, 5, 0), moab) < 200
    assert TH.blimp_dps("buccaneer", "0-5-0") < 200, TH.blimp_dps("buccaneer", "0-5-0")


def test_counters_json_is_up_to_date():
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "build_bloon_kb.py"), "--check"],
                       cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-800:] + r.stderr[-800:]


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
