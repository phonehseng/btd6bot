"""The sandbox lab's queue, state, result store and idle hook
(btd6bot/sandbox_queue.py). Offline: temporary folders and a fake adapter.
Run: python tests/test_sandbox_queue_offline.py"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import sandbox_queue as Q   # noqa: E402

NOW = 1_800_000_000.0

TEXT = """
experiments:
  - {id: probe, kind: probe_ui, priority: 0, est_minutes: 5}
  - {id: b, kind: crossing, priority: 2, needs: [probe], est_minutes: 5}
  - {id: a, kind: crossing, priority: 1, needs: [probe], est_minutes: 5}
  - {id: big, kind: opening, priority: 1, needs: [probe], est_minutes: 40, params: {strategy: x}}
"""


def _queue():
    return Q.parse_queue(TEXT)


def test_parse_fills_defaults_and_orders_by_priority():
    q = _queue()
    assert [e.id for e in q] == ["probe", "b", "a", "big"]
    assert q[0].params["map"] == "Monkey Meadow"            # kind default
    assert q[1].params["bloons"][0] == "red"
    state = {}
    picks = []
    for _ in range(3):
        e = Q.pick_next(q, state, NOW)
        picks.append(e.id)
        Q.mark(state, e, "running", NOW)
        Q.mark(state, e, "done", NOW)
    assert picks == ["probe", "a", "big"]                    # needs wait for probe, then priority


def test_parse_collects_every_problem():
    bad = "experiments:\n- {id: x, kind: nope}\n- {id: x, kind: crossing}\n- {id: y, kind: sight}\n- {id: z, kind: crossing, needs: [q]}\n"
    try:
        Q.parse_queue(bad)
    except ValueError as e:
        msg = str(e)
        assert "unknown kind" in msg and "missing params" in msg and "unknown experiment" in msg
    else:
        raise AssertionError("bad queue accepted")


def test_shipped_queue_parses_and_kinds_match_procedures():
    q = Q.load_queue()
    assert len(q) >= 10 and q[0].kind == "probe_ui"
    from btd6bot import sandbox_procedures as P
    assert set(Q.KINDS) == set(P.PROCEDURES)
    assert all(e.kind in P.PROCEDURES for e in q)


def test_budget_runnable_attempts_and_cooldowns():
    q = _queue()
    state = {}
    e = Q.pick_next(q, state, NOW)
    Q.mark(state, e, "running", NOW)
    Q.mark(state, e, "done", NOW)
    assert Q.pick_next(q, state, NOW, budget_s=10 * 60).id == "a"      # big (40 min) does not fit
    assert Q.pick_next(q, state, NOW, runnable=lambda x: x.id == "big").id == "big"
    assert Q.pick_next(q, state, NOW, budget_s=60) is None
    # failed: waits, then retries until max_attempts
    a = q[2]
    for i in range(a.max_attempts):
        Q.mark(state, a, "running", NOW + i)
        Q.mark(state, a, "failed", NOW + i)
    assert Q._status(state, "a", NOW + 10) == "failed"
    assert Q._status(state, "a", NOW + Q.FAILED_RETRY_S + 100) == "queued"
    assert Q.pick_next([a], {"probe": {"status": "done"}, **state}, NOW + Q.FAILED_RETRY_S + 100) is None
    # blocked retried after a day; stale running counts as queued
    Q.mark(state, q[1], "blocked", NOW)
    assert Q._status(state, "b", NOW + 10) == "blocked"
    assert Q._status(state, "b", NOW + Q.BLOCKED_RETRY_S + 1) == "queued"
    Q.mark(state, q[3], "running", NOW)
    assert Q._status(state, "big", NOW + Q.RUNNING_STALE_S + 1) == "queued"


def test_refund_gives_the_attempt_back():
    q = _queue()
    state = {}
    Q.mark(state, q[0], "running", NOW)
    assert state["probe"]["attempts"] == 1
    Q.mark(state, q[0], "queued", NOW, refund=True)
    assert state["probe"]["attempts"] == 0 and state["probe"]["status"] == "queued"


def test_state_and_results_round_trip():
    with tempfile.TemporaryDirectory() as tmp:
        sf = Path(tmp) / "state.json"
        Q.save_state({"a": {"status": "done"}}, sf)
        assert Q.load_state(sf) == {"a": {"status": "done"}}
        assert Q.load_state(Path(tmp) / "none.json") == {}
        q = _queue()
        tmp = str(Path(tmp) / "results")
        stamp = {"version": "58.1", "steam_build": "1", "bundle": "game_data_abcdef123456"}
        p = Q.write_result(q[0], "ok", {"x": 1.5}, ["f"], ["s.jpg"], stamp=stamp, folder=tmp, now=NOW)
        Q.write_result(q[1], "error", {}, [], [], stamp=stamp, folder=tmp, now=NOW + 5)
        assert p.name.startswith("probe__")
        docs = Q.load_results(tmp)
        assert len(docs) == 1 and docs[0]["measurements"] == {"x": 1.5}
        assert len(Q.load_results(tmp, outcome=None)) == 2
        assert Q.load_results(tmp, game="nope") == []
        assert len(Q.load_results(tmp, game=Q.stamp_key(stamp))) == 1


def test_version_stamp_from_files():
    with tempfile.TemporaryDirectory() as tmp:
        lib = Path(tmp) / "steamapps"
        inst = lib / "common" / "BloonsTD6"
        (inst / "BloonsTD6_Data").mkdir(parents=True)
        (inst / "BloonsTD6_Data" / "globalgamemanagers").write_bytes(b"\0\0junk 6000.3.2 \0 58.1\0more")
        (lib / "appmanifest_960090.acf").write_text('"buildid"\t\t"27107919"\n')
        assert Q.read_game_version(inst) == {"version": "58.1", "steam_build": "27107919"}
        src = Path(tmp) / "source.json"
        src.write_text(json.dumps({"bundle": "game_data_0123456789abcdef"}))
        st = Q.game_version_stamp(install=inst, source=src)
        assert st["version"] == "58.1" and st["bundle"].endswith("cdef")
        assert Q.stamp_key(st) == "58.1|27107919|456789abcdef"
        assert Q.stamp_key(None) == "?|?|?"


class FakeAdapter:
    """The live side of run_idle: scripted answers, recorded calls."""

    def __init__(self, outcomes, playable=()):
        self.outcomes, self.playable, self.ran, self.asked = list(outcomes), list(playable), [], 0

    def medal_playable(self):
        self.asked += 1
        return self.playable.pop(0) if self.playable else False

    def runnable(self, exp):
        return True

    def run(self, exp):
        self.ran.append(exp.id)
        out = self.outcomes.pop(0) if self.outcomes else "ok"
        if isinstance(out, Exception):
            raise out
        return out, {"n": 1}, [], []


def _idle(adapter, tmp, queue=None, budget=3600, enable=True, reraise=()):
    en = Path(tmp) / "SANDBOX_LAB"
    if enable:
        en.write_text("")
    kw = dict(queue=queue or _queue(), state_file=Path(tmp) / "state.json", results_folder=Path(tmp) / "res",
              enable_file=en, now=lambda: NOW, reraise=reraise)
    return Q.run_idle(adapter, budget, **kw), kw["state_file"]


def test_idle_hook_does_nothing_without_the_switch():
    with tempfile.TemporaryDirectory() as tmp:
        ad = FakeAdapter(["ok"])
        n, _ = _idle(ad, tmp, enable=False)
        assert n == 0 and ad.ran == [] and ad.asked == 0


def test_idle_hook_runs_in_order_and_records():
    with tempfile.TemporaryDirectory() as tmp:
        ad = FakeAdapter(["ok", "ok", "error"])
        n, sf = _idle(ad, tmp)
        assert ad.ran[:3] == ["probe", "a", "big"] or ad.ran[:3] == ["probe", "a", "b"]
        st = Q.load_state(sf)
        assert st["probe"]["status"] == "done" and st["probe"]["result"].startswith("probe__")
        assert any(v["status"] == "failed" for v in st.values())


def test_idle_hook_never_starts_while_a_medal_is_playable():
    with tempfile.TemporaryDirectory() as tmp:
        ad = FakeAdapter(["ok"], playable=[True])
        n, _ = _idle(ad, tmp)
        assert n == 0 and ad.ran == []
        ad = FakeAdapter(["ok", "ok"], playable=[False, True])        # playable after the first run
        Path(tmp, "x").mkdir()
        n, _ = _idle(ad, tmp + "/x")
        assert n == 1 and len(ad.ran) == 1


def test_idle_hook_budget_limits_what_starts():
    with tempfile.TemporaryDirectory() as tmp:
        ad = FakeAdapter(["ok"] * 5)
        n, _ = _idle(ad, tmp, budget=6 * 60)           # only the 5-minute entries fit, one at a time
        assert "big" not in ad.ran


def test_aborted_is_refunded_and_stops_the_window():
    with tempfile.TemporaryDirectory() as tmp:
        ad = FakeAdapter(["aborted", "ok"])
        n, sf = _idle(ad, tmp)
        st = Q.load_state(sf)
        assert n == 1 and st["probe"]["status"] == "queued" and st["probe"]["attempts"] == 0


def test_blocked_and_exceptions_never_escape():
    with tempfile.TemporaryDirectory() as tmp:
        ad = FakeAdapter(["blocked", RuntimeError("boom"), "ok"])
        n, sf = _idle(ad, tmp)
        st = Q.load_state(sf)
        assert st["probe"]["status"] == "blocked"
    with tempfile.TemporaryDirectory() as tmp:
        q = [e for e in _queue() if e.id != "probe"]
        for e in q:
            e.needs = []
        ad = FakeAdapter([RuntimeError("boom"), "ok", "ok"])
        n, sf = _idle(ad, tmp, queue=q)
        st = Q.load_state(sf)
        assert st["a"]["status"] == "failed" and "boom" in st["a"]["note"]


def test_a_stale_probe_runs_again():
    class Stale(FakeAdapter):
        def stale(self, exp):
            return exp.kind == "probe_ui"
    with tempfile.TemporaryDirectory() as tmp:
        sf = Path(tmp) / "state.json"
        Q.save_state({"probe": {"status": "done", "attempts": 1, "at": NOW}}, sf)
        ad = Stale(["ok"], playable=[False, True])
        n, _ = _idle(ad, tmp)
        assert ad.ran == ["probe"]


def test_reraise_returns_the_attempt_and_propagates():
    class Stop(Exception):
        pass
    with tempfile.TemporaryDirectory() as tmp:
        ad = FakeAdapter([Stop("esc")])
        try:
            _idle(ad, tmp, reraise=(Stop,))
        except Stop:
            pass
        else:
            raise AssertionError("not re-raised")
        st = Q.load_state(Path(tmp) / "state.json")
        assert st["probe"]["status"] == "queued" and st["probe"]["attempts"] == 0


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except Exception as e:      # noqa: BLE001
                fails += 1
                print("FAIL", name, type(e).__name__, e)
    sys.exit(1 if fails else 0)
