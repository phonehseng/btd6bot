"""From Sandbox measurements to calibration proposals
(btd6bot/sandbox_analysis.py). Offline: synthetic runs with known answers,
and the real damage model on Balance for the bench smoke tests.
Run: python tests/test_sandbox_analysis_offline.py"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import sandbox_analysis as A   # noqa: E402
from btd6bot import sandbox_queue as Q      # noqa: E402

SNIPER = {"tid": "s1", "kind": "sniper", "tiers": [0, 0, 0], "at": [0.5, 0.521]}
_BENCH = []


def bench():
    """One Balance bench for the whole file (building it is the slow part)."""
    if not _BENCH:
        _BENCH.append(A.ModelBench("Balance", "hard"))
    return _BENCH[0]


# -- estimators with known answers --------------------------------------------

def test_window_from_pops_recovers_a_known_window():
    # a tower with a 2 s reload sees each bloon for a 12 s spell; 40 bloons 0.6 s apart:
    # it fires over 39 x 0.6 + 12 = 35.4 s, i.e. 17.7 shots
    spell, stretch = A.window_from_pops(35.4 / 2.0, 40, 0.6, 2.0, speed=30.0)
    assert abs(spell - 12.0) < 1e-6 and abs(stretch - 360.0) < 1e-4
    assert A.window_from_pops(3, 40, 0.6, 2.0, 30.0) == (0.0, 0.0)      # too few pops to say


def test_window_from_series_recovers_first_and_last_positions():
    # speed 10/s, bloon 0 enters the view at 3 s (30 units) and the window ends for
    # the last bloon (#9, 5 s behind) at t = 5 + 9 x 0.5... built from the definition:
    count, spacing, speed, spawn = 10, 0.5, 10.0, 0.0
    start_t, end_pos = 3.0, 80.0
    last_t = spawn + (count - 1) * spacing + end_pos / speed
    series = [(0.0, 0), (start_t - 0.1, 0), (start_t, 1), (6.0, 4), (last_t, 9), (last_t + 1, 9)]
    start, end = A.window_from_series(series, count, spacing, spawn, speed)
    assert abs(start - 30.0) < 1e-6 and abs(end - 80.0) < 1e-6
    assert A.window_from_series([(0, 0), (5, 0)], 5, 1, 0, 10) is None


def test_small_estimators():
    assert A.popped_share({"a": 30, "b": None, "c": 20}, 100) == 0.5
    assert A.popped_share({"a": 500}, 100) == 1.0 and A.popped_share({}, 0) == 0.0
    assert A.cash_popped_share(150, 100, 60, True) == 0.9
    assert A.cash_popped_share(150, 100, 60, False) == 1.0
    assert A.cash_popped_share(10, 0, 0, True) is None
    assert A.median_ratio([None, 0, 2.0, 1.0, 3.0]) == 2.0 and A.median_ratio([]) is None


def test_bloon_ids_and_stream_groups():
    table = {"Red": 1, "RedCamo": 1, "LeadFortified": 1, "Lead": 1, "RedRegrowCamo": 1}
    assert A.game_bloon_id("red", True, True, False, table) == "RedRegrowCamo"
    assert A.game_bloon_id("red", False, False, True, table) == "Red"          # no such variant
    assert A.game_bloon_id("lead", False, False, True, table) == "LeadFortified"
    g = A.stream_groups("Red", 40, 0.6)[0]
    assert g["count"] == 40 and abs(g["end_s"] - 23.4) < 1e-9
    assert A.nodes("Red") == 1 and A.nodes("Blue") == 2


# -- the model bench ------------------------------------------------------------

def test_equivalent_strength_is_monotonic_and_one_for_the_model_itself():
    b = bench()
    groups = A.stream_groups("Red", 40, 0.6)
    model_pops, sent = b.pops([SNIPER], groups)
    assert 0 < model_pops < sent
    value, note = b.equivalent_strength([SNIPER], groups, model_pops)
    assert note == "" and abs(value - 1.0) < 0.05, value
    last = 0
    for live in (10, 20, 28, 33):
        v, _ = b.equivalent_strength([SNIPER], groups, live)
        assert v > last
        last = v
    assert b.equivalent_strength([SNIPER], groups, sent)[1].startswith(">=")


def test_design_stream_aims_for_a_partial_leak():
    count, leak = A.design_stream(bench(), [SNIPER], "Red", 0.6)
    assert 0.3 <= leak <= 0.7 and count in A.STREAM_COUNTS


def test_model_reload_and_speed_fallbacks():
    b = bench()
    assert 0.5 < b.reload_seconds("sniper", [0, 0, 0]) < 3
    assert b.bloon_speed("Blue") > b.bloon_speed("Red")
    v = b.visible_share([SNIPER], True)
    w = b.visible_share([SNIPER], False)
    assert 0 <= v["share"] <= w["share"] <= 1


# -- analysing synthetic results -------------------------------------------------

def _result(kind, params, measurements, rid="x"):
    return {"id": rid, "kind": kind, "params": params, "measurements": measurements, "why": "q",
            "game": {"version": "58.1"}, "outcome": "ok", "finished": 1.8e9, "flags": [], "_file": f"{rid}__1.json"}


def _throughput(live):
    return _result("throughput", {"map": "Balance", "bloon": "red", "tower": {"kind": "sniper", "tiers": [0, 0, 0],
                                                                                "at": [0.5, 0.521]}},
                   {"difficulty": "hard", "runs": [{"count": 40, "spacing_s": 0.6, "pops": live}]})


def test_throughput_analysis_and_proposal():
    b = bench()
    model_pops, _ = b.pops([SNIPER], A.stream_groups("Red", 40, 0.6))
    ok = A.analyse(_throughput(model_pops), b)
    assert ok["live_over_model"] and abs(ok["live_over_model"] - 1.0) < 0.1
    assert A.proposals_from(_throughput(model_pops), ok) == []                   # inside the noise band
    weak = A.analyse(_throughput(model_pops * 0.5), b)
    assert weak["live_over_model"] < A.PROPOSE_BELOW
    props = A.proposals_from(_throughput(model_pops * 0.5), weak)
    assert props and props[0]["type"] == "tower_efficiency" and props[0]["factor"] < 1
    unread = A.analyse(_throughput(None), b)
    assert unread["bounds_only"] and unread["runs"][0]["note"] == "pop count unreadable"
    saturated = A.analyse(_throughput(40), b)                                    # every bloon popped
    assert saturated["bounds_only"]


def test_sight_analysis_uses_model_reload_and_speed():
    spots = [{"at": [0.5, 0.521], "count": 40, "spacing_s": 0.6, "pops": 30},
             {"at": [0.045, 0.589], "count": 40, "spacing_s": 0.6, "pops": 12}]
    res = _result("sight", {"map": "Balance", "kind": "sniper", "tiers": [0, 0, 0], "bloon": "red"},
                  {"difficulty": "hard", "spots": spots, "control": {"at": [0.5, 0.521], "pops": 30}})
    an = A.analyse(res, bench())
    rows = an["spots"]
    assert rows[1]["live_over_control"] == 0.4
    assert "live_stretch_units" in rows[0]                                       # the fallback made it run
    assert rows[0]["model_visible_share"] >= 0 and "model_visible_share_without_blockers" in rows[0]
    A.proposals_from(res, an)                                                    # must not raise


def test_opening_crossing_placement_analyses():
    opening = _result("opening", {"strategy": "s"}, {"rounds": [
        {"round": 6, "leak_share": 0.0, "model_margin": 1.8},
        {"round": 7, "leak_share": 0.2, "model_margin": 1.9},
        {"round": 8, "leak_share": 0.0, "model_margin": 0.5}]})
    an = A.analyse(opening)
    assert an["first_failed_round"] == 7 and an["model_optimistic_rounds"] == [7]
    assert an["model_pessimistic_rounds"] == [8]
    assert A.proposals_from(opening, an)[0]["type"] == "opening"
    cross = _result("crossing", {"map": "Balance"}, {"difficulty": "hard", "bloons": {"red": 10.0}, "rounds": {}})
    an = A.analyse(cross, bench())
    assert an["bloons"][0]["ratio"] and an["bloons"][0]["live_s"] == 10.0
    plc = _result("placement", {"map": "Balance"}, {"kinds": {"heli": [
        {"at": [0.5, 0.5], "probe": True, "click": None}, {"at": [0.1, 0.1], "probe": False, "click": False}]}})
    an = A.analyse(plc)
    assert an["kinds"]["heli"]["cells"] == 2
    assert A.analyse({"kind": "probe_ui", "params": {}, "measurements": {}}) is None


def test_analyse_all_writes_reports_and_proposals_without_touching_the_model():
    b = bench()
    model_pops, _ = b.pops([SNIPER], A.stream_groups("Red", 40, 0.6))
    with tempfile.TemporaryDirectory() as tmp:
        res, props, reps = Path(tmp) / "r", Path(tmp) / "p", Path(tmp) / "m"
        exp = Q.Experiment(id="tp", kind="throughput", params=_throughput(0)["params"], why="why")
        Q.write_result(exp, "ok", _throughput(model_pops * 0.5)["measurements"], stamp={"version": "58.1"},
                       folder=res, now=1.8e9)
        bad = Q.Experiment(id="broken", kind="throughput", params={"map": "Nowhere", "tower": {}, "bloon": "red"})
        Q.write_result(bad, "ok", {"runs": []}, stamp={"version": "58.1"}, folder=res, now=1.8e9 + 1)
        done = A.analyse_all(res, out_proposals=props, out_reports=reps, bench_factory=lambda r: b if r["id"] == "tp" else None)
        ids = {d[0]: d for d in done}
        assert set(ids) == {"tp", "broken"} and "error" in ids["broken"][1]
        assert (reps / "tp.md").exists() and "Proposals (not applied)" in (reps / "tp.md").read_text(encoding="utf-8")
        files = list(props.glob("*.json"))
        assert len(files) == 1 and json.loads(files[0].read_text())["type"] == "tower_efficiency"


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except Exception as e:      # noqa: BLE001
                import traceback
                fails += 1
                print("FAIL", name, type(e).__name__, e)
                traceback.print_exc()
    sys.exit(1 if fails else 0)
