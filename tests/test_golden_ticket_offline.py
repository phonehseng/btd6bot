"""Offline checks for the Golden Ticket routine (btd6bot/goldenticket.py):
the click order and its timing, the checks that stop every click (wrong map,
round started, something held, a panel open, the HUD gone, not Candy Falls'
track), capture-first while the points are unconfirmed, the calibration file,
build readiness, Match's pre_round hook and the calibration tool.

Fixtures (play-field crops of the bot's bloon-watch pictures, 640x432):
  candyfalls_playfield_r10.jpg   Candy Falls Easy round 10 (2026-10-22, Halloween skin)
  moonlanding_playfield_r10.jpg  Moon Landing Easy round 10 (2026-10-22)

Run: python tests/test_golden_ticket_offline.py
"""
import json
import logging
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from btd6bot import goldenticket as G  # noqa: E402
from btd6bot import layout as L  # noqa: E402
from btd6bot import strategy as S  # noqa: E402
from btd6bot.maplearn import MapModel  # noqa: E402
from btd6bot.match import Match  # noqa: E402
from btd6bot.vision import Word  # noqa: E402
import golden_ticket_points as TOOL  # noqa: E402

logging.getLogger("goldenticket").setLevel(logging.ERROR)
FIX = ROOT / "tests" / "fixtures"
PLAYFIELD = L.LAYOUTS["16:10"]["playfield"]
SIZE = (1280, 800)


def full_frame(playfield_img):
    """A 1280x800 client frame with a play-field picture in its place."""
    w, h = SIZE
    f = np.zeros((h, w, 3), np.uint8)
    x0, y0, x1, y1 = (int(PLAYFIELD[0] * w), int(PLAYFIELD[1] * h), int(PLAYFIELD[2] * w), int(PLAYFIELD[3] * h))
    f[y0:y1, x0:x1] = cv2.resize(playfield_img, (x1 - x0, y1 - y0))
    return f


CANDY = full_frame(cv2.imread(str(FIX / "candyfalls_playfield_r10.jpg")))
MOON = full_frame(cv2.imread(str(FIX / "moonlanding_playfield_r10.jpg")))
MODEL = MapModel.load("Candy Falls", PLAYFIELD)


def confirmed_cal():
    cal = G.load_calibration()
    cal["confirmed"] = True
    return cal


# -- fakes ----------------------------------------------------------------------------
class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += max(0.0, s)


class FakeInput:
    def __init__(self, clock, click_s=0.15):
        self.clock, self.click_s = clock, click_s
        self.clicks = []

    def click(self, fx, fy):
        self.clicks.append((round(fx, 4), round(fy, 4), self.clock.t))
        self.clock.t += self.click_s       # Input.click's hold + delay


class FakeGame:
    def __init__(self, clock, frame=CANDY, rnd=1, button="play_idle", holding=False,
                 sticky_hold=False, panel=None, sticky_panel=False, in_game=True):
        self.inp = FakeInput(clock)
        self.frame, self.button, self._in_game = frame, button, in_game
        self.holding, self.sticky_hold = holding, sticky_hold
        self.panel, self.sticky_panel = panel, sticky_panel
        self.hud = SimpleNamespace(round=lambda f: rnd)
        self.cancelled = self.closed = 0

    def fresh(self):
        return self.frame

    def in_game(self, f=None):
        return self._in_game

    def button_state(self, f=None):
        return self.button

    def is_holding(self, f=None):
        return self.holding

    def cancel_hold(self):
        self.cancelled += 1
        if not self.sticky_hold:
            self.holding = False

    def _open_side(self, f=None):
        return self.panel

    def close_panels(self):
        self.closed += 1
        if not self.sticky_panel:
            self.panel = None


class FakeVision:
    def __init__(self, words=()):
        self.words = list(words)
        self.reads = 0

    def read(self, region=(0, 0, 1, 1), img=None, scale=1.0):
        self.reads += 1
        return list(self.words)


def routine(game=None, cal=None, spec=None, words=(), model=MODEL, capture_dir=None, clock=None):
    clock = clock or Clock()
    game = game or FakeGame(clock)
    menus = SimpleNamespace(v=FakeVision(words))
    capture_dir = capture_dir or tempfile.mkdtemp()
    r = G.GoldenTicket(game, menus, model, spec=spec or {"routine": "golden_ticket"},
                       calibration=confirmed_cal() if cal is None else cal,
                       capture_dir=capture_dir, sleep=clock.sleep, clock=clock)
    return r, game, Path(capture_dir)


# -- order and timing -------------------------------------------------------------------
def test_order():
    assert G.LANDMARKS == ("top_right_corner", "house_door", "chocolate_waterfall", "top_left_corner",
                           "river_right_middle_to_lower_lane", "bottom_right_corner", "watermill",
                           "bottom_left_corner")
    cal = confirmed_cal()
    assert set(cal["points"]) == set(G.LANDMARKS)
    r, game, _ = routine(words=[Word("Golden Ticket", 0.5, 0.1, 0.1, 0.03, 0.9)])
    res = r.run()
    assert res["result"] == "unlocked" and res["unlocked"] is True, res
    want = [tuple(round(v, 4) for v in cal["points"][n]) for n in G.LANDMARKS]
    assert [c[:2] for c in game.inp.clicks] == want, game.inp.clicks
    gaps = [b[2] - a[2] for a, b in zip(game.inp.clicks, game.inp.clicks[1:])]
    # a fixed gap, well under the pause that resets the song
    assert all(abs(g - G.CLICK_GAP_S) < 1e-9 for g in gaps), gaps
    assert max(gaps) < G.RESET_PAUSE_S / 2


def test_no_achievement_text_logged_as_such():
    r, game, cap = routine(words=[Word("Round", 0.76, 0.06, 0.05, 0.02, 0.9)])
    res = r.run()
    assert len(game.inp.clicks) == 8 and res["unlocked"] is False
    assert res["result"] == "clicked, no achievement text seen"
    assert list(cap.glob("golden_ticket_after_clicks_*.png")), "after-clicks capture missing"


def test_screen_change_mid_sequence_stops():
    clock = Clock()
    game = FakeGame(clock)
    orig = game.inp.click

    def click(fx, fy):
        orig(fx, fy)
        if len(game.inp.clicks) == 3:
            game._in_game = False          # a popup came up
    game.inp.click = click
    res = routine(game=game, clock=clock)[0].run()
    assert len(game.inp.clicks) == 3 and res["result"].startswith("aborted"), res


# -- gating: no clicks -------------------------------------------------------------------
def _no_clicks(game=None, model=MODEL, why=""):
    clock = Clock()
    if callable(game):
        game = game(clock)
    r, g, cap = routine(game=game, model=model, clock=clock)
    res = r.run()
    assert not g.inp.clicks, (why, g.inp.clicks)
    assert res["result"].startswith("aborted") and why in res["result"], (why, res)
    assert not list(cap.glob("*.png")), why
    return g


def test_gating():
    other = MapModel("Moon Landing", PLAYFIELD)
    other.heat = MODEL.heat
    _no_clicks(model=other, why="not Candy Falls")
    _no_clicks(lambda c: FakeGame(c, button="play_fast"), why="round has started")
    _no_clicks(lambda c: FakeGame(c, button="play_run"), why="round has started")
    _no_clicks(lambda c: FakeGame(c, rnd=None), why="round counter")
    g = _no_clicks(lambda c: FakeGame(c, holding=True, sticky_hold=True), why="held")
    assert g.cancelled == 1
    g = _no_clicks(lambda c: FakeGame(c, panel="upg_left", sticky_panel=True), why="panel")
    assert g.closed == 1
    _no_clicks(lambda c: FakeGame(c, in_game=False), why="HUD")
    _no_clicks(lambda c: FakeGame(c, frame=MOON), why="track")


def test_held_tower_dropped_then_clicks():
    clock = Clock()
    game = FakeGame(clock, holding=True, panel="upg_right")
    routine(game=game, clock=clock)[0].run()
    assert game.cancelled == 1 and game.closed == 1 and len(game.inp.clicks) == 8


def test_track_share_tells_candy_falls():
    candy, moon = G.track_share(CANDY, MODEL), G.track_share(MOON, MODEL)
    assert candy >= G.TRACK_PINK_MIN + 0.1, candy
    assert moon < G.TRACK_PINK_MIN / 2, moon
    assert G.track_share(CANDY, MapModel("x", PLAYFIELD)) is None   # no track model


# -- capture first -----------------------------------------------------------------------
def test_capture_first():
    cal = G.load_calibration()
    cal["confirmed"] = False
    r, game, cap = routine(cal=cal, words=[Word("10/40", 0.76, 0.08, 0.05, 0.02, 0.9)])
    res = r.run()
    assert not game.inp.clicks and res["result"].startswith("captured"), res
    pngs = sorted(p.name for p in cap.glob("golden_ticket_before_r1_*"))
    assert len(pngs) == 3 and any(p.endswith("_points.png") for p in pngs), pngs
    info = json.loads(next(cap.glob("golden_ticket_before_r1_*.json")).read_text(encoding="utf-8"))
    assert info["order"] == list(G.LANDMARKS) and info["words"][0]["text"] == "10/40"
    assert info["round"] == 1 and info["frame_size"] == [1280, 800] and not info["confirmed"]
    img = cv2.imread(str(next(cap.glob("golden_ticket_before_r1_*[0-9].png"))))
    assert img.shape[:2] == (800, 1280)
    # the capture build never clicks, even with confirmed points
    r, game, _ = routine(spec={"routine": "golden_ticket", "capture_only": True})
    assert r.run()["result"].startswith("captured") and not game.inp.clicks
    # and a capture is still gated: never on a screen that fails the checks
    _no_clicks(lambda c: FakeGame(c, button="play_fast"), why="round has started")


# -- calibration ---------------------------------------------------------------------------
def test_calibration_loading():
    d = Path(tempfile.mkdtemp())
    assert G.load_calibration(d / "missing.json") == {"confirmed": False, "points": {}}
    (d / "bad.json").write_text("{not json", encoding="utf-8")
    assert G.load_calibration(d / "bad.json")["confirmed"] is False
    repo = G.load_calibration()
    assert G.point_problems(repo["points"]) == [], G.point_problems(repo["points"])
    # "confirmed" must be literally true
    (d / "c.json").write_text(json.dumps({"confirmed": "yes", "points": repo["points"]}), encoding="utf-8")
    assert G.load_calibration(d / "c.json")["confirmed"] is False
    good = {"confirmed": True, "points": dict(repo["points"])}
    assert G.calibrated(good)
    lay = L.LAYOUTS["16:10"]
    for bad, zone in ((lay["gear"], "HUD"), (lay["play_button"], "outside"), ((0.10, 0.07), "lives"),
                      ((0.95, 0.5), "outside"), ((0.035, 0.92), "bottom_left_button")):
        pts = dict(repo["points"], house_door=bad)
        probs = G.point_problems(pts)
        assert probs and zone in probs[0], (bad, probs)
        assert not G.calibrated({"confirmed": True, "points": pts})
    pts = dict(repo["points"])
    del pts["watermill"]
    assert "watermill: no point" in G.point_problems(pts)


def test_unconfirmed_points_never_clicked_even_if_called():
    cal = G.load_calibration()
    cal["confirmed"] = True
    cal["points"] = dict(cal["points"], watermill=L.LAYOUTS["16:10"]["gear"])  # on the HUD
    r, game, _ = routine(cal=cal)
    assert r.run()["result"].startswith("captured") and not game.inp.clicks


# -- readiness and wiring -----------------------------------------------------------------
def test_readiness():
    strats = S.load_all()
    click, cap = strats["ach_golden_ticket"], strats["ach_golden_ticket_capture"]
    for s in (click, cap):
        assert s["map"] == "Candy Falls" and s["modes"] == ["easy"] and s["achievement"] == "Golden Ticket"
        assert S.validate(s) == [] and S.extends_problems(s, strats) == []
        assert s["constraints"]["wins_needed"] == 1
    unconf = {"confirmed": False, "points": G.load_calibration()["points"]}
    conf = dict(unconf, confirmed=True)
    assert G.readiness_problems(cap, unconf) == [] and G.readiness_problems(click, conf) == []
    assert G.readiness_problems(cap, conf) and G.readiness_problems(click, unconf)
    assert G.readiness_problems(dict(click, map="Logs"), conf)
    assert G.readiness_problems(dict(click, pre_round={"routine": "nope"}), conf)
    # exactly one of the two is bot-ready, whatever the repo file says
    assert click["bot_ready"] != cap["bot_ready"]


def test_match_pre_round_hook():
    calls = []
    orig = G.run_pre_round
    G.run_pre_round = lambda spec, g, menus, m: calls.append(spec) or {"result": "x"}
    try:
        def fake(strat):
            return SimpleNamespace(ex=SimpleNamespace(strat=strat), g=None, menus=None, m=None, stats={})
        m = fake({"id": "candyfalls_easy"})
        Match._pre_round(m)
        assert not calls and "pre_round" not in m.stats
        m = fake({"pre_round": {"routine": "other"}})
        Match._pre_round(m)
        assert not calls
        m = fake({"pre_round": {"routine": "golden_ticket"}})
        Match._pre_round(m)
        assert calls == [{"routine": "golden_ticket"}] and m.stats["pre_round"] == {"result": "x"}
    finally:
        G.run_pre_round = orig
    # it runs before the opening build places anything
    import inspect
    src = inspect.getsource(Match.play)
    assert src.index("self._pre_round()") < src.index("self.setup()")


# -- the calibration tool ------------------------------------------------------------------
def test_tool():
    d = Path(tempfile.mkdtemp())
    f = d / "gt.json"
    f.write_text(json.dumps({"confirmed": False, "points": {k: list(v) for k, v in
                                                            G.load_calibration()["points"].items()}}),
                 encoding="utf-8")
    assert TOOL.to_fractions(640, 400, (1280, 800)) == (0.5, 0.5)
    assert TOOL.to_fractions(0.25, 0.5, (1280, 800)) == (0.25, 0.5)
    TOOL.main(["--file", str(f), "confirm"])
    assert G.load_calibration(f)["confirmed"] is True
    TOOL.main(["--file", str(f), "set", "house_door", "730", "190"])
    cal = G.load_calibration(f)
    assert cal["confirmed"] is False and cal["points"]["house_door"] == (0.5703, 0.2375)
    TOOL.main(["--file", str(f), "set", "house_door", "1060", "60"])       # on the gear
    try:
        TOOL.main(["--file", str(f), "confirm"])
        raise AssertionError("confirmed a point on the HUD")
    except SystemExit as e:
        assert "on the HUD" in str(e)
    assert G.load_calibration(f)["confirmed"] is False
    cap = d / "cap.png"
    cv2.imwrite(str(cap), CANDY)
    TOOL.main(["--file", str(f), "show", str(cap)])
    assert (d / "cap_check.png").exists()


if __name__ == "__main__":
    tests = [(n, fn) for n, fn in sorted(globals().items()) if n.startswith("test_") and callable(fn)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"ok   {name}")
        except Exception as e:
            failed += 1
            print(f"FAIL {name}: {e!r}")
            import traceback
            traceback.print_exc()
    print(f"{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
