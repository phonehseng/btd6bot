"""The sandbox lab's command line (docs/sandbox_lab.md).

    python tools/sandbox_lab.py list                  the queue with its state
    python tools/sandbox_lab.py catalogue             every experiment, ranked, with its question
    python tools/sandbox_lab.py plan [id]             dry run: what each experiment resolves to (no game)
    python tools/sandbox_lab.py enable | disable      create / remove the SANDBOX_LAB switch file
    python tools/sandbox_lab.py run <id> [--ignore-medals]
                                                      run ONE experiment live (the game must be at
                                                      the main menu, the bot process stopped)
    python tools/sandbox_lab.py analyse [--game KEY]  results -> reports and calibration proposals
    python tools/sandbox_lab.py report <id>           print an experiment's report
    python tools/sandbox_lab.py queue add <kind> <id> [--priority N] [--needs a,b] [--minutes N]
                                          [--why TEXT] [key=value ...]
    python tools/sandbox_lab.py reset <id>            forget an entry's state (it runs again)
    python tools/sandbox_lab.py selftest              the lab's offline tests

Only `run` touches the game, and only through btd6bot/sandbox.py's guarded
input. Everything else reads and writes files under data/sandbox/.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from btd6bot import sandbox_analysis as A  # noqa: E402
from btd6bot import sandbox_queue as Q  # noqa: E402

TESTS = ("test_sandbox_queue_offline.py", "test_sandbox_offline.py", "test_sandbox_analysis_offline.py",
         "test_sandbox_procedures_offline.py")


def ago(t, now=None):
    """'3h ago' for a time stamp."""
    secs = (now or time.time()) - t
    for unit, size in (("d", 86400), ("h", 3600), ("min", 60)):
        if secs >= size:
            return f"{secs / size:.0f}{unit} ago"
    return "just now"


def cmd_list(args):
    queue, state, now = Q.load_queue(), Q.load_state(), time.time()
    print(f"switch file SANDBOX_LAB: {'PRESENT (idle hook active)' if Q.enabled() else 'absent (idle hook off)'}")
    print(f"{'id':32s} {'kind':11s} pri {'min':>4s}  {'status':8s} tries  last")
    for e in queue:
        s = state.get(e.id) or {}
        status = Q._status(state, e.id, now)
        print(f"{e.id:32s} {e.kind:11s} {e.priority:3d} {e.est_minutes:4.0f}  {status:8s} "
              f"{s.get('attempts', 0)}/{e.max_attempts}   {ago(s['at']) if s.get('at') else '-'} {s.get('note', '')[:50]}")
    nxt = Q.pick_next(queue, state, now)
    print("\nnext in line:", nxt.id if nxt else "(nothing)")


def cmd_catalogue(args):
    for e in sorted(Q.load_queue(), key=lambda x: x.priority):
        print(f"[{e.priority}] {e.id}  ({e.kind}, about {e.est_minutes:.0f} min)")
        if e.needs:
            print(f"    needs: {', '.join(e.needs)}")
        print("    " + " ".join(e.why.split()))
        print(f"    params: {json.dumps(e.params, default=str)}\n")


def cmd_plan(args):
    """Resolve every experiment the way the live run would (stream sizes, auto spots, opening
    schedule) without touching the game; shows the Skip reason of those that cannot run."""
    from btd6bot import sandbox as S
    from btd6bot import sandbox_procedures as P
    ui = S.UiState.load()
    if not ui.probed_at:
        ui = S.UiState(probed_at=1.0)       # a dry run: pretend probe_ui has run
        print("(probe_ui has not run: planning as if it had)\n")
    for e in Q.load_queue():
        if args.id and e.id != args.id:
            continue
        try:
            prepared = P.prepare(e, ui)
            shown = {k: v for k, v in prepared.params.items() if not k.startswith("_")}
            print(f"{e.id}: ok {json.dumps(shown, default=str)}")
            sched = prepared.params.get("_schedule")
            if sched:
                for r in prepared.params["rounds"]:
                    print(f"    round {r}: steps standing {[i for i, _ in P.board_steps(sched, r)]} "
                          f"model margin {sched['margins'].get(r)}")
        except P.Skip as ex:
            print(f"{e.id}: SKIP {ex}")
        except Exception as ex:             # noqa: BLE001
            print(f"{e.id}: ERROR {type(ex).__name__}: {ex}")


def cmd_enable(args):
    Q.ENABLE_FILE.write_text("# the sandbox lab's switch: delete this file to stop it (docs/sandbox_lab.md)\n")
    print("created", Q.ENABLE_FILE)


def cmd_disable(args):
    if Q.ENABLE_FILE.exists():
        Q.ENABLE_FILE.unlink()
    print("removed", Q.ENABLE_FILE)


def cmd_run(args):
    """One experiment live. The same code path as the idle hook, with the same stops (the
    SANDBOX_LAB file must exist, so deleting it stops the run between two steps)."""
    queue = {e.id: e for e in Q.load_queue()}
    exp = queue.get(args.id)
    if exp is None:
        sys.exit(f"no experiment {args.id!r}; known: {', '.join(queue)}")
    if not Q.enabled():
        sys.exit("the SANDBOX_LAB file is absent: create it first (`enable`); deleting it later stops the run")
    from btd6bot import identity
    from btd6bot.runner import Bot
    from btd6bot.sandbox import LabAdapter
    bot = Bot(identity.current_path())
    bot.s.focus()
    adapter = LabAdapter(bot)
    if args.ignore_medals:
        adapter.medal_playable = lambda: False
    elif adapter.medal_playable():
        sys.exit("a medal game is playable: the lab would not run now (use --ignore-medals to run anyway)")
    if not adapter.runnable(exp) and not args.force:
        sys.exit(f"{exp.id} is not runnable now (probe_ui not done on this game version, or the map's "
                 "Sandbox is locked); `--force` tries anyway")
    state = Q.load_state()
    started = time.time()
    Q.save_state(Q.mark(state, exp, "running", started))
    try:
        outcome, measurements, flags, stills = adapter.run(exp)
        err = ""
    except BaseException as ex:             # noqa: BLE001  (also Ctrl-C: record, then re-raise)
        Q.finish(exp, "aborted" if isinstance(ex, KeyboardInterrupt) else "error", {}, [f"{type(ex).__name__}: {ex}"[:200]],
                 [], started, str(ex)[:200])
        raise
    path = Q.finish(exp, outcome, measurements, flags, stills, started, err)
    print(f"outcome: {outcome}\nresult: {path}\nflags: {flags}\nstills: {len(stills)} in logs/sandbox_capture/")


def cmd_analyse(args):
    done = A.analyse_all(game=args.game)
    if not done:
        print("no results yet (data/sandbox/results/)")
    for rid, analysis, props in done:
        ratio = (analysis or {}).get("live_over_model")
        err = (analysis or {}).get("error")
        print(f"{rid}: {'ERROR ' + err if err else 'live/model ' + (f'{ratio:.2f}' if ratio else 'n/a')}; "
              f"{len(props)} proposal(s)")
    print(f"\nreports: {Q.REPORTS_DIR}\nproposals: {Q.PROPOSALS_DIR} (never applied automatically)")


def cmd_report(args):
    f = Q.REPORTS_DIR / f"{args.id}.md"
    if not f.exists():
        sys.exit(f"no report for {args.id}; run `analyse` first")
    print(f.read_text(encoding="utf-8"))


def _value(text):
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError:
        return text


def cmd_queue_add(args):
    """Append an entry to experiments.yaml (comments in the file stay); the file is parsed again and
    restored when the new entry makes it invalid."""
    params = {}
    for kv in args.params:
        key, _, val = kv.partition("=")
        if not _:
            sys.exit(f"parameter {kv!r} is not key=value")
        params[key] = _value(val)
    entry = {"id": args.id, "kind": args.kind, "priority": args.priority}
    if args.needs:
        entry["needs"] = args.needs.split(",")
    entry["est_minutes"] = args.minutes
    if args.why:
        entry["why"] = args.why
    entry["params"] = params
    old = Q.QUEUE_FILE.read_text(encoding="utf-8")
    block = yaml.safe_dump([entry], sort_keys=False, default_flow_style=None, width=100)
    block = "".join("  " + line if line.strip() else line for line in block.splitlines(True))
    Q.QUEUE_FILE.write_text(old.rstrip("\n") + "\n\n" + block, encoding="utf-8")
    try:
        Q.load_queue()
    except ValueError as ex:
        Q.QUEUE_FILE.write_text(old, encoding="utf-8")
        sys.exit(f"not added:\n{ex}")
    print("added", args.id)


def cmd_reset(args):
    state = Q.load_state()
    if state.pop(args.id, None) is None:
        print("nothing recorded for", args.id)
    Q.save_state(state)


def cmd_selftest(args):
    """Run the lab's offline tests, one process each, at below-normal priority on Windows."""
    flags = 0x00004000 if sys.platform == "win32" else 0         # BELOW_NORMAL_PRIORITY_CLASS
    bad = 0
    for t in TESTS:
        r = subprocess.run([sys.executable, str(ROOT / "tests" / t)], capture_output=True, text=True,
                           creationflags=flags, cwd=ROOT)
        lines = [ln for ln in r.stdout.splitlines() if ln.startswith(("ok", "FAIL"))]
        failed = [ln for ln in lines if ln.startswith("FAIL")]
        print(f"{t}: {len(lines) - len(failed)} ok, {len(failed)} failed")
        for ln in failed:
            print("   ", ln)
        bad += bool(failed) or r.returncode != 0
    sys.exit(1 if bad else 0)


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("list", cmd_list), ("catalogue", cmd_catalogue), ("enable", cmd_enable),
                     ("disable", cmd_disable), ("selftest", cmd_selftest)):
        sub.add_parser(name).set_defaults(fn=fn)
    p = sub.add_parser("plan")
    p.add_argument("id", nargs="?")
    p.set_defaults(fn=cmd_plan)
    p = sub.add_parser("run")
    p.add_argument("id")
    p.add_argument("--ignore-medals", action="store_true", help="run although the planner has a game to play")
    p.add_argument("--force", action="store_true", help="run although the entry is not runnable now")
    p.set_defaults(fn=cmd_run)
    p = sub.add_parser("analyse")
    p.add_argument("--game", help="only results of this version stamp key (sandbox_queue.stamp_key)")
    p.set_defaults(fn=cmd_analyse)
    p = sub.add_parser("report")
    p.add_argument("id")
    p.set_defaults(fn=cmd_report)
    p = sub.add_parser("reset")
    p.add_argument("id")
    p.set_defaults(fn=cmd_reset)
    q = sub.add_parser("queue").add_subparsers(dest="qcmd", required=True)
    p = q.add_parser("add")
    p.add_argument("kind", choices=sorted(Q.KINDS))
    p.add_argument("id")
    p.add_argument("--priority", type=int, default=3)
    p.add_argument("--needs", default="probe_ui_meadow")
    p.add_argument("--minutes", type=float, default=10.0)
    p.add_argument("--why", default="")
    p.add_argument("params", nargs="*", help="key=value (values are YAML: spots='[[0.1,0.2]]')")
    p.set_defaults(fn=cmd_queue_add)
    return ap


if __name__ == "__main__":
    args = build_parser().parse_args()
    args.fn(args)
