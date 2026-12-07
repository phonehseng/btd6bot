"""Impoppable map builds from a game that got far: its opening as played, a late game from the damage model.

Why
---
After the BTD6 update of 2026-12-04 the general builds (chimps_ninja_sun,
chimps_sub_druid_water) lost Impoppable on Balance, Cargo, Castle Revenge,
Dark Path and Chutes over and over, most often at rounds 92-98, with about
$300,000 spread over 35-45 towers: the plan is a CHIMPS plan, and the Double
Cash money beyond it went to reinforce and blimp-check buys one by one
(the boards of the loss cases list 8-12 darts, 4-6 snipers, three bare
super monkeys and a dozen towers at tier 0-2). The fourteen map builds of
2026-11-11/12 that tools/pin_spots.py wrote from scratch lost early instead
(rounds 6-40) on spots and openings no game had tried.

So a build here keeps what the live games proved and changes what they lost:

  * opening: the purchases of a game that held through round R, in its own
    order, each tower at the very spot where the game placed it (the game
    accepted that spot; nothing is re-pinned). Starter and free towers are
    kept under their own ids, so the executor's own starter and free-opener
    steps answer them ("done") instead of buying them twice.
  * late game: from round R on, tools/optimize_builds.py's greedy
    (Optimizer._make_safe and the threat answers) buys on the replayed
    board with Double Cash, round by round, at spots the live map file has
    not refused.

Usage
-----
    python tools/impoppable_builds.py opening CASE_OR_JOURNAL --until 70
        print the plan steps a game bought before round 70, with their spots
    python tools/impoppable_builds.py extend BUILD.yaml --from 70 [--hero obyn]
        print the build with the greedy late game added from round 70
    python tools/impoppable_builds.py rate BUILD.yaml [--rounds 60-100] [--status off]
        replay a build as the executor buys it (Double Cash) and print the margins

Every replay here uses the account's Double Cash (no Fast Track: it is off
for Impoppable on this account) and the live map file's refusals.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import optimize_builds as O  # noqa: E402
from btd6bot import dps_model as D  # noqa: E402
from btd6bot import towers as T  # noqa: E402

LOSS_DIR = Path.home() / ".btd6bot_cache" / "losses"
MODE = "impoppable"
BOOSTS = {"double_cash": True}
# The scenario a written build carries, so optimize_builds.replay_plan (and
# the tests) replay it on the same economy: Double Cash doubles the rounds'
# income; the start is the mode's own (round 6, $650).
SCENARIO = {"income_multiplier": 2.0}


# ---------------------------------------------------------------------------
# Live map files
# ---------------------------------------------------------------------------

def use_live_maps():
    """Plan on the main checkout's learned map files (the refusals the live
    game made), as tools/pin_spots.py does: a worktree's copy is stale."""
    import pin_spots
    from btd6bot import maplearn as ML
    ML.DATA = pin_spots.live_maps_dir()
    O.USE_LEARNED = True


# ---------------------------------------------------------------------------
# The opening of a played game
# ---------------------------------------------------------------------------

def journal_path(arg):
    """A loss case folder, its name under ~/.btd6bot_cache/losses, or a journal file."""
    p = Path(arg)
    if not p.exists():
        p = LOSS_DIR / arg
    return p / "journal.jsonl" if p.is_dir() else p


# The executor's blimp check names the towers it places "ans_<need>_<kind>"
# (Executor._answer_copy_ids) and counts any tower of that id as its own: a
# plan tower carrying such an id would be taken over by the check (it places
# its next copy under the id, and the plan's step then reads "done" at the
# check's spot). Openings copied from a game rename them.
ANSWER_PREFIX = "ans_"
RENAMED_PREFIX = "bl_"
# game.log, when a plan tower popped nothing for rounds: "n2 (ninja, $1575
# spent) has not popped ... - it is ninja3 from now on, the plan places n2 anew".
# The journal keeps no such event, so the old tower's later upgrades come
# under its new name and the plan's id is placed a second time.
RENAMED = re.compile(r"strategy: (\S+) \(\w+, \$\d+ spent\) .* it is (\S+) from now on")


def plan_id(tid):
    """The id a copied opening gives a tower (see ANSWER_PREFIX)."""
    return RENAMED_PREFIX + tid[len(ANSWER_PREFIX):] if tid.startswith(ANSWER_PREFIX) else tid


# Why the bot placed a plan id a second time, besides a rename (RENAMED), as
# game.log says it. The first tower is gone in both: "could not be selected 2
# times in a row - not on the map; forgotten" (it was never there, or the
# map took it: Pat's Pond d3 and sni517, Balance ac1/b1/sp1), or the game
# sold it ("sold ans_blimps_bomb"). On Erosion "the map destroyed the
# ground under n1, n2, ... - forgotten; N plan steps queued again": the
# executor rebuilds the plan's towers itself when their ice melts, so the
# rebuild is not a step of its own.
FORGOTTEN = re.compile(r"strategy: (\S+) \(\w+\) could not be selected \d+ times in a row - not on the map")
SOLD = re.compile(r"game: sold (\S+) ")
DESTROYED = re.compile(r"the map destroyed the ground under (.+?) - forgotten")


def _tiers(cross):
    return tuple(int(c) for c in str(cross).split("-"))


def opening(journal, until):
    """The plan steps of a played game: every placement and upgrade made
    before round `until`, in order, each placement at the spot the game
    placed it. Returns (steps, game_start event).

    A plan id placed again (read from the case's game.log, if there is one):
      * renamed (RENAMED): the standing tower keeps its steps under its new name;
      * rebuilt after the map destroyed its ground (DESTROYED, Erosion's ice):
        the rebuild and the upgrades it repeats are left out - the executor
        queues the plan's steps again itself;
      * forgotten or sold (FORGOTTEN, SOLD): the first tower's steps are left
        out (it is not on the board), the new one stands for it.
    Without game.log a second placement counts as the last case. A sale of a
    tower drops its steps too. Blimp-check ids are renamed (plan_id)."""
    path = journal_path(journal)
    events = [json.loads(line) for line in open(path, encoding="utf-8")]
    renames, destroyed = [], set()
    log_file = path.parent / "game.log"
    if log_file.exists():
        text = log_file.read_text(encoding="utf-8", errors="replace")
        renames = [(m[1], m[2]) for m in RENAMED.finditer(text)]
        for m in DESTROYED.finditer(text):
            destroyed.update(t.strip() for t in m[1].split(","))
    start = events[0]
    steps, kinds, tiers, rebuilding = [], {}, {}, set()

    def drop(tid):
        steps[:] = [st for st in steps if st.get("id") != plan_id(tid)]

    for e in events:
        if e.get("rnd", 0) >= until:
            break
        tid = e.get("tid")
        if e["ev"] == "place":
            if tid in kinds:
                new = next((n for old, n in renames if old == tid), None)
                if new is not None:
                    renames.remove((tid, new))
                    for st in steps:
                        if st.get("id") == plan_id(tid):
                            st["id"] = plan_id(new)
                    kinds[new], tiers[new] = kinds[tid], tiers.get(tid, (0, 0, 0))
                elif tid in destroyed:
                    rebuilding.add(tid)
                    continue
                else:
                    drop(tid)
            kinds[tid], tiers[tid] = e["kind"], (0, 0, 0)
            rebuilding.discard(tid)
            step = {"do": "place", "id": plan_id(tid), "kind": e["kind"]}
            if e["kind"] != "hero":
                step["role"] = "dps"
            step["at"] = [round(e["x"], 3), round(e["y"], 3)]
            steps.append(step)
        elif e["ev"] == "upgrade" and tid in kinds:
            after = _tiers(e["cross_after"])
            if tid in rebuilding and all(a <= b for a, b in zip(after, tiers[tid])):
                continue          # the rebuild climbing back to where the plan had it
            rebuilding.discard(tid)
            tiers[tid] = tuple(max(a, b) for a, b in zip(after, tiers[tid]))
            steps.append({"do": "upgrade", "id": plan_id(tid), "to": e["cross_after"]})
        elif e["ev"] == "sell" and tid in kinds:
            drop(tid)
            kinds.pop(tid)
    return steps, start


# ---------------------------------------------------------------------------
# Replaying a plan to a round (as the executor buys: in order, as cash allows)
# ---------------------------------------------------------------------------

def replay_to(opt, steps, until):
    """(towers, cash, hero round, steps left) once the plan's steps are bought
    in order as the cash allows, up to the start of round `until`, on the
    optimizer's economy (Double Cash). towers: optimize_builds.Tower."""
    econ, setup = opt.econ, opt.setup
    towers, cash, i, hero_round = {}, econ.start_cash, 0, None
    unplaced = {}     # id -> (kind, tiers): a tower with no `at` (an exit tower), paid for, off the board
    for rnd in range(econ.start_round, until):
        while i < len(steps):
            st = steps[i]
            if st.get("round") and rnd < int(st["round"]):
                break             # the step's `round:` gate, as the executor waits for it
            if st["do"] not in ("place", "upgrade") or (st["do"] == "upgrade" and st["id"] not in towers
                                                         and st["id"] not in unplaced):
                i += 1            # targeting, abilities ...; or a tower whose ice melted (Erosion)
                continue
            if st["do"] == "place" and st["kind"] == "hero":
                cost = T.hero_cost(opt.hero, econ.family)
            elif st["do"] == "place" and not st.get("at"):
                # left to the executor's choice: paid for, but the model cannot know where
                # it stands (optimize_builds.replay_plan does the same)
                cost = O.place_cost(st["kind"], (0, 0, 0), econ.family, None, [])
                if cost > cash:
                    break
                cash -= cost
                unplaced[st.get("id") or f"unplaced{i}"] = (st["kind"], (0, 0, 0))
                i += 1
                continue
            elif st["do"] == "upgrade" and st["id"] in unplaced:
                kind, tiers = unplaced[st["id"]]
                cost = O.upgrade_cost(kind, tiers, O.parse_cross(st["to"]), econ.family)
                if cost > cash:
                    break
                cash -= cost
                unplaced[st["id"]] = (kind, O.parse_cross(st["to"]))
                i += 1
                continue
            elif st["do"] == "place":
                spot = setup.cell_spot(setup.model.frac_to_cell(*st["at"]))
                cost = O.place_cost(st["kind"], (0, 0, 0), econ.family, spot, list(towers.values()))
            else:
                t = towers[st["id"]]
                cost = O.upgrade_cost(t.kind, t.tiers, O.parse_cross(st["to"]), econ.family,
                                      O.spot_discount(t.spot, list(towers.values()), own=t))
            if cost > cash:
                break
            cash -= cost
            if st["do"] == "place" and st["kind"] == "hero":
                hero_round = rnd
                spot = setup.cell_spot(setup.model.frac_to_cell(*st["at"])) if st.get("at") \
                    else setup.hero_spot(opt.hero, list(towers.values()))
                if spot is not None:
                    towers["hero"] = O.Tower("hero", "hero", spot, (1,), cost)
            elif st["do"] == "place":
                # on Erosion's ice the tower lasts to the end of the phase it was bought in
                spot.until = setup.spot_until(spot.cell, st["kind"], rnd)
                towers[st["id"]] = O.Tower(st["id"], st["kind"], spot, (0, 0, 0), cost)
            else:
                t = towers[st["id"]]
                towers[st["id"]] = O.Tower(t.tid, t.kind, t.spot, O.parse_cross(st["to"]), t.spent + cost)
            i += 1
        # the towers whose ice melted at a phase's end are gone (as replay_plan has it)
        towers = {tid: t for tid, t in towers.items() if t.spot.until is None or rnd <= t.spot.until}
        opt.hero_at = hero_round
        cash += opt.round_cash(list(towers.values()), rnd)
    return list(towers.values()), cash, hero_round, steps[i:]


def late_game(build, from_round, hero=None, kinds=None, lookahead=O.LOOKAHEAD, ahead=O.SURPLUS_WINDOW,
              status=False):
    """The greedy's purchases from round `from_round` to the end, on the board
    the build's plan has bought by then (Double Cash). Returns (new plan
    steps, {round: margin} of the whole game as replayed, worst rounds).

    kinds: tower kinds the greedy may buy (None: all the optimizer allows).
    status: search with status effects counted (dps_model.STATUS_RATING).
    Off by default: on a 40-tower late board a search with them on did not
    finish rounds 60-100 of Balance in two hours; rate() checks the result
    with them on."""
    D.STATUS_RATING = status
    hero = hero or build.get("hero") or "quincy"
    account = O.load_account()
    opt = O.Optimizer(build["map"], MODE, account=account, hero=hero, boosts=BOOSTS, reserve=True)
    if kinds:
        opt.kinds = [k for k in opt.kinds if k in kinds]
    steps = list(build.get("plan") or [])
    towers, cash, hero_round, left = replay_to(opt, steps, from_round)
    if left:
        print(f"# note: {len(left)} plan steps were not bought by round {from_round}; "
              "the late game is planned without them", file=sys.stderr)
    used = {str(s.get("id")) for s in steps}
    n = 500
    while any(f"{k[:3]}{n + j}" in used for k in T.TOWERS for j in range(1, 60)):
        n += 500
    plan = O.Plan(build["map"], MODE, None, hero, econ=opt.econ, boosts=BOOSTS)
    last = opt.econ.end_round
    for rnd in range(from_round, last + 1):
        if hero_round is not None:
            towers = opt._level_hero(towers, hero_round, rnd)
        window = list(range(rnd, min(last, rnd + lookahead) + 1))
        towers, cash, n = opt._make_safe(plan, towers, cash, n, rnd, window, must=True)
        towers, cash, n = opt._answer_threats(plan, towers, cash, n, rnd, window)
        far = list(range(rnd, min(last, rnd + ahead) + 1))
        towers, cash, n = opt._make_safe(plan, towers, cash, n, rnd, far, must=False)
        cash += opt.round_cash(towers, rnd)
        print(f"# round {rnd}: {len(plan.steps)} purchases so far, ${cash:,.0f} in hand", file=sys.stderr, flush=True)
    new = []
    for st in plan.steps:
        a = st.action
        if a.tid is None:
            new.append({"do": "place", "id": st.tid, "kind": a.kind, "role": "dps",
                        "at": [round(a.spot.fx, 3), round(a.spot.fy, 3)], "_note": f"round {st.rnd}: {st.why}"})
            if any(a.tiers):
                new.append({"do": "upgrade", "id": st.tid, "to": "-".join(map(str, a.tiers))})
        else:
            new.append({"do": "upgrade", "id": st.tid, "to": "-".join(map(str, a.tiers)),
                        "_note": f"round {st.rnd}: {st.why}"})
    return new


# ---------------------------------------------------------------------------
# Rating a build
# ---------------------------------------------------------------------------

def rate(build, rounds=None, live_sight=True):
    """{round: margin} of a build replayed as the executor buys it, with
    Double Cash (optimize_builds.replay_plan on SCENARIO)."""
    b = dict(build)
    b["optimizer"] = {**(b.get("optimizer") or {}), "scenario": {**SCENARIO, **((b.get("optimizer") or {})
                                                                               .get("scenario") or {})}}
    b["modes"] = [MODE]
    return O.replay_plan(b, rounds=rounds, live_sight=live_sight)


def waits(build, min_blimp_rounds=3):
    """[(step index, step, round it became the plan's next step, round bought,
    blimp rounds passed meanwhile)] of a plan_first build's steps that wait
    through at least `min_blimp_rounds` blimp rounds, replayed with Double
    Cash (rate's economy).

    Why: while a plan_first build waits for a step it cannot pay before a
    blimp round the blimp check reads short, the executor gives the plan's
    turn away and buys off-plan blimp damage (Executor._plan_first_gives_up_
    ramp, kept for Pat's Pond's round-91 losses with $57-101k idle). The
    replay buys in order and never sees those buys, so such a wait is where
    a build's rating and its game part: Chutes Impoppable (2026-12-06, loss
    case 20261206_094333) waited from round 71 for a $60,000 Wizard Lord
    Phoenix while about $100,000 went off plan. A build should not wait
    there; this lists where it does."""
    from btd6bot import threats as TH
    b = dict(build)
    b["optimizer"] = {**(b.get("optimizer") or {}), "scenario": {**SCENARIO, **((b.get("optimizer") or {})
                                                                               .get("scenario") or {})}}
    b["modes"] = [MODE]
    bought = {}
    O.replay_plan(b, rounds=set(), live_sight=True, bought=bought)
    blimp = {r for r in range(6, 101) if TH.round_blimp_load("standard", r)}
    steps = b.get("plan") or []
    out, became = [], 6
    for i, st in enumerate(steps):
        got = bought.get(i)
        end = got if got is not None else 101
        passed = len([r for r in blimp if became <= r < end])
        if passed >= min_blimp_rounds:
            out.append((i, st, became, got, passed))
        if got is None:
            break
        became = got
    return out


def _flow(step):
    body = ", ".join(f"{k}: {json.dumps(v) if isinstance(v, list) else v}" for k, v in step.items()
                     if not k.startswith("_"))
    note = step.get("_note")
    return f"  - {{{body}}}" + (f"   # {note}" if note else "")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("opening")
    a.add_argument("journal")
    a.add_argument("--until", type=int, required=True)
    a = sub.add_parser("extend")
    a.add_argument("build")
    a.add_argument("--from", dest="from_round", type=int, required=True)
    a.add_argument("--hero")
    a.add_argument("--kinds", help="comma separated tower kinds the late game may buy")
    a.add_argument("--ahead", type=int, default=O.LOOKAHEAD,
                   help="rounds ahead the greedy also buys for once the next ones are safe "
                        f"(optimize_builds uses {O.SURPLUS_WINDOW}; fewer is faster)")
    a.add_argument("--status", choices=("on", "off"), default="off", help="status effects in the search")
    a = sub.add_parser("waits")
    a.add_argument("build")
    a.add_argument("--blimp-rounds", type=int, default=3)
    a = sub.add_parser("rate")
    a.add_argument("build")
    a.add_argument("--rounds", default="6-100")
    a.add_argument("--status", choices=("on", "off"), default="on")
    args = ap.parse_args()
    O.lower_priority()
    use_live_maps()
    if args.cmd == "opening":
        steps, start = opening(args.journal, args.until)
        print(f"# {start['map']} {start['mode']}: {start['strategy']}'s game, purchases before round {args.until}")
        for st in steps:
            print(_flow(st))
    elif args.cmd == "extend":
        build = yaml.safe_load(Path(args.build).read_text(encoding="utf-8"))
        new = late_game(build, args.from_round, hero=args.hero,
                        kinds=args.kinds.split(",") if args.kinds else None,
                        ahead=args.ahead, status=args.status == "on")
        for st in new:
            print(_flow(st))
    elif args.cmd == "waits":
        build = yaml.safe_load(Path(args.build).read_text(encoding="utf-8"))
        for i, st, became, got, passed in waits(build, args.blimp_rounds):
            print(f"step {i} {st}: next from round {became}, bought {got or 'never'}, {passed} blimp rounds")
    else:
        build = yaml.safe_load(Path(args.build).read_text(encoding="utf-8"))
        D.STATUS_RATING = args.status == "on"
        lo, hi = (int(x) for x in args.rounds.split("-"))
        m = rate(build, rounds=set(range(lo, hi + 1)))
        print(" ".join(f"{r}:{v:.2f}" for r, v in sorted(m.items())))
        weak = [r for r, v in sorted(m.items()) if v < 1.0]
        print(f"worst {min(m.values()):.2f} at round {min(m, key=m.get)}; under 1.0: {weak}")


if __name__ == "__main__":
    main()
