"""The sandbox lab's experiment procedures: what to do in the Sandbox, step by step.

One function per experiment kind (sandbox_queue.KINDS). Each takes a
SandboxLab (the live session, sandbox.py) and the experiment, and returns the
measurements dict that goes into the result file. A procedure only uses the
lab's methods (place, send_bloons, send_round, watch, pops, cash, ...), never
the screen directly, so every one of them is tested offline against a fake
lab (tests/test_sandbox_procedures_offline.py).

Each kind has a preparation step that runs BEFORE the game is touched
(prepare()): it uses the damage model to choose what to send (a stream the
model says is informative), or to schedule a build's purchases by round. A
preparation that cannot be done (no geometry for the map) makes the
experiment `blocked`, not failed.

run_experiment() is what the idle hook calls (sandbox.LabAdapter): prepare,
open the Sandbox, run the procedure, always walk back to the main menu.
docs/sandbox_lab.md lists every procedure with its exact steps and what it
measures.
"""
from __future__ import annotations

import copy
import logging
import sys
import time
from pathlib import Path

from . import sandbox_analysis as A
from . import sandbox_queue as Q

log = logging.getLogger("sandbox")

ROOT = Path(__file__).resolve().parents[1]

WATCH_SLACK_S = 90.0            # seconds a stream may take beyond its own length before the watch gives up
POPS_PER_BOARD_LIMIT = 10       # towers whose pops are read after each opening round


class Skip(Exception):
    """The experiment cannot run (reason in the message): result `blocked`."""


# ---------------------------------------------------------------------------
# Helpers shared by the procedures
# ---------------------------------------------------------------------------

def hue_bloon(lab, bloon):
    """The bloon name to watch for by colour, or None (watch for any new
    vivid colour) when data/bloons.json gives it no hue."""
    return bloon if (lab.bloons_data.get(bloon) or {}).get("hue") else None


def last_pops(watch):
    """The newest readable pop count of a watch's series (None: unreadable)."""
    for _, p in reversed(watch["series"]):
        if p is not None:
            return p
    return None


def spacing_for(lab, units):
    return lab.spacing_seconds(units)


def good_spots(map_name, kind, n=3, separation=7, moving=None):
    """Up to n legal cells for `kind` close to the track, as screen
    fractions: the model's valid_spots scored by how much track lies within
    reach (a box filter over the track heat). Used by probe_ui, which needs
    a spot the game will certainly take. moving=True also counts ground that
    moves (Geared's gears, which carry their towers: placement.valid_spots).
    Raises Skip without geometry."""
    import cv2
    import numpy as np
    from . import placement as P
    from . import sandbox as S
    model = A.load_model(map_name)
    valid = P.valid_spots(model, kind, moving=moving)
    if valid is None:
        raise Skip(f"no geometry for {map_name}: cannot choose a legal spot")
    near = cv2.boxFilter((model.heat > 0).astype(np.float32), -1, (15, 15), normalize=False)
    score = np.where(valid, near, -1.0)
    out, taken = [], []
    for idx in np.argsort(score, axis=None)[::-1]:
        cy, cx = divmod(int(idx), score.shape[1])
        if score[cy, cx] <= 0:
            break
        if S.inside(S.side_strip(), *model.cell_to_frac(cx, cy)):
            continue                     # the Sandbox's button column covers this part of the map
        if all((cx - tx) ** 2 + (cy - ty) ** 2 >= separation ** 2 for tx, ty in taken):
            taken.append((cx, cy))
            out.append(tuple(round(v, 4) for v in model.cell_to_frac(cx, cy)))
            if len(out) == n:
                break
    return out


# ---------------------------------------------------------------------------
# probe_ui: learn the Sandbox screen
# ---------------------------------------------------------------------------

def measure_spacing_unit(lab, count=6, spacings=(5, 15), timeout_s=90):
    """Seconds one unit of the SPACING field lasts, from two streams of
    `count` reds sent with different spacings and no towers: the time red
    bloons are on the field is (count-1) x spacing + one crossing, so the
    difference of the two is (count-1) x (spacing difference) x unit.
    Returns (unit or None, [durations])."""
    lab.set_speed(False)
    durations = []
    for s in spacings:
        lab.destroy_bloons()
        lab.presence.set_baseline(lab.g.fresh())
        lab.send_bloons("red", count, s)
        w = lab.watch(timeout_s, bloon="red")
        if w["t_first_seen"] is None or w["timed_out"]:
            lab.flag(f"spacing {s}: the stream was not seen to clear")
            return None, durations
        durations.append(round(w["t_last_seen"] - w["t_first_seen"], 2))
    unit = (durations[1] - durations[0]) / ((count - 1) * (spacings[1] - spacings[0]))
    if not 0.02 <= unit <= 2.0:
        lab.flag(f"spacing unit came out {unit:.3f} s - not believed")
        return None, durations
    return round(unit, 4), durations


def probe_ui(lab, exp):
    """First live run on a game version: everything the other procedures
    need to know about this Sandbox screen.

    Steps (each recorded, each tolerant of failing on its own):
      1. stills of the entered Sandbox; panel found; the bloon grid's colours
         against data/bloons.json (grid_ok)
      2. cash and lives text read (cash_readable; lives_readable is judged
         from stills: the lives text is partly hidden by the cash icon)
      3. the SPACING unit (two streams, measure_spacing_unit)
      4. a round with no towers: is the end-of-round bonus paid (round_bonus_paid)
      5. a dart monkey on a legal spot: placed, pop line read (pop_line_readable),
         tier 4 and 5 attempts without spending XP (locked_tiers)
      6. a stream the dart pops: the count rises; Reset Damage clicked: the
         count falls to 0? (reset_damage_works)
      7. the hero placed: its level read (hero_level_settable stays None: only a
         human can say whether a slider exists; the stills show the panel)
    Writes data/sandbox/ui_state.json."""
    from . import sandbox as S
    ui, out = lab.ui, {"steps": {}}
    g = lab.g
    frame = g.fresh()
    lab.cap.still(frame, "probe_panel")
    grid = S.check_bloon_grid(frame, lab.bloons_data)
    ui.grid_ok = all(v is not False for v in grid.values()) and sum(1 for v in grid.values() if v) >= 4
    out["steps"]["grid"] = grid
    if not ui.grid_ok:
        lab.flag("bloon grid colours do not match: custom sends are unreliable on this screen")
    cash = lab.cash()
    ui.cash_readable = cash is not None and cash > 1_000_000
    out["steps"]["cash"] = {"read": cash}
    lives = g.lives()
    out["steps"]["lives"] = {"read": lives, "note": "compare with the stills: the cash icon hides the last digit"}
    ui.lives_readable = None            # a human judges it from logs/sandbox_capture
    try:
        unit, durations = measure_spacing_unit(lab)
        ui.spacing_unit_s = unit
        out["steps"]["spacing"] = {"unit_s": unit, "durations_s": durations}
    except S.LabAbort:
        raise
    except Exception as e:
        lab.flag(f"spacing unit: {type(e).__name__}: {e}")
    out["steps"]["round_bonus"] = _probe_round_bonus(lab, ui)
    out["steps"]["dart"] = _probe_dart(lab, ui, exp)
    lab.destroy_monkeys()
    out["steps"]["hero"] = _probe_hero(lab, ui, exp)
    ui.game = Q.game_version_stamp()
    ui.probed_at = time.time()
    ui.save()
    out["ui_state"] = {k: getattr(ui, k) for k in ("grid_ok", "spacing_unit_s", "round_bonus_paid",
                                                    "pop_line_readable", "cash_readable", "locked_tiers",
                                                    "reset_damage_works")}
    return out


def _probe_round_bonus(lab, ui):
    """Send round 1 with no towers and see whether any cash arrives at the
    end of it (the bonus; nothing is popped)."""
    import json
    rounds = json.loads((Q.ROOT / "data" / "rounds.json").read_text(encoding="utf-8"))["standard"]
    bonus = (rounds.get("1") or {}).get("cash_bonus") or 0
    try:
        lab.destroy_bloons()
        lab.presence.set_baseline(lab.g.fresh())
        before = lab.cash()
        lab.send_round(1)
        w = lab.watch(120)
        time.sleep(3.0)
        after = lab.cash()
        if before is None or after is None:
            return {"note": "cash unreadable"}
        gain = after - before
        ui.round_bonus_paid = bool(bonus) and gain >= 0.5 * bonus
        return {"bonus_in_data": bonus, "gain": gain, "paid": ui.round_bonus_paid, "timed_out": w["timed_out"]}
    except Exception as e:
        if type(e).__name__ in ("LabAbort", "ForbiddenInput", "Blocked"):
            raise
        return {"error": f"{type(e).__name__}: {e}"}


def _probe_dart(lab, ui, exp):
    """A dart monkey: pop line, tier locks, pops rising, Reset Damage."""
    res = {}
    try:
        spots = good_spots(lab.map_name, "dart", 4)
    except Skip as e:
        lab.flag(str(e))
        return {"error": str(e)}
    p = None
    for at in spots:
        p = lab.place("probe_dart", "dart", at)
        if p is not None:
            break
    if p is None:
        return {"error": "no dart could be placed on the model's legal spots", "spots": spots}
    res["at"] = p.x, p.y
    first = lab.pops(p)
    ui.pop_line_readable = first is not None
    res["pops_new"] = first
    lab.cap.still(lab.g.fresh(), "probe_dart_placed")
    # tier locks: does Sandbox hand out every tier? (no XP is ever spent)
    for tiers in ([2, 0, 0], [4, 0, 0], [5, 0, 0]):
        ok = lab.upgrade_to(p, tiers)
        res[f"upgrade_{tiers[0]}"] = ok
        if not ok:
            break
    lab.destroy_bloons()
    lab.presence.set_baseline(lab.g.fresh())
    lab.send_bloons("red", 12, 8)
    lab.watch(60, bloon="red")
    after = lab.pops(p)
    res["pops_after_stream"] = after
    if after:
        lab.side_button("reset_damage")
        reset = lab.pops(p)
        res["pops_after_reset"] = reset
        ui.reset_damage_works = reset is not None and reset < after
        lab.cap.still(lab.g.fresh(), "probe_after_reset")
    return res


def _probe_hero(lab, ui, exp):
    """The equipped hero: placed, its level read; stills of its panel."""
    try:
        spots = good_spots(lab.map_name, "hero", 2)
    except Skip as e:
        return {"error": str(e)}
    for at in spots:
        p = lab.place("hero", "hero", at)
        if p is not None:
            level = lab.g.hero_level(p)
            lab.cap.still(lab.g.fresh(), "probe_hero")
            return {"at": at, "level": level, "pops": lab.pops(p)}
    return {"error": "the hero could not be placed"}


# ---------------------------------------------------------------------------
# crossing: how long bloons take
# ---------------------------------------------------------------------------

def crossing(lab, exp):
    """No towers: send single bloons (and whole rounds) at 1x and time them
    from the first sight to the last. Compares with the model's route length
    / speed (and the round's last-exit time) in the analysis."""
    prm = exp.params
    lab.set_speed(False)
    out = {"bloons": {}, "rounds": {}, "difficulty": lab.difficulty, "map": lab.map_name}
    for b in prm["bloons"]:
        lab.destroy_bloons()
        lab.presence.set_baseline(lab.g.fresh())
        lab.send_bloons(b, 1, 1)
        w = lab.watch(150, bloon=hue_bloon(lab, b))
        if w["t_first_seen"] is not None and not w["timed_out"]:
            out["bloons"][b] = round(w["t_last_seen"] - w["t_first_seen"], 2)
        else:
            lab.flag(f"{b}: not seen to cross")
    for r in prm.get("rounds") or []:
        lab.destroy_bloons()
        lab.presence.set_baseline(lab.g.fresh())
        lab.send_round(r)
        w = lab.watch(240, min_s=5.0)
        if w["t_last_seen"] is not None and not w["timed_out"]:
            out["rounds"][str(r)] = round(w["t_last_seen"], 2)
        else:
            lab.flag(f"round {r}: not seen to clear")
    return out


# ---------------------------------------------------------------------------
# sight: line of sight
# ---------------------------------------------------------------------------

def sight(lab, exp):
    """For each spot (and the control spot): place one `kind` tower, send a
    DENSE stream of `count` reds (spacing well under the tower's reload), and
    record the pops and the pop count over time. A tower that needs line of
    sight pops only while a bloon is in view, so pops x reload = stream
    length + one bloon's time in view (A.window_from_pops); the model's
    prediction for the same spot is computed in the analysis from the same
    map grids. The control spot (a place the model sees all of the track
    from) gives the tower's own pace."""
    prm = exp.params
    lab.set_speed(False)
    units = prm["spacing"]
    spacing_s = spacing_for(lab, units)
    out = {"map": lab.map_name, "difficulty": lab.difficulty, "spots": [], "control": None}
    targets = [("control", prm["control"])] if prm.get("control") else []
    targets += [("spot", s) for s in prm["spots"]]
    for role, at in targets:
        runs = []
        for _ in range(int(prm.get("repeats") or 1)):
            runs.append(_one_sight_run(lab, prm, at, units, spacing_s))
        usable = [r for r in runs if r["pops"] is not None]
        row = {"at": list(at), "count": prm["count"], "spacing_s": spacing_s, "runs": runs,
               "pops": sum(r["pops"] for r in usable) / len(usable) if usable else None,
               "series": usable[0]["series"] if usable else [], "spawn_t": usable[0]["spawn_t"] if usable else None}
        if role == "control":
            out["control"] = row
        else:
            out["spots"].append(row)
    return out


def _one_sight_run(lab, prm, at, units, spacing_s):
    lab.destroy_bloons()
    lab.destroy_monkeys()
    lab.presence.set_baseline(lab.g.fresh())
    p = lab.place("s1", prm["kind"], at, prm.get("tiers"), target="strong")
    if p is None:
        return {"pops": None, "series": [], "spawn_t": None, "refused": True}
    before = lab.pops(p) or 0
    lab.send_bloons(prm["bloon"], prm["count"], units)
    length = (prm["count"] - 1) * spacing_s
    w = lab.watch(length + WATCH_SLACK_S, focus=p, bloon=hue_bloon(lab, prm["bloon"]))
    after = last_pops(w)
    if after is None:
        after = lab.pops(p)
    return {"pops": None if after is None else after - before, "series": w["series"],
            "spawn_t": w["t_first_seen"], "timed_out": w["timed_out"]}


# ---------------------------------------------------------------------------
# throughput: pops of one tower against a designed stream
# ---------------------------------------------------------------------------

def throughput(lab, exp):
    """Place the tower (and its support towers), send a stream the model says
    the tower cannot quite pop, read the pops. If the live tower popped
    nearly all or nearly none, send a stream three times bigger or smaller
    (max_runs runs): a saturated stream only gives an inequality. Pops of
    each run are the counter's difference (counts keep adding up)."""
    prm = exp.params
    tower = prm["tower"]
    lab.set_speed(prm.get("speed") == "fast")
    out = {"map": lab.map_name, "difficulty": lab.difficulty, "runs": []}
    for i, s in enumerate(prm.get("support") or []):
        if lab.place(s.get("tid", f"sup{i}"), s["kind"], s["at"], s.get("tiers"), s.get("target")) is None:
            lab.flag(f"support {s['kind']} could not be placed")
    p = lab.place(tower.get("tid", "t1"), tower["kind"], tower["at"], tower.get("tiers"), tower.get("target"))
    if p is None:
        out["refused"] = True
        return out
    if tower["kind"] == "hero":
        out["hero_level"] = lab.g.hero_level(p)
    units = prm["spacing"]
    count = int(prm["count"])
    for _ in range(int(prm.get("max_runs") or 1)):
        spacing_s = spacing_for(lab, units)
        lab.destroy_bloons()
        lab.presence.set_baseline(lab.g.fresh())
        before = lab.pops(p) or 0
        lab.send_bloons(prm["bloon"], count, units, prm.get("camo", False), prm.get("regrow", False),
                        prm.get("fortified", False))
        w = lab.watch((count - 1) * spacing_s / lab.speed_factor + WATCH_SLACK_S, focus=p,
                      bloon=hue_bloon(lab, prm["bloon"]))
        after = last_pops(w)
        if after is None:
            after = lab.pops(p)
        pops = None if after is None else after - before
        bid = A.game_bloon_id(prm["bloon"], prm.get("camo"), prm.get("regrow"), prm.get("fortified"))
        sent = count * A.nodes(bid)
        out["runs"].append({"count": count, "spacing_s": spacing_s, "pops": pops, "sent_pops": sent,
                            "camo": prm.get("camo", False), "regrow": prm.get("regrow", False),
                            "fortified": prm.get("fortified", False), "timed_out": w["timed_out"],
                            "hero_level": out.get("hero_level"), "series": w["series"][:200]})
        if pops is None:
            break
        leak = 1.0 - min(pops, sent) / sent
        if A.SATURATED_LEAK[0] <= leak <= A.SATURATED_LEAK[1]:
            break
        count = int(min(max(count * (3 if leak < A.SATURATED_LEAK[0] else 1 / 3), 3), 320))
    return out


# ---------------------------------------------------------------------------
# opening: a build against the real rounds
# ---------------------------------------------------------------------------

def opening_schedule(strat, rounds, replay=None):
    """When a build's plan steps are bought, by the economy model: {
    "mode", "map", "hero", "steps": the plan steps, "bought": {step index:
    first round it stands in}, "margins": {round: model margin}}.

    `replay` is optimize_builds.replay_plan (or a stand-in); it replays the
    steps in order with the mode's income (the same cash a one-life game has)
    and records the round each step is bought before. That is how Sandbox's
    unlimited cash is held to a real game's: only what the economy affords by
    round r stands on the board in round r."""
    if replay is None:
        sys.path.insert(0, str(ROOT / "tools"))
        import optimize_builds as O
        replay = O.replay_plan
    (mode,) = strat["modes"][:1]
    bought = {}
    margins = replay(strat, rounds=set(rounds), bought=bought)
    return {"mode": mode, "map": strat["map"], "hero": strat.get("hero"), "steps": list(strat["plan"]),
            "bought": bought, "margins": margins}


def board_steps(schedule, rnd):
    """The plan steps standing in round `rnd`, in plan order, as (index, step)."""
    return [(i, schedule["steps"][i]) for i in sorted(schedule["bought"]) if schedule["bought"][i] <= rnd]


def opening(lab, exp):
    """For each round in `rounds` (ascending): add the plan steps the economy
    has afforded by then (place / upgrade, hero included), send the round
    with Set Round, wait for it to clear, and record

      * leak_share - the share of the round's pops that did NOT happen, from
        the cash the pops paid (primary) and the towers' pop counters
        (secondary);
      * clear_s - game seconds until the field was empty;
      * towers - how many towers stood; board_complete - False when a step
        could not be done in Sandbox (refused spot, locked tier);
      * model_margin - the damage model's margin for the same round.

    Each round is its own test: Set Round deletes the previous round's
    bloons. Towers carry over, so the board grows as in the real game."""
    prm = exp.params
    sched = prm["_schedule"]
    lab.set_speed(True)
    out = {"map": lab.map_name, "difficulty": lab.difficulty, "mode": sched["mode"], "rounds": [],
           "hero": sched.get("hero")}
    towers, done = {}, set()
    incomplete = False
    rounds_data = _rounds_data()
    for rnd in sorted(prm["rounds"]):
        lab.check(f"before round {rnd}")
        for i, step in board_steps(sched, rnd):
            if i in done:
                continue
            done.add(i)
            incomplete |= not _do_step(lab, towers, step)
        lab.destroy_bloons()
        lab.presence.set_baseline(lab.g.fresh())
        row = _play_round(lab, rnd, towers, rounds_data, sched)
        row["board_complete"] = not incomplete
        out["rounds"].append(row)
    return out


def _do_step(lab, towers, step):
    """One plan step in the Sandbox. True when it was done."""
    tid = step.get("id") or step["kind"]
    if step["do"] == "place":
        if not step.get("at"):
            lab.flag(f"{tid}: placed by the executor's choice in the real game; not placed here")
            return False
        p = lab.place(tid, step["kind"], step["at"], None, step.get("target"))
        if p is None:
            return False
        towers[tid] = p
        return True
    if step["do"] == "upgrade":
        p = towers.get(step["id"])
        if p is None:
            return False
        want = [int(c) for c in str(step["to"]).split("-")]
        return lab.upgrade_to(p, want)
    return True


def _rounds_data():
    import json
    return json.loads((Q.ROOT / "data" / "rounds.json").read_text(encoding="utf-8"))["standard"]


def _play_round(lab, rnd, towers, rounds_data, sched):
    cash0 = lab.cash()
    pops0 = {tid: lab.pops(p) for tid, p in list(towers.items())[:POPS_PER_BOARD_LIMIT]}
    lab.send_round(rnd)
    info = rounds_data.get(str(rnd)) or {}
    timeout = (info.get("duration_s") or 60) / lab.speed_factor + WATCH_SLACK_S * 2
    w = lab.watch(timeout, min_s=3.0)
    time.sleep(3.0)                     # the end-of-round cash lands a moment after the last pop
    cash1 = lab.cash()
    pops1 = {tid: lab.pops(p) for tid, p in list(towers.items())[:POPS_PER_BOARD_LIMIT]}
    gained = None if cash0 is None or cash1 is None else cash1 - cash0
    share = A.cash_popped_share(gained, info.get("cash_pop"), info.get("cash_bonus") or 0.0,
                                lab.ui.round_bonus_paid) if gained is not None else None
    by_tower = {t: (pops1[t] - pops0[t]) for t in pops1 if pops1.get(t) is not None and pops0.get(t) is not None}
    sent = sum(g["count"] * A.nodes(A.game_bloon_id(g["bloon"], g.get("camo"), g.get("regrow"), g.get("fortified")))
               for g in info.get("groups") or [])
    pop_share = A.popped_share(by_tower, sent) if by_tower and sent else None
    leak = None if share is None else round(1.0 - share, 4)
    if leak is None and pop_share is not None:
        leak = round(1.0 - pop_share, 4)
    return {"round": rnd, "leak_share": leak, "leak_share_by_pops": None if pop_share is None else round(1 - pop_share, 4),
            "cash_gained": gained, "pops_by_tower": by_tower,
            "clear_s": None if w["t_last_seen"] is None else round(w["t_last_seen"] * lab.speed_factor, 1),
            "timed_out": w["timed_out"], "towers": len(towers),
            "model_margin": sched["margins"].get(rnd)}


# ---------------------------------------------------------------------------
# placement: which cells the game accepts
# ---------------------------------------------------------------------------

def grid_cells(area, step):
    """Cell centres of a grid over `area` (x0, y0, x1, y1 as fractions)."""
    x0, y0, x1, y1 = area
    nx, ny = int((x1 - x0) / step) + 1, int((y1 - y0) / step) + 1
    return [(round(x0 + i * step, 4), round(y0 + j * step, 4)) for j in range(ny) for i in range(nx)]


def placement(lab, exp):
    """For each tower kind: hover a held tower over a grid of cells (the
    red-circle probe the bot's own placer trusts) and, for the cells where
    the probe disagrees with the model or that the entry lists, click to
    place for real (the game's own answer), selling the tower again. Result:
    per kind a list of {at, probe, click} (click None when not tried)."""
    from . import sandbox as S
    prm = exp.params
    cells = [c for c in grid_cells(prm["area"], prm["step"]) if not S.inside(S.side_strip(), *c)]
    out = {"map": lab.map_name, "kinds": {}, "step": prm["step"]}
    for kind in prm["kinds"]:
        probes = lab.probe_cells(kind, cells) if prm.get("mode") in ("probe", "both") else {}
        model_valid = _model_valid(lab.map_name, kind, [tuple(c) for c in cells])
        rows = []
        for at in cells:
            rows.append({"at": list(at), "probe": probes.get(tuple(at)), "click": None})
        # the listed spots are clicked first, then the cells where the probe and
        # the model disagree, until max_clicks is used up
        want = [tuple(s) for s in prm.get("spots") or []]
        if prm.get("click_disagreements", True):
            want += sorted({tuple(r["at"]) for r in rows if r["probe"] is not None
                            and model_valid.get(tuple(r["at"])) is not None
                            and model_valid[tuple(r["at"])] != r["probe"]} - set(want))
        by_at = {tuple(r["at"]): r for r in rows}
        for at in want[:int(prm.get("max_clicks") or 40)]:
            row = by_at.setdefault(at, {"at": list(at), "probe": None, "click": None})
            if row not in rows:
                rows.append(row)
            row["click"] = lab.click_test(kind, at)
        out["kinds"][kind] = rows
    return out


def _model_valid(map_name, kind, cells):
    """{cell: bool} of the model's valid_spots at the cells ({} without geometry)."""
    from . import placement as P
    try:
        model = A.load_model(map_name)
        valid = P.valid_spots(model, kind)
        if valid is None:
            return {}
        out = {}
        for c in cells:
            cx, cy = model.frac_to_cell(*c)
            if 0 <= cy < valid.shape[0] and 0 <= cx < valid.shape[1]:
                out[c] = bool(valid[cy, cx])
        return out
    except Exception:
        return {}


PROCEDURES = {"probe_ui": probe_ui, "crossing": crossing, "sight": sight, "throughput": throughput,
              "opening": opening, "placement": placement}


# ---------------------------------------------------------------------------
# Preparation (before the game is touched) and the runner
# ---------------------------------------------------------------------------

DIFFICULTY_OF_FAMILY = {"easy": "easy", "medium": "medium", "hard": "hard"}


def prepare(exp, ui=None, bench_factory=None, load_strategies=None, replay=None):
    """The experiment with everything resolved that needs the model, or Skip.

    throughput: count and spacing chosen by A.design_stream when the entry
    leaves them None (the stream the model says the tower cannot quite
    pop); needs the map's geometry. opening: the plan's purchase schedule.
    Other kinds are unchanged. Never touches the game."""
    exp = copy.deepcopy(exp)
    prm = exp.params
    if exp.kind not in PROCEDURES:
        raise Skip(f"no procedure for kind {exp.kind}")
    if exp.kind != "probe_ui" and ui is not None and not ui.probed_at:
        raise Skip("probe_ui has not run on this game version yet")
    if exp.kind == "sight":
        _resolve_sight_spots(prm, bench_factory)
    if exp.kind == "throughput":
        _resolve_auto_at(prm)
        if prm.get("spacing") is None:
            prm["spacing"] = A.DEFAULT_SPACING_UNITS
        if prm.get("count") is None:
            try:
                bench = (bench_factory or A.ModelBench)(prm["map"], "medium", hero=prm["tower"].get("hero"))
                unit = (ui.spacing_unit_s if ui and ui.spacing_unit_s else 0.1)
                bid = A.game_bloon_id(prm["bloon"], prm.get("camo"), prm.get("regrow"), prm.get("fortified"))
                specs = [A._spec(prm["tower"])] + [A._spec(s, i + 1) for i, s in enumerate(prm.get("support") or [])]
                prm["count"], leak = A.design_stream(bench, specs, bid, prm["spacing"] * unit)
                log.info("sandbox lab: %s stream of %d (model leak %.0f%%)", exp.id, prm["count"], 100 * leak)
            except Exception as e:
                raise Skip(f"cannot design the stream: {type(e).__name__}: {e}")
    elif exp.kind == "opening":
        if load_strategies is None:
            from .strategy import load_all as load_strategies
        strat = load_strategies().get(prm["strategy"])
        if strat is None:
            raise Skip(f"unknown strategy {prm['strategy']!r}")
        try:
            prm["_schedule"] = opening_schedule(strat, prm["rounds"], replay)
        except Exception as e:
            raise Skip(f"cannot schedule {prm['strategy']}: {type(e).__name__}: {e}")
        prm["map"] = prm.get("map") or strat["map"]
        if not prm.get("difficulty"):
            from .strategy import PRICE_FAMILY
            prm["difficulty"] = DIFFICULTY_OF_FAMILY.get(PRICE_FAMILY.get(prm["_schedule"]["mode"], "hard"))
    return exp


AUTO = "auto"                    # an `at` / `control` the lab picks from the model's legal spots
AUTO_BLOCKED = "auto_blocked"    # a spot the model says sees little of the track (tests its "blocked" claims)


def _resolve_auto_at(prm):
    """`at: auto` of the tower and its supports become legal spots near the
    track (good_spots); fixed spots stay as written. `on_gear: true` lets a
    tower stand on moving ground (Geared's gears carry it round)."""
    towers = [prm["tower"]] + list(prm.get("support") or [])
    wanted = [t for t in towers if t.get("at") == AUTO]
    if not wanted:
        return
    for t in wanted:
        # on_gear: ground that moves counts (Geared: every legal cell is a gear)
        spots = good_spots(prm["map"], t["kind"], len(wanted) + 1, moving=True if t.get("on_gear") else None)
        t["at"] = list(spots[wanted.index(t)])


def _resolve_sight_spots(prm, bench_factory=None):
    """Replace the tokens `auto` (control) and `auto_blocked` (a spot) of a
    sight experiment: among legal spots near the track, the one the model
    sees the most of is the control, the one it sees the least of tests the
    model's claim that sight is blocked there."""
    tokens = prm.get("control") == AUTO or AUTO_BLOCKED in (prm.get("spots") or [])
    if not tokens:
        return
    cands = good_spots(prm["map"], prm["kind"], 14, separation=5)
    try:
        bench = (bench_factory or A.ModelBench)(prm["map"], "medium")
        share = {c: bench.visible_share([{"kind": prm["kind"], "tiers": prm.get("tiers"), "at": c}])["share"]
                 for c in cands}
    except Exception as e:
        raise Skip(f"cannot rate the spots: {type(e).__name__}: {e}")
    if not share:
        raise Skip("no legal spot found")
    if prm.get("control") == AUTO:
        prm["control"] = list(max(share, key=share.get))
    prm["spots"] = [list(min(share, key=share.get)) if s == AUTO_BLOCKED else s for s in prm["spots"]]


def run_experiment(bot, exp, capture=None, should_stop=None, lab_factory=None, prepared=None):
    """Run one experiment end to end: (outcome, measurements, flags, stills).

    outcome: "ok", "blocked" (cannot run on this account now), "aborted" (the
    lab stepped aside because should_stop() said so) or "error". The lab
    always walks back to the main menu."""
    from . import sandbox as S
    lab = (lab_factory or S.SandboxLab)(bot, capture=capture, should_stop=should_stop)
    flags, stills = lab.flags, lab.cap.made
    try:
        prepared = prepared or prepare(exp, lab.ui)
        proc = PROCEDURES[exp.kind]
        map_name = prepared.params.get("map")
        if not map_name:
            raise Skip("the experiment names no map")
        with lab.session(map_name, prepared.params.get("difficulty")):
            measurements = proc(lab, prepared)
        measurements.setdefault("map", lab.map_name)
        measurements.setdefault("difficulty", lab.difficulty)
        return "ok", _clean(measurements), flags, stills
    except Skip as e:
        return "blocked", {}, [str(e)] + flags, stills
    except S.Blocked as e:
        return "blocked", {}, [str(e)] + flags, stills
    except S.LabAbort as e:
        stopped = bool(should_stop and should_stop())
        return ("aborted" if stopped else "error"), {}, [f"LabAbort: {e}"] + flags, stills


def _clean(obj):
    """The measurements without keys that start with an underscore (the
    prepared schedule is large and lives in the strategy file)."""
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items() if not str(k).startswith("_")}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj
