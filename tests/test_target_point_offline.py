"""Target points (btd6bot/targetpoint.py) and the builds that use them.

What is checked, offline with a fake game (no clicks, no keys, no screen):
* the capture-first flow: with the kind unconfirmed it presses only a
  button that reads "target", clicks the point, keeps the panel / armed /
  after / check frames with their OCR words, and puts a Dartling back on
  the targeting it had; no button -> no click on the map at all; a point
  under the open panel is never clicked; the confirmed flow reads the
  label back;
* the Cave Monkey point comes from the map's own collision marker and
  lands where the map image shows the bottom-right ice field;
* readiness: `mode: locked` is fine with a point, a `needs_confirmed` step
  holds the build until the calibration file confirms the kind;
* the executor runs a `do: target` step with a point through set_point,
  and never judges such a tower dead for popping nothing;
* ach_cave_monkey: bot-ready, legal spots in plan order, every Mortar
  aimed at the marker from the right half (its panel opens on the left,
  away from the point) and clear of the point.
Run: python tests/test_target_point_offline.py (also collectable by pytest)."""
from __future__ import annotations

import json
import logging
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from btd6bot import layout as L               # noqa: E402
from btd6bot import strategy as S             # noqa: E402
from btd6bot import targetpoint as TP         # noqa: E402
from btd6bot.vision import Word               # noqa: E402

logging.disable(logging.CRITICAL)

RIGHT = dict(L.LAYOUTS["16:10"]["upg_right"])
LEFT = {k: (L.mirror(v) if isinstance(v, tuple) else v) for k, v in RIGHT.items()}


class Tower:
    def __init__(self, tid, kind, x, y):
        self.tid, self.kind, self.x, self.y = tid, kind, x, y
        self.tiers = [0, 0, 0]


class FakeVision:
    def __init__(self, game):
        self.g = game

    def read(self, region=(0, 0, 1, 1), img=None, scale=1.0):
        out = []
        if not self.g.open:
            return out
        pan = self.g.panel(None)
        x0, y0, x1, y1 = region
        tx = (pan["target_text"][0] + pan["target_text"][2]) / 2
        ty = (pan["target_text"][1] + pan["target_text"][3]) / 2
        words = [Word(self.g.labels[self.g.label_i], tx, ty, 0.05, 0.02, 0.9)]
        if self.g.button:
            words.append(Word(self.g.button, tx, ty + 0.05, 0.05, 0.02, 0.9))
        words.append(Word("Sell", pan["sell"][0], pan["sell"][1], 0.04, 0.02, 0.9))
        return [w for w in words if x0 <= w.x <= x1 and y0 <= w.y <= y1]


class FakeGame:
    """Clicks are recorded; the targeting label cycles on target_next; the
    panel opens on select and closes on close_panels."""

    def __init__(self, labels=("First",), button="Set Target", side=None):
        self.labels, self.label_i, self.button = list(labels), 0, button
        self.clicks, self.open, self.holding = [], False, False
        self.side = side or LEFT
        self.inp = mock.Mock()
        self.inp.click.side_effect = self._click
        self.vis = FakeVision(self)

    def _click(self, x, y):
        self.clicks.append((round(x, 3), round(y, 3)))
        nx, ny = self.side["target_next"]
        if self.open and abs(x - nx) < 1e-6 and abs(y - ny) < 1e-6:
            self.label_i = (self.label_i + 1) % len(self.labels)

    def screen_ok(self):
        return True

    def is_holding(self):
        return self.holding

    def cancel_hold(self):
        self.holding = False

    def select(self, p):
        self.open = True
        return True

    def close_panels(self):
        self.open = False

    def panel(self, p):
        return self.side

    def fresh(self):
        import numpy as np
        return np.zeros((12, 19, 3), np.uint8)

    def _vision(self):
        return self.vis

    @property
    def label(self):
        return self.labels[self.label_i]


def no_sleep(_s):
    pass


def captures(d):
    return sorted(p.name for p in Path(d).glob("*.png"))


# -- the flow ----------------------------------------------------------------------
def test_capture_first_mortar_clicks_the_button_then_the_point_and_keeps_frames():
    g = FakeGame(labels=("Set Target",), button="Set Target")
    p = Tower("m1", "mortar", 0.6, 0.8)
    with tempfile.TemporaryDirectory() as d:
        out = TP.set_point(g, p, (0.748, 0.757), calib={}, capture_dir=d, sleep=no_sleep)
        assert out == "unconfirmed", out
        assert (0.748, 0.757) in g.clicks, g.clicks
        shots = captures(d)
        assert [s.split("_")[3] for s in shots] == ["after", "armed", "check", "panel"], shots
        info = json.loads(next(Path(d).glob("*_panel_*.json")).read_text(encoding="utf-8"))
        assert info["button"] == "Set Target" and info["point"] == [0.748, 0.757] and not info["confirmed"]
        assert any(w["text"] == "Set Target" for w in info["words"])


def test_no_button_means_no_click_on_the_map():
    g = FakeGame(labels=("First",), button=None)
    p = Tower("m1", "mortar", 0.6, 0.8)
    with tempfile.TemporaryDirectory() as d:
        out = TP.set_point(g, p, (0.748, 0.757), calib={}, capture_dir=d, sleep=no_sleep)
        assert out == "no_button", out
        assert (0.748, 0.757) not in g.clicks
        assert len(captures(d)) == 1        # the panel, to see what is there instead


def test_a_button_word_must_read_target_and_never_sell():
    words = [Word("Sell", 0.1, 0.85, 0.04, 0.02, 0.9), Word("SellTarget", 0.1, 0.5, 0.04, 0.02, 0.9),
             Word("SET TARGET", 0.1, 0.4, 0.04, 0.02, 0.9)]
    assert TP.find_button(words, LEFT["box"]).text == "SET TARGET"
    assert TP.find_button(words[:2], LEFT["box"]) is None


def test_dartling_capture_first_is_put_back_on_its_own_targeting():
    g = FakeGame(labels=("Follow Touch", "Locked"), button="Set Target", side=RIGHT)
    p = Tower("dg1", "dartling", 0.38, 0.92)
    with tempfile.TemporaryDirectory() as d:
        out = TP.set_point(g, p, (0.04, 0.10), mode="lock", calib={}, capture_dir=d, sleep=no_sleep)
    assert out == "unconfirmed", out
    assert (0.04, 0.1) in g.clicks
    assert g.label == "Follow Touch", g.label       # the cursor-following default again


def test_point_under_the_open_panel_is_never_clicked():
    g = FakeGame(labels=("Set Target",), button="Set Target", side=LEFT)
    p = Tower("dg1", "mortar", 0.6, 0.5)
    point = (0.1, 0.5)                               # inside the left panel's box
    assert TP.under_panel(point, LEFT["box"])
    with tempfile.TemporaryDirectory() as d:
        out = TP.set_point(g, p, point, calib={}, capture_dir=d, sleep=no_sleep)
        assert out == "under_panel" and point not in g.clicks, (out, g.clicks)
        assert (0.6, 0.5) in g.clicks               # the armed state ended on the tower's own spot
    g = FakeGame(labels=("Set Target",), button="Set Target", side=LEFT)
    with tempfile.TemporaryDirectory() as d:
        out = TP.set_point(g, p, point, calib={"mortar": {"confirmed": True}}, capture_dir=d, sleep=no_sleep)
        assert out == "under_panel" and g.clicks == [], g.clicks    # confirmed: nothing pressed at all
        assert captures(d) == []
    g = FakeGame(labels=("Set Target",), button="Set Target", side=LEFT)
    out = TP.set_point(g, p, point, calib={"mortar": {"confirmed": True, "panel_hides_when_armed": True}},
                       sleep=no_sleep)
    assert out == "set" and point in g.clicks


def test_confirmed_dartling_reads_its_lock_back():
    g = FakeGame(labels=("Follow Touch", "Locked"), button="Set Target", side=RIGHT)
    p = Tower("dg1", "dartling", 0.38, 0.92)
    with tempfile.TemporaryDirectory() as d:
        out = TP.set_point(g, p, (0.04, 0.10), mode="lock", calib={"dartling": {"confirmed": True}},
                           capture_dir=d, sleep=no_sleep)
        assert out == "set" and g.label == "Locked", (out, g.label)
        assert captures(d) == []                    # confirmed: no captures
    g = FakeGame(labels=("Follow Touch", "Strong"), button="Set Target", side=RIGHT)
    out = TP.set_point(g, p, (0.04, 0.10), mode="lock", calib={"dartling": {"confirmed": True}}, sleep=no_sleep)
    assert out == "no_mode" and g.label == "Follow Touch" and (0.04, 0.1) not in g.clicks


def test_captures_are_capped_per_day():
    with tempfile.TemporaryDirectory() as d:
        for _ in range(TP.CAPTURES_PER_DAY + 2):
            g = FakeGame(labels=("Set Target",), button="Set Target")
            TP.set_point(g, Tower("m1", "mortar", 0.6, 0.8), (0.748, 0.757), calib={}, capture_dir=d,
                         sleep=no_sleep)
        assert len(list(Path(d).glob("*_panel_*.png"))) <= TP.CAPTURES_PER_DAY


# -- points ------------------------------------------------------------------------
def test_cave_monkey_point_is_the_maps_collision_marker():
    geom = json.loads((ROOT / "data" / "map_geometry" / "frozenover.json").read_text(encoding="utf-8"))
    tracker = [e for e in geom["mechanics"]["events"] if e["name"] == "CaveMonkeyAchievementTracker"]
    assert tracker and tracker[0]["triggers"][0]["collisionRadius"] == TP.CAVE_MONKEY_RADIUS
    fx, fy = TP.resolve_point("cave_monkey", "Frozen Over")
    assert abs(fx - 0.748) < 0.003 and abs(fy - 0.757) < 0.003, (fx, fy)
    assert TP.resolve_point("cave_monkey", "Logs") is None
    assert TP.resolve_point([0.2, 0.3], "Logs") == (0.2, 0.3)
    assert TP.valid_point("cave_monkey", "Frozen Over") and not TP.valid_point("cave_monkey", "Logs")
    assert not TP.valid_point([1.2, 0.3]) and TP.valid_point("track")
    # a Mortar's shells land within its deviation of the reticle: all inside the marker
    from btd6bot import dps_model as D
    assert max(D.MORTAR_DEVIATION) <= TP.CAVE_MONKEY_RADIUS


def test_calibration_file_starts_unconfirmed():
    calib = TP.calibration()
    assert set(TP.POINT_KINDS) <= set(calib)
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "c.json"
        f.write_text(json.dumps({"_note": "x", "mortar": {"confirmed": True}}), encoding="utf-8")
        assert TP.confirmed("mortar", TP.calibration(f)) and not TP.confirmed("dartling", TP.calibration(f))
        assert TP.calibration(Path(d) / "missing.json") == {}


# -- readiness / validate ------------------------------------------------------------
def _strat(**step):
    return {"id": "x", "achievement": "X", "modes": ["easy"], "map": "Frozen Over",
            "plan": [{"do": "place", "id": "dg1", "kind": "dartling"},
                     dict({"do": "target", "id": "dg1"}, **step)]}


def test_readiness_of_point_steps():
    assert any("needs a calibrated point" in r for r in S.readiness(_strat(mode="locked")))
    assert S.readiness(_strat(mode="locked", point=[0.1, 0.2])) == []
    with mock.patch.object(TP, "confirmed", return_value=False):
        rs = S.readiness(_strat(mode="locked", point=[0.1, 0.2], needs_confirmed=True))
        assert any("not confirmed live" in r for r in rs), rs
    with mock.patch.object(TP, "confirmed", return_value=True):
        assert S.readiness(_strat(mode="locked", point=[0.1, 0.2], needs_confirmed=True)) == []
    # a point that is only tried (Cave Monkey): playable until a try is
    # captured, then it waits for the confirmation like the others
    with mock.patch.object(TP, "confirmed", return_value=False), \
            mock.patch.object(TP, "captured", return_value=False):
        assert S.readiness(_strat(mode="locked", point=[0.1, 0.2])) == []
    with mock.patch.object(TP, "confirmed", return_value=False), \
            mock.patch.object(TP, "captured", return_value=True):
        rs = S.readiness(_strat(mode="locked", point=[0.1, 0.2]))
        assert any("waits to be confirmed" in r for r in rs), rs
    with tempfile.TemporaryDirectory() as d:
        assert not TP.captured("mortar", d)
        (Path(d) / "target_mortar_m1_panel_20261206_120000.png").write_bytes(b"x")
        assert TP.captured("mortar", d) and not TP.captured("dartling", d)
    assert any("bad target point" in r for r in S.validate(_strat(point="nowhere")))
    bad = _strat(point=[0.1, 0.2])
    bad["plan"][0]["kind"] = "tack"
    assert any("takes no target point" in r for r in S.validate(bad))
    on_place = _strat()
    on_place["plan"][0]["point"] = [0.1, 0.2]
    assert any("belongs on a `do: target`" in r for r in S.validate(on_place))


# -- executor ----------------------------------------------------------------------
def test_executor_target_step_goes_through_set_point_and_never_calls_it_dead():
    import test_achievement_strats_offline as F
    strat = {"id": "x", "modes": ["easy"], "plan": [
        {"do": "place", "id": "m1", "kind": "mortar"},
        {"do": "target", "id": "m1", "point": [0.748, 0.757]},
        {"do": "place", "id": "d1", "kind": "dart"}]}
    g = F.FakeGame()
    ex = S.Executor(g, F.FakeModel(), strat, "easy", F.full_account())
    with mock.patch.object(TP, "set_point", return_value="unconfirmed") as sp:
        for _ in range(6):
            ex.tick(10 ** 6, 3)
    assert sp.call_count == 1 and sp.call_args[0][2] == (0.748, 0.757), sp.call_args
    m1 = g.towers["m1"]
    assert m1.aim == "tried point" and m1.point_outcome == "unconfirmed"
    m1.zero_reads, m1.pops = 99, 0
    assert ex._aimed_by_plan(m1) and not ex._dead(m1)
    d1 = g.towers["d1"]
    d1.zero_reads, d1.pops = 99, 0
    assert not ex._aimed_by_plan(d1)


# -- the Cave Monkey build ---------------------------------------------------------
def test_cave_monkey_build():
    import test_map_hints_offline as H
    a = S.load_all()["ach_cave_monkey"]
    assert a["bot_ready"] and S.validate(a) == [], a.get("bot_ready_reasons")
    spots = [(st["kind"], a["hero"] if st["kind"] == "hero" else None, tuple(st["at"]))
             for st in a["plan"] if st.get("do") == "place"]
    assert H.illegal_spots(a["map"], spots, 60) == []
    point = TP.resolve_point("cave_monkey", a["map"])
    mid = L.LAYOUTS["16:10"]["playfield"][2] / 2
    mortars = {st["id"]: st["at"] for st in a["plan"] if st.get("kind") == "mortar"}
    aimed = {st["id"] for st in a["plan"] if st.get("do") == "target" and st.get("point") == "cave_monkey"}
    assert len(mortars) == 8 and aimed == set(mortars), (mortars, aimed)
    for tid, (fx, fy) in mortars.items():
        assert fx > mid, tid                        # its panel opens on the left ...
        assert not TP.under_panel(point, LEFT["box"])     # ... away from the point
        assert ((fx - point[0]) ** 2 + (fy - point[1]) ** 2) ** 0.5 >= 0.08, tid
    # the base build's plan is kept whole, in order (frozenover_medium won live)
    base = S.load_all()["frozenover_medium"]["plan"]
    extra = set(mortars) | {"dg1"}                  # dg1: the Dartling that captures its Locked flow
    mine = [st for st in a["plan"] if st.get("id") not in extra]
    dg = [st for st in a["plan"] if st.get("id") == "dg1"]
    assert dg[0]["at"][0] > mid and dg[1] == {"do": "target", "id": "dg1", "mode": "locked", "point": "track"}
    assert not dg[1].get("needs_confirmed")         # the game is won without it
    assert mine == base, "the defence must be frozenover_medium's own plan"


if __name__ == "__main__":
    import inspect
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and inspect.isfunction(fn):
            try:
                fn()
                print("ok  ", name)
            except Exception as e:  # noqa: BLE001
                fails += 1
                import traceback
                traceback.print_exc()
                print("FAIL", name, e)
    print("all passed" if not fails else f"{fails} failed")
    sys.exit(1 if fails else 0)
