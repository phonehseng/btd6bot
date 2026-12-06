"""Cornfield CHIMPS guide build (strategies/maps/cornfield_chimps.yaml, 2026-12-06).

A win with it is both the account's missing Cornfield CHIMPS medal and the
No Harvest achievement (no corn removed): the bot removes an obstacle only on
a `do: clear` step.

Checked here:
  * the No Harvest rule: no `clear` step anywhere (plan, fill, panic,
    answers), and every tower stands on ground that is free with all the
    corn in place (placement.valid_spots with nothing removed, plan order);
  * the checks every CHIMPS guide build gets
    (tests/test_chimps_intermediate_guides_offline.py, run here on this build
    alone): an UNTESTED plan_first guide build with a sourced header; every
    spot legal and never refused on the live learned map; every pinned damage
    tower reaches the track; no locked or income tier; the threat simulation
    buys the whole plan with no gap; affordable by round 100; the opening
    meets tools/opening_rule;
  * the strategy validates, is bot-ready, and is usable with full coverage
    on a fully unlocked account with the main account's tier caps.

Run: python tests/test_cornfield_chimps_offline.py (no game)."""
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

import pin_spots  # noqa: E402
import test_chimps_intermediate_guides_offline as TG  # noqa: E402
from btd6bot import maplearn as ML  # noqa: E402
from btd6bot import placement as PL  # noqa: E402
from btd6bot import strategy as S  # noqa: E402

logging.getLogger().setLevel(logging.ERROR)

SID, MAP = "cornfield_chimps", "Cornfield"

# the shared CHIMPS guide-build checks, run on this build alone
SHARED = ("test_each_build_is_an_untested_plan_first_guide_build",
          "test_every_tower_is_pinned_legal_and_never_refused",
          "test_every_pinned_damage_tower_reaches_the_track",
          "test_no_locked_or_income_tier",
          "test_threat_simulation_has_no_gaps_and_buys_the_plan",
          "test_plan_is_affordable_by_round_100",
          "test_every_opening_meets_the_opening_rule")


def _steps(d):
    out = list(d["plan"]) + list(d.get("fill") or []) + list(d.get("panic") or [])
    for steps in (d.get("answers") or {}).values():
        out += steps
    return out


def test_no_corn_is_removed():
    _, d = TG._load(SID)
    assert not [st for st in _steps(d) if st.get("do") == "clear"]


def test_every_tower_stands_on_ground_free_with_the_corn():
    """Each place step's spot is legal with no obstacle removed, given the
    towers placed before it (plan order)."""
    ML.DATA = pin_spots.live_maps_dir()
    _, d = TG._load(SID)
    pinner = pin_spots.Pinner(MAP, "chimps", d["hero"])
    placed = []
    for st in d["plan"]:
        if st["do"] != "place":
            continue
        hero = d["hero"] if st["kind"] == "hero" else None
        kind = "hero" if hero else st["kind"]
        ok = PL.valid_spots(pinner.model, kind, hero, placed, last_round=100, removed=())
        cx, cy = pinner.model.frac_to_cell(*st["at"])
        assert ok is not None and ok[cy, cx], (st["id"], st["at"])
        placed.append((cx, cy, kind, hero))


def test_shared_guide_build_checks():
    saved = TG.BUILDS, TG.OPENING_KNOWN
    TG.BUILDS, TG.OPENING_KNOWN = {SID: MAP}, {}
    try:
        for name in SHARED:
            getattr(TG, name)()
    finally:
        TG.BUILDS, TG.OPENING_KNOWN = saved


def test_validates_bot_ready_usable_and_covered():
    strat = S.load_all()[SID]
    assert not S.validate(strat), S.validate(strat)
    assert strat.get("bot_ready") is True, strat.get("bot_ready_reasons")
    acct = TG._account_for_planner(__import__("btd6bot.account", fromlist=["AccountState"]).AccountState)
    ok, why = S.usable(strat, "chimps", acct, MAP)
    assert ok, why
    ok, missing = S.coverage(strat, "chimps", acct)
    assert ok, missing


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
                import traceback
                traceback.print_exc()
                print("FAIL", fname, repr(e)[:600])
    print("all passed" if not fails else f"{fails} failed")
    sys.exit(1 if fails else 0)
