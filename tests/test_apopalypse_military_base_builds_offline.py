"""Apopalypse map builds for Erosion, Geared, Sanctuary and Tricky Tracks (2026-12-13).

Why
---
These four Apopalypse medals were open with no map build: the general
Apopalypse builds lost them (Erosion 0-3, Sanctuary 0-3, Tricky Tracks 0-2,
Geared 0-1, Nov 2026) and were then kept off. Each map's Military Only build
has won its medal on this account (Apopalypse is unlocked by it), and
bloonswiki's Strategy:Apopalypse_(BTD6) names the same military towers
(snipers, aces, helis) as the mode's general answer. Geared and Sanctuary
reuse that won Military Only plan, plus MOAB damage at the end
where tools/apopalypse_check.py found the late rounds short; Erosion's
military plan rated 0.06 there and Tricky Tracks' 0.31, so they open with
a heli instead. Each header
gives its check numbers.

This test keeps their shape: valid, map scoped, Apopalypse only, no farms
(Apopalypse never pauses), every tower pinned, and every pin legal in plan
order and never refused live (guide_checks.pins_are_legal_and_never_refused).
Run directly (python tests/test_apopalypse_military_base_builds_offline.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import guide_checks as G  # noqa: E402  (puts the repo root and tools/ on sys.path)
from btd6bot import strategy as S  # noqa: E402

BUILDS = {
    "erosion_apopalypse": "Erosion",
    "geared_apopalypse": "Geared",
    "sanctuary_apopalypse": "Sanctuary",
    "trickytracks_apopalypse": "Tricky Tracks",
}

# Towers left to the executor's own spot search, with the reason in the build's header.
# Geared: the hero has no legal cell on the current geometry; s7 and s8's
# pins sat inside the gear's sniper cluster and were refused five times
# (case 20261213_084830), so the executor picks their spots.
UNPINNED = {"geared_apopalypse": ("hero", "s7", "s8")}


def test_builds_are_valid_map_scoped_and_apopalypse_only():
    strats = S.load_all()
    for sid, map_name in BUILDS.items():
        st = strats[sid]
        assert S.validate(st) == [], (sid, S.validate(st))
        assert st["modes"] == ["apopalypse"], sid
        assert st["map"] == map_name and st["planner"]["maps"] == [map_name], sid
        assert not any(step.get("kind") == "farm" for _, step in S._all_steps(st)), sid
        assert all(step.get("at") for step in st["plan"] if step["do"] == "place" and step["id"] not in UNPINNED.get(sid, ())), sid


def test_sanctuary_is_benched_after_two_losses():
    """Sanctuary lost both games on 2026-12-13 (cases 052418, 065509): its
    round-16 board rates 0.44 and round 17 took 128 lives. It stays off
    the planner (bot_ready false, with the reason) until a stronger board."""
    st = S.load_all()["sanctuary_apopalypse"]
    assert st["bot_ready"] is False and st.get("bot_ready_reason"), st.get("bot_ready")


def test_geared_and_tricky_tracks_are_benched_with_no_general_in_their_place():
    """Both lost 4 of 4 on 2026-12-13, the last games after 6b8efb74
    (cases 084830, 085432). They stay off the planner, and no general build
    takes the medal in their place: none has ever won either one
    (apopalypse_apache_spikes 0-1 on Geared, apopalypse_ninja_sniper 0-2
    on Tricky Tracks, logs/results.jsonl)."""
    from btd6bot import planner as P
    from btd6bot.account import AccountState
    every = S.load_all()
    acct = AccountState()
    specs = {sid: P.StrategySpec.from_any(dict(s, id=sid, **(s.get("planner") or {})))
             for sid, s in every.items() if not s.get("achievement")}
    for sid, m in (("geared_apopalypse", "Geared"), ("trickytracks_apopalypse", "Tricky Tracks")):
        assert every[sid]["bot_ready"] is False and every[sid].get("bot_ready_reason"), sid
        fits = [o for o, sp in specs.items()
                if P._strategy_fits(sp, m, acct.map_category(m), "apopalypse") and every[o].get("bot_ready")]
        assert fits == [], (m, fits)


def test_pins_are_legal_and_never_refused():
    for sid in BUILDS:
        G.pins_are_legal_and_never_refused(sid, unpinned=UNPINNED.get(sid, ()))


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
