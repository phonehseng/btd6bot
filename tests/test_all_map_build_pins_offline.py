"""Every bot_ready map build's pins are legal on the current geometry and never refused.

Why
---
data/map_geometry is regenerated from time to time, and the live bot keeps
learning refused spots (data/maps of the main checkout). Either can turn a
pinned `at` into a spot the game will not take. On 2026-12-12 the regenerated
geometry broke Covered Garden's and Party Parade's Impoppable pins, and a sweep
found several hundred more across strategies/maps. Each map's own test checks
only its own builds; this one checks them all, the same way
tests/guide_checks.pins_are_legal_and_never_refused does:

  * every pinned spot is legal in plan order (test_map_hints_offline.illegal_spots),
    unless the live game has accepted that cell for the tower's surface;
  * no refusal layer of the tower's kind covers its cell (pin_spots.never_refused).

Only builds the bot can still pick are checked (IN_SCOPE): Impoppable, CHIMPS,
guide and Half Cash builds and the ones an achievement extends. The beaten
modes (easy, medium, deflation, military ...) are never replayed, so their
pins are left as they are. Builds marked `bot_ready: false` and maps without
geometry are skipped.

FAR_PINS lists the pins the 2026-12-12 sweep left in place: the nearest legal,
never-refused cell is more than 5 grid cells away (or there is none), which may
change the tower's role, so each waits for its map's own re-pin. They are
not failures here (the repo runs tests as plain scripts, without xfail);
far_pins_still_bad() lists the ones still bad, and running this file prints them.
Run directly (python tests/test_all_map_build_pins_offline.py); no game needed.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import guide_checks as G  # noqa: E402  (puts the repo root and tools/ on sys.path)
import pin_spots  # noqa: E402
from btd6bot import strategy as S  # noqa: E402


# Build-name parts of the builds the bot can still pick, and the beaten-mode
# builds an achievement build extends (strategies/achievements: ach_golden_ticket*).
IN_SCOPE_PARTS = ("impoppable", "chimps", "guide", "half_cash")
ACHIEVEMENT_BASES = {"candyfalls_easy"}

# build id -> {(kind, (fx, fy))} left in place on 2026-12-12 (see the docstring)
FAR_PINS = {
    "bazaar_half_cash": {("sniper", (0.142, 0.504)), ("bomb", (0.633, 0.845)), ("village", (0.751, 0.675))},
    "hedge_half_cash": {("tack", (0.697, 0.555)), ("tack", (0.697, 0.479)), ("wizard", (0.697, 0.4))},
    "midnightmansion_impoppable": {("sniper", (0.158, 0.129)), ("ninja", (0.692, 0.138))},
    "ravine_half_cash": {("wizard", (0.302, 0.777)), ("hero", (0.09, 0.56))},
    "shipcapture_half_cash": {("sniper", (0.409, 0.215)), ("bomb", (0.468, 0.138)), ("sniper", (0.452, 0.215))},
    "skates_half_cash": {("buccaneer", (0.398, 0.606))},
    "workshop_impoppable": {("farm", (0.04, 0.257))},
}


def in_scope(build_id):
    return build_id in ACHIEVEMENT_BASES or any(part in build_id for part in IN_SCOPE_PARTS)


def _pinned_spots(d, mode):
    """[(kind, hero, (fx, fy))] of the build's pinned towers in plan order, with
    ("clear", obstacle, None) for each `do: clear` step (illegal_spots reads it)."""
    spots = []
    for st in d["plan"] + (d.get("fill") or []):
        if st.get("modes") and mode not in st["modes"]:
            continue
        if st.get("do") == "clear":
            spots.append(("clear", st.get("obstacle") or st.get("id"), None))
        elif st.get("do") == "place" and st.get("role") != "exit" and st.get("at"):
            hero = d.get("hero") if st["kind"] == "hero" else None
            spots.append((st["kind"], hero, tuple(st["at"])))
    return spots


def _map_builds():
    """(build id, parsed) of every bot_ready plan build under strategies/maps."""
    for path in sorted(G.MAPS.glob("*.yaml")):
        _, d = G.load(path.stem)
        if in_scope(path.stem) and isinstance(d, dict) and d.get("plan") and d.get("map") and d.get("modes") \
                and d.get("bot_ready") is not False:
            yield path.stem, d


def bad_pins():
    """{build id: [(problem, spot)]} for every pin that is illegal or refused."""
    G.ML.DATA = pin_spots.live_maps_dir()
    out = {}
    for build_id, d in _map_builds():
        mode = d["modes"][0]
        try:
            model = pin_spots.Pinner(d["map"], mode).model
        except ValueError:          # no geometry for this map yet
            continue
        spots = _pinned_spots(d, mode)
        last_round = S.MODE_RULES[mode]["end_round"]
        problems = [("illegal", s) for s in G.TM.illegal_spots(d["map"], spots, last_round)
                    if not G.TI._accepted_live(model, s)]
        problems += [("refused", s) for s in spots if s[0] != "clear"
                     and not pin_spots.never_refused(model, s[0], model.frac_to_cell(*s[2]), s[1])]
        if problems:
            out[build_id] = problems
    return out


def _split(bad):
    """(problems outside FAR_PINS, problems on FAR_PINS) of bad_pins()."""
    new, known = {}, {}
    for build_id, problems in bad.items():
        for problem, spot in problems:
            far = (spot[0], spot[2]) in FAR_PINS.get(build_id, ())
            (known if far else new).setdefault(build_id, []).append((problem, spot))
    return new, known


def test_every_pickable_build_pins_legal_never_refused_spots():
    new, _ = _split(bad_pins())
    assert not new, new


def far_pins_still_bad():
    """The FAR_PINS problems still present (expected until each map's re-pin);
    a FAR_PINS entry that no longer shows here can be dropped from the list."""
    return _split(bad_pins())[1]


if __name__ == "__main__":
    test_every_pickable_build_pins_legal_never_refused_spots()
    print("ok; FAR_PINS still bad (expected):", far_pins_still_bad())
