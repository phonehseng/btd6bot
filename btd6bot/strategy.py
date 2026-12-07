"""Map-independent strategies and the executor that plays them.

A strategy is a YAML build plan (strategies/*.yaml). Steps name *roles*, not
coordinates; the executor turns roles into spots using the learned map model:

  role: dps      maximise covered track (optionally within a progress segment)
  role: support  stand within reach of the towers listed in `near`
  role: exit     cover the last part of the track (spike factories, cleanup)
  role: far      away from the track (banana farms)

Plan steps run in order as cash allows. `fill` steps repeat afterwards to spend
surplus cash; `panic` runs whenever lives drop during a round.

Achievement strategies (strategies/achievements/**/*.yaml)
----------------------------------------------------------
load_all() also loads these. Each one carries `achievement: <name>` (always set,
also `source: "achievements"`), an optional `map:` and a `constraints:` block.
They are *not* general-purpose strategies:

  * usable() rejects every strategy with an `achievement` unless the caller
    passes allow_achievement=True - so a planner that does not know about
    achievements never picks them;
  * load_all() sets `bot_ready` (and `bot_ready_reasons`) on every strategy;
    bot_ready False means "never auto-play", and usable() always rejects it;
  * a strategy pinned to a `map:` also gets planner.maps = [map], and usable()
    rejects other maps when map_name is passed;
  * `extends: <map build id>` marks a plan that is a proven map build plus
    extra steps (extends_problems checks the claim; the planner then judges
    it as that map's own build).

Constraints the executor enforces (see Executor / usable / hero_for):
  allowed_towers, forbidden_towers, land_only, no_income_towers, no_sell,
  max_towers_on_screen, max_towers_purchased (the hero counts as a tower for
  both caps), place_hero: false, hero_allowed: false, required_hero,
  allowed_heroes, forbidden_heroes, no_hero_fallback, no_default_panic,
  no_answers, min_difficulty, map, min_spend_one_tower, keep_out_of_discount;
  wins_needed is informational; no_powers and
  no_continues always hold (the bot never buys powers or continues).
Anything else (exact cash/lives, pop/damage budgets, MK off, map secrets,
event-only tower sets, plans that leak lives) makes the strategy bot_ready False.
"""
import contextlib
import logging
import math
import re
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import yaml

from . import clicktime as CT
from . import reinforce as RF
from . import threats as TH
from . import towers as T
from .strategy_tables import (  # noqa: F401 - re-exported: other modules import these from here
    ABR_SHIFT,
    ANSWERS,
    CAMO_BACKUPS,
    CAMO_LEAD_BULK,
    DIFFICULTY_ORDER,
    EXIT_KINDS,
    HAND_ANSWERS,
    INCOME_TOWERS,
    INCOME_UPGRADES,
    MODE_FAMILY,
    MODE_RULES,
    MODE_TOWER_FILTER,
    NEEDS_CAMO,
    PANIC_KINDS,
    PLAN_EXHAUSTED,
    PRICE_FAMILY,
    RADAR,
    RESERVED_CELLS,
    STRONG_CAMO,
    SUSPECT_CLICK_STREAK,
    TARGETED_ABILITIES,
    THREATS,
    UNREAD_RETRY_S,
    VILLAGE_KEYSTONES,
    _ABR,
    _FIRST_KEYS,
    _STD,
    _all_steps,
    _answer_kinds,
    _answers_from_damage_model,
    _answers_from_game_model,
    _camo_backups_from_data,
    _first_appearance,
    _first_bulk_camo_lead,
    _gives_discount,
    _hero_fits,
    _income_upgrades,
    _more_kinds,
    _norm,
    _paragon_kinds,
    _targeted_abilities,
    _village_keystones,
    _water_fits,
    buyable_answers,
    camo_backup,
    constraints,
    coverage,
    final_build,
    invested_cash,
    legal_cross,
    log,
    parse_cross,
    pops_on_its_own,
    reachable_tier,
    refusals_are_trusted,
    rules,
    strong_camo,
)
from .executor_obstacles import ObstaclesMixin
from .executor_aim import AimMixin
from .executor_surplus import SurplusMixin
from .executor_plan_first import PlanFirstMixin
from .executor_plan_queue import PlanQueueMixin
from .executor_holds import HoldsMixin
from .executor_blimp import BlimpMixin
from .executor_economy import EconomyMixin
from .executor_answers import AnswersMixin
from .executor_decision import DecisionMixin
from .executor_upkeep import UpkeepMixin
from .executor_steps import StepsMixin
from .executor_clock import ClockMixin
from .executor_spot_rules import SpotRulesMixin
from .executor_spots import SpotsMixin


STRAT_DIR = Path(__file__).resolve().parents[1] / "strategies"
ACH_DIR = STRAT_DIR / "achievements"


# -- achievement constraints ----------------------------------------------------------
# Constraint keys the bot enforces (or that always hold for this bot).
ENFORCED_CONSTRAINTS = {
    "allowed_towers", "forbidden_towers", "land_only", "no_income_towers", "no_sell",
    "max_towers_on_screen", "max_towers_purchased",
    "place_hero", "hero_allowed", "required_hero", "allowed_heroes", "forbidden_heroes",
    "no_hero_fallback", "no_default_panic", "no_answers", "min_difficulty", "wins_needed",
    "min_spend_one_tower",   # {id, amount}: Executor._note_spend logs what it paid (_spend_problems)
    "keep_out_of_discount",  # {id}: no village ever gets a discount tier (Executor._discount_forbidden)
    "no_powers",      # the bot never buys or uses powers (menus.FORBIDDEN)
    "no_continues",   # the bot never continues (menus.leave_defeat)
}
# Constraint keys a screen bot cannot enforce -> bot_ready False (reason).
UNENFORCEABLE_CONSTRAINTS = {
    "one_tower_damage_min": "needs a per-tower damage meter",
    "other_towers_pop_budget": "needs per-tower pop counts (pop budget)",
    "spend_exact": "needs an exact cash total",
    "mk": "Monkey Knowledge cannot be toggled by the bot",
    "map_secret": "needs a hand-calibrated map-secret click sequence",
    "no_removables": "removable-obstacle rule / precise hidden spots",
    "dynamic_tower_set": "tower set is read from an event screen at play time",
    "event_window_utc": "only playable inside an event window",
}
# Constraint keys that would break the owner's hard rules (never deliberately
# lose lives or games, never spend Monkey Money on continues).
SAFETY_CONSTRAINTS = {
    "end_lives_exact": "SAFETY: requires deliberately leaking lives",
    "lives_lost_exact": "SAFETY: requires deliberately leaking lives",
    "no_life_gain": "SAFETY: part of a deliberate-leak plan",
    "conflicts_with_rule": "SAFETY: conflicts with an owner rule",
    "requires_continue": "SAFETY: requires a Monkey Money continue",
    "leak_lives": "SAFETY: requires deliberately leaking lives",
}
SAFETY_ACHIEVEMENTS = {
    "livingontheedge": "SAFETY: needs deliberately leaked lives (end on exactly 1 life)",
    "illbeback": "SAFETY: needs a Monkey Money continue",
    "snapofyourfingers": "SAFETY: needs exactly 100 deliberately leaked lives",
}
STEP_KEYS = {"do", "id", "kind", "role", "segment", "near", "near_radius", "round", "max",
             "target", "to", "mode",
             "modes",      # only in these game modes (Executor._step_allowed), e.g. [half_cash]
             "not_maps",   # skipped on these maps (Executor._step_allowed), e.g. [Covered Garden]
             "at",         # exact spot [fx, fy] (screen fractions) from a map's own build
             "lane",       # "blimp": score only the track blimps ride (Executor.pick_spots)
             "obstacle",   # do: clear - the removable obstacle's name in the map file
             "name",       # do: ability - the ability (TARGETED_ABILITIES)
             "when",       # do: ability - {round, hero_level_min, hero_level_max, min_margin}
             "min_value",  # do: ability - the target's least worth (table price of its tiers)
             "point",      # do: target - [fx, fy] or a name the tower fires at (targetpoint.py)
             "needs_confirmed",  # do: target - the build needs the point: playable only once the
                                 # flow is confirmed live (targetpoint.confirmed)
             "extra"}      # do: paragon - dollars on the cash slider (default: paragon.extra_target)
# min_margin: the damage model must rate every round left (the one being
# played to the mode's last) at least this high on the board without the
# target, or the step waits (Executor._sacrifice_margin).
# max_seconds_into_round: the step fires only this soon after a round
# started (Executor._round_age), when the round's bloons are still near the
# entrance and the target is shooting at nothing the rest of the defence
# cannot reach yet; otherwise it waits for the next round's start.
# calm_rounds: no lives may have fallen in the round being played or the
# calm_rounds - 1 before it (Executor.lives_fell_lately).
ABILITY_WHEN_KEYS = {"round", "hero_level_min", "hero_level_max", "min_margin",
                     "max_seconds_into_round", "calm_rounds"}


UNSUPPORTED_STEP_KEYS = {
    "avoid": "spot avoidance (`avoid`) is not implemented by pick_spot",
    "avoid_radius": "spot avoidance (`avoid`) is not implemented by pick_spot",
    "note": "hand-calibrated placement notes (`note`) cannot be followed",
}
TARGET_MODES = {"first", "last", "close", "strong"}  # cycled by Game.target()
# Targeting words that take a point: allowed only on a `do: target` step
# that gives one (`point`, set by targetpoint.set_point).
POINT_MODES = {"locked", "lock"}


def validate(strat):
    """Structural problems of a strategy (unknown towers/heroes/modes, illegal
    crosspaths, dangling ids, steps that break its own constraints)."""
    probs = []
    c = constraints(strat)
    for m in strat.get("modes") or []:
        if m not in MODE_RULES:
            probs.append(f"unknown mode {m}")
    for where, st in _all_steps(strat):
        for m in st.get("modes") or ():
            if m not in MODE_RULES:
                probs.append(f"unknown mode {m} in a step's modes [{where}]")
        for m in st.get("not_maps") or ():
            try:
                from .account import canonical_map
                canonical_map(m)
            except KeyError:
                probs.append(f"not_maps: {m!r} is not a real map [{where}]")
    hero = strat.get("hero")
    if hero is not None and hero not in T.HEROES:
        probs.append(f"unknown hero {hero}")
    for k in ("required_hero",):
        if c.get(k) is not None and c[k] not in T.HEROES:
            probs.append(f"unknown hero {c[k]} in {k}")
    for k in ("allowed_heroes", "forbidden_heroes"):
        for h in c.get(k) or []:
            if h not in T.HEROES:
                probs.append(f"unknown hero {h} in {k}")
    if c.get("min_difficulty") is not None and c["min_difficulty"] not in DIFFICULTY_ORDER:
        probs.append(f"unknown min_difficulty {c['min_difficulty']}")
    for k in ("max_towers_on_screen", "max_towers_purchased"):
        if c.get(k) is not None and not (isinstance(c[k], int) and c[k] >= 1):
            probs.append(f"{k} must be a positive integer")
    for k in ("allowed_towers", "forbidden_towers"):
        for t in c.get(k) or []:
            if t not in T.TOWERS:
                probs.append(f"unknown tower {t} in {k}")
    # planner.towers is the per-path unlock requirement over all towers of a kind
    # (e.g. ninja 4-0-2 + 2-0-4 -> [4, 0, 4]), not one tower's crosspath
    for kind, tiers in ((strat.get("planner") or {}).get("towers") or {}).items():
        if kind not in T.TOWERS:
            probs.append(f"planner: unknown tower {kind}")
        elif len(list(tiers)) != 3 or not all(0 <= x <= 5 for x in tiers):
            probs.append(f"planner: bad tiers {kind} {tiers}")
    # `starter: {kind, at}`: the tower Match adds beside a lone opener in a
    # one-life game (match.Match._starter_spec)
    starter = strat.get("starter")
    if starter is not None and starter != "none":   # none: no starter at all (match.Match._no_starter)
        if not isinstance(starter, dict) or set(starter) - {"kind", "at"}:
            probs.append("starter: must be {kind: <tower>, at: [fx, fy]} or none")
        elif starter.get("kind") not in T.TOWERS:
            probs.append(f"starter: unknown tower {starter.get('kind')}")
        elif starter.get("at") is not None and not (
                isinstance(starter["at"], (list, tuple)) and len(starter["at"]) == 2
                and all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in starter["at"])):
            probs.append(f"starter: bad spot {starter['at']!r} (two screen fractions)")
    placed = {}
    for where, st in _all_steps(strat):
        if st.get("do") == "place" and st.get("id"):
            placed[st["id"]] = st.get("kind")
    merged = {}
    allowed = set(c["allowed_towers"]) if c.get("allowed_towers") is not None else None
    forbidden = set(c.get("forbidden_towers") or ())
    for where, st in _all_steps(strat):
        do = st.get("do")
        if do not in ("place", "upgrade", "target", "sell", "clear", "ability", "paragon"):
            probs.append(f"{where}: unknown step {do!r}")
            continue
        if do == "ability":
            probs += _ability_problems(strat, where, st, placed)
            continue
        if do == "paragon":
            probs += _paragon_problems(strat, where, st)
            continue
        if do == "clear":
            if not st.get("obstacle"):
                probs.append(f"{where}: clear without obstacle")
            continue
        kind = st.get("kind")
        if kind is not None and kind != "hero" and kind not in T.TOWERS:
            probs.append(f"{where}: unknown tower {kind}")
            continue
        if do == "place":
            if kind is None:
                probs.append(f"{where}: place without kind")
            elif kind != "hero" and ((allowed is not None and kind not in allowed) or kind in forbidden):
                probs.append(f"{where}: places {kind}, which its constraints forbid")
            elif kind == "hero" and (c.get("place_hero") is False or c.get("hero_allowed") is False):
                probs.append(f"{where}: places the hero although place_hero is false")
        if do == "upgrade":
            try:
                t = parse_cross(st["to"])
            except (KeyError, ValueError):
                probs.append(f"{where}: bad upgrade target {st.get('to')!r}")
                continue
            if not legal_cross(t):
                probs.append(f"{where}: illegal crosspath {st['to']}")
            if st.get("id"):
                if st["id"] not in placed:
                    probs.append(f"{where}: upgrade of {st['id']}, which is never placed")
                m = merged.setdefault(st["id"], [0, 0, 0])
                merged[st["id"]] = [max(a, b) for a, b in zip(m, t)]
        if do in ("target", "sell") and st.get("id") and st["id"] not in placed:
            probs.append(f"{where}: {do} of {st['id']}, which is never placed")
        if st.get("point") is not None:
            probs += _point_problems(strat, where, st, placed)
        for n in st.get("near") or []:
            if n not in placed:
                probs.append(f"{where}: near {n}, which is never placed")
    probs += _spend_problems(strat, placed, merged)
    for tid, t in merged.items():
        if not legal_cross(t):
            probs.append(f"{tid}: upgrade targets combine to an illegal crosspath "
                         f"{'-'.join(map(str, t))}")
    return probs


def _spend_problems(strat, placed, merged):
    """Problems of `min_spend_one_tower: {id, amount}` and
    `keep_out_of_discount: {id}` (Josh's Constant: $40,870 on one Spike
    Factory). The tower must be placed and its final tiers must cost at
    least `amount` at the mode's table prices (Hard for CHIMPS); a village
    discount on the base or tiers 1-3 would take it under, so with
    keep_out_of_discount no step may give any village a discount tier (the
    executor refuses them too: Executor._discount_forbidden), which keeps
    every purchase of the tower at full price wherever it stands."""
    c = constraints(strat)
    probs = []
    spend, keep = c.get("min_spend_one_tower"), c.get("keep_out_of_discount")
    for key, val in (("min_spend_one_tower", spend), ("keep_out_of_discount", keep)):
        if val is None:
            continue
        if not isinstance(val, dict) or not val.get("id"):
            probs.append(f"{key} must name the tower: {{id: <tower id>{', amount: <dollars>' if key.startswith('min') else ''}}}")
        elif val["id"] not in placed:
            probs.append(f"{key}: {val['id']} is never placed")
    if isinstance(spend, dict) and spend.get("id") in placed:
        amount = spend.get("amount")
        tid = spend["id"]
        if not (isinstance(amount, int) and amount > 0):
            probs.append("min_spend_one_tower: amount must be a positive whole number of dollars")
        else:
            fams = {PRICE_FAMILY.get(m, "hard") for m in strat.get("modes") or ["chimps"]}
            final = tuple(merged.get(tid, (0, 0, 0)))
            for fam in sorted(fams):
                full = T.total_cost(placed[tid], final, fam)
                if full < amount:
                    probs.append(f"min_spend_one_tower: {tid} ends at {'-'.join(map(str, final))}, "
                                 f"${full:,} at {fam} prices, under ${amount:,}")
    if isinstance(keep, dict):
        for where, st in _all_steps(strat):
            if st.get("do") != "upgrade":
                continue
            kind = st.get("kind") or placed.get(st.get("id"))
            try:
                if _gives_discount(kind, parse_cross(st["to"])):
                    probs.append(f"{where}: gives a village a discount tier ({st['to']}) although "
                                 f"keep_out_of_discount keeps {keep.get('id')} at full price")
            except (KeyError, ValueError):
                pass
    return probs


def _point_problems(strat, where, st, placed):
    """Problems of a step's `point` (validate): only on a `do: target` step
    of a tower that takes a point (targetpoint.POINT_KINDS), and a point
    that is two screen fractions, "track" or a named point of the map."""
    from . import targetpoint as TP
    if st.get("do") != "target":
        return [f"{where}: `point` belongs on a `do: target` step"]
    probs = []
    kind = st.get("kind") or placed.get(st.get("id"))
    if kind not in TP.POINT_KINDS:
        probs.append(f"{where}: {kind} takes no target point (only {', '.join(sorted(TP.POINT_KINDS))})")
    if not TP.valid_point(st["point"], strat.get("map")):
        probs.append(f"{where}: bad target point {st['point']!r} ([fx, fy], track or a named point"
                     f" of {strat.get('map') or 'the map'})")
    return probs


def _ability_problems(strat, where, st, placed):
    """Problems of one `do: ability` step (validate): a known targeted
    ability of the strategy's own hero, given a placed, non-hero tower,
    only in the plan (an answer or fill step would fire it at any time)."""
    probs = []
    spec = TARGETED_ABILITIES.get(st.get("name"))
    if spec is None:
        return [f"{where}: unknown targeted ability {st.get('name')!r} "
                f"(known: {', '.join(sorted(TARGETED_ABILITIES))})"]
    hero = constraints(strat).get("required_hero") or strat.get("hero")
    if hero != spec["hero"]:
        probs.append(f"{where}: {st['name']} is {spec['hero']}'s ability, the strategy's hero is {hero}")
    if not where.startswith("plan"):
        probs.append(f"{where}: an ability step belongs in the plan")
    tgt = st.get("target")
    if not tgt or tgt not in placed:
        probs.append(f"{where}: ability target {tgt!r} is never placed")
    elif placed[tgt] == "hero":
        probs.append(f"{where}: ability target {tgt!r} is the hero")
    when = st.get("when") or {}
    if not isinstance(when, dict) or set(when) - ABILITY_WHEN_KEYS:
        probs.append(f"{where}: ability `when` takes only {sorted(ABILITY_WHEN_KEYS)}")
    elif when.get("hero_level_min") is not None and when["hero_level_min"] < spec["level"]:
        probs.append(f"{where}: hero_level_min {when['hero_level_min']} is below "
                     f"{st['name']}'s unlock level {spec['level']}")
    if isinstance(when, dict) and when.get("min_margin") is not None and \
            not (isinstance(when["min_margin"], (int, float)) and when["min_margin"] > 0):
        probs.append(f"{where}: min_margin must be a positive number (a damage-model margin)")
    if isinstance(when, dict) and when.get("max_seconds_into_round") is not None and             not (isinstance(when["max_seconds_into_round"], (int, float)) and when["max_seconds_into_round"] > 0):
        probs.append(f"{where}: max_seconds_into_round must be a positive number of seconds")
    if isinstance(when, dict) and when.get("calm_rounds") is not None and             not (isinstance(when["calm_rounds"], int) and when["calm_rounds"] > 0):
        probs.append(f"{where}: calm_rounds must be a positive whole number of rounds")
    if st.get("min_value") is not None and not (isinstance(st["min_value"], int) and st["min_value"] > 0):
        probs.append(f"{where}: min_value must be a positive whole number of dollars")
    return probs


def _point_readiness(strat, where, st):
    """Reasons a `do: target` step with a `point` keeps the build from being
    auto-played: a step that says `needs_confirmed` (the build cannot win
    without the point) waits until the tower kind's flow is confirmed live
    in data/target_point_calibration.json. A point that is only nice to
    have (a Cave Monkey reticle) is tried capture-first - until a try has
    been captured: then the build waits for the confirmation as well, so
    its later games do not aim on a flow nobody has looked at
    (targetpoint.captured)."""
    if st.get("do") != "target" or st.get("point") is None:
        return []
    from . import targetpoint as TP
    kind = st.get("kind") or next((s.get("kind") for _, s in _all_steps(strat)
                                   if s.get("do") == "place" and s.get("id") == st.get("id")), None)
    if kind not in TP.POINT_KINDS or TP.confirmed(kind):
        return []
    if st.get("needs_confirmed"):
        return [f"the {kind} target-point flow is not confirmed live yet "
                f"({TP.CALIBRATION_FILE.name}; captures in logs/achievement_captures/target_{kind}_*) [{where}]"]
    if TP.captured(kind):
        return [f"the {kind} target-point flow was captured and waits to be confirmed "
                f"(logs/achievement_captures/target_{kind}_*, then {TP.CALIBRATION_FILE.name}) [{where}]"]
    return []


def _paragon_problems(strat, where, st):
    """Problems of one `do: paragon` step (validate): a tower kind with a
    Paragon (data/paragons.json), only in the plan, after plan steps that
    take three different towers of that kind to tier 5 on each path - the
    game wants 5-x-x, x-5-x and x-x-5 standing (Executor._try_paragon)."""
    from . import paragon as PG
    probs = []
    kind = st.get("kind")
    if kind not in PG.paragon_table():
        return [f"{where}: {kind!r} has no Paragon (data/paragons.json)"]
    if not where.startswith("plan"):
        probs.append(f"{where}: a paragon step belongs in the plan")
    extra = st.get("extra")
    if extra is not None and not (isinstance(extra, int) and extra > 0):
        probs.append(f"{where}: extra must be a positive whole number of dollars")
    plan = strat.get("plan") or []
    # only the plan steps before this one count (_all_steps gives no index)
    idx = next((i for i, s in enumerate(plan) if s is st), len(plan))
    kinds = {s.get("id"): s.get("kind") for s in plan[:idx] if s.get("do") == "place"}
    best = {}
    for s in plan[:idx]:
        if s.get("do") == "upgrade" and kinds.get(s.get("id")) == kind:
            t = parse_cross(s["to"])
            best[s["id"]] = [max(a, b) for a, b in zip(best.get(s["id"], [0, 0, 0]), t)]
    for path in range(3):
        if not any(t[path] >= 5 for t in best.values()):
            probs.append(f"{where}: no {kind} is taken to tier 5 on path {path + 1} before the paragon step")
    return probs


def readiness(strat):
    """Reasons this strategy must not be auto-played (empty list: bot-ready)."""
    reasons = []
    c = constraints(strat)
    name = _norm(strat.get("achievement") or "")
    if name in SAFETY_ACHIEVEMENTS:
        reasons.append(SAFETY_ACHIEVEMENTS[name])
    for k, v in c.items():
        if k in SAFETY_CONSTRAINTS:
            reasons.append(f"{SAFETY_CONSTRAINTS[k]} ({k})")
        elif k == "mk":
            if _norm(v) in ("off", "false", "no", "disabled"):
                reasons.append(f"{UNENFORCEABLE_CONSTRAINTS['mk']} (mk: {v})")
        elif k == "bot_feasible":
            if _norm(v) in ("no", "false"):
                reasons.append("research marked it not bot-feasible")
        elif k in UNENFORCEABLE_CONSTRAINTS:
            reasons.append(f"{UNENFORCEABLE_CONSTRAINTS[k]} ({k})")
        elif k not in ENFORCED_CONSTRAINTS:
            reasons.append(f"unknown constraint {k}")
    for where, st in _all_steps(strat):
        for k in st:
            if k in UNSUPPORTED_STEP_KEYS:
                reasons.append(f"{UNSUPPORTED_STEP_KEYS[k]} [{where}]")
            elif k not in STEP_KEYS:
                reasons.append(f"unknown step key {k!r} [{where}]")
        # an ability step's `target` is the tower it is given, not a targeting mode
        tmode = st.get("target") if st.get("do") != "ability" else None
        for tm in (tmode, st.get("mode") if st.get("do") == "target" else None):
            if tm is None or str(tm).lower() in TARGET_MODES:
                continue
            if not (str(tm).lower() in POINT_MODES and tm is st.get("mode") and st.get("point") is not None):
                reasons.append(f"targeting {tm!r} needs a calibrated point [{where}]")
        reasons += _point_readiness(strat, where, st)
        if st.get("do") == "sell" and (c.get("no_sell") or "chimps" in (strat.get("modes") or [])):
            reasons.append(f"sells although selling is not allowed [{where}]")
        if st.get("do") == "paragon":
            # capture-first: the Paragon screens were never seen (paragon.stage)
            from . import paragon as PG
            reasons += PG.readiness_reasons(PG.load_calibration(), bool(strat.get("freeplay")))
    mp = strat.get("map")
    if mp:
        try:
            from .account import canonical_map
            canonical_map(mp)
        except KeyError:
            reasons.append(f"map {mp!r} is not a real map")
    if not [s for s in strat.get("plan") or [] if s.get("do") == "place"]:
        reasons.append("plan places no tower")
    reasons += validate(strat)
    if strat.get("pre_round"):
        # a routine run before the opening build (match.Match._pre_round):
        # it decides itself when it may be played (calibrated clicks)
        from . import goldenticket
        reasons += goldenticket.readiness_problems(strat)
    if strat.get("bot_ready") is False and not reasons:
        reasons.append(strat.get("bot_ready_reason") or "marked bot_ready: false in YAML")
    # de-duplicate, keep order
    return list(dict.fromkeys(reasons))


# An optimized build's win chance before it has been played, from the
# model's lowest margin over all its rounds (docs/optimizer.md, section 3:
# 0.5% of logged rounds at a margin of 2.0 or more lost lives, 5.4% below
# 1.0). Below OPTIMIZED_MIN_MARGIN it is never auto-played. Kept under
# the researched map builds (0.9): the model misses what some map files do
# not record - Ravine Easy, rated 2.99, was lost at round 18 (2026-10-23),
# while researched builds won their first seven Hard games.
OPTIMIZED_SAFE_MARGIN = 2.0
OPTIMIZED_MIN_MARGIN = 1.0
OPTIMIZED_PRIOR = {"safe": 0.88, "thin": 0.8}


def _optimized_prior(d, planner):
    """Set planner.base_success and d["needs_boosts"] for an optimized
    build from its `optimizer:` block; returns reasons it may not be played."""
    opt = d.get("optimizer") or {}
    worst = opt.get("worst_margin")
    if worst is None:
        return ["optimized build without optimizer.worst_margin"]
    if opt.get("unsafe_rounds") or worst < OPTIMIZED_MIN_MARGIN:
        return [f"model margin too thin (worst {worst:.2f}, unsafe rounds {opt.get('unsafe_rounds')})"]
    p = OPTIMIZED_PRIOR["safe" if worst >= OPTIMIZED_SAFE_MARGIN else "thin"]
    planner["base_success"] = {m: p for m in d.get("modes") or ()}
    # planned with the account's Double Cash / Fast Track income: not proven
    # safe without them (runner.planner_specs skips it then)
    boosts = (opt.get("scenario") or {}).get("boosts") or []
    d["needs_boosts"] = [b.replace(" ", "_") for b in boosts]
    return []


def load_all():
    """All strategies by id: strategies/*.yaml, strategies/generated/*.yaml and
    strategies/achievements/**/*.yaml.

    Every strategy gets `bot_ready` (bool). Achievement strategies also get
    `source: "achievements"`, `bot_ready_reasons`, and planner.maps from `map:`.
    Generated builds (tools/gen_builds.py: one solo XP build per tower) get
    `source: "generated"` and `bot_ready_reasons`; one that does not parse is
    skipped and one that fails readiness() is never auto-played, so a bad
    file there can neither stop the bot nor be played.
    Ids stay unique: a later file with a used id is skipped (logged)."""
    out = {}
    for f in sorted(STRAT_DIR.glob("*.yaml")):
        d = yaml.safe_load(f.read_text(encoding="utf-8"))
        d.setdefault("id", f.stem)
        d.setdefault("bot_ready", True)
        out[d["id"]] = d
    gen_dir = STRAT_DIR / "generated"
    for f in sorted(gen_dir.glob("*.yaml")) if gen_dir.is_dir() else ():
        try:
            d = yaml.safe_load(f.read_text(encoding="utf-8"))
        except Exception as e:  # a half-written or broken file must not stop the bot
            log.error("generated strategy %s does not parse: %s", f.name, e)
            continue
        if not isinstance(d, dict):
            log.error("generated strategy %s is not a mapping", f.name)
            continue
        d.setdefault("id", f.stem)
        if d["id"] in out:
            log.error("duplicate strategy id %s in %s - skipped", d["id"], f)
            continue
        d["source"] = "generated"
        try:
            reasons = readiness(d)
        except Exception as e:
            reasons = [f"validation failed: {e!r}"]
        d["bot_ready"] = not reasons
        d["bot_ready_reasons"] = reasons
        out[d["id"]] = d
    # Map-specific builds, only ever planned on their own map:
    #   strategies/maps       researched per map (docs/map_strategies.md)
    #   strategies/optimized  proven round by round on the game's own numbers
    #                         (tools/optimize_builds.py, docs/optimizer.md)
    # Both carry exact `at` spots.
    for source in ("maps", "optimized"):
        src_dir = STRAT_DIR / source
        for f in sorted(src_dir.glob("*.yaml")) if src_dir.is_dir() else ():
            try:
                d = yaml.safe_load(f.read_text(encoding="utf-8"))
            except Exception as e:  # a broken file must not stop the bot
                log.error("%s strategy %s does not parse: %s", source, f.name, e)
                continue
            if not isinstance(d, dict) or not d.get("map"):
                log.error("%s strategy %s has no `map:` - skipped", source, f.name)
                continue
            d.setdefault("id", f.stem)
            if d["id"] in out:
                log.error("duplicate strategy id %s in %s - skipped", d["id"], f)
                continue
            d["source"] = source
            try:
                reasons = readiness(d)
            except Exception as e:
                reasons = [f"validation failed: {e!r}"]
            planner = dict(d.get("planner") or {})
            planner["maps"] = [d["map"]]          # never on another map
            if source == "optimized":
                reasons += _optimized_prior(d, planner)
            d["bot_ready"] = not reasons
            d["bot_ready_reasons"] = reasons
            d["planner"] = planner
            out[d["id"]] = d
    if ACH_DIR.is_dir():
        for f in sorted(ACH_DIR.rglob("*.yaml")):
            try:
                d = yaml.safe_load(f.read_text(encoding="utf-8"))
            except Exception as e:  # one broken research file must not stop the bot
                log.error("achievement strategy %s does not parse: %s", f.name, e)
                continue
            if not isinstance(d, dict):
                log.error("achievement strategy %s is not a mapping", f.name)
                continue
            d.setdefault("id", f.stem)
            if d["id"] in out:
                log.error("duplicate strategy id %s in %s - skipped", d["id"], f)
                continue
            d.setdefault("achievement", f.stem)
            d["source"] = "achievements"
            try:
                reasons = readiness(d)
            except Exception as e:
                reasons = [f"validation failed: {e!r}"]
            reasons += extends_problems(d, out)
            d["bot_ready"] = not reasons
            d["bot_ready_reasons"] = reasons
            mp = d.get("map")
            if mp and d["bot_ready"]:
                p = dict(d.get("planner") or {})
                p.setdefault("maps", [mp])
                d["planner"] = p
            out[d["id"]] = d
    return out


# An achievement plan that `extends` a map's proven build must keep that
# build's plan as its own first steps; it may leave off at most this many of
# the proven plan's LAST steps (whose cash then pays for the achievement's
# extra steps). ach_axis_of_havoc drops candyfalls_chimps' last two steps
# (the exit Spike Factory) for its tier-5 snipers.
EXTENDS_MAX_DROPPED = 3


def extends_problems(strat, loaded):
    """Why an achievement plan's `extends: <map build id>` does not hold
    (empty list: it holds). loaded: the strategies loaded so far (the map
    builds are loaded before the achievement plans).

    `extends` says "this plan is that map build, proven in play, plus extra
    steps bought with its surplus cash"; the planner then judges it as the
    map's own build (planner.is_own_map_build), which matters in CHIMPS: an
    untested achievement plan is otherwise held just under the CHIMPS bar.
    So the claim is checked here rather than trusted: the base must be a
    bot-ready map build (strategies/maps or strategies/optimized) for the same
    map, cover every mode of this plan, and its plan steps must open this
    plan unchanged, in order, but for at most EXTENDS_MAX_DROPPED of its last
    steps."""
    base_id = strat.get("extends")
    if not base_id:
        return []
    base = loaded.get(base_id)
    if base is None:
        return [f"extends {base_id!r}, which is not a loaded strategy"]
    probs = []
    if base.get("source") not in ("maps", "optimized") or not base.get("bot_ready"):
        probs.append(f"extends {base_id!r}, which is not a bot-ready map build")
    if base.get("map") != strat.get("map"):
        probs.append(f"extends {base_id!r}, a build for {base.get('map')!r}, not {strat.get('map')!r}")
    missing = set(strat.get("modes") or ()) - set(base.get("modes") or ())
    if missing:
        probs.append(f"extends {base_id!r}, which does not play {sorted(missing)}")
    own, proven = strat.get("plan") or [], base.get("plan") or []
    kept = 0
    while kept < min(len(own), len(proven)) and own[kept] == proven[kept]:
        kept += 1
    if len(proven) - kept > EXTENDS_MAX_DROPPED:
        probs.append(f"extends {base_id!r} but keeps only its first {kept} of {len(proven)} plan steps")
    return probs


def achievement_strategies(strats, cards=None):
    """Bot-ready achievement strategies whose achievement is still wanted.

    cards: achievements.Achievements.load() ({name: {status, ...}}); an achievement
    whose card says "complete" or "collect" is done. None: all bot-ready ones."""
    done = set()
    for name, card in (cards or {}).items():
        if (card or {}).get("status") in ("complete", "collect", "claimed"):
            done.add(_norm(name))
    return {sid: s for sid, s in strats.items()
            if s.get("achievement") and s.get("bot_ready") and _norm(s["achievement"]) not in done}


# Heroes tried, in order, when a strategy's own hero is not owned or not
# allowed: every hero best first on merit (towers.hero_merit_order, ranked in
# the damage model by tools/rank_heroes.py; water heroes after land ones),
# the four fresh-account heroes (towers.FRESH_ACCOUNT_HEROES, once the whole
# list) after them, Corvus last.
# docs/tower_exclusions_audit.md item 1.
HERO_FALLBACK = list(T.hero_fallback_order())


def hero_for(strat, account):
    """The hero to equip: the strategy's (or required) hero if owned, else the best
    owned fallback that its constraints allow. If no owned hero is allowed, an owned
    hero is still returned (one must be equipped) and the Executor never places it."""
    c = constraints(strat)
    want = c.get("required_hero") or strat.get("hero")
    if account is None:
        if want or not c:
            return want
        owned = None
    else:
        owned = account.unlocked_heroes
    have = (lambda h: True) if owned is None else (lambda h: h in owned)
    cands = [want] + list(c.get("allowed_heroes") or []) + HERO_FALLBACK
    for h in cands:
        if h and have(h) and _hero_fits(h, c):
            return h
    for h in [want] + HERO_FALLBACK:
        if h and have(h):
            return h
    return "quincy"


def usable(strat, mode, account, map_name=None, allow_achievement=False):
    """Can this account run this strategy in this mode (on this map)? Returns (ok, why).

    Achievement strategies are refused unless allow_achievement=True; strategies
    with bot_ready False are always refused."""
    if strat.get("bot_ready") is False:
        why = "; ".join(strat.get("bot_ready_reasons") or []) or "marked not bot-ready"
        return False, f"not bot-ready: {why}"
    if strat.get("achievement") and not allow_achievement:
        return False, "achievement strategy (not targeted)"
    if mode not in strat.get("modes", []):
        return False, "mode not supported"
    c = constraints(strat)
    if map_name is not None and strat.get("map"):
        from .account import canonical_map
        try:
            if canonical_map(map_name) != canonical_map(strat["map"]):
                return False, f"only for map {strat['map']}"
        except KeyError:
            return False, f"unknown map {map_name}"
    if c.get("min_difficulty"):
        fam = MODE_FAMILY.get(mode, "hard")
        if DIFFICULTY_ORDER.index(fam) < DIFFICULTY_ORDER.index(c["min_difficulty"]):
            return False, f"needs {c['min_difficulty']} or harder"
    cat = MODE_TOWER_FILTER.get(mode)
    allowed = set(c["allowed_towers"]) if c.get("allowed_towers") is not None else None
    forbidden = set(c.get("forbidden_towers") or ())
    # Core towers must be unlocked; optional ones (fill, backups, answers) are
    # simply skipped in-game when locked.
    core = set((strat.get("planner") or {}).get("towers") or {})
    if not core:
        core = {st["kind"] for st in strat.get("plan") or []
                if st.get("do") == "place" and st.get("kind") not in (None, "hero")}
    for k in core:
        if k not in T.TOWERS:
            return False, f"unknown tower {k}"
        if cat and T.TOWERS[k]["category"] != cat:
            return False, f"{k} not allowed in {mode}"
        if (allowed is not None and k not in allowed) or k in forbidden:
            return False, f"{k} breaks the strategy's own constraints"
        if c.get("land_only") and T.TOWERS[k].get("placement") == "water":
            return False, f"{k} is a water tower (land_only)"
        if account is not None and k not in account.unlocked_towers:
            return False, f"{k} locked"
        if not T.TOWERS[k].get("hotkey"):
            # placed by hotkey only: Desperado, Mermonkey and Skywarden have
            # none by default (docs/backlog.md) - a build leaning on them
            # would start its rounds with towers missing
            return False, f"{k} has no hotkey bound"
    if (mode == "chimps" or c.get("no_income_towers")) and strat.get("uses_income"):
        return False, "income not allowed"
    # a locked preferred hero falls back to an owned one (see hero_for) - unless
    # the strategy needs exactly that hero
    need_hero = c.get("required_hero") or (strat.get("hero") if c.get("no_hero_fallback") else None)
    if need_hero and account is not None and need_hero not in account.unlocked_heroes:
        return False, f"hero {need_hero} not owned"
    for kind, need in (strat.get("requires_upgrades") or {}).items():
        have = account.unlocked_upgrades.get(kind, [0, 0, 0]) if account else [5, 5, 5]
        if any(h < n for h, n in zip(have, parse_cross(need))):
            return False, f"{kind} {need} not unlocked"
    return True, "ok"


class Executor(ObstaclesMixin, AimMixin, SurplusMixin, PlanFirstMixin, PlanQueueMixin, HoldsMixin, BlimpMixin, EconomyMixin, AnswersMixin, DecisionMixin, UpkeepMixin, StepsMixin, ClockMixin, SpotRulesMixin, SpotsMixin):
    def __init__(self, game, model, strat, mode, account=None):
        self.g = game
        self.m = model
        backup = camo_backup(strat, account, mode)
        if backup:  # strong camo for rounds 51/59 the plan itself lacks
            answers = dict(strat.get("answers") or {})
            answers.setdefault("camo_ceramic", backup)
            answers.setdefault("camo_lead", backup)
            strat = dict(strat, answers=answers)
        self.strat = strat
        self.mode = mode
        self.account = account
        self.rules = rules(mode)
        c = self.c = constraints(strat)
        self.no_sell = bool(self.rules.get("no_sell") or c.get("no_sell"))
        self.no_income = bool(self.rules.get("no_income_towers") or c.get("no_income_towers"))
        self.no_answers = bool(c.get("no_answers"))
        self.no_removals = bool(self.rules.get("no_removables") or c.get("no_removables"))
        # obstacles bought this game, by their map id (mapgeom.removables):
        # names repeat - High Finance has eleven obstacles all called
        # "Removable" - so a name cannot say which one went
        self.removed = []
        self.removal_fails = {}     # obstacle id -> failed attempts
        # plan placements with no ground, waiting for an obstacle to be
        # bought (_clear_for_place): step key -> (the obstacles gone when it
        # was chosen, the obstacle's entry or None when none helps)
        self.clear_wait = {}
        self.allowed = set(c["allowed_towers"]) if c.get("allowed_towers") is not None else None
        self.forbidden = set(c.get("forbidden_towers") or ())
        self.land_only = bool(c.get("land_only"))
        self.max_on_screen = c.get("max_towers_on_screen")
        self.max_purchased = c.get("max_towers_purchased")
        self.purchased = len(game.towers)  # towers bought this game (hero included)
        self.hero_ok = self._hero_placeable()
        self._id_kind = {s.get("id"): s.get("kind") for _, s in _all_steps(strat)
                         if s.get("do") == "place" and s.get("id")}
        self.plan = self._with_opener([dict(s) for s in strat.get("plan") or [] if self._step_allowed(s)])
        self.fill = [dict(s) for s in strat.get("fill") or [] if self._step_allowed(s)]
        self.panic_steps = [dict(s) for s in strat.get("panic") or [] if self._step_allowed(s)]
        # a `do: paragon` kind: how many towers of it the plan places
        # (kind_allowed keeps every other buy off that kind)
        self.paragon_kinds = _paragon_kinds(self.plan)
        if not self.panic_steps and not c.get("no_default_panic"):
            k = self._best_panic_kind()
            if k:
                self.panic_steps = [{"do": "place", "kind": k, "role": "exit" if k in EXIT_KINDS else "dps"}]
        self.idx = 0
        # last round the ground under a new tower must last, besides the
        # game's end; set by the match on maps with path phases (Erosion:
        # the end of the current phase, mapgeom.phase_end). None: whole game.
        self.ground_horizon = None
        self.counter = {}
        self.capped = set()          # (tid, path) that turned out locked
        self.unread_until = {}       # (tid, path) -> time: its price was not read, try later
        self.failed_spots = set()
        self.panic_pending = 0
        self.unanswerable = set()
        self.hold_fails = {}       # kind -> times the hotkey would not pick it up while others did
        self.blind_hold_fails = 0  # pick-ups that failed before any tower stood (_note_hold_failure)
        # Refused spots are counted per step under a key that survives copying
        # (_step_key): panic and answer steps run from fresh dict copies, so a
        # count keyed by id(step) never added up and they retried forever.
        self.step_spot_fails = {}  # step key -> spots refused in a row for that step
        self.dead_steps = set()    # step keys given up for this game (no spot accepted)
        # ... of those, the ones the game itself refused at least one spot for
        # (placement trouble); a step given up after 0 refused spots found no
        # legal spot in reach on the bot's own map data: the build does not
        # fit the map, the ground is not at fault (runner._note_placement)
        self.refused_dead_steps = set()
        self.deferred = []         # plan steps retried later instead (the hero)
        self.pane_empty = {}       # step key -> open panes that left its tower no spot (_wait_for_next_pane)
        self.retry_at = {}         # step key -> time before which it is not retried
        self.hero_misses = 0       # times the hero ran out of accepted spots
        self.learned_blocks = 0
        self.upgrade_fails = {}    # (tid, path) -> non-XP failures this game
        self.panel_price = {}      # (tid, path, tier) -> price the panel asked (above table)
        self.last_try = 0.0
        # `do: ability` steps (_try_ability): the match's AbilityPlanner
        # (Match sets it: its hotkey order and the hero's placement round),
        # presses made per step, and the round the hero was placed in
        self.abil = None
        self.ability_tries = {}
        self.hero_round = None
        self.blocked = np.zeros(model.heat.shape, bool)  # this game's no-go cells
        self.layer_blocked = {}   # refusal layer -> no-go cells for that layer's towers only
        for p in game.towers.values():
            cx, cy = model.frac_to_cell(p.x, p.y)
            self._block(cx, cy, 3)

    # -- constraints --------------------------------------------------------------
    def _hero_placeable(self):
        c = self.c
        if c.get("place_hero") is False or c.get("hero_allowed") is False:
            return False
        if not (c.get("required_hero") or c.get("allowed_heroes") is not None
                or c.get("forbidden_heroes") or c.get("land_only")):
            return True
        return _hero_fits(getattr(self.g, "hero", None), c)

    # Towers that hold rounds 1-5 cheaply: a plan that opens with one gets no
    # dart prepended (_with_opener), and a one-life game tries them in this
    # order for its starter (Match._starter_steps). The hand six come first,
    # then every other tower that pops on its own and costs no more than the
    # dearest of them, cheapest first: Desperado, Mermonkey, Skywarden,
    # Beast Handler and Engineer got hotkeys and were never added
    # (docs/tower_exclusions_audit.md item 12).
    HAND_OPENERS = ("dart", "tack", "boomerang", "sniper", "sub", "wizard")
    CHEAP_OPENERS = HAND_OPENERS + tuple(_more_kinds(HAND_OPENERS, max(T.tower_cost(k) for k in HAND_OPENERS)))

    def _with_opener(self, plan):
        """Rounds 1-5 leak when a plan opens with one slow/expensive tower (seen:
        lone base Ninja on Medium). Prepend a $200 Dart near the entrance unless
        the plan already opens cheap or the mode/constraints forbid darts."""
        if self.rules.get("start_round", 1) > 5 or self.rules.get("buy_all_upfront"):
            return plan  # no early rounds to hold (Deflation starts at 31 on fixed cash)
        first = next((st for st in plan if st.get("do") == "place"), None)
        if first is None or first.get("kind") in self.CHEAP_OPENERS + ("hero",):
            return plan  # a hero (or cheap tower) already holds the early rounds
        cons = self.strat.get("constraints") or {}
        if self.strat.get("achievement") or cons:
            return plan  # constrained plans are exact; never add towers to them
        if not self.kind_allowed("dart"):
            return plan
        return [{"do": "place", "id": "opener", "kind": "dart", "role": "dps",
                 "segment": [0.05, 0.45]}] + plan

    def kind_allowed(self, kind):
        """May a tower of this kind be placed at all in this game?"""
        if kind == "hero":
            return self.hero_ok
        if kind not in T.TOWERS:
            return False
        if not T.TOWERS[kind].get("hotkey"):
            # it cannot be picked up (Game.hold): a threat answer chose a
            # Mermonkey, which has no hotkey bound, on every tick of a game
            return False
        if self.allowed is not None and kind not in self.allowed:
            return False
        if kind in self.forbidden:
            return False
        cap = (getattr(self, "paragon_kinds", None) or {}).get(kind)
        if cap is not None and sum(1 for p in self.g.towers.values() if p.kind == kind) >= cap:
            # every other tower of a Paragon's kind is sacrificed into it, and
            # its cash shares the slider's cap (paragon.slider_max_bounds):
            # nothing but the plan's own towers of that kind is bought
            return False
        if self.land_only and T.TOWERS[kind].get("placement") == "water":
            return False
        if self.no_income and kind in INCOME_TOWERS:
            return False
        only = MODE_TOWER_FILTER.get(self.mode)
        if only and T.TOWERS[kind]["category"] != only:
            return False
        return True

    def _is_income(self, kind, target):
        """True when target (tiers per path) ends on an income tier on some
        path (INCOME_UPGRADES), or the kind is an income tower. A target past
        the income tiers (an 0-0-5 alchemist) is judged by its own tier."""
        if kind in INCOME_TOWERS:
            return True
        return any((kind, path, target[path - 1]) in INCOME_UPGRADES for path in (1, 2, 3))

    def _income_pays_nothing(self):
        """True where an income tier earns nothing: CHIMPS and `no_income_towers`
        (no income allowed) and Deflation (no cash comes in at all). Only the
        executor's own choices (upgrade_choices: surplus and reinforcing)
        skip income tiers in Deflation; its plan steps stay as written."""
        rules_ = getattr(self, "rules", None) or {}
        return bool(getattr(self, "no_income", False) or rules_.get("income") is False)

    def _step_allowed(self, step):
        """Is this plan/fill/panic step played in this game? A step with
        `modes: [...]` is played only in those modes: hard_ninja_alch_sun's
        round-63 Druids and Bomb Shooter are a Half Cash fix (2026-11-09) and
        in Hard and Double HP, where the Dartships already stand by round 63,
        they only delayed the rest of the plan.

        A step with `not_maps: [...]` is skipped on those maps: a tower kind
        that has no ground there. Covered Garden Apopalypse (2026-11-09, lost
        round 45 with apopalypse_ninja_sniper) spent 15 s of round 45 on seven
        refused clicks for the exit spike - the panes leave a spike nowhere
        that reaches the track (data/map_fit.json: spike 0.17 early, 0.0
        late) - while the MOABs came; apopalypse_apache_spikes skips its
        spikes there and its fill buys helis instead."""
        only = step.get("modes")
        if only and self.mode not in only:
            return False
        if step.get("not_maps") and self._on_map(step["not_maps"]):
            return False
        do = step.get("do")
        if do == "place":
            return self.kind_allowed(step.get("kind"))
        if do == "upgrade" and self.no_income:
            kind = step.get("kind") or self._id_kind.get(step.get("id"))
            try:
                return not (kind and self._is_income(kind, parse_cross(step["to"])))
            except (KeyError, ValueError):
                return False
        if do == "sell":
            return not self.no_sell
        return True

    def _on_map(self, maps):
        """Is this game's map one of `maps` (names compared canonically)?"""
        from .account import canonical_map
        here = getattr(self.m, "name", None)
        if not here:
            return False
        here = canonical_map(here)
        return any(canonical_map(m) == here for m in maps)

    def _cap_kept_for_plan(self, step):
        """In a game that may buy only so many towers (max_towers_purchased,
        2TC), a placement the plan does not name - fill, panic, an answer
        or surplus tower, a starter - may only take a purchase the plan's
        own towers still to come leave free. Otherwise a panic tack bought
        in round 6 is one of 2TC's two towers and its Dartling never comes."""
        cap = getattr(self, "max_purchased", None)
        if cap is None:
            return False
        ids = [st.get("id") for st in getattr(self, "plan", None) or () if st.get("do") == "place" and st.get("id")]
        if step.get("id") in ids:
            return False
        to_come = sum(1 for tid in dict.fromkeys(ids) if tid not in self.g.towers)
        return self.purchased + to_come >= cap

    def at_tower_cap(self):
        if self.max_on_screen is not None and len(self.g.towers) >= self.max_on_screen:
            return True
        if self.max_purchased is not None and self.purchased >= self.max_purchased:
            return True
        return False

    # -- helpers ------------------------------------------------------------
    def _learn_blocked(self, kind, cx, cy):
        """The game refused this spot although the map model said it was fine:
        record it in the model's refused layer (MapModel.refuse), so later
        games (any mode) never try it again.

        Root cause of the refused-spot loop: refusals used to be written into
        model.scan, which mapgeom.apply() rebuilds from the game files; and
        after 10 refusals the scan was dropped "to rescan next visit", which
        on a map with game geometry only re-applied the same geometry (the
        bad spots came back) and, for the rest of that game, left spot
        picking with no placement data at all. The refused layer is never
        touched by the geometry, so neither happens any more."""
        if kind == "hero":
            cls = T.HEROES.get(self.g.hero, {}).get("placement") or "land"
        else:
            cls = T.TOWERS.get(kind, {}).get("placement") or "land"
        refuse = getattr(self.m, "refuse", None)
        if refuse is None:
            return
        # Ground under a cycling pane (Covered Garden) is only open one round
        # in four: a refusal there most likely means the round turned over
        # between reading it and clicking, not that the ground is bad.
        try:
            from . import mapgeom
            if mapgeom.pane_at(self.m, *self.m.cell_to_frac(cx, cy), None)[0] is not None:
                log.info("spot (%d,%d) under a pane refused - not learned (the pane may have just closed)",
                         cx, cy)
                return
            # Ground a moving platform covers (Sanctuary) is there only in
            # some rounds: a refusal says where the platform was not then.
            # Learned, 944 such cells took half of Sanctuary's ground.
            ground = mapgeom.platform_ground(self.m)
            if ground is not None and 0 <= cy < ground.shape[0] and 0 <= cx < ground.shape[1] \
                    and ground[cy, cx]:
                log.info("spot (%d,%d) on platform ground refused - not learned (the platform "
                         "stands elsewhere this round)", cx, cy)
                return
            # Ground a gear turns over (Geared) changes with each turn: a
            # refusal there, learned, would bar the cell in every pose for
            # every later game (audit 2026-11-12: gear ground eroded).
            ground = mapgeom.rotor_ground(self.m)
            if ground is not None and 0 <= cy < ground.shape[0] and 0 <= cx < ground.shape[1]                     and ground[cy, cx]:
                log.info("spot (%d,%d) on a gear refused - not learned (the gear turns)", cx, cy)
                return
        except Exception:
            pass
        near = self._tower_in_the_way(kind, cx, cy)
        if near is not None:
            log.info("spot (%d,%d) refused beside %s - not learned (the game keeps towers apart; "
                     "the ground may be fine on an empty map)", cx, cy, near)
            return
        layers = self._refusal_layers(kind)
        for layer in layers:
            refuse(layer, cx, cy)
        log.info("learned: %s spot (%d,%d) is not placeable on this map", "/".join(layers), cx, cy)
        self.learned_blocks += 1
        if (self.learned_blocks > 10 and cls in self.m.scan
                and getattr(self.m, "geometry_bundle", None) is None):
            # only a map without game geometry has a scan of its own that can
            # be wrong as a whole: redo that scan next visit
            log.warning("map scan disagrees with the game too often - rescanning next visit")
            self.m.scan.pop(cls, None)

    # Extra room, in world units, on top of the two footprints: the probe's
    # spot and the tower's centre are read off the screen and can be a few
    # units out.
    TOWER_GAP_SLACK = 3.0

    def _tower_in_the_way(self, kind, cx, cy):
        """The id of a standing tower whose footprint may be why the game
        refused `kind` at cell (cx, cy), else None.

        The game keeps towers' footprints apart, so a spot beside one of the
        bot's own towers is refused although the ground is fine. Such a
        refusal used to be learned for the map, for every later game, where
        that tower does not stand: the 2026-11-12 pin audit found 673
        refused cells in the 4x4 blocks where a tower later stood, 39% of
        Sunset Gulch's land refused, and the Impoppable map builds' pinned
        spots refused one after another during the day."""
        from . import placement as PL
        try:
            hero = self.g.hero
            upc = PL.units_per_cell(self.m)
            own = PL.footprint_radius(kind, hero if kind == "hero" else None)
            for p in self.g.towers.values():
                theirs = PL.footprint_radius(p.kind, hero if p.kind == "hero" else None)
                px, py = self.m.frac_to_cell(p.x, p.y)
                dist = ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5 * upc
                if dist <= own + theirs + self.TOWER_GAP_SLACK:
                    return p.tid
        except Exception:
            return None
        return None

    def _refusal_layers(self, kind):
        """The MapModel.refused layers a refusal of `kind` is learned in: an
        amphibious tower refused somewhere stands neither on land nor on
        water; a big tower's refusal is kept for its kind only
        (placement.refusal_layer, "land@quincy"), a small one's in the
        surface's shared layer ("land")."""
        from .placement import refusal_layer
        if kind == "hero":
            cls = T.HEROES.get(self.g.hero, {}).get("placement") or "land"
        else:
            cls = T.TOWERS.get(kind, {}).get("placement") or "land"
        hero = self.g.hero if kind == "hero" else None
        return [refusal_layer(surface, kind, hero)
                for surface in (("land", "water") if cls == "land_or_water" else (cls,))]

    def _block(self, cx, cy, r, layer=None):
        """Mark the cells within r of (cx, cy) as no-go for this game: for
        every tower (layer None), or only for the towers whose refusals are
        learned in `layer` (a big tower's own layer, _block_refused)."""
        if layer is None:
            grid = self.blocked
        else:
            layers = self.__dict__.setdefault("layer_blocked", {})
            grid = layers.setdefault(layer, np.zeros(self.blocked.shape, bool))
        h, w = grid.shape
        grid[max(0, cy - r):min(h, cy + r + 1), max(0, cx - r):min(w, cx + r + 1)] = True

    def _block_refused(self, kind, cx, cy, r=2):
        """A `kind` tower was refused at (cx, cy): keep the cells round it
        from being offered again this game - to every tower when the refusal
        says the ground is bad (a small tower's, the shared layer), to this
        tower's own kind only when it says its footprint did not fit (a big
        tower's own layer, as the map learns it: _learn_blocked).

        Glacial Trail Medium (2026-11-09 19:12): Quincy was refused twice on
        Floor2, one of the map's two patches of ground beside the track. The
        map learned it for Quincy alone ("land@quincy"), but the game's block
        took the whole patch from every tower: the tack, the dart, the glue
        and later the camo answers found no spot that reached the track, 7
        plan steps and 12 answers were given up, and round 40 was lost with a
        lone boomerang and a sniper standing."""
        layers = self._refusal_layers(kind)
        own = [layer for layer in layers if "@" in layer]
        if not own:
            self._block(cx, cy, r)
            return
        for layer in own:
            self._block(cx, cy, r, layer=layer)

    def _blocked_for(self, kind):
        """This game's no-go cells for a new `kind` tower: the shared ones
        plus those blocked for its own refusal layer (_block_refused)."""
        blocked = getattr(self, "layer_blocked", None) or {}
        own = [blocked[layer] for layer in self._refusal_layers(kind) if layer in blocked]
        if not own:
            return self.blocked
        return self.blocked | np.logical_or.reduce(own)

    def _build_ids(self):
        """The ids the build's own steps name (plan, fill and answers): the
        ids a later step can wait for. Computed once per game."""
        if not hasattr(self, "_reserved_ids"):
            steps = list(self.plan) + list(self.strat.get("fill") or []) \
                + [a for v in (self.strat.get("answers") or {}).values() for a in v]
            self._reserved_ids = {st["id"] for st in steps if st.get("id")}
        return self._reserved_ids

    def _new_tid(self, kind):
        """An id for a tower placed without one (surplus, fills, answers):
        never one the board or the build already uses - a surplus "sub1"
        made the plan's own sub1 look placed, so it was never built and its
        upgrades went to the other tower."""
        reserved = self._build_ids()
        while True:
            self.counter[kind] = self.counter.get(kind, 0) + 1
            tid = f"{kind}{self.counter[kind]}"
            if tid not in reserved and tid not in self.g.towers:
                return tid

    def _range_cells(self, kind):
        if kind == "hero":
            rng = T.HEROES.get(self.g.hero, {}).get("range") or 40
        else:
            rng = T.TOWERS[kind].get("range") or 400
        return self.m.radius_cells(rng, self.g.s.width)

    def _covered(self):
        """Grid of how well placed damage towers already cover each cell
        (0 = not at all, 1 = by the strongest tower on the board).

        A tower's cover is the cash in it (price + upgrades) against the
        most-invested damage tower's: a bare 0-0-0 dart beside two 2-0-2
        ninjas covers its lane barely at all. With plain 0/1 cover, on
        Firing Range ABR (2026-11-04) the fast-track opener dart made the
        right lane look defended, so the second ninja, the alchemist and the
        village all went to the left lane; the right lane leaked 74 lives in
        rounds 23-24. The hero counts by its own price the same way (see
        _tower_cover).

        On maps whose bloon paths split, a cell also counts as covered as
        far as its lane is (see _lane_cover): bloons passing it meet every
        tower along their own lane, so a lane already shot at elsewhere
        needs the next tower less than a lane nobody guards."""
        grid = self._tower_cover()
        lane = self._lane_cover(grid)
        return grid if lane is None else 1.0 - (1.0 - grid) * (1.0 - lane)

    # How much a lane's defence (relative to the best-defended lane) counts
    # as cover on its cells: 0.5 makes the best-guarded lane's own track
    # half as wanted; lanes defended alike all get the same factor, so
    # balanced lanes keep the plain per-cell ranking.
    LANE_COVER_WEIGHT = 0.5

    def _lane_grids(self):
        """The map's grids as the lane code reads them: with the bloon paths
        of the round being played only (mapgeom.grids_for with now_round
        leaves the idle phase paths out of path_masks, as the match's
        repaint_track leaves them out of the track).

        Without the round all six of Erosion's phase paths counted as lanes,
        five of them empty for the first 13 rounds, so open_lanes() >= 2
        held on every board and the match opened with a sniper every game
        (audit 2026-11-12)."""
        from . import mapgeom
        return mapgeom.grids_for(self.m, removed=tuple(self.removed),
                                 now_round=getattr(self, "now_round", None))

    def _lane_cover(self, cover):
        """Grid: for each track cell, how well its bloon path is defended
        against the best-defended path (mean tower cover over the path's
        cells, 0..1, times LANE_COVER_WEIGHT); a cell shared by several
        paths takes the least-defended one, since a tower there guards that
        lane too. On Firing Range both paths share the top rows and split
        into the left and right lanes. None on maps without geometry, with a
        single path, or with no cover yet (it would change nothing)."""
        try:
            grids = self._lane_grids()
        except Exception:
            return None
        masks = (grids or {}).get("path_masks") or []
        if len(masks) < 2 or any(mask.shape != cover.shape for mask in masks):
            return None
        shares = [float(cover[mask].mean()) for mask in masks]
        best = max(shares)
        if best <= 0:
            return None
        lane = np.full(cover.shape, np.inf, np.float32)
        for mask, share in zip(masks, shares):
            lane[mask] = np.minimum(lane[mask], self.LANE_COVER_WEIGHT * share / best)
        lane[np.isinf(lane)] = 0.0
        return lane

    # A bloon path counts as open while the placed damage towers cover under
    # this share of what they cover of the best-guarded path.
    OPEN_LANE_SHARE = 0.1

    def open_lanes(self):
        """How many of the map's bloon paths the placed damage towers leave
        unguarded (mean tower cover under OPEN_LANE_SHARE of the best-guarded
        path's). 0 on maps without geometry, with a single path, or with no
        tower standing yet.

        Spillway Impoppable (2026-11-11 15:41, lost in round 7): bloons come
        down four lanes, and n1 in the top-left corner covered three of the
        five paths (0.18, 0.13, 0.18) and nothing of the other two."""
        cover = self._tower_cover()
        try:
            grids = self._lane_grids()
        except Exception:
            return 0
        masks = (grids or {}).get("path_masks") or []
        if len(masks) < 2 or any(mask.shape != cover.shape for mask in masks):
            return 0
        shares = [float(cover[mask].mean()) for mask in masks]
        best = max(shares)
        if best <= 0:
            return 0
        return sum(1 for share in shares if share < self.OPEN_LANE_SHARE * best)

    def _tower_cover(self):
        """The cover grid of the towers alone (see _covered).

        The hero is valued at its placement price (towers.HEROES 'cost'),
        like a tower with no upgrades. It used to count in full, as if it
        were the strongest tower on the board: on Party Parade Medium
        (2026-11-04, fast track from round 15) Quincy stood in the left
        lane, so that lane looked as defended as the right one with its
        0-2-2 bomb, and a2, b1 and the village all went right. Bloons split
        between the two lanes, and the left one leaked 90 lives by round 31.
        A hero with no known price still counts in full.

        Towers that pop wherever they stand (_needs_no_reach: heli, sniper,
        mortar, dartling) are left out: they cover every cell alike, so they
        say nothing about where the next tower is needed. Counted as a disc
        round the spot they stand on, a heli bought early (hard_ninja_alch_sun
        in Half Cash since 2026-11-09: 3-0-0, $4.6k, right after n1) was the
        most-invested tower, so the ninjas after it counted for a fraction of
        their cost and n2 went to n1's lane: on Mesa both ninjas, the hero
        and both villages ended up on the left lane, and the replay rated
        round 78 at 0.71 against 1.43 with the same towers spread over both
        lanes (X Factor 0.52 -> 1.09, Dark Castle 0.62 -> 0.76)."""
        import cv2
        from .towerxp import invested
        family = PRICE_FAMILY.get(self.mode, "hard")
        poppers = [p for p in self.g.towers.values()
                   if p.kind not in ("village", "alchemist", "farm")   # support towers do not pop
                   and not self._needs_no_reach(p.kind)]
        cash = {p.tid: sum(invested([p], family).values()) for p in poppers}
        hero_price = T.HEROES.get(self.g.hero, {}).get("cost") if self.g.hero else None
        for p in poppers:
            if p.kind == "hero" and hero_price:
                cash[p.tid] = hero_price
        top = max((c for c in cash.values() if c > 0), default=0)
        grid = np.zeros(self.m.heat.shape, np.float32)
        for p in poppers:
            unpriced_hero = p.kind == "hero" and not cash[p.tid]
            strength = 1.0 if unpriced_hero or top <= 0 else min(1.0, cash[p.tid] / top)
            cx, cy = self.m.frac_to_cell(p.x, p.y)
            r = int(round(min(self._range_cells(p.kind), 60)))
            disc = np.zeros_like(grid)
            cv2.circle(disc, (int(cx), int(cy)), max(1, r), strength, -1)
            np.maximum(grid, disc, out=grid)
        return grid

    def _occupied(self):
        out = []
        for p in self.g.towers.values():
            cx, cy = self.m.frac_to_cell(p.x, p.y)
            out.append((cx, cy, 3))  # footprints: ~3 cells radius each
        return out

    # -- threat calendar ---------------------------------------------------------
    # Two kinds of threat are checked ahead of the round they arrive in.
    #
    #  * Property threats (threats.py): bloons the defence cannot pop AT ALL -
    #    camo, lead, purple, zebra, camo lead, DDT ... Each is a signature (the
    #    immunities ONE attack has to get past). Their rounds come from the
    #    game's own round set for this mode, and every round they appear in
    #    counts, not only the first: a camo tower that never got placed matters
    #    again at the next camo round. Buying starts early enough to afford the
    #    cheapest answer from the income of the rounds in between.
    #  * Strength threats (THREATS / ANSWERS above): ceramic rounds, MOAB-class
    #    rounds, the R63 rush, strong camo - a tower of the right tier must
    #    stand - plus a rough blimp-damage ramp check (threats.blimp_capacity).

                                 # (Fast Track: round 22 -> 40 is 18; a round-3 Hard start is 37)

                                # (more when it has more points to click: _removal_tries)

    def _main_kind(self):
        """The kind the plan places most: surplus buys another copy of it.
        Not a kind the plan aims at a point (`do: target` with `point`):
        a copy gets no target step and would fire wherever its default
        aim is (the Cave Monkey build's four Mortars outnumber its other
        kinds, and surplus bought unaimed Mortars offline)."""
        aimed = {(getattr(self, "_id_kind", None) or {}).get(st.get("id")) or st.get("kind")
                 for st in getattr(self, "plan", None) or ()
                 if st.get("do") == "target" and st.get("point") is not None}
        counts = {}
        for st in self.plan:
            k = st.get("kind")
            if st.get("do") == "place" and k and k != "hero" and k not in aimed and self._allowed(k):
                counts[k] = counts.get(k, 0) + 1
        return max(counts, key=counts.get) if counts else None

    def _allowed(self, kind):
        f = getattr(self, "kind_allowed", None)
        try:
            return f(kind) if f else True
        except TypeError:
            return True

    def defended(self):
        """At least one real tower (not just the hero) is on the map. A lone
        hero leaked 20 lives on Logs when the first tower's spot was refused;
        the rule is never to start a round without a real defence.

        Only verified towers count (Placed.verified: placed with proof, and
        not doubtful after a failed selection): a tower the game never placed
        must not let a round start.

        A build whose opening is its hero (`hero_opens: true` in the file)
        counts the placed hero: the Cracked CHIMPS strategy opens with Quincy
        alone on $650 (2026-11-07), and the bot refused round 6 with the hero
        standing as the plan wanted."""
        strat = getattr(self, "strat", None)
        hero_opens = isinstance(strat, dict) and bool(strat.get("hero_opens"))
        return any((p.kind != "hero" or hero_opens) and getattr(p, "verified", True)
                   for p in self.g.towers.values())
