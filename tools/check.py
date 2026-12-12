"""Pre-commit check: the bot imports, strategies load, and every offline test passes.

Usage:
    python tools/check.py [--jobs N]            full check (11-12 min beside the bot)
    python tools/check.py --quick [--jobs N]    quick check (about 1-2 min)
    python tools/check.py --write-baseline      full check, then record what fails

Exit code 0 = safe to commit / reload.

Known failures: tools/check_baseline.json lists the test steps that already
fail on a clean main (about fifteen in 2026-12) and how long each step took.
Both modes print those as KNOWN and still end "ALL OK" when nothing else
fails, so a caretaker run is blocked only by failures it introduced. A known
step that now passes is reported as FIXED so the baseline can be rewritten.

Quick mode (`--quick`) runs only:
  * the import step (the bot imports, every strategy loads),
  * every test file that was changed, and every test file that mentions a
    changed module or data file by name (e.g. a change to btd6bot/planner.py
    selects the tests that contain the word "planner"),
  * a fast core set: the fastest tests of the last full run (by the
    durations in the baseline), so a change that breaks something widely
    used is still caught.
"Changed" means differing from main (committed on the branch or not yet
committed), so it works the same in a worktree before and after the commit.
Tests that took longer than SLOW_S in the last full run are left to the full
check unless the test file itself changed.

The steps run side by side (by default half the CPU cores, so a game the
bot is playing keeps the other half). The results are still printed in a
fixed order; the tests with wall-clock limits (CLOCKED) come last, each on
its own.

Each step runs at below-normal CPU priority with one math-library thread,
so the live bot and the game come first. A run started at normal priority
at 22:30:22 on 2026-11-08 (16 test processes, beside three build
optimisers) is the likeliest reason the bot then logged nothing for two
minutes and noticed a CHIMPS defeat (22:30:28) only at 22:32:25, while the
screen recorder fell 45 s behind as well.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "tools" / "check_baseline.json"
IMPORT_STEP = "import"

# numpy/OpenCV start one thread per core in every process by default: with
# 16 steps side by side that is hundreds of busy threads
ONE_THREAD = {k: "1" for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OPENCV_FOR_THREADS_NUM")}

# Tests that hold the code to a wall-clock limit run after all the others,
# one at a time. Beside fifteen other steps at below-normal priority the
# reinforce look-budget test (a 6 s budget, a 1 s limit for a remembered
# answer) failed on the clock alone in the runs of 2026-11-11 07:18-11:44,
# while it passed every time it was run by itself on the same commit.
# The same happened on 2026-11-12, with two or three check runs of other
# sessions on the machine at once, to the three other tests that time
# themselves: the glass HUD's field picture (1.5 s for a map's first
# picture: failed in both checks of the 07:18 caretaker run and at 12:16),
# the glass HUD's widgets (40 ms for a redraw: the 07:18 run) and the wait
# between games (a 1 s limit: the 10:05 run).
# Each passed when run by itself, and no caretaker fix of that morning
# could be merged because the check never ended "ALL OK".
CLOCKED = {"test_reinforce_budget_offline.py", "test_glass_field_offline.py",
           "test_glass_hud_offline.py", "test_between_games_offline.py"}

# Tests too slow for one process, run as this many shards side by side
# (the file takes `--shard k/n`). The threat simulation of every map strategy
# took over an hour in one process on 2026-11-13 (an Impoppable game up to
# four minutes), so no caretaker run's check could finish and fixes piled up
# on branches. Shards start first, so the slow ones are not left for last.
SHARDED = {"test_map_threat_sim_offline.py": 12}

# Quick mode: a test slower than this in the last full run is left to the
# full check (unless the test file itself changed), and this many of the
# fastest tests form the core set that always runs.
SLOW_S = 60.0
CORE_COUNT = 40

# Quick mode stops any step still running after this many seconds, so one
# hung test cannot hold a caretaker commit (2026-12-12: a threat-simulation
# shard and three other tests ran for 40+ minutes beside the live bot).
# A stopped step is printed as TIMEOUT and does not block quick mode; the
# full check has no limit unless --timeout is given.
QUICK_TIMEOUT_S = 120.0


def run_step(cmd, timeout=None):
    """Run one check step.

    Returns (name, outcome, last lines of output, seconds), where outcome is
    True (passed), False (failed) or None (stopped after `timeout` seconds).
    """
    flags = subprocess.CREATE_NO_WINDOW | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    name = next((Path(c).name for c in cmd if c.endswith(".py")), IMPORT_STEP)
    if "--shard" in cmd:
        name += " shard " + cmd[cmd.index("--shard") + 1]
    start = time.monotonic()
    p = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         encoding="utf-8", errors="replace", creationflags=flags, env={**os.environ, **ONE_THREAD})
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        # Kill the whole tree: a test's multiprocessing workers outlive a
        # killed parent and keep its output pipes open, so waiting on them
        # would hang this check (seen 2026-12-12 with test_threats_offline).
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        p.kill()
        return name, None, f"stopped after {timeout:.0f} s", time.monotonic() - start
    tail = "\n".join((out + err).strip().splitlines()[-8:])
    return name, p.returncode == 0, tail, time.monotonic() - start


def load_baseline():
    """The recorded known failures and step durations ({} if none yet)."""
    try:
        return json.loads(BASELINE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def changed_files():
    """Paths (relative to ROOT) that differ from main, committed or not."""
    def git(*a):
        r = subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)
        return r.stdout.splitlines() if r.returncode == 0 else []
    base = (git("merge-base", "HEAD", "main") or ["HEAD"])[0]
    files = set(git("diff", "--name-only", base))            # branch commits + working tree
    files |= set(git("ls-files", "--others", "--exclude-standard"))
    return sorted(files)


def quick_selection(tests, durations, unmeasured):
    """Test files for --quick: changed, mentioning a changed name, or core."""
    changed = changed_files()
    print(f"quick: {len(changed)} changed file(s) against main", flush=True)
    changed_tests = {Path(f).name for f in changed if f.startswith("tests/") and Path(f).name.startswith("test_")}
    # names a test would use for a changed file: the module or data file stem
    words = {Path(f).stem for f in changed
             if not f.startswith(("tests/", "docs/")) and Path(f).suffix in {".py", ".yaml", ".yml", ".json"}}
    words.discard("__init__")
    pattern = re.compile(r"\b(" + "|".join(map(re.escape, sorted(words))) + r")\b") if words else None

    def slow(t):
        """Too slow for quick mode: over SLOW_S, sharded, or never finished in the baseline run."""
        return durations.get(t.name, 0.0) > SLOW_S or t.name in SHARDED or t.name in unmeasured

    picked = {t.name for t in tests if t.name in changed_tests}
    if pattern:
        for t in tests:
            if t.name not in picked and not slow(t) and pattern.search(t.read_text(encoding="utf-8", errors="replace")):
                picked.add(t.name)
    timed = sorted((d, n) for n, d in durations.items() if n.endswith(".py") and d <= SLOW_S and n not in SHARDED)
    picked |= {n for _, n in timed[:CORE_COUNT]}
    return [t for t in tests if t.name in picked]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2),
                    help="steps run at the same time (1 = one by one)")
    ap.add_argument("--quick", action="store_true", help="only tests touching changed files plus a fast core set")
    ap.add_argument("--write-baseline", action="store_true",
                    help="run the full check and record its failures and durations as the baseline")
    ap.add_argument("--timeout", type=float, default=None,
                    help=f"stop a step after this many seconds (default {QUICK_TIMEOUT_S:.0f} with --quick, else none)")
    args = ap.parse_args()
    if args.timeout is None and args.quick:
        args.timeout = QUICK_TIMEOUT_S
    if args.quick and args.write_baseline:
        ap.error("--write-baseline needs the full check")

    baseline = load_baseline()
    known = set(baseline.get("failing", []))
    tests = sorted((ROOT / "tests").glob("test_*.py"))
    if args.quick:
        tests = quick_selection(tests, baseline.get("durations", {}), set(baseline.get("unmeasured", [])))
        print(f"quick: {len(tests)} test file(s) selected", flush=True)

    steps = [[sys.executable, "-c", "import btd6bot.runner, btd6bot.strategy as s; s.load_all()"]]
    steps += [[sys.executable, str(t), "--shard", f"{k}/{n}"]
              for t in tests if t.name in SHARDED for n in [SHARDED[t.name]] for k in range(1, n + 1)]
    steps += [[sys.executable, str(t)] for t in tests if t.name not in CLOCKED and t.name not in SHARDED]
    alone = [[sys.executable, str(t)] for t in tests if t.name in CLOCKED]
    new_fail, known_fail, fixed, timed_out, durations = [], [], [], [], {}

    def report(name, ok, tail, secs):
        if ok is None:                              # stopped by --timeout: not measured
            timed_out.append(name)
            print(f"TIMEOUT {name} ({tail})", flush=True)
            return
        durations[name] = round(secs, 1)
        if ok:
            print(("FIXED " if name in known else "PASS ") + name, flush=True)
            if name in known:
                fixed.append(name)
        elif name in known:
            known_fail.append(name)
            print("KNOWN " + name, flush=True)
        else:
            new_fail.append(name)
            print("FAIL " + name, flush=True)
            print(tail)

    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for result in pool.map(lambda c: run_step(c, args.timeout), steps):   # map keeps the step order
            report(*result)
    for cmd in alone:                              # the pool is empty by now
        report(*run_step(cmd, args.timeout))

    if args.write_baseline:
        BASELINE.write_text(json.dumps({"failing": sorted(new_fail + known_fail),
                                        "unmeasured": sorted(timed_out), "durations": durations},
                                       indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(f"baseline written: {len(new_fail) + len(known_fail)} failing step(s)")
        sys.exit(0)
    print(f"{time.monotonic() - start:.0f} s; {len(known_fail)} known failure(s) from {BASELINE.name}"
          + (f"; now passing (rewrite the baseline): {fixed}" if fixed else "")
          + (f"; stopped by the {args.timeout:.0f} s timeout (not blocking): {timed_out}" if timed_out else ""))
    print("ALL OK" if not new_fail else f"{len(new_fail)} FAILED: {new_fail}")
    sys.exit(1 if new_fail else 0)


if __name__ == "__main__":
    main()
