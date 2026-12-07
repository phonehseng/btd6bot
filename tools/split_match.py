"""Split btd6bot/match.py the way tools/split_strategy.py split strategy.py: the Match class into mixins.

match.py keeps `Match.__init__`, `play` and `_play_loop` (a test reads the source of `Match.play`) and
the module docstring; the module-level classes, constants and helpers (LoopBeat, LivesTracker, RoundVotes,
...) move, in order, to match_support.py and are imported back; the rest of the Match methods move to
match_<group>.py mixins. Same lock (tools/golden_lock.py), one commit per stage.

Usage: python tools/split_match.py list | all [--commit]
"""
from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import move_members as MM  # noqa: E402
import split_strategy as SS  # noqa: E402

SRC = ROOT / "btd6bot" / "match.py"
SUPPORT = ("match_support",
           "The classes, constants and helpers the match loop uses (LoopBeat, LivesTracker, RoundVotes,",
           "the timing constants, ...).")
SUPPORT_DOC = (SUPPORT[1] + chr(10) + SUPPORT[2] + chr(10) + chr(10) +
               "Moved out of match.py unchanged (docs/consolidation_plan.md); match.py imports them back," + chr(10) +
               "so `match.LivesTracker` and the rest keep working." + chr(10))

# (group, module, mixin, ranges, extra names, documentation) - see tools/split_strategy.GROUPS
GROUPS = [
    ("setup", "match_setup", "MatchSetupMixin", [("setup", "play")], [],
     "Before round 1: the setup screen check, the starter tower and the free openers."),
    ("rounds", "match_rounds", "MatchRoundsMixin", [("STUCK_ROUND_S", "_hold_round")], [],
     "Round bookkeeping: stuck-round reports, round length, in-round powers, the pre-round routine."),
    ("holds", "match_holds", "MatchHoldsMixin", [("_hold_round", "_follow_ground")], [],
     "Holding Play: for a crisis round (spend first), until the track is clear, rebuilding; time limits."),
    ("follow", "match_follow", "MatchFollowMixin", [("_follow_ground", "_crisis_margin")], [],
     "Following a map that changes: ground, platforms, track phases, melting ground."),
    ("report", "match_report", "MatchReportMixin", [("_crisis_margin", "_cash_held")], [],
     "The round forecast, the HUD and the journal of rounds and leaks."),
    ("spend", "match_spend", "MatchSpendMixin", [("_cash_held", "_learn_empty_map")], [],
     "The match's side of the buy decision: which cash is held, what reinforce saves for, may reinforce spend."),
    ("watch", "match_watch", "MatchWatchMixin", [("_learn_empty_map", "_abilities")], [],
     "The bloon watch and the scheduled pop reads."),
    ("end", "match_end", "MatchEndMixin", [("_abilities", "__END__")], [],
     "Abilities, off-screen recovery, the mouse's resting place and how a game ends."),
]


def members():
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Match")
    return [n for node in cls.body for n in MM._names_of(node)]


def assignment():
    names = members()
    out = {}
    for group, _, _, ranges, _, _ in GROUPS:
        taken = []
        for first, nxt in ranges:
            i = names.index(first)
            j = names.index(nxt) if nxt in names else len(names)
            taken += names[i:j]
        out[group] = taken
    return out


def support_names():
    """Every module-level statement before `class Match` that is not an import."""
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    out = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "Match":
            break
        out += MM._names_of(node)
    return out


def run_support():
    new = ROOT / "btd6bot" / f"{SUPPORT[0]}.py"
    rest, text, back = MM.move_module_defs(str(SRC), str(new), support_names(), SUPPORT_DOC, [])
    MM._merge_imports(rest, back)
    new.write_text(text, encoding="utf-8")
    SRC.write_text(chr(10).join(rest), encoding="utf-8")


def run_group(group, names):
    spec = next(g for g in GROUPS if g[0] == group)
    new = ROOT / "btd6bot" / f"{spec[1]}.py"
    leaves = [MM._leaf_info(ROOT / "btd6bot" / f"{SUPPORT[0]}.py")]
    rest, text, back = MM.move_class_members(str(SRC), "Match", str(new), spec[2], names, spec[5], leaves)
    MM._merge_imports(rest, back)
    new.write_text(text, encoding="utf-8")
    SRC.write_text(chr(10).join(rest), encoding="utf-8")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    plan = assignment()
    if cmd == "list":
        print("support:", len(support_names()), "names")
        for g, n in plan.items():
            print(f"{g:8s} {len(n):3d}")
        left = [m for m in members() if m not in {x for v in plan.values() for x in v}]
        print("left in Match:", left)
    elif cmd == "all":
        for stage in ["support"] + [g[0] for g in GROUPS]:
            if stage == "support":
                run_support()
                message = "Move match.py's module-level classes and helpers to match_support.py (pure move)"
            else:
                run_group(stage, plan[stage])
                message = f"Move the Match's {stage} methods to match_{stage}.py (pure move)"
            if not SS.lock_ok():
                raise SystemExit(f"stage {stage}: the lock says something changed - stopped, nothing committed")
            if "--commit" in sys.argv:
                SS.commit(message)


if __name__ == "__main__":
    main()
