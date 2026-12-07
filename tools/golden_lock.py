"""Behaviour lock for refactors of the bot's code: capture, then compare.

Why
---
The bot is ~50k lines and a rule that looked right in one layer broke
another more than once (docs/consolidation_plan.md). Moving code between
modules must change nothing. This tool records what the code does today,
offline, and says exactly what differs after a move. It never touches the
game, the mouse or the keyboard.

What it records (each part is one JSON file in the golden folder)
-----------------------------------------------------------------
structure  every function, method, class and module constant of the play
           code, keyed by the module it BELONGS to (see LOGICAL: a module
           split in parts counts as the one module it came from; the mixin
           classes of the executor count as the one Executor): the hash of
           its source text and of its syntax tree, and for every function
           the value each global name it reads resolves to (a function, a
           class, a constant's hash). A pure move leaves all of these
           unchanged; a forgotten import or a moved constant shows here at
           once, without playing anything.
replay     optimize_builds.replay_plan for every build under strategies/
           and each of its modes: the margin of every round and the round
           each plan step was bought before (the purchase order).
sim        tools/simulate_threats.simulate (the real Executor.tick against
           a fake game that charges real prices) for a fixed sample of
           builds: the threat gaps, blimp ratios, the answers and surplus
           bought on top of the plan, the final board and the money spent.
planner    the planner's picks (planner.next_game) over simulated accounts
           with fixed seeds (the log of tests/test_planner.simulate).

Usage
-----
    python tools/golden_lock.py capture [parts...] [--out DIR]
    python tools/golden_lock.py compare [parts...] [--golden DIR]
    python tools/golden_lock.py check-determinism [parts...]

`compare` captures into a scratch folder and diffs it with the golden one;
exit code 0 = identical. The default golden folder is tests/golden/. Parts
default to all of them; `structure` takes seconds, `replay` and `sim` run on
a pool of below-normal-priority processes (--jobs N, default a quarter of
the cores).
"""
from __future__ import annotations

import argparse
import ast
import dis
import fnmatch
import hashlib
import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

GOLDEN = ROOT / "tests" / "golden"
PARTS = ("structure", "replay", "sim", "planner")

# ---------------------------------------------------------------------------
# Logical modules
# ---------------------------------------------------------------------------

# A module that was split into parts is still one module to the lock. Each
# entry: the module's original dotted name -> the names (fnmatch patterns) of
# the parts that now hold its code. Add the entry in the commit that does the
# split.
LOGICAL = {
    "btd6bot.strategy": ["btd6bot.strategy_tables", "btd6bot.executor_*"],
    "btd6bot.match": ["btd6bot.match_*"],
}

# Classes that are parts of one class: a name pattern -> the class. A mixin
# the executor was split into counts as the Executor it came from.
CLASS_PARTS = {
    re.compile(r"^Match\w*Mixin$"): "Match",
    re.compile(r".*Mixin$"): "Executor",
}


def logical_module(name):
    """The original module a (possibly split-off) module belongs to."""
    for origin, parts in LOGICAL.items():
        for part in parts:
            if fnmatch.fnmatchcase(name, part):
                return origin
    return name


def logical_class(name):
    """The class a mixin belongs to, else the name itself."""
    for pattern, cls in CLASS_PARTS.items():
        if pattern.match(name):
            return cls
    return name


def logical_qualname(qualname):
    """qualname with its class part mapped by logical_class."""
    head, dot, tail = qualname.partition(".")
    return logical_class(head) + dot + tail


def _sha(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# structure: source and syntax-tree hashes, global resolution
# ---------------------------------------------------------------------------

def _modules():
    """[(dotted name, path)] of every module of the btd6bot package."""
    out = []
    for p in sorted((ROOT / "btd6bot").rglob("*.py")):
        rel = p.relative_to(ROOT).with_suffix("")
        parts = list(rel.parts)
        if parts[-1] == "__init__":
            parts.pop()
        out.append((".".join(parts), p))
    return out


def _target_names(node):
    """Names a module-level statement binds, for keys of constants."""
    names = []
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    for t in targets:
        for n in ast.walk(t):
            if isinstance(n, ast.Name):
                names.append(n.id)
    return names


def _members(tree, source):
    """{key: [source hash, tree hash]} of a module's definitions (imports and
    the module docstring left out - they legitimately change in a move).
    Class members are keyed "Class.member"; an anonymous statement by the
    hash of its text."""
    out, dups = {}, []

    def put(key, node):
        seg = ast.get_source_segment(source, node) or ""
        val = [_sha(seg), _sha(ast.dump(node))]
        if key in out:
            dups.append(key)
            key = f"{key}#{len(dups) + 1}"
        out[key] = val

    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        if isinstance(node, ast.Expr) and isinstance(getattr(node, "value", None), ast.Constant):
            continue                                     # the module docstring
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            put(node.name, node)
        elif isinstance(node, ast.ClassDef):
            cls = logical_class(node.name)
            # (the bases of a class made of mixins change by design: its
            # attributes are compared as a whole in "class_attributes")
            bases = [] if node.name in CLASS_PARTS.values() else node.bases
            hdr = ast.dump(ast.ClassDef(node.name, bases, node.keywords, [], node.decorator_list))
            if cls == node.name:                         # a real class: its header counts
                out[f"{cls}:header"] = [_sha(hdr), _sha(hdr)]
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    put(f"{cls}.{sub.name}", sub)
                elif isinstance(sub, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                    for n in _target_names(sub):
                        put(f"{cls}.{n}", sub)
                elif isinstance(sub, ast.Expr) and isinstance(getattr(sub, "value", None), ast.Constant):
                    if cls == node.name:
                        put(f"{cls}:doc", sub)
                elif isinstance(sub, ast.ClassDef):
                    put(f"{cls}.{sub.name}", sub)
                else:
                    put(f"{cls}:stmt:{_sha(ast.dump(sub))}", sub)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            for n in _target_names(node):
                put(n, node)
        else:
            put(f"stmt:{_sha(ast.dump(node))}", node)
    return out, dups


def _stable_repr(obj, depth=0):
    """A repr that does not depend on hash order or memory addresses."""
    if isinstance(obj, (set, frozenset)):
        return "set(" + ",".join(sorted(_stable_repr(x, depth + 1) for x in obj)) + ")"
    if isinstance(obj, dict) and depth < 6:
        return "{" + ",".join(f"{_stable_repr(k, depth + 1)}:{_stable_repr(v, depth + 1)}"
                              for k, v in obj.items()) + "}"
    if isinstance(obj, (list, tuple)) and depth < 6:
        return "[" + ",".join(_stable_repr(x, depth + 1) for x in obj) + "]"
    if not isinstance(obj, type) and hasattr(obj, "tobytes") and hasattr(obj, "shape"):
        return f"array{obj.shape}{obj.dtype}:{_sha(repr(obj.tobytes()))}"
    if not isinstance(obj, type) and hasattr(obj, "pattern") and hasattr(obj, "flags"):
        return f"re:{obj.pattern}:{obj.flags}"
    text = re.sub(r" at 0x[0-9a-fA-F]+", " at 0x?", repr(obj))
    # a path inside the checkout reads the same in every worktree
    for root in {str(ROOT), ROOT.as_posix(), str(ROOT).replace("\\", "\\\\")}:
        text = text.replace(root, "<ROOT>")
    return text


# Module globals that hold state of this process (a start time, a session
# id), not code or data: only their type is recorded.
VOLATILE = {"_session"}


def _describe(obj):
    """What a global name resolves to, in terms that survive a move."""
    import types
    if isinstance(obj, types.ModuleType):
        return "mod:" + obj.__name__
    if isinstance(obj, (types.FunctionType, type)):
        mod = logical_module(getattr(obj, "__module__", "?"))
        kind = "cls" if isinstance(obj, type) else "fn"
        return f"{kind}:{mod}.{logical_qualname(obj.__qualname__)}"
    if isinstance(obj, types.BuiltinFunctionType):
        return "builtin:" + obj.__name__
    return f"val:{type(obj).__name__}:{_sha(_stable_repr(obj))}"


def _global_reads(code):
    """Names a code object (and the code inside it) loads as globals."""
    names = set()
    for ins in dis.get_instructions(code):
        if ins.opname in ("LOAD_GLOBAL", "LOAD_NAME", "STORE_GLOBAL", "DELETE_GLOBAL"):
            names.add(ins.argval)
    for const in code.co_consts:
        if hasattr(const, "co_code"):
            names |= _global_reads(const)
    return names


def _function_globals(fn):
    """{name: description} of the globals a function reads."""
    import builtins
    out = {}
    for name in sorted(_global_reads(fn.__code__)):
        if name == "__file__" and name in fn.__globals__:
            # a function moved to another module of the same folder finds
            # the same neighbours: only the folder counts
            out[name] = "folder:" + _stable_repr(str(Path(fn.__globals__[name]).parent))
        elif name in VOLATILE and name in fn.__globals__:
            out[name] = "volatile:" + type(fn.__globals__[name]).__name__
        elif name in fn.__globals__:
            out[name] = _describe(fn.__globals__[name])
        elif hasattr(builtins, name):
            out[name] = "builtin"
        else:
            out[name] = "<MISSING>"
    return out


def capture_structure():
    """The 'structure' part: member hashes per logical module and the global
    resolution of every function."""
    members, dups, resolved, errors = {}, {}, {}, {}
    for name, path in _modules():
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        logical = logical_module(name)
        mem, d = _members(tree, source)
        bucket = members.setdefault(logical, {})
        for k, v in mem.items():
            if k in bucket and not k.endswith(":header"):
                dups.setdefault(logical, []).append(k)
            bucket[k] = v
        if d:
            dups.setdefault(logical, []).extend(d)
    for name, _ in _modules():
        try:
            mod = importlib.import_module(name)
        except Exception as e:  # noqa: BLE001 - recorded: a module that cannot load is a finding
            errors[name] = repr(e)[:200]
            continue
        logical = logical_module(name)
        bucket = resolved.setdefault(logical, {})
        for attr, val in list(vars(mod).items()):
            if getattr(val, "__module__", None) == name and hasattr(val, "__code__"):
                bucket[val.__qualname__] = _function_globals(val)
            elif isinstance(val, type) and val.__module__ == name:
                cls = logical_class(val.__name__)
                for mname, m in vars(val).items():
                    fn = getattr(m, "__func__", m)
                    if isinstance(m, property):
                        fn = m.fget
                    if hasattr(fn, "__code__"):
                        bucket[f"{cls}.{mname}"] = _function_globals(fn)
    classes = {}
    for name, _ in _modules():
        mod = sys.modules.get(name)
        if mod is None:
            continue
        for attr, val in vars(mod).items():
            if (isinstance(val, type) and val.__module__ == name
                    and logical_class(val.__name__) == val.__name__):     # not a mixin: it has no attributes of its own to compare
                classes[f"{logical_module(name)}.{val.__name__}"] = sorted(
                    a for c in val.__mro__ if c is not object for a in vars(c) if not a.startswith("__"))
    return {"members": members, "duplicates": dups, "resolved": resolved,
            "class_attributes": classes, "import_errors": errors}


# ---------------------------------------------------------------------------
# replay: optimize_builds.replay_plan over every build
# ---------------------------------------------------------------------------

def _build_files():
    import yaml
    out = []
    for f in sorted((ROOT / "strategies").rglob("*.yaml")):
        try:
            d = yaml.safe_load(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 - a file that does not parse has nothing to replay
            continue
        if isinstance(d, dict) and d.get("plan") and d.get("map") and d.get("modes"):
            out.append((f.relative_to(ROOT).as_posix(), d))
    return out


def _replay_one(args):
    path, mode = args
    import yaml
    import logging
    logging.disable(logging.CRITICAL)
    import optimize_builds as O
    d = yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))
    plan = dict(d, modes=[mode])
    bought = {}
    try:
        margins = O.replay_plan(plan, account=None, bought=bought)
        return f"{path}|{mode}", {"margins": {str(r): m for r, m in margins.items()},
                                  "bought": {str(k): v for k, v in sorted(bought.items())}}
    except Exception as e:  # noqa: BLE001 - an error is part of the record
        return f"{path}|{mode}", {"error": repr(e)[:300]}


def capture_replay(jobs):
    work = [(path, mode) for path, d in _build_files() for mode in d["modes"]]
    return dict(_pool_map(_replay_one, work, jobs))


# ---------------------------------------------------------------------------
# sim: the Executor against a fake game
# ---------------------------------------------------------------------------

# Every Nth map build (and every general build) is simulated: the whole set
# is the hour-long test_map_threat_sim_offline. Real-map games take 15-90 s
# each (Impoppable the most), so the strides are wide; the sample is fixed by
# the sorted list of builds, so it only changes when a build is added.
SIM_STRIDE = 9
SIM_IMPOPPABLE_STRIDE = 7


def _sim_games():
    """[(kind, build id, mode)]: every general build in each of its modes on
    the open field, and a stride of the map builds on their own map."""
    import yaml
    import test_map_hints_offline as MH
    maps = [("maps", sid, mode) for sid, s in sorted(MH.map_strategies().items()) for mode in s["modes"]]
    general = []
    for f in sorted((ROOT / "strategies").glob("*.yaml")):
        d = yaml.safe_load(f.read_text(encoding="utf-8"))
        if isinstance(d, dict) and d.get("plan"):
            general += [("general", d.get("id", f.stem), mode) for mode in d.get("modes") or ()]
    normal = [g for g in maps if g[2] != "impoppable"][::SIM_STRIDE]
    imp = [g for g in maps if g[2] == "impoppable"][::SIM_IMPOPPABLE_STRIDE]
    return imp + normal + general        # the slowest first


def _recording_game(SIM):
    """SIM.CashGame that also writes down which part of the bot (the `why`
    source the executor sets) made each purchase and sale."""
    class RecordingGame(SIM.CashGame):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.trace = []

        def _noted(self, what, before, call, *a, **kw):
            result = call(*a, **kw)
            why = getattr(self, "why", None) or {}
            for rnd, text in self.bought[before:]:
                self.trace.append([rnd, text, why.get("source"), why.get("reason")])
            return result

        def place(self, *a, **kw):
            return self._noted("place", len(self.bought), super().place, *a, **kw)

        def upgrade(self, *a, **kw):
            return self._noted("upgrade", len(self.bought), super().upgrade, *a, **kw)

        def remove_obstacle(self, *a, **kw):
            return self._noted("remove", len(self.bought), super().remove_obstacle, *a, **kw)

        def targeted_ability(self, *a, **kw):
            return self._noted("ability", len(self.bought), super().targeted_ability, *a, **kw)

        def sell(self, p):
            why = getattr(self, "why", None) or {}
            self.trace.append([self.round, f"sell {p.tid}", why.get("source"), why.get("reason")])
            return super().sell(p)
    return RecordingGame


class _FakeClock:
    """A clock that moves a millisecond per reading. The executor reads the
    wall clock for pauses, holds that last a number of seconds and look-ahead
    budgets; on a busy machine those ran out at different moments in two
    captures of the same code (chimps_ninja_sun Impoppable, 2026-12-07), so
    the lock plays on this clock: same code, same readings, same answer."""

    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        self.now += 0.001
        return self.now


def _sim_one(args):
    kind, sid, mode = args
    import logging
    import yaml
    logging.disable(logging.CRITICAL)
    import simulate_threats as SIM
    import test_map_hints_offline as MH
    from btd6bot import strategy as S
    if kind == "maps":
        s = MH.map_strategies()[sid]
        kwargs = {"real_map": True, "map_name": s["map"]}
    else:
        s = yaml.safe_load((ROOT / "strategies" / f"{sid}.yaml").read_text(encoding="utf-8"))
        s.setdefault("id", sid)
        kwargs = {}
    games, ticks = [], []
    Recording = _recording_game(SIM)
    original_game, original_tick = SIM.CashGame, S.Executor.tick

    def made(*a, **kw):
        g = Recording(*a, **kw)
        games.append(g)
        return g

    def tick(self, cash, rnd, lives_dropped=False):
        result = original_tick(self, cash, rnd, lives_dropped=lives_dropped)
        ticks.append([rnd, round(cash, 2), result, str(getattr(self, "waiting", None)),
                      round(float(getattr(self, "wait_cost", None) or 0), 2),
                      bool(getattr(self, "saving_for_threat", False)),
                      round(float(getattr(self, "held_cash", 0) or 0), 2),
                      bool(getattr(self, "firm_hold", False)), getattr(self, "idx", None)])
        return result
    import time
    real_clocks = (time.time, time.monotonic, time.perf_counter)
    clock = _FakeClock()
    time.time = time.monotonic = time.perf_counter = clock
    own_tick = "tick" in vars(S.Executor)
    SIM.CashGame, S.Executor.tick = made, tick
    try:
        r = SIM.simulate(dict(s, bot_ready=True), mode, **kwargs)
        r = json.loads(json.dumps(r, default=str))
        r["purchases"] = games[0].trace if games else []
        r["ticks"] = len(ticks)
        r["tick_hash"] = _sha(json.dumps(ticks, default=str))
        return f"{kind}|{sid}|{mode}", r
    except Exception as e:  # noqa: BLE001
        return f"{kind}|{sid}|{mode}", {"error": repr(e)[:300]}
    finally:
        time.time, time.monotonic, time.perf_counter = real_clocks
        SIM.CashGame = original_game
        if own_tick:
            S.Executor.tick = original_tick
        else:
            del S.Executor.tick          # the method is inherited (a mixin's): leave the class as it was


def capture_sim(jobs):
    return dict(_pool_map(_sim_one, _sim_games(), jobs))


# ---------------------------------------------------------------------------
# planner: next_game over simulated accounts
# ---------------------------------------------------------------------------

PLANNER_RUNS = ((1, 400), (2, 400), (3, 400), (11, 400))      # (seed, games)


def _planner_one(args):
    seed, games = args
    import logging
    logging.disable(logging.CRITICAL)
    import test_planner as TP
    acc, log = TP.simulate(games, seed=seed, verbose_first=games)
    return f"seed{seed}", {"log": log, "medals": acc.medal_count(), "games": acc.games_played}


def capture_planner(jobs):
    return dict(_pool_map(_planner_one, list(PLANNER_RUNS), min(jobs, len(PLANNER_RUNS))))


# ---------------------------------------------------------------------------
# plumbing
# ---------------------------------------------------------------------------

def _below_normal():
    """Pool worker start-up: below-normal priority, one thread of numpy, a
    fixed hash seed is set by the parent."""
    try:
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
    except Exception:  # noqa: BLE001 - not Windows: leave the priority alone
        pass


def _pool_map(fn, work, jobs):
    from multiprocessing import Pool
    if not work:
        return []
    with Pool(max(1, jobs), initializer=_below_normal, maxtasksperchild=8) as pool:
        return list(pool.imap(fn, work, chunksize=1))


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=True, default=str) + "\n", encoding="utf-8")


def capture(parts, out, jobs):
    fns = {"structure": lambda: capture_structure(), "replay": lambda: capture_replay(jobs),
           "sim": lambda: capture_sim(jobs), "planner": lambda: capture_planner(jobs)}
    for part in parts:
        t0 = time.time()
        data = fns[part]()
        _write(out / f"{part}.json", data)
        print(f"captured {part}: {len(data)} entries in {time.time() - t0:.0f}s", flush=True)


def _diff(a, b, path="", out=None, limit=40):
    """Paths where two JSON values differ (at most `limit`)."""
    out = [] if out is None else out
    if len(out) >= limit:
        return out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a:
                out.append(f"{path}/{k}: only in new")
            elif k not in b:
                out.append(f"{path}/{k}: only in golden")
            else:
                _diff(a[k], b[k], f"{path}/{k}", out, limit)
    elif a != b:
        out.append(f"{path}: golden {str(a)[:80]} != new {str(b)[:80]}")
    return out


# Differences that are the point of a stage, each with its reason: a path
# pattern (fnmatch on the difference's path) -> why it may differ.
ACCEPTED = {
    "/members/btd6bot.retry/PLAY_CODE_MODULES":
        "retry.PLAY_CODE_MODULES lists the split-off strategy files too (they are play code)",
    "/resolved/btd6bot.retry/*/PLAY_CODE_MODULES":
        "retry.PLAY_CODE_MODULES lists the split-off strategy files too (they are play code)",
}


def _accepted(diff):
    path = diff.split(":", 1)[0]
    return any(fnmatch.fnmatchcase(path, pat) for pat in ACCEPTED)


def compare(parts, golden, jobs):
    """Capture again and diff with the golden files; True when identical."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        capture(parts, Path(tmp), jobs)
        for part in parts:
            old = json.loads((golden / f"{part}.json").read_text(encoding="utf-8"))
            new = json.loads((Path(tmp) / f"{part}.json").read_text(encoding="utf-8"))
            diffs = _diff(old, new)
            for d in [d for d in diffs if _accepted(d)]:
                print("    accepted:", d.split(":", 1)[0])
            diffs = [d for d in diffs if not _accepted(d)]
            if diffs:
                ok = False
                print(f"DIFFERENT {part}:")
                for d in diffs:
                    print("   ", d)
            else:
                print(f"identical {part}")
    return ok


def check_determinism(parts, jobs):
    """Capture twice and compare the two."""
    with tempfile.TemporaryDirectory() as t1, tempfile.TemporaryDirectory() as t2:
        capture(parts, Path(t1), jobs)
        capture(parts, Path(t2), jobs)
        ok = True
        for part in parts:
            a = json.loads((Path(t1) / f"{part}.json").read_text(encoding="utf-8"))
            b = json.loads((Path(t2) / f"{part}.json").read_text(encoding="utf-8"))
            d = _diff(a, b)
            print(("identical " if not d else "NOT DETERMINISTIC ") + part)
            for line in d:
                print("   ", line)
            ok = ok and not d
    return ok


def main():
    # the lock must see the same hash order in every process
    if os.environ.get("PYTHONHASHSEED") != "0":
        os.environ["PYTHONHASHSEED"] = "0"
        # (not os.execv: on Windows that ends this process with exit code 0
        # at once, whatever the new one finds)
        sys.exit(subprocess.call([sys.executable, *sys.argv]))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("capture", "compare", "check-determinism"))
    ap.add_argument("parts", nargs="*", choices=PARTS, help="default: all of them")
    ap.add_argument("--out", type=Path, default=GOLDEN)
    ap.add_argument("--golden", type=Path, default=GOLDEN)
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 4) // 4))
    a = ap.parse_args()
    parts = tuple(a.parts) or PARTS
    if a.cmd == "capture":
        capture(parts, a.out, a.jobs)
    elif a.cmd == "compare":
        sys.exit(0 if compare(parts, a.golden, a.jobs) else 1)
    else:
        sys.exit(0 if check_determinism(parts, a.jobs) else 1)


if __name__ == "__main__":
    main()
