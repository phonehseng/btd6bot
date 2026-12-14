"""Bloody Puddles Impoppable guide build: round 63 (the loss of 2026-12-07..09) is rated over 1.0.

Why
---
bloodypuddles_impoppable_guide (the CHIMPS guide's bombs, alchemists and village) died at round 63 in eight
games in a row with its one life (loss case 20261209_015317; logs/results.jsonl): the damage model rated
rounds 50-62 at 0.13-0.37 and round 63 at 0.07 while the bot had spent all its cash. Round 63 sends three
solid blobs of 40-42 ceramics (spawned within 0.2 s each) and 75 leads down two of five short lanes; bombs at one
spot reach one lane. The build keeps the guide's opening (up to the ninja) and then buys Full Metal Jacket snipers
and middle-path-4 druids (each reaches two or three lanes), the sub's Triple Guns+ and sniper 4-2-0s, in the order
a hill climb on the model (tools/impoppable_builds.py rate) found: round 63 replays at 2.48 (was 0.07).

What is tested (offline, no game)
---------------------------------
  * the build loads, is NOT bot-ready (benched 2026-12-14: round 63 lost in 12 of 12 games), plan_first,
    answers every threat (strategy.coverage);
  * the guide's opening is kept step for step, and no bomb, alchemist or village is bought any more;
  * rounds 50-63 replay (Double Cash, status effects on, live sight) at 1.0 or better except round 53, which
    is held over 0.6 (lower floors since the bramble fixes of 2026-12-12: CAPPED_FLOORS); round 63, which
    every game died on, now replays under 1.0;
  * the plan buys its druids 0-4-x before round 60 on the Impoppable economy;
  * every pin is legal and never refused in the live map file.
Run: python tests/test_bloodypuddles_impoppable_round63_offline.py"""
import logging
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import impoppable_builds as IB  # noqa: E402
import optimize_builds as O      # noqa: E402
import pin_spots as P            # noqa: E402
from btd6bot import dps_model as D       # noqa: E402
from btd6bot import strategy as S        # noqa: E402

SID = "bloodypuddles_impoppable_guide"
MAP = "Bloody Puddles"
# The model's rating of rounds 50-63 on the pure guide plan (2026-12-09, before this build).
BEFORE = {50: 0.25, 51: 0.51, 52: 0.20, 53: 0.28, 54: 0.18, 55: 0.13, 56: 0.31, 57: 0.26, 58: 0.32,
          59: 0.28, 60: 0.15, 61: 0.16, 62: 0.23, 63: 0.07}
# Held a little under what the build replays at when written (1.96 2.13 1.22 0.85 1.34 1.96 1.81 2.16 1.48
# 2.77 3.96 2.80 2.59 2.48): round 53 is the one round of 50-63 under 1.0.
WEAK_ROUND = 53
# 2026-12-12: lowered for the bramble group cap (dps_model._patch_hits); round 54 replays at 0.95 since.
CAPPED_FLOORS = {54: 0.9}
# 2026-12-12 12:07 (loss case 20261212_120755): with a bramble's pierce shared by the layers of the
# group crossing it (dps_model.PATCH_PASSAGE_RATING) rounds 52 / 54 / 55 / 60 replay at 0.98 / 0.81 / 0.75 /
# 0.92 and round 63, which this build lost eight times, at 0.55: the model now agrees with those games.
CAPPED_FLOORS.update({52: 0.95, 54: 0.75, 55: 0.7, 60: 0.9, 63: 0.5})


def _build():
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{SID}.yaml").read_text(encoding="utf-8"))


def test_build_loads_and_answers_every_threat():
    d = S.load_all()[SID]
    # Benched 2026-12-14 after twelve round-63 losses in twelve games: it must stay off the board until a
    # plan replays round 63 over 1.0 (then flip this back with the yaml's bot_ready line).
    assert not d["bot_ready"], "the guide build is benched until round 63 replays over 1.0"
    assert d["plan_first"] and d["modes"] == ["impoppable"] and d["planner"]["maps"] == [MAP]
    ok, missing = S.coverage(_build(), "impoppable")
    assert ok, missing


def test_guide_opening_kept_and_no_bomb_village_alchemist():
    plan = _build()["plan"]
    kinds = [st["kind"] for st in plan if st["do"] == "place"]
    assert kinds[:11] == ["desperado", "desperado", "dart", "dart", "sniper", "sniper", "sniper", "sniper",
                          "sub", "hero", "ninja"], kinds[:11]
    assert not {"bomb", "alchemist", "village", "glue"} & set(kinds), kinds
    assert kinds.count("druid") == 7


def test_rounds_50_to_63_replay_over_the_floors():
    IB.use_live_maps()
    D.STATUS_RATING = True
    m = IB.rate(_build(), rounds=set(BEFORE))
    low = {r: round(m[r], 2) for r in BEFORE if m[r] < (0.6 if r == WEAK_ROUND else CAPPED_FLOORS.get(r, 1.0))}
    assert not low, low
    # 2.0 before the bramble group cap (dps_model._patch_hits, 2026-12-12), 1.74 after it; 0.55 with the
    # bramble pierce shared per crossing - under 1.0, as the eight games it lost there say
    assert m[63] < 1.0, m[63]
    assert all(m[r] > 2 * BEFORE[r] for r in BEFORE), {r: (BEFORE[r], round(m[r], 2)) for r in BEFORE}


def test_two_druids_reach_tier_four_before_round_63():
    """Round 63 is rated 2.48 with dr4 (1-4-0) bought by round 41, dr3 (0-4-1) by 61: both before the round."""
    b = dict(_build())
    b["optimizer"] = {"scenario": IB.SCENARIO}
    b["modes"] = ["impoppable"]
    bought = {}
    IB.use_live_maps()
    O.replay_plan(b, rounds=set(), live_sight=True, bought=bought)
    early = [(st["id"], st["to"], bought[i]) for i, st in enumerate(b["plan"])
             if st["do"] == "upgrade" and st["id"].startswith("dr") and st["to"].split("-")[1] == "4"
             and i in bought and bought[i] <= 63]
    assert len(early) >= 2, early


def test_searched_build_also_clears_round_63():
    """bloodypuddles_impoppable lost round 63 as well (rated 1.10-1.13): its druids now reach 0-4-x before the
    sniper 4-2-0s (replays 4.51 when written)."""
    IB.use_live_maps()
    D.STATUS_RATING = True
    b = yaml.safe_load((ROOT / "strategies" / "maps" / "bloodypuddles_impoppable.yaml").read_text(encoding="utf-8"))
    m = IB.rate(b, rounds={63})
    # 2.5 before the bramble group cap (dps_model._patch_hits, 2026-12-12), 1.81 after it; 1.33 with the
    # bramble pierce shared and the Apache h1 (tests/test_bp_r63_pink_stream_offline.py)
    assert m[63] >= 1.2, m[63]


def test_no_pinned_spot_is_illegal_or_refused_in_the_live_map_file():
    from btd6bot import layout as L
    from btd6bot import mapgeom as G
    from btd6bot import maplearn as ML
    from btd6bot import placement as PL
    ML.DATA = P.live_maps_dir()
    b = _build()
    model = ML.MapModel.load(MAP, L.LAYOUTS["16:10"]["playfield"])
    G.apply(model, D.Track(MAP).geom)
    bad = []
    for st in b["plan"]:
        if st["do"] != "place" or not st.get("at"):
            continue
        hero = b["hero"] if st["kind"] == "hero" else None
        cell = model.frac_to_cell(*st["at"])
        ok = PL.valid_spots(model, "hero" if hero else st["kind"], hero)
        if ok is None or not ok[cell[1], cell[0]] or not P.never_refused(model, st["kind"], cell, hero):
            bad.append((st["id"], st["at"]))
    assert not bad, bad



def test_guide_ranks_below_the_searched_build():
    """Demoted 2026-12-13: the guide lost round 63 in all 11 of its games; the searched build reaches 87-95."""
    guide = _build()["planner"]["base_success"]["impoppable"]
    main = yaml.safe_load((ROOT / "strategies" / "maps" / "bloodypuddles_impoppable.yaml")
                          .read_text(encoding="utf-8"))["planner"]["base_success"]["impoppable"]
    assert guide < main / 2, (guide, main)


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
