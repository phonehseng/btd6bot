"""Offline tests for the researched map hints and the map-specific strategies.

data/map_strategy_hints.json holds, per map, what community guides do there
(docs/map_strategies.md has the findings and sources): preferred towers per
mode, towers to avoid, removable obstacles worth buying, and spot lists in
buy order. strategies/maps/<map>_<mode>.yaml are builds for maps that no
general strategy handles, with exact spots (`at: [fx, fy]`, screen fractions
of the 1920x1200 window).

Checked here:
  * the hints load, name real maps, towers, heroes, modes and removables;
  * every hinted spot is a legal spot for its tower on the map's geometry
    (placement.valid_spots on a MapModel filled by mapgeom.apply), in build
    order - each spot given the towers placed before it - for the longest
    game the build serves;
  * every map strategy loads, is valid and bot-ready (apart from the `at` step
    key the executor does not read yet), is usable and covers every threat in
    each mode it lists on a fully unlocked account, and every `at` is legal
    in plan order. (The offline threat simulation of each map strategy is
    tests/test_map_threat_sim_offline.py, which tools/check.py runs in shards.)

Run: python tests/test_map_hints_offline.py (also collectable by pytest).
Never touches the game, mouse or keyboard."""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from btd6bot import mapgeom as G  # noqa: E402
from btd6bot import placement as PL  # noqa: E402
from btd6bot import strategy as S  # noqa: E402
from btd6bot import towers as T  # noqa: E402
from btd6bot.account import MAPS, canonical_map  # noqa: E402
from btd6bot.layout import LAYOUTS  # noqa: E402
from btd6bot.maplearn import MapModel  # noqa: E402

import simulate_threats as SIM  # noqa: E402

logging.getLogger().setLevel(logging.ERROR)
for _name in ("strategy", "threats", "planner", "mapfit", "mapgeom", "placement"):
    logging.getLogger(_name).setLevel(logging.ERROR)

HINTS_FILE = ROOT / "data" / "map_strategy_hints.json"
MAP_STRAT_DIR = S.STRAT_DIR / "maps"
PLAYFIELD = LAYOUTS["16:10"]["playfield"]
LANE_TYPES = {"single", "simultaneous", "alternating", "rotating", "merging"}
BUY = {"recommended", "optional", "never"}
# Towers that buff or earn instead of popping: their spot need not reach the track.
SUPPORT = {"alchemist", "village", "farm"}

_MODELS = {}


def hints():
    return json.loads(HINTS_FILE.read_text(encoding="utf-8"))


def model(map_name):
    """A MapModel filled from the map's game geometry (as mapfit does)."""
    if map_name not in _MODELS:
        geom = G.load(map_name)
        assert geom is not None, f"{map_name}: no geometry"
        m = MapModel(map_name, PLAYFIELD)
        G.apply(m, geom)
        _MODELS[map_name] = m
    return _MODELS[map_name]


def _pane_round(m, fx, fy):
    """The first round whose open pane covers (fx, fy), or None when no pane
    does (ground open all game, and every map without panes)."""
    pane, _ = G.pane_at(m, fx, fy, None)
    if pane is None:
        return None
    return next(r for r in range(1, 9) if G.pane_at(m, fx, fy, r)[1])


def illegal_spots(map_name, spots, last_round):
    """Spots [(kind, hero, (fx, fy))] that are not legal, placed in order. An
    entry ("clear", obstacle name, None) - a build's `do: clear` step -
    removes that obstacle for the spots after it."""
    m = model(map_name)
    placed, bad, removed = [], [], []
    phases = _phase_windows(map_name, last_round)
    for kind, hero, at in spots:
        if kind == "clear":
            removed += [r["id"] for r in G.removables(map_name, PLAYFIELD) if hero in (r["name"], r["id"])]
            continue
        fx, fy = at
        if phases:
            # Erosion (2026-11-12): a tower on a phase's ice is bought in that
            # phase and destroyed when its ice melts, so its spot is legal when
            # it holds a tower through one whole phase; it collides only with
            # the towers on ground that lasts the game (the others are gone)
            cx, cy = m.frac_to_cell(fx, fy)
            lasting = PL.valid_spots(m, kind, hero, placed, last_round=last_round, removed=tuple(removed))
            ok_any = any(PL.valid_spots(m, kind, hero, placed, now_round=a, last_round=b,
                                        removed=tuple(removed))[cy, cx] for a, b in phases)
            if not ok_any:
                bad.append((kind, hero, (fx, fy)))
            elif lasting[cy, cx]:
                placed.append((cx, cy, kind, hero))
            continue
        # a spot under a cycling pane (Covered Garden) is built in that
        # pane's round (Executor._pane_shut): check it for that round
        pane_round = _pane_round(m, fx, fy)
        # a village or alchemist may ride moving ground (Geared's gears) beside the
        # towers it buffs, as Executor._legal_cells asks for it (moving=True)
        ok = PL.valid_spots(m, kind, hero, placed, last_round=last_round, removed=tuple(removed),
                            now_round=pane_round, moving=True if kind in S.Executor.BUFFERS else None)
        cx, cy = m.frac_to_cell(fx, fy)
        inside = 0 <= cy < ok.shape[0] and 0 <= cx < ok.shape[1]
        if not (inside and ok[cy, cx]):
            bad.append((kind, hero, (fx, fy)))
        placed.append((cx, cy, kind, hero))
    return bad


def _phase_windows(map_name, last_round):
    """[(first round, last round)] of a map's long path phases up to
    `last_round` (mapgeom.phase_end: Erosion's six 18-round phases), or []
    on a map without them."""
    geom = G.load(map_name)
    if not geom or G.phase_end(geom, 1) is None:
        return []
    out, start = [], 1
    while start <= last_round:
        end = G.phase_end(geom, start) or last_round
        out.append((start, min(end, last_round)))
        start = end + 1
    return out


def longest(modes):
    return max(S.MODE_RULES[m]["end_round"] for m in modes)


def map_strategies():
    """{id: strategy} of strategies/maps/*.yaml, read as load_all reads files."""
    out = {}
    for f in sorted(MAP_STRAT_DIR.glob("*.yaml")):
        d = yaml.safe_load(f.read_text(encoding="utf-8"))
        assert isinstance(d, dict), f.name
        d.setdefault("id", f.stem)
        assert d["id"] == f.stem, (f.name, d["id"])
        out[d["id"]] = d
    return out


def readiness_with_at(strat):
    """strategy.readiness, with `at` (an exact spot) accepted as a step key."""
    saved = S.STEP_KEYS
    S.STEP_KEYS = set(saved) | {"at"}
    try:
        return S.readiness(strat)
    finally:
        S.STEP_KEYS = saved


# -- the hints file --------------------------------------------------------------------

def test_hints_load():
    d = hints()
    assert d["version"] == 1 and d["maps"]
    for name, h in d["maps"].items():
        assert canonical_map(name) == name, name
        assert h["category"] == MAPS[name], name
        assert h["insight"] and h["lane_type"] in LANE_TYPES, name
        assert h["sources"] and all(u.startswith("http") for u in h["sources"]), name
        builds = h["builds"]
        assert builds and sum(1 for b in builds if b.get("default")) == 1, name
        claimed = []
        for b in builds:
            assert b["modes"], (name, b["id"])
            for m in b["modes"]:
                assert m in S.MODE_RULES, (name, b["id"], m)
            claimed += b["modes"]
            assert b["last_round"] == longest(b["modes"]), (name, b["id"])
            assert b.get("hero") is None or b["hero"] in T.HEROES, (name, b["hero"])
            assert b["source"].startswith("http"), (name, b["id"])
            for s in b["spots"]:
                assert s["tower"] in T.TOWERS or (s["tower"] == "hero" and s["hero"] in T.HEROES), (name, s)
                fx, fy = s["at"]
                x0, y0, x1, y1 = PLAYFIELD
                assert x0 <= fx <= x1 and y0 <= fy <= y1, (name, s)
            assert b["towers"] == list(dict.fromkeys(s["tower"] for s in b["spots"] if s["tower"] != "hero"))
        assert len(claimed) == len(set(claimed)), (name, "a mode served by two builds")
        for a in h["avoid"]:
            assert a["tower"] in T.TOWERS and a["why"], (name, a)
            for m in a.get("modes") or []:
                assert m in S.MODE_RULES, (name, a)
        names = {r["name"] for r in G.removables(name, PLAYFIELD)}
        for r in h.get("removables", []):
            assert r["name"] in names, (name, r["name"])
            assert r["buy"] in BUY and r["why"] and r["source"].startswith("http"), (name, r)
        for sid in h.get("strategies", []):
            assert (MAP_STRAT_DIR / f"{sid}.yaml").is_file(), (name, sid)


def test_every_lost_and_expert_map_has_hints():
    """The maps the bot lost and every Advanced/Expert map are covered."""
    have = set(hints()["maps"])
    lost = {"Luminous Cove", "Castle Revenge", "Dark Path", "Last Resort", "Pat's Pond", "Party Parade",
            "Enchanted Glade", "Covered Garden", "Ancient Portal", "Bloonarius Prime"}
    assert lost <= have, lost - have
    hard_maps = {m for m, cat in MAPS.items() if cat in ("advanced", "expert") and G.load(m) is not None}
    assert hard_maps <= have, hard_maps - have


def test_every_spot_is_legal_for_its_tower():
    for name, h in hints()["maps"].items():
        for b in h["builds"]:
            spots = [(s["tower"], s.get("hero"), tuple(s["at"])) for s in b["spots"]]
            bad = illegal_spots(name, spots, b["last_round"])
            assert not bad, (name, b["id"], bad)


def test_damage_spots_reach_the_track():
    """A hinted damage tower with a finite range has track within its range
    (line of sight left out: some spots see over walls the model cannot judge)."""
    import numpy as np
    for name, h in hints()["maps"].items():
        m = model(name)
        track = m.t_cnt > 0
        hh, ww = track.shape
        yy, xx = np.mgrid[0:hh, 0:ww]
        for b in h["builds"]:
            for s in b["spots"]:
                rng = PL.reach_units(s["tower"], s.get("hero"))
                if s["tower"] in SUPPORT or s["tower"] == "hero" or not rng:
                    continue
                cx, cy = m.frac_to_cell(*s["at"])
                rc = rng / PL.units_per_cell(m)
                near = track & ((xx - cx) ** 2 + (yy - cy) ** 2 <= rc * rc)
                assert near.any(), (name, b["id"], s)


# -- map strategies ----------------------------------------------------------------------

# a map build's base_success at or under this is "parked": kept on file, not played
PARKED_SUCCESS = 0.1

def test_map_strategies_load_valid_and_ready():
    strats = map_strategies()
    assert strats
    general = S.load_all()
    pinned = {sid: name for name, h in hints()["maps"].items() for sid in h.get("strategies", [])}
    for sid, s in strats.items():
        assert canonical_map(s["map"]) == s["map"], sid
        assert s["planner"].get("maps") == [s["map"]], sid
        # builds listed in data/map_strategy_hints.json must be listed under
        # their own map; the per-group research builds are not listed there
        assert sid not in pinned or pinned[sid] == s["map"], (sid, "listed under another map's hints")
        assert S.validate(s) == [], (sid, S.validate(s))
        assert readiness_with_at(s) == [], (sid, readiness_with_at(s))
        assert set(s["planner"]["base_success"]) == set(s["modes"]), sid
        assert sid not in general or general[sid].get("map") == s["map"], (sid, "id clash")
        for mode in s["modes"]:
            assert mode in S.MODE_RULES, (sid, mode)
            # conservative: below the hand-tested strategies of the same
            # difficulty - or parked after live losses (Spring Spring CHIMPS,
            # Ship Capture Half Cash at 0.05: the planner stops picking them
            # until a new core is designed, the file stays as the record)
            p = s["planner"]["base_success"][mode]
            assert 0.5 <= p <= 0.85 or p <= PARKED_SUCCESS, (sid, mode, p)


def test_map_strategies_usable_and_covered():
    acct = SIM.full_account()
    for sid, s in map_strategies().items():
        s = dict(s, bot_ready=True)
        for mode in s["modes"]:
            ok, why = S.usable(s, mode, acct, map_name=s["map"])
            assert ok, (sid, mode, why)
            ok, why = S.usable(s, mode, acct, map_name="Monkey Meadow")
            assert not ok, (sid, "usable on another map")
            ok, missing = S.coverage(s, mode, acct)
            assert ok, (sid, mode, missing)


# Pins on ground the map file marks blocked but the game takes the tower on:
# {build id: {tower id}}. The geometry model used here knows no learned
# cells, so these are named with their evidence instead:
#   ravine_magic_only nM - a ninja at (0.377, 0.743), the middle spot: placed
#     there live on 2026-11-12 19:37 (case 20261112_194415_Ravine_magic_only,
#     "the game accepts ninja at a spot the map file marks blocked (70,82)")
#     and legal in play since placement.valid_spots keeps accepted cells
#     (tests/test_accepted_cells_offline.py).
#   bazaar_chimps x4 - a dart at (0.43, 0.496), the middle of the strip: the
#     dart x3 was placed on that very cell in the CHIMPS game of 2026-11-13
#     11:06 (case 20261113_110931, game.log "placed x3 (dart) at
#     0.430,0.496").
#   ravine_half_cash nM - the same ninja cell as ravine_magic_only (2026-12-06).
#   Cargo's dr2 (0.719, 0.692) and dart1 (0.751, 0.717): the opening of
#     cargo_impoppable is case 20261204_005825's, whose game.log has "placed dr2
#     (dart) at 0.719,0.692" and "placed dart1 (dart) at 0.751,0.717"; 17 Cargo
#     loss cases placed darts on one of those cells. Chutes' bl_blimps_super
#     (0.414, 0.819), beside the ninja ninja3 (0.452, 0.777): case 20261204_132924
#     placed it there at 13:15:25 with that ninja standing (placed 13:01:57, never sold).
#   Encrypted's sk1 (0.43, 0.419), a skywarden (footprint 6, a dart's) on the
#     crypt's centre octagon: the painted bloon lanes on both sides leave the
#     geometry one cell column there, but the game took the spike factory sp1 on
#     that cell in both Encrypted Impoppable games of 2026-12-02 (bot.log 02:42
#     and 05:02, "placed sp1 (spike) at 0.430,0.411 / 0.430,0.419", journals
#     20261202_022812 and 20261202_043010, the second won) and darts five times
#     (the live map's spot_stats); the live map keeps the cell for small towers.
# An accepted cell stays legal in play for footprints up to
# placement.SHARED_REFUSAL_RADIUS and for no wider one (placement.valid_spots).
# Bazaar's boomerang was named for that same cell "with a dart's footprint";
# it is a unit wider, the executor found nothing legal near its pin and placed
# it across the map, and round 9 was lost three times (cases
# 20261113_145054, 20261113_160008 and 20261205_025133_Bazaar_chimps). So a
# pin named here is either one of the smallest towers, or a wider tower with
# a cell legal for its own footprint within EXCUSED_NEAR_CELLS of the pin on
# the empty map, where the executor's search round its pin stands it.
GAME_ACCEPTED = {"ravine_magic_only": {"nM"}, "ravine_half_cash": {"nM"}, "bazaar_chimps": {"x4"}, "cargo_impoppable": {"dr2", "dart1"},
                 # the two right-bank cells the won Cargo Impoppable game placed its darts on
                 # (dr2, dart1); the guide build stands its snipers there
                 "cargo_chimps_guide": {"s1", "s3"},
                 "chutes_impoppable": {"bl_blimps_super"}, "encrypted_chimps": {"sk1"},
                 # case 20261112_093009 (game.log): "placed sn1 (sniper) at 0.158,0.129",
                 # "placed n4 (ninja) at 0.692,0.138"; neither cell refused since
                 "midnightmansion_impoppable": {"sn1", "n4"}}

# Pins on moving ground that were legal only through float residue in
# mapgeom.steady_spots (fixed 2026-12-06): Ezili "at the hub of the big gear"
# (0.51, 0.845), a cell that drifts 133 units and reaches no track, and
# Sanctuary's dr1 (0.414, 0.888). The game itself takes towers anywhere on a
# gear or a platform; it is the bot's steady rule that now turns them down,
# so the executor places these towers by role instead. Their medals are won
# (Geared Easy, Medium and Military Only; Sanctuary Medium and Reverse)
# except Geared Deflation, whose plan never counted the hero.
STEADY_RESIDUE = {"geared_easy": {"hero"}, "geared_medium": {"hero"}, "geared_military_only": {"hero"},
                  "geared_deflation": {"hero"}, "sanctuary_medium": {"dr1"}}

EXCUSED_NEAR_CELLS = 3


def test_game_accepted_pins_are_small_or_have_legal_ground_beside_them():
    """Every pin excused from the legality check exists in its build and is a
    tower small enough for the executor to stand on an accepted cell, or has a
    cell legal for its own footprint within EXCUSED_NEAR_CELLS of the pin."""
    import numpy as np
    strategies = map_strategies()
    for sid, ids in GAME_ACCEPTED.items():
        s = strategies[sid]
        places = {st.get("id"): st for st in s.get("plan") or [] if st.get("do") == "place"}
        for tid in ids:
            assert tid in places, (sid, tid, "no such place step")
            kind = places[tid]["kind"]
            hero = s.get("hero") if kind == "hero" else None
            if PL.footprint_radius(kind, hero) <= PL.SHARED_REFUSAL_RADIUS:
                continue
            m = model(s["map"])
            cx, cy = m.frac_to_cell(*places[tid]["at"])
            ok = PL.valid_spots(m, kind, hero, [])
            ys, xs = np.nonzero(ok)
            near = ((xs - cx) ** 2 + (ys - cy) ** 2).min() ** 0.5 if len(xs) else float("inf")
            assert near <= EXCUSED_NEAR_CELLS, (sid, tid, kind, round(float(near), 1))


def test_map_strategy_spots_are_legal():
    """Every `at` in plan/fill order is a legal spot for its tower; an answer
    step that re-places a planned tower uses that tower's own spot. A pin in
    GAME_ACCEPTED is not checked itself, but still takes its room from the
    towers placed after it."""
    for sid, s in map_strategies().items():
        hero = s.get("hero")
        spots, where = [], {}
        proven = {tuple(st["at"]) for st in s.get("plan") or []
                  if st.get("do") == "place"
                  and st.get("id") in GAME_ACCEPTED.get(sid, set()) | STEADY_RESIDUE.get(sid, set())}
        for st in (s.get("plan") or []) + (s.get("fill") or []):
            if st.get("do") == "clear":
                spots.append(("clear", st.get("obstacle"), None))
            if st.get("do") == "place" and st.get("at"):
                kind = st["kind"]
                spots.append((kind, hero if kind == "hero" else None, tuple(st["at"])))
                where[st.get("id")] = tuple(st["at"])
        bad = [b for b in illegal_spots(s["map"], spots, longest(s["modes"])) if b[2] not in proven]
        assert not bad, (sid, bad)
        for steps in (s.get("answers") or {}).values():
            for st in steps:
                if st.get("do") == "place" and st.get("at"):
                    if st.get("id") in where:
                        # re-placing a planned tower: at that tower's own spot
                        assert where[st["id"]] == tuple(st["at"]), (sid, st)
                    else:
                        # a tower of the answer's own: a legal spot
                        kind = st["kind"]
                        one = [(kind, hero if kind == "hero" else None, tuple(st["at"]))]
                        assert not illegal_spots(s["map"], one, longest(s["modes"])), (sid, st)


# The threat simulation of every map strategy lives in
# tests/test_map_threat_sim_offline.py: it takes over an hour in one process
# since the Impoppable map builds, so tools/check.py runs it in shards.


if __name__ == "__main__":
    import inspect
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and inspect.isfunction(fn):
            try:
                fn()
                print("ok  ", name)
            except Exception as e:  # noqa: BLE001 - report every failure, then fail the run
                fails += 1
                import traceback
                traceback.print_exc()
                print("FAIL", name, repr(e)[:600])
    print("all passed" if not fails else f"{fails} failed")
    sys.exit(1 if fails else 0)
