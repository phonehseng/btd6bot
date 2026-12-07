"""From Sandbox measurements to calibration proposals: the sandbox lab's maths.

The lab (sandbox.py, sandbox_procedures.py) writes what it saw into
data/sandbox/results/*.json. This module turns those results into
  * predictions of what the damage model says about the very same set-up
    (the model is asked, never edited),
  * a comparison (the "live over model" ratio of every experiment),
  * proposals under data/sandbox/proposals/ - a human or a developer session
    decides whether to apply one; nothing here changes dps_model.py,
    mapgeom.py or any build,
  * one Markdown report per experiment under data/sandbox/reports/.

Everything that does not need the game is plain functions on dicts, tested
offline (tests/test_sandbox_analysis_offline.py): the estimators are tried on
synthetic runs whose answer is known.

The common yardstick: "equivalent strength"
-------------------------------------------
dps_model plays a round against stations at a `strength` (1.0 = as modelled,
2.0 = every tower twice as strong). equivalent_strength() finds the strength
at which the model would have popped exactly as many bloons as the live game
did. 1.0 means the model is right for that tower and stream; 0.5 means the
live tower is twice as weak as modelled (the model is optimistic: skywardens
were rated about 2x live), 2.0 that it is twice as strong (the model is
pessimistic: the starter sniper's line of sight).
"""
from __future__ import annotations

import json
import math
import statistics
import time
from pathlib import Path
from types import SimpleNamespace

from . import sandbox_queue as Q

# A ratio this far from 1.0 is worth a proposal; closer is noise at the
# precision of a few pops. The thresholds are the lab's, not the model's.
PROPOSE_BELOW = 0.8
PROPOSE_ABOVE = 1.25
MIN_RUNS = 1            # runs of the same set-up needed before a proposal (the report always shows them)
STRENGTH_LO, STRENGTH_HI = 1 / 16, 16.0      # the model's own margin search bounds (dps_model.MARGIN_LO/HI)
SANDBOX_MODE = {"easy": "easy", "medium": "medium", "hard": "hard"}   # Sandbox difficulty -> model mode
SATURATED_LEAK = (0.08, 0.92)    # a stream that leaks less / more than this says only "at least"/"at most"


# ---------------------------------------------------------------------------
# Bloons
# ---------------------------------------------------------------------------

def game_bloon_id(bloon, camo=False, regrow=False, fortified=False, table=None):
    """The game's id for a Sandbox bloon with properties ("RedRegrowCamo",
    "LeadFortified"): the lower-case grid name, capitalised, plus the
    properties in the game's order. Falls back to the plain bloon when the
    game has no such variant (the model's table is the authority)."""
    if table is None:
        from . import dps_model as D
        table = D.bloon_table()
    base = bloon.capitalize()
    name = base + ("Regrow" if regrow else "") + ("Camo" if camo else "") + ("Fortified" if fortified else "")
    for candidate in (name, base + ("Fortified" if fortified else ""), base + ("Camo" if camo else ""), base):
        if candidate in table:
            return candidate
    return base


def nodes(bloon_id):
    """Pops needed to take a bloon completely apart: every layer node of its
    tree counts once (the pop counter counts popped layers)."""
    from . import dps_model as D
    return sum(n for _, n, _ in D.subtree(bloon_id))


def stream_groups(bloon_id, count, spacing_s):
    """The model's spawn-group form of a Sandbox stream: `count` bloons
    `spacing_s` apart starting at 0. A single bloon is a group of one."""
    end = max(0.0, (count - 1) * spacing_s)
    return [{"id": bloon_id, "count": float(count), "start_s": 0.0, "end_s": end}]


# ---------------------------------------------------------------------------
# The model, asked about a Sandbox set-up
# ---------------------------------------------------------------------------

def load_model(map_name):
    """The map's MapModel as the bot plays it: the saved model with the
    game's geometry applied when the saved one lacks the geometry grids
    (what runner._refresh_map_geometry does before a game)."""
    from . import mapgeom
    from .layout import LAYOUTS
    from .maplearn import MapModel
    model = MapModel.load(map_name, LAYOUTS["16:10"]["playfield"])
    if not (model.scanned("land") and model.has_geometry_grids()):
        geom = mapgeom.load(map_name)
        if geom is not None:
            mapgeom.apply(model, geom)
    return model


class ModelBench:
    """The damage model on one map and mode, built once and asked many
    questions. Mirrors forecast.RoundForecast (what the live bot uses)."""

    def __init__(self, map_name, mode, hero=None):
        from .forecast import RoundForecast
        self.map_name, self.mode = map_name, mode
        model = load_model(map_name)
        sight = getattr(model, "sight", None)
        heights = (getattr(model, "sight_height", None), getattr(model, "ground_height", None))
        self.fc = RoundForecast(map_name, mode, sight_grid=sight, sight_heights=heights, hero=hero)
        if not self.fc._ready():
            raise ValueError(f"no damage model for {map_name!r}")
        self.track = self.fc.track
        self.model = model

    @staticmethod
    def towers(specs):
        """Tower records the forecast reads from specs [{tid, kind, tiers, at}]."""
        return [SimpleNamespace(tid=s.get("tid", f"t{i}"), kind=s["kind"], tiers=tuple(s.get("tiers") or (0, 0, 0)),
                                x=s["at"][0], y=s["at"][1]) for i, s in enumerate(specs)]

    def stations(self, specs, hero_level=None, pressed=True):
        return self.fc.stations(self.towers(specs), hero_level, pressed) or []

    def play(self, specs, groups, strength=1.0, scenario=0, hero_level=None, rnd=None):
        """The model's RoundResult of a stream or round against these towers
        (one scenario of the map's lanes)."""
        from . import dps_model as D
        stations = self.stations(specs, hero_level)
        lots = D.groups_lots(self.mode, groups, self.track, scenario=scenario, rnd=rnd)
        return D._play(stations, self.track, lots, strength)

    def pops(self, specs, groups, strength=1.0, scenario=0, hero_level=None, rnd=None):
        """Pops the model expects (layers popped = layers sent - layers that
        leaked), with the total sent."""
        res = self.play(specs, groups, strength, scenario, hero_level, rnd)
        sent = sum(g["count"] * nodes(g["id"]) for g in groups)
        leaked = sum(n * nodes(b) for b, n in res.leaked.items())
        return max(0.0, sent - leaked), sent

    def equivalent_strength(self, specs, groups, live_pops, scenario=0, hero_level=None, iterations=12):
        """The strength at which the model pops `live_pops`: (value, note).
        note is "" for a real estimate, ">= 16" / "<= 1/16" when even the
        model's bounds do not reach the live count (a saturated stream says
        only that the tower is at least that strong)."""
        lo, hi = STRENGTH_LO, STRENGTH_HI
        p_lo, sent = self.pops(specs, groups, lo, scenario, hero_level)
        p_hi, _ = self.pops(specs, groups, hi, scenario, hero_level)
        if live_pops >= p_hi - 1e-6:
            return hi, ">= %g" % hi
        if live_pops <= p_lo + 1e-6:
            return lo, "<= 1/16"
        for _ in range(iterations):          # geometric bisection: strengths are ratios
            mid = math.sqrt(lo * hi)
            p, _ = self.pops(specs, groups, mid, scenario, hero_level)
            lo, hi = (mid, hi) if p < live_pops else (lo, mid)
        return math.sqrt(lo * hi), ""

    def visible_share(self, specs, with_sight=True):
        """Share of the map's route length the first tower's zone covers, with
        the map's line-of-sight blockers or without: the model's own idea of
        what a spot can see. Also the zone's entry and length per route."""
        from . import dps_model as D
        tw = self.towers(specs)
        saved = self.fc.sight
        try:
            self.fc.sight = saved if with_sight else None
            st = self.fc._build_stations(tw[:1])
        finally:
            self.fc.sight = saved
        if not st:
            return {"share": 0.0, "routes": []}
        zones = st[0].zones
        routes = []
        for z, path in zip(zones, self.track.paths):
            routes.append({"entry": None if z is None else round(z.entry, 1),
                           "length": 0.0 if z is None else round(z.length, 1),
                           "route": round(path["length"], 1)})
        total = sum(r["route"] for r in routes) or 1.0
        return {"share": sum(r["length"] for r in routes) / total, "routes": routes}

    def crossing_seconds(self, bloon_id):
        """Seconds a lone bloon needs from its spawn to the exit, per route
        (length / speed with the mode's speed multiplier)."""
        from . import dps_model as D
        v = D.layer(bloon_id).speed * D.mode_rules(self.mode)["speed"]
        return [round(p["length"] / v, 2) for p in self.track.paths]

    def reload_seconds(self, kind, tiers):
        """Seconds between the main attack's shots of a tower, from the model's
        own profile (1 / its first source's shots per second); None when the
        profile has no source. Used when a result does not carry the reload."""
        from . import dps_model as D
        prof = D.profile(kind, tuple(tiers or (0, 0, 0)))
        shots = prof.sources[0].shots if prof and prof.sources else 0.0
        return 1.0 / shots if shots else None

    def bloon_speed(self, bloon_id):
        """World units per second a bloon moves at in this mode (the model's)."""
        from . import dps_model as D
        return D.layer(bloon_id).speed * D.mode_rules(self.mode)["speed"]

    def round_last_exit(self, rnd):
        """The time the last bloon of round `rnd` would reach the exit if
        nothing popped it: the longest spawn time + route length / speed."""
        from . import dps_model as D
        worst = 0.0
        for scenario in self.scenarios_of(rnd):
            for lot in D.round_lots(self.mode, rnd, self.track, scenario):
                length = self.track.paths[lot.path]["length"]
                worst = max(worst, lot.t0 + length / max(lot.speed, 1e-6))
        return worst

    def scenarios_of(self, rnd):
        try:
            return list(self.track.scenarios_in(rnd)) or [0]
        except Exception:
            return [0]


# ---------------------------------------------------------------------------
# Designing an informative stream
# ---------------------------------------------------------------------------

STREAM_COUNTS = (10, 20, 40, 80, 160, 320)
DEFAULT_SPACING_UNITS = 6            # 0.6 s at the default unit of 0.1 s: dense against any tower's reload
INFORMATIVE_LEAK = (0.30, 0.70)      # model leak share the design aims for


def design_stream(bench, specs, bloon_id, spacing_s, counts=STREAM_COUNTS):
    """The smallest count of bloons for which the model leaks between 30% and
    70% of the stream against these towers: a stream that is all popped, or
    all leaked, tells only an inequality. Returns (count, model leak share).
    Falls back to the count closest to a 50% leak."""
    best = None
    for n in counts:
        groups = stream_groups(bloon_id, n, spacing_s)
        pops, sent = bench.pops(specs, groups)
        leak = 1.0 - pops / sent if sent else 0.0
        if INFORMATIVE_LEAK[0] <= leak <= INFORMATIVE_LEAK[1]:
            return n, leak
        if best is None or abs(leak - 0.5) < abs(best[1] - 0.5):
            best = (n, leak)
    return best


# ---------------------------------------------------------------------------
# Estimators (pure: tested on synthetic runs)
# ---------------------------------------------------------------------------

def window_from_pops(pops, count, spacing_s, reload_s, speed):
    """How long a stretch of the route a single-target tower sees, from the
    pops of a DENSE stream (bloons closer together than the tower's reload).

    A tower that shoots every `reload_s` while any bloon is in view fires
    over the union of the bloons' visible spells: (count-1) x spacing_s (the
    stream's own length) plus the spell one bloon spends in view. So
    pops x reload_s = stream length + spell, i.e. spell = pops x reload_s -
    (count-1) x spacing_s, and the stretch = spell x speed (world units).
    Returns (spell seconds, stretch units); (0, 0) when the pops are too few
    to say (the stream outlasted the shots)."""
    spell = max(0.0, pops * reload_s - (count - 1) * spacing_s)
    return spell, spell * speed


def window_from_series(series, count, spacing_s, spawn_t, speed):
    """The first and last route positions a tower popped at, from the
    pop-count-over-time series [(t, pops)] of a dense stream (t in game
    seconds from the send, spawn_t the time the first bloon appeared).

    The first pop happens when bloon 0 enters the tower's view: its position
    is speed x (t_first - spawn_t). The last pop is the last bloon (number
    count-1, spawned (count-1) x spacing_s later) leaving the view, so the
    window's end is speed x (t_last - spawn_t - (count-1) x spacing_s); it
    can be short by up to one reload. Returns (start, end) in world units,
    or None when no pop was seen."""
    ups = [(t, p) for (t, p), (_, q) in zip(series[1:], series[:-1]) if p is not None and q is not None and p > q]
    first = next(((t, p) for t, p in series if p), None)
    if first is None:
        return None
    t_first = first[0]
    t_last = ups[-1][0] if ups else t_first
    start = speed * (t_first - spawn_t)
    end = speed * (t_last - spawn_t - (count - 1) * spacing_s)
    return start, max(start, end)


def popped_share(pops_by_tower, sent_pops):
    """Share of the pops a round needs that the towers' counters add up to
    (capped at 1: overkill pops and abilities can count a layer twice)."""
    total = sum(v for v in pops_by_tower.values() if v is not None)
    return min(1.0, total / sent_pops) if sent_pops else 0.0


def cash_popped_share(cash_gain, cash_pop, bonus, bonus_paid):
    """Share of a round's pops from the cash it paid: the pops pay their
    layers one for one (data/rounds.json cash_pop), and Sandbox may or may
    not add the end-of-round bonus (UiState.round_bonus_paid)."""
    if not cash_pop:
        return None
    gain = cash_gain - (bonus if bonus_paid else 0.0)
    return max(0.0, min(1.0, gain / cash_pop))


def median_ratio(values):
    values = [v for v in values if v is not None and v > 0]
    return statistics.median(values) if values else None


# ---------------------------------------------------------------------------
# Analysing one result
# ---------------------------------------------------------------------------

def mode_of(result):
    diff = (result.get("measurements") or {}).get("difficulty") or result["params"].get("difficulty")
    return SANDBOX_MODE.get(diff, "medium")


def analyse(result, bench=None):
    """The analysis dict of a result document (or None for a kind with
    nothing to compare). `bench`: a ModelBench to reuse (tests pass a fake)."""
    fn = ANALYSERS.get(result.get("kind"))
    return fn(result, bench) if fn else None


def _bench_for(result, bench, hero=None):
    return bench or ModelBench(result["params"]["map"] if result["params"].get("map") else
                               result["measurements"]["map"], mode_of(result), hero=hero)


def _spec(tower, i=0):
    """A tower spec of a result's params as the model reads it."""
    return {"tid": tower.get("tid", f"t{i}"), "kind": tower["kind"], "tiers": tower.get("tiers") or [0, 0, 0],
            "at": tower["at"]}


def analyse_throughput(result, bench=None):
    """Live pops against the model's, per run, for one tower on one stream."""
    m, prm = result["measurements"], result["params"]
    bench = _bench_for(result, bench, hero=prm["tower"].get("hero"))
    specs = [_spec(prm["tower"])] + [_spec(s, i + 1) for i, s in enumerate(prm.get("support") or [])]
    rows = []
    for run in m.get("runs", []):
        bid = game_bloon_id(prm["bloon"], run.get("camo"), run.get("regrow"), run.get("fortified"))
        groups = stream_groups(bid, run["count"], run["spacing_s"])
        live = run.get("pops")
        if live is None:
            rows.append({"count": run["count"], "live_pops": None, "note": "pop count unreadable"})
            continue
        model_pops, sent = bench.pops(specs, groups, hero_level=run.get("hero_level"))
        strength, note = bench.equivalent_strength(specs, groups, min(live, sent), hero_level=run.get("hero_level"))
        leak = 1.0 - min(live, sent) / sent if sent else 0.0
        if not note and not (SATURATED_LEAK[0] <= leak <= SATURATED_LEAK[1]):
            note = "saturated: the stream was " + ("almost all popped" if leak < SATURATED_LEAK[0] else "almost all leaked")
        rows.append({"count": run["count"], "spacing_s": run["spacing_s"], "sent_pops": sent,
                     "live_pops": live, "model_pops": round(model_pops, 1), "live_leak": round(leak, 3),
                     "model_leak": round(1.0 - model_pops / sent, 3) if sent else 0.0,
                     "equivalent_strength": round(strength, 3), "note": note})
    usable = [r["equivalent_strength"] for r in rows if r.get("equivalent_strength") and not r["note"]]
    return {"kind": "throughput", "tower": prm["tower"], "bloon": prm["bloon"], "runs": rows,
            "live_over_model": median_ratio(usable), "bounds_only": not usable}


def analyse_sight(result, bench=None):
    """The line-of-sight test: pops at each spot against the model's, and
    against the control spot that sees everything."""
    m, prm = result["measurements"], result["params"]
    bench = _bench_for(result, bench)
    out = []
    control = m.get("control")
    for spot in m.get("spots", []):
        spec = {"tid": "s1", "kind": prm["kind"], "tiers": prm.get("tiers"), "at": spot["at"]}
        groups = stream_groups(game_bloon_id(prm["bloon"]), spot["count"], spot["spacing_s"])
        model_pops, sent = bench.pops([spec], groups)
        vis_with = bench.visible_share([spec], True)
        vis_without = bench.visible_share([spec], False)
        row = {"at": spot["at"], "live_pops": spot.get("pops"), "model_pops": round(model_pops, 1),
               "model_visible_share": round(vis_with["share"], 3),
               "model_visible_share_without_blockers": round(vis_without["share"], 3)}
        if spot.get("pops") is not None:
            strength, note = bench.equivalent_strength([spec], groups, min(spot["pops"], sent))
            row.update(equivalent_strength=round(strength, 3), note=note)
            if control and control.get("pops"):
                row["live_over_control"] = round(spot["pops"] / control["pops"], 3)
            # the reload and the bloon's speed come from the model when the run
            # did not measure them (the procedures do not): only the bloon's own
            # speed is then compared, never the tower's rate
            reload_s = (spot.get("reload_s") or (control or {}).get("reload_s")
                        or bench.reload_seconds(prm["kind"], prm.get("tiers")))
            speed = spot.get("speed") or m.get("bloon_speed") or bench.bloon_speed(game_bloon_id(prm["bloon"]))
            if reload_s and speed:
                spell, stretch = window_from_pops(spot["pops"], spot["count"], spot["spacing_s"], reload_s, speed)
                row.update(live_spell_s=round(spell, 1), live_stretch_units=round(stretch, 1))
            if spot.get("series") and speed:
                w = window_from_series(spot["series"], spot["count"], spot["spacing_s"],
                                       spot.get("spawn_t", 0.0), speed)
                if w:
                    row.update(live_window_units=[round(w[0], 1), round(w[1], 1)])
        out.append(row)
    ratios = [r.get("equivalent_strength") for r in out if r.get("equivalent_strength") and not r.get("note")]
    return {"kind": "sight", "spots": out, "control": control, "live_over_model": median_ratio(ratios)}


def analyse_opening(result, bench=None):
    """A build's opening: per round, did the live board hold, and what did
    the model say about the same board."""
    m, prm = result["measurements"], result["params"]
    rows = []
    for r in m.get("rounds", []):
        row = {"round": r["round"], "live_leak_share": r.get("leak_share"), "towers": r.get("towers"),
               "clear_s": r.get("clear_s"), "board_complete": r.get("board_complete", True)}
        if r.get("model_margin") is not None:
            row["model_margin"] = r["model_margin"]
        held = r.get("leak_share") is not None and r["leak_share"] < 0.01
        row["held"] = held if r.get("leak_share") is not None else None
        rows.append(row)
    first_fail = next((r["round"] for r in rows if r["held"] is False), None)
    # the model's verdicts that the live run contradicts, both ways
    optimistic = [r["round"] for r in rows if r["held"] is False and (r.get("model_margin") or 0) >= 1.5]
    pessimistic = [r["round"] for r in rows if r["held"] and r.get("model_margin") is not None and r["model_margin"] < 0.9]
    return {"kind": "opening", "strategy": prm.get("strategy"), "rounds": rows, "first_failed_round": first_fail,
            "model_optimistic_rounds": optimistic, "model_pessimistic_rounds": pessimistic}


def analyse_placement(result, bench=None):
    """The game's answers against placement.valid_spots for the same cells."""
    from . import placement as P
    m, prm = result["measurements"], result["params"]
    model = load_model(prm["map"])
    out = {}
    for kind, cells in (m.get("kinds") or {}).items():
        valid = P.valid_spots(model, kind)
        counts = {"agree_ok": 0, "agree_blocked": 0, "model_ok_game_refuses": 0, "model_blocked_game_accepts": 0}
        wrong_ok, wrong_blocked = [], []
        for c in cells:
            truth = c["click"] if c.get("click") is not None else c.get("probe")
            if truth is None or valid is None:
                continue
            cx, cy = model.frac_to_cell(c["at"][0], c["at"][1])
            says = bool(valid[cy, cx])
            if says and truth:
                counts["agree_ok"] += 1
            elif not says and not truth:
                counts["agree_blocked"] += 1
            elif says:
                counts["model_ok_game_refuses"] += 1
                wrong_ok.append(c["at"])
            else:
                counts["model_blocked_game_accepts"] += 1
                wrong_blocked.append(c["at"])
        out[kind] = {"counts": counts, "model_ok_game_refuses": wrong_ok, "model_blocked_game_accepts": wrong_blocked,
                     "cells": len(cells), "no_geometry": valid is None}
    return {"kind": "placement", "map": prm["map"], "kinds": out}


def analyse_crossing(result, bench=None):
    """Seconds a bloon (or a round's last bloon) needs against the model."""
    m, prm = result["measurements"], result["params"]
    bench = _bench_for(result, bench)
    rows = []
    for bloon, secs in (m.get("bloons") or {}).items():
        model = bench.crossing_seconds(game_bloon_id(bloon))
        rows.append({"bloon": bloon, "live_s": secs, "model_s_per_route": model,
                     "ratio": round(secs / statistics.mean(model), 3) if secs and model else None})
    rounds = []
    for r, secs in (m.get("rounds") or {}).items():
        model = bench.round_last_exit(int(r))
        rounds.append({"round": int(r), "live_s": secs, "model_s": round(model, 1),
                       "ratio": round(secs / model, 3) if secs and model else None})
    ratios = [r["ratio"] for r in rows + rounds if r["ratio"]]
    return {"kind": "crossing", "bloons": rows, "rounds": rounds, "live_over_model": median_ratio(ratios)}


ANALYSERS = {"throughput": analyse_throughput, "sight": analyse_sight, "opening": analyse_opening,
             "placement": analyse_placement, "crossing": analyse_crossing}


# ---------------------------------------------------------------------------
# Proposals
# ---------------------------------------------------------------------------

def proposals_from(result, analysis):
    """Calibration proposals (dicts) one analysed result supports. Never
    applied automatically: each names the knob a developer would turn and
    the evidence file."""
    if not analysis:
        return []
    src = {"result": result.get("_file"), "experiment": result["id"], "game": result.get("game")}
    kind, out = analysis["kind"], []
    if kind == "throughput" and analysis.get("live_over_model") and not analysis["bounds_only"]:
        f = analysis["live_over_model"]
        if f < PROPOSE_BELOW or f > PROPOSE_ABOVE:
            t = analysis["tower"]
            out.append({"type": "tower_efficiency", "tower": t["kind"], "tiers": t.get("tiers"),
                        "factor": round(f, 3),
                        "meaning": "live pops equal the model's at strength %.2f: %s" % (
                            f, "the model is optimistic for this tower" if f < 1 else "the model is pessimistic"),
                        "apply": "scale the tower's Source rate in dps_model by this factor (a per-kind table "
                                 "next to TOWER_EFFICIENCY; HERO_RATING / PURSUIT_RATING / LOCKED_HELI_RATING "
                                 "for heroes and helis)", **src})
    elif kind == "sight":
        for s in analysis["spots"]:
            f = s.get("equivalent_strength")
            if f and not s.get("note") and (f < PROPOSE_BELOW or f > PROPOSE_ABOVE):
                out.append({"type": "sight", "spot": s["at"], "factor": f,
                            "model_visible_share": s["model_visible_share"],
                            "model_visible_share_without_blockers": s["model_visible_share_without_blockers"],
                            "meaning": "live pops equal the model's at strength %.2f; the model sees %.0f%% of the "
                                       "track from here (%.0f%% with no blockers at all)" % (
                                           f, 100 * s["model_visible_share"],
                                           100 * s["model_visible_share_without_blockers"]),
                            "apply": "mapgeom sight blockers / placement.needs_line_of_sight for this map and tower "
                                     "(SIGHT_SAMPLES, which cells count as blockers)", **src})
    elif kind == "opening" and (analysis["model_optimistic_rounds"] or analysis["model_pessimistic_rounds"]):
        out.append({"type": "opening", "strategy": analysis["strategy"],
                    "first_failed_round": analysis["first_failed_round"],
                    "model_optimistic_rounds": analysis["model_optimistic_rounds"],
                    "model_pessimistic_rounds": analysis["model_pessimistic_rounds"],
                    "apply": "change the opening (these rounds leak live although the model rated them safe), and "
                             "raise optimize_builds.SAFETY_MARGIN or add the board to tools/opening_rule", **src})
    elif kind == "placement":
        for k, c in analysis["kinds"].items():
            if c["model_ok_game_refuses"] or c["model_blocked_game_accepts"]:
                out.append({"type": "placement", "map": analysis["map"], "tower": k,
                            "refuse": c["model_ok_game_refuses"], "accept": c["model_blocked_game_accepts"],
                            "apply": "MapModel.refuse(surface, cx, cy) for `refuse` and MapModel.accept for `accept` "
                                     "(data/maps/<map>.npz), or fix the geometry rule they show", **src})
    elif kind == "crossing" and analysis.get("live_over_model"):
        f = analysis["live_over_model"]
        if f < 0.92 or f > 1.08:
            out.append({"type": "bloon_speed", "factor": round(f, 3),
                        "meaning": "bloons take %.2fx the modelled time to cross" % f,
                        "apply": "dps_model.mode_rules speed multiplier for this difficulty, or the route lengths", **src})
    return out


def write_proposals(proposals, folder=None, now=None):
    """One JSON file per proposal in data/sandbox/proposals/. Returns the paths."""
    folder = Path(folder or Q.PROPOSALS_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(now or time.time()))
    paths = []
    for i, p in enumerate(proposals):
        name = f"{stamp}_{p['type']}_{p['experiment']}_{i}.json".replace(" ", "_")
        path = folder / name
        path.write_text(json.dumps(p, indent=1), encoding="utf-8")
        paths.append(path)
    return paths


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------

def report_markdown(result, analysis, proposals=()):
    """A short Markdown report of one experiment: the question, the set-up,
    what was measured, what the model says, the proposals."""
    lines = [f"# {result['id']} ({result['kind']})", "",
             f"Question: {result.get('why') or '(not stated)'}", "",
             f"Game: {Q.stamp_key(result.get('game'))}; outcome: {result.get('outcome')}; "
             f"finished {time.strftime('%Y-%m-%d %H:%M', time.localtime(result.get('finished', 0)))}", ""]
    if result.get("flags"):
        lines += ["Flags:"] + [f"- {f}" for f in result["flags"]] + [""]
    if analysis:
        lines += ["## Live against the model", "", "```json", json.dumps(analysis, indent=1, default=str)[:6000], "```", ""]
        f = analysis.get("live_over_model")
        if f:
            lines += [f"Live over model (equivalent strength): **{f:.2f}**", ""]
    else:
        lines += ["No analysis for this kind of result.", ""]
    if proposals:
        lines += ["## Proposals (not applied)", ""] + [f"- {p['type']}: {p.get('meaning') or p.get('apply')}" for p in proposals] + [""]
    return "\n".join(lines)


def analyse_all(results_folder=None, game=None, out_proposals=None, out_reports=None, bench_factory=None, write=True):
    """Analyse every ok result (of one game version when `game` is given),
    write a report per experiment and the proposals. Returns
    [(result id, analysis, proposals)]."""
    done = []
    for result in Q.load_results(results_folder, game=game):
        try:
            analysis = analyse(result, bench_factory(result) if bench_factory else None)
        except Exception as e:           # one broken result must not stop the others
            analysis = {"kind": result.get("kind"), "error": f"{type(e).__name__}: {e}"}
        props = proposals_from(result, analysis) if analysis and "error" not in analysis else []
        if write:
            if props:
                write_proposals(props, out_proposals)
            folder = Path(out_reports or Q.REPORTS_DIR)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{result['id']}.md").write_text(report_markdown(result, analysis, props), encoding="utf-8")
        done.append((result["id"], analysis, props))
    return done
