"""Split btd6bot/strategy.py into the modules of docs/consolidation_plan.md, one stage at a time.

Why this is a script and not a hand edit: the work is moving ~8,000 lines
verbatim, and other branches keep editing strategy.py. After they land, the
split can be run again on the new main (`git checkout main -- btd6bot` in a
fresh worktree, then the stages below) instead of merging a branch whose
every hunk conflicts with theirs. Members are chosen by their position in
the file (the ranges below name the first method of a range and the first of
the next), so a method another branch adds lands with its neighbours.

Usage
-----
    python tools/split_strategy.py list              # every group and what it would take
    python tools/split_strategy.py tables            # stage: module-level tables -> strategy_tables.py
    python tools/split_strategy.py obstacles         # stage: one executor group -> executor_obstacles.py
    python tools/split_strategy.py leftovers         # members no group claims

Each stage is meant to be one commit; run tools/golden_lock.py compare after it.
"""
from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import move_members as MM  # noqa: E402

SRC = ROOT / "btd6bot" / "strategy.py"

# The module-level names the executor reads, and everything those need.
TABLES = {
    "module": "strategy_tables",
    "doc": ("The tables and small helpers the strategy executor reads: mode rules, threat answers,\n"
            "income towers, camo backups, crosspath parsing.\n\n"
            "Moved out of strategy.py unchanged (docs/consolidation_plan.md): the executor's modules\n"
            "import them from here instead of from strategy.py, which imports them back so that\n"
            "`from btd6bot.strategy import ANSWERS` keeps working.\n"),
}

# (group, module, mixin, ranges, extra names, documentation). A range is
# (first member, first member of the next range): the members from the one up
# to, not including, the other. `extra` names are taken whatever their place.
GROUPS = [
    ("obstacles", "executor_obstacles", "ObstaclesMixin",
     [("_removal_tries", "upgrade_choices")], [],
     "Removable obstacles: buying their removal, clearing ground for a placement."),
    ("aim", "executor_aim", "AimMixin",
     [("_aim_point", "_removal_tries")], [],
     "Aiming: the targeting modes a tower is set to, aim points, and discount rules."),
    ("surplus", "executor_surplus", "SurplusMixin",
     [("given_up_plan_cost", "_aim_point"), ("upgrade_choices", "_main_kind")], [],
     "Surplus: what spare cash buys when nothing above it spent it (the third and last way\n"
     "the bot buys, after Executor.tick and reinforce.buy_best), and the crosspath rules it follows."),
    ("plan_first", "executor_plan_first", "PlanFirstMixin",
     [("plan_claim", "given_up_plan_cost")], [],
     "The plan's claim on the bank: `plan_first` builds, when they yield, what a waiting step keeps\n"
     "out of surplus's hands."),
    ("plan_queue", "executor_plan_queue", "PlanQueueMixin",
     [("_only_free_steps_left", "plan_claim")], [],
     "The plan's queue: bundles of steps, a quicker step first under a click budget, steps set aside\n"
     "after refused spots, and the idle line of a waiting step."),
    ("holds", "executor_holds", "HoldsMixin",
     [("_defer_far_answer", "_generic_answer")], ["FAR_ROUNDS"],
     "Cash holds: keeping cash for a far threat or the blimp damage (`_hold_for`), letting go of a\n"
     "hold that comes too late, and what the plan's waiting step is stuck on."),
    ("blimp", "executor_blimp", "BlimpMixin",
     [("_track_length", "_threat_tick")], ["ramp_bar"],
     "The blimp check: how much blimp damage the board has against a blimp round, the bar it must\n"
     "reach, and the purchases (the ramp) that close the gap."),
    ("economy", "executor_economy", "EconomyMixin",
     [("_cash_by", "_track_length")], [],
     "Income and the damage model's reading of the board: cash by a round, margin now, the weakest\n"
     "round ahead."),
    ("answers", "executor_answers", "AnswersMixin",
     [("_init_threats", "_cash_by")], ["_generic_answer"],
     "Threat answers: which bloon signatures the board can pop, which are due, and the purchases\n"
     "that answer them."),
    ("decision", "executor_decision", "DecisionMixin",
     [("_best_panic_kind", "_build_ids"), ("tick", "_only_free_steps_left")],
     ["_threat_tick", "_panic_buys", "PANIC_MIN_BUYS", "PANIC_CASH_PER_BUY", "PANIC_MAX_BUYS"],
     "WHAT TO BUY NEXT: the order of the layers (Executor.tick). See docs/consolidation_plan.md."),
    ("upkeep", "executor_upkeep", "UpkeepMixin",
     [("sell_useless", "_at_in_reach"), ("_upgrade_failed", "_init_threats")], [],
     "Keeping the board right: selling what is useless, avoiding a bad spot, finding a tower that is\n"
     "gone, rebuilding on lost ground."),
    ("steps", "executor_steps", "StepsMixin",
     [("why", "_damage_towers")], [],
     "Doing one plan step: placing, upgrading tier by tier, abilities, the paragon, set-aside spots."),
    ("clock", "executor_clock", "ClockMixin",
     [("_step_key", "why")], [],
     "The game's clock as the executor reads it: the round, cycling panes, moving platforms and gears."),
    ("spot_rules", "executor_spot_rules", "SpotRulesMixin",
     [("_damage_towers", "sell_useless")], [],
     "Where a tower may and should stand: reach, legal cells, buff spots, probes, scarce ground."),
    ("spots", "executor_spots", "SpotsMixin",
     [("pick_spot", "_step_key"), ("_at_in_reach", "_upgrade_failed")], [],
     "Choosing the spot for a placement: scoring, widening, reserved cells, the spots beside a given tower."),
    ("cover", "executor_cover", "CoverMixin",
     [("_build_ids", "pick_spot")], [],
     "Track coverage: tower ids, range cells, lanes and what the standing towers cover."),
    ("refusals", "executor_refusals", "RefusalsMixin",
     [("_learn_blocked", "_best_panic_kind")], [],
     "Spots the game refused: learning them, the layers they are kept in, blocking a spot."),
    ("permissions", "executor_permissions", "PermissionsMixin",
     [("_hero_placeable", "_learn_blocked")], ["_main_kind", "_allowed", "defended"],
     "What the build may use: allowed kinds and steps, tower caps, income rules."),
]


def _members():
    """[(name, first line, last line)] of the Executor class body, in order."""
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Executor")
    out = []
    for node in cls.body:
        for name in MM._names_of(node):
            out.append((name, MM._first_line(node), node.end_lineno))
    return out


def assignment():
    """{group: [member names]}, decided on the source as it is NOW: call it
    once, before the first stage, because the boundary members of a range move
    away with their stages."""
    members = [m[0] for m in _members()]
    out = {}
    for group, _, _, ranges, extra, _ in GROUPS:
        taken = []
        for first, nxt in ranges:
            if first not in members:
                raise SystemExit(f"{first} is not a member of Executor any more")
            i = members.index(first)
            j = members.index(nxt) if nxt in members else len(members)
            taken += members[i:j]
        taken += [n for n in extra if n in members and n not in taken]
        out[group] = taken
    # a name another group lists as an extra goes to that group only
    for group, _, _, _, extra, _ in GROUPS:
        for name in extra:
            for other, names in out.items():
                if other != group and name in names:
                    names.remove(name)
    return out


# Names that stay in strategy.py: the validation of a build reads them, and the
# tests that patch the module (STEP_KEYS, STRAT_DIR, ACH_DIR) patch them there.
KEEP = {"STRAT_DIR", "ACH_DIR", "ENFORCED_CONSTRAINTS", "UNENFORCEABLE_CONSTRAINTS", "SAFETY_CONSTRAINTS",
        "SAFETY_ACHIEVEMENTS", "STEP_KEYS", "ABILITY_WHEN_KEYS", "UNSUPPORTED_STEP_KEYS", "TARGET_MODES",
        "POINT_MODES"}


def table_names():
    """The module-level statements to move to strategy_tables.py, by name (a
    statement with no name is "@line"): everything between the imports and
    `validate`, in order - the tables are built step by step (a `try:` block,
    `ANSWERS[...] += ...`, calls made for their effect), so they move as one
    block - except KEEP, plus whatever the executor reads from further down."""
    text = SRC.read_text(encoding="utf-8")
    tree = ast.parse(text)
    lines = text.split("\n")
    top = [n for n in tree.body if not (isinstance(n, ast.ClassDef) and n.name == "Executor")]
    first = next(i for i, n in enumerate(top) if not isinstance(n, (ast.Import, ast.ImportFrom, ast.Expr)))
    last = next(i for i, n in enumerate(top) if isinstance(n, ast.FunctionDef) and n.name == "validate")
    names = set()
    for node in top[first:last]:
        mine = MM._names_of(node)
        if not (set(mine) & KEEP):
            names.update(mine)
    defs = {}
    for node in top:
        for n in MM._names_of(node):
            defs.setdefault(n, []).append(node)
    ex = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Executor")
    seg = ["\n".join(lines[MM._first_line(n) - 1:n.end_lineno]) for n in ex.body]
    stack = [n for n in MM._globals_read(seg) if n in defs]
    while stack:                    # what the executor reads, and what that reads
        k = stack.pop()
        if k in names:
            continue
        names.add(k)
        for node in defs[k]:
            body = "\n".join(lines[MM._first_line(node) - 1:node.end_lineno])
            stack += [n for n in MM._globals_read([body]) if n in defs and n not in names]
    bad = names & KEEP
    if bad:
        raise SystemExit(f"the tables need {sorted(bad)}, which must stay in strategy.py")
    return sorted(names)


def run_tables():
    new = ROOT / "btd6bot" / f"{TABLES['module']}.py"
    names = table_names()
    rest, text, back = MM.move_module_defs(str(SRC), str(new), names, TABLES["doc"], [])
    MM._merge_imports(rest, back)
    new.write_text(text, encoding="utf-8")
    SRC.write_text("\n".join(rest), encoding="utf-8")
    print(f"strategy_tables.py: {len(names)} names")


def run_group(group, names):
    spec = next(g for g in GROUPS if g[0] == group)
    new = ROOT / "btd6bot" / f"{spec[1]}.py"
    leaf = ROOT / "btd6bot" / f"{TABLES['module']}.py"
    leaves = [MM._leaf_info(leaf)] if leaf.exists() else []
    rest, text, back = MM.move_class_members(str(SRC), "Executor", str(new), spec[2], names, spec[5], leaves)
    MM._merge_imports(rest, back)
    new.write_text(text, encoding="utf-8")
    SRC.write_text("\n".join(rest), encoding="utf-8")
    print(f"{spec[1]}.py: {len(names)} members")


def lock_ok():
    """Does tools/golden_lock.py say the structure is unchanged?"""
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "golden_lock.py"), "compare", "structure"],
                       cwd=ROOT, capture_output=True, text=True)
    print(r.stdout[-3000:], r.stderr[-1500:])
    return r.returncode == 0


def format_bases():
    """`class Executor(A, B, ...):` on one line per base, with a comment saying
    where to read the order of the layers."""
    text = SRC.read_text(encoding="utf-8")
    lines = text.split("\n")
    i = next(k for k, l in enumerate(lines) if l.startswith("class Executor("))
    bases = [b.strip() for b in lines[i][len("class Executor("):-len("):")].split(",")]
    head = ["# The executor is one class in several files (docs/consolidation_plan.md): each mixin is a",
            "# group of its methods. What to buy next is decided in DecisionMixin.tick (executor_decision.py).",
            "class Executor("]
    lines[i:i + 1] = head + [f"    {b}," for b in bases] + ["):"]
    SRC.write_text("\n".join(lines), encoding="utf-8")


def commit(message):
    subprocess.run(["git", "add", "-A", "btd6bot"], cwd=ROOT, check=True)
    subprocess.run(["git", "commit", "-q", "-m", message], cwd=ROOT, check=True)


def main():
    args = sys.argv[1:] or ["list"]
    cmd, flags = args[0], set(args[1:])
    plan = assignment()
    if cmd == "list":
        print("tables:", len(table_names()), "names")
        for group, names in plan.items():
            print(f"{group:12s} {len(names):3d} members")
        claimed = {n for names in plan.values() for n in names}
        print("left in Executor:", [m[0] for m in _members() if m[0] not in claimed])
    elif cmd == "tables":
        run_tables()
    elif cmd == "all":
        # every stage in turn, each checked against the lock and (--commit) committed
        stages = ["tables"] + [g[0] for g in GROUPS]
        for stage in stages:
            if stage == "tables":
                run_tables()
                message = "Move the executor's module-level tables to strategy_tables.py (pure move)"
            else:
                run_group(stage, plan[stage])
                message = f"Move the executor's {stage} methods to executor_{stage}.py (pure move)"
            if not lock_ok():
                raise SystemExit(f"stage {stage}: the lock says something changed - stopped, nothing committed")
            if "--commit" in flags:
                commit(message)
        format_bases()
        if not lock_ok():
            raise SystemExit("formatting the bases changed something")
        if "--commit" in flags:
            commit("Write the Executor's mixin bases one to a line (formatting only)")
    else:
        run_group(cmd, plan[cmd])


if __name__ == "__main__":
    main()
