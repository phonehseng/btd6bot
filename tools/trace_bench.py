"""What the decision trace (btd6bot/trace.py) costs, measured offline.

Three numbers:

  tick     Trace.after_tick per loop pass (the one hook in the match loop), with a
           waiting plan, against a bare loop of the same fake executor
  wrapped  a wrapped Executor.try_step call against the bare method
  replay   real journals (logs/journal of the main checkout) replayed event by
           event into a fresh journal with the trace's observer on versus off:
           microseconds per event, decision lines written, bytes added

No screen is read and no game is touched: fakes from tests/trace_fakes.py.
Run: python tools/trace_bench.py [--journals N] [--dir DIR]
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from btd6bot import journal as J   # noqa: E402
from btd6bot import trace as DT    # noqa: E402
from trace_fakes import FakeMatch, FakeTower  # noqa: E402

PASSES = 200_000


def bench_tick():
    """Microseconds per Trace.after_tick on a waiting plan, and per wrapped try_step."""
    with tempfile.TemporaryDirectory() as tmp:
        J.JOURNAL_DIR = Path(tmp)
        J.start_game("Bench", "chimps", "s", "obyn", {})
        m = FakeMatch()
        bare = FakeMatch()
        m.ex.waiting = bare.ex.waiting = "plan step 0 {'do': 'place'} -> wait (None)"
        tr = DT.begin(m)
        t0 = time.perf_counter()
        for _ in range(PASSES):
            tr.after_tick(m, 300, 6, 100, False, False)
        tick_us = (time.perf_counter() - t0) / PASSES * 1e6
        t0 = time.perf_counter()
        for _ in range(PASSES):
            m.ex.try_step({"do": "place"}, 300, 6)
        wrapped_us = (time.perf_counter() - t0) / PASSES * 1e6
        t0 = time.perf_counter()
        for _ in range(PASSES):
            bare.ex.try_step({"do": "place"}, 300, 6)
        bare_us = (time.perf_counter() - t0) / PASSES * 1e6
        lines = sum(1 for e in J.current().events if e["ev"] == "dec")
        J.close()
    return tick_us, wrapped_us, bare_us, lines


def replay(path, traced):
    """Replay one journal into a fresh one; (seconds, events, bytes, dec lines)."""
    events = J.read(path)
    with tempfile.TemporaryDirectory() as tmp:
        J.JOURNAL_DIR = Path(tmp)
        jr = J.start_game("Bench", "chimps", "s", "obyn", {})
        m = FakeMatch()
        if traced:
            tr = DT.begin(m)
        t0 = time.perf_counter()
        for e in events:
            if e["ev"] in ("game_start", "dec", "mvg", "leak_at", "mvg_summary"):
                continue
            fields = {k: v for k, v in e.items() if k not in ("t", "ev")}
            if e["ev"] == "round":
                m._margins[e.get("rnd")] = e.get("margin")
                m.g.towers = {t[0]: FakeTower(t[0], t[1], 0.5, 0.5, t[2]) for t in e.get("towers") or []}
                if traced:     # the passes of the match loop before the round change
                    m.ex.waiting = e.get("waiting")
                    for _ in range(5):
                        tr.after_tick(m, e.get("cash"), e.get("rnd"), e.get("lives"), False, False)
            jr.event(e["ev"], **fields)
        secs = time.perf_counter() - t0
        size = jr.path.stat().st_size
        decs = sum(1 for e in jr.events if e["ev"] == "dec")
        n = len(events)
        J.close()
    return secs, n, size, decs


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--journals", type=int, default=12)
    ap.add_argument("--dir", default=str(ROOT.parents[2] / "logs" / "journal"))
    args = ap.parse_args(argv)
    old = J.JOURNAL_DIR
    try:
        tick_us, wrapped_us, bare_us, lines = bench_tick()
        print(f"Trace.after_tick: {tick_us:.1f} us per loop pass ({lines} wait line written in {PASSES} passes)")
        print(f"try_step: {wrapped_us:.2f} us wrapped, {bare_us:.2f} us bare (+{wrapped_us - bare_us:.2f} us per call)")
        files = sorted(Path(args.dir).glob("*.jsonl"), key=lambda p: -p.stat().st_size)[:args.journals]
        tot = {False: [0.0, 0, 0, 0], True: [0.0, 0, 0, 0]}
        for f in files:
            for traced in (False, True):
                r = replay(f, traced)
                for i in range(4):
                    tot[traced][i] += r[i]
        for traced, label in ((False, "journal alone"), (True, "with the trace")):
            s, n, size, decs = tot[traced]
            print(f"replay {label}: {s / max(n, 1) * 1e6:.1f} us per event over {n} events in {len(files)} journals, "
                  f"{size / 1e6:.2f} MB, {decs} decision lines")
        extra = tot[True][2] - tot[False][2]
        print(f"the trace adds {extra / max(tot[False][2], 1):.0%} to the journals' size "
              f"({extra / max(len(files), 1) / 1e3:.0f} KB per game)")
    finally:
        J.JOURNAL_DIR = old


if __name__ == "__main__":
    main()
