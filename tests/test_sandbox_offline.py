"""The sandbox lab's screen-side safety and pixel helpers (btd6bot/sandbox.py):
the click whitelist, the guarded input, panel and bloon detection on real
stills, the stills folder and the saved UI facts. Offline: fixtures only.
Run: python tests/test_sandbox_offline.py"""
import json
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import layout as L            # noqa: E402
from btd6bot import sandbox as S           # noqa: E402
from btd6bot import sandbox_queue as Q     # noqa: E402

FIX = Path(__file__).parent / "fixtures"
BLOONS = json.loads((Path(__file__).resolve().parents[1] / "data" / "bloons.json").read_text(encoding="utf-8"))["bloons"]


def _guard():
    return S.ClickGuard(L.get(1920, 1200))


class FakeInput:
    """Records what would have been sent to the game."""

    def __init__(self):
        self.sent = []

    def click(self, fx, fy, hold=0.07):
        self.sent.append(("click", fx, fy))

    def right_click(self, fx, fy):
        self.sent.append(("right", fx, fy))

    def press(self, key, hold=0.05):
        self.sent.append(("press", key))

    def type_text(self, text):
        self.sent.append(("type", text))

    def scroll(self, clicks, fx=0.5, fy=0.5):
        self.sent.append(("scroll", clicks))

    def delay(self, s):
        pass


def _refused(fn, *a):
    try:
        fn(*a)
    except S.ForbiddenInput:
        return True
    return False


def test_layout_has_a_cell_for_every_bloon_button():
    cells = S.LAYOUT.bloon_cells()
    assert cells["red"] == (S.LAYOUT.grid_cols[2], S.LAYOUT.grid_rows[0])
    assert cells["bad"] == (S.LAYOUT.grid_cols[0], S.LAYOUT.grid_rows[6])
    assert len(cells) == 19
    assert len(set(cells.values())) == 19
    try:
        S.LAYOUT.bloon_cell("nope")
    except KeyError:
        pass
    else:
        raise AssertionError("unknown bloon accepted")


def test_whitelist_allows_the_panel_and_refuses_the_rest():
    g, lay = _guard(), S.LAYOUT
    with g.phase("sandbox"):
        for c in (lay.round_field, lay.send, lay.spacing_field, lay.count_field,
                  lay.bloon_cell("red"), lay.toggle("camo"), lay.side("destroy_bloons"), (0.4, 0.5)):
            g.check_click(*c)
        assert g.where(*lay.send) == "send"
        assert g.where(0.4, 0.5) == "playfield"
        # Powers button, the store-ish corners and the pause area are not on the list
        for c in (lay.side("powers"), (0.99, 0.99), (0.01, 0.01), (0.5, 0.99)):
            assert _refused(g.check_click, *c), c
    assert g.refused and all(p == "sandbox" for p, _, _ in g.refused)


def test_no_phase_no_clicks_and_menu_phase_is_checked():
    g = _guard()
    assert _refused(g.check_click, 0.5, 0.5)
    seen = []
    g = S.ClickGuard(L.get(1920, 1200), menu_check=lambda fx, fy: (seen.append((fx, fy)), fx < 0.9)[1])
    with g.phase("menu"):
        g.check_click(0.5, 0.5)
        assert _refused(g.check_click, 0.95, 0.5)          # a forbidden word is there
        for _ in range(S.ClickGuard.MENU_CLICK_BUDGET):
            if _refused(g.check_click, 0.5, 0.5):
                break
        else:
            raise AssertionError("menu click budget not enforced")


def test_keys_esc_never_and_only_the_whitelist():
    g = _guard()
    with g.phase("sandbox"):
        for k in ("1", "backspace", "q", ",", "."):
            try:
                g.check_key(k)
            except S.ForbiddenInput:
                assert k in (",", "."), k            # only if the project's hotkeys differ
        for k in ("esc", "Esc", "escape", "ctrl+esc", "f4", "enter", "tab"):
            assert _refused(g.check_key, k), k
    assert _refused(g.check_key, "1")                # phase off


def test_guarded_input_forwards_only_what_the_guard_allows():
    inner = FakeInput()
    g = _guard()
    gi = S.GuardedInput(inner, g)
    with g.phase("sandbox"):
        gi.click(*S.LAYOUT.send)
        gi.type_text("25")
        assert _refused(gi.click, 0.99, 0.99)
        assert _refused(gi.type_text, "abc")
        assert _refused(gi.drag, 0.1, 0.1, 0.2, 0.2)
        assert _refused(gi.scroll, 3)
        assert _refused(gi.press, "esc")
    assert inner.sent == [("click", *S.LAYOUT.send), ("type", "25")]
    with g.phase("menu"):
        gi.scroll(2)
        gi.type_text("Monkey Meadow")                 # the map search box
        gi.type_text("Pat's Pond")
        assert _refused(gi.type_text, "hunter2")      # nothing with digits or symbols
        assert _refused(gi.type_text, "a" * 41)
    assert inner.sent[-3:] == [("scroll", 2), ("type", "Monkey Meadow"), ("type", "Pat's Pond")]
    assert gi.delay is not None                       # unknown names go to the inner input


def _img(name):
    img = cv2.imread(str(FIX / "sandbox" / name))
    assert img is not None, name
    return img


def test_panel_visible_on_sandbox_stills_not_on_a_game():
    assert S.panel_visible(_img("empty_field.jpg"))
    assert S.panel_visible(_img("reds_on_field.jpg"))
    other = cv2.imread(str(FIX / "cracked_not_holding.jpg"))
    assert other is not None and not S.panel_visible(other)
    assert not S.panel_visible(np.zeros((800, 1280, 3), np.uint8))


def test_bloon_grid_colours_match_the_data():
    res = S.check_bloon_grid(_img("empty_field.jpg"), BLOONS)
    for b in ("red", "blue", "green", "yellow", "pink"):
        assert res[b] is True, (b, res)
    assert not any(v is False for v in res.values()), res
    bad = S.check_bloon_grid(np.zeros((800, 1280, 3), np.uint8), BLOONS)
    assert not any(v for v in bad.values())


def test_hue_helpers():
    assert S.hue_in(179, [[0, 4]]) and S.hue_in(2, [[176, 180]])     # red wraps around
    assert not S.hue_in(60, [[0, 4]]) and not S.hue_in(None, [[0, 4]])


def test_presence_sees_reds_and_not_an_empty_field():
    empty, reds = _img("empty_field.jpg"), _img("reds_on_field.jpg")
    p = S.BloonPresence(BLOONS)
    assert p.score(empty) == 0                        # no baseline yet
    p.set_baseline(empty)
    assert p.score(empty) == 0 and not p.present(empty)
    assert p.present(reds) and p.present(reds, "red")
    assert not p.present(reds, "blue")
    assert p.score(reds, "red") <= p.score(reds)


def test_capture_keeps_the_newest_stills_and_notes():
    with tempfile.TemporaryDirectory() as tmp:
        cap = S.Capture(tmp, keep=3, clock=lambda: 1_800_000_000.0)
        frame = np.zeros((20, 20, 3), np.uint8)
        names = [cap.still(frame, f"step {i}/odd") for i in range(5)]
        assert all(names) and cap.still(None, "x") is None
        assert len(list(Path(tmp).glob("*.jpg"))) == 3
        assert "/" not in names[0] and " " not in names[0]
        cap.note(step="a", x=1)
        line = json.loads((Path(tmp) / "notes.jsonl").read_text().splitlines()[0])
        assert line["step"] == "a" and line["x"] == 1


def test_ui_state_round_trip_and_version_check():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "ui.json"
        assert S.UiState.load(path).spacing_unit_s is None
        stamp = {"version": "58.1", "steam_build": "1", "bundle": "b"}
        ui = S.UiState(game=stamp, probed_at=5.0, spacing_unit_s=0.1, locked_tiers={"sniper": 4})
        ui.save(path)
        back = S.UiState.load(path)
        assert back.spacing_unit_s == 0.1 and back.locked_tiers == {"sniper": 4}
        assert back.current(stamp) and not back.current({"version": "59.0"})
        path.write_text(json.dumps({"spacing_unit_s": 0.2, "someday_field": 1}))
        assert S.UiState.load(path).spacing_unit_s == 0.2     # unknown keys are ignored
        assert not S.UiState().current(stamp)


def test_tower_panel_is_recognised_and_is_not_the_bloon_panel():
    """Once a tower is placed the right panel becomes the tower shop (UPGRADES
    button on top); the lab must accept it and know it is the other view."""
    shop = _img("tower_panel.jpg")
    assert S.tower_panel_visible(shop)
    assert not S.panel_visible(shop)
    bloons = _img("empty_field.jpg")
    assert S.panel_visible(bloons) and not S.tower_panel_visible(bloons)
    assert not S.tower_panel_visible(np.zeros((800, 1280, 3), np.uint8))


def test_view_switch_button_is_whitelisted_and_clear_of_other_buttons():
    g = _guard()
    g.phase_name = "sandbox"
    assert g.where(*S.LAYOUT.view_switch) == "view_switch"
    assert g.where(*S.LAYOUT.side("powers")) is None


class _FakeGame:
    """Stands in for Game: serves a chosen frame, switches it on a view click."""

    def __init__(self, frames):
        self.frames = frames
        self.view = "tower"
        self.closed = 0

    def fresh(self):
        return self.frames[self.view]

    def in_game(self, f=None):
        return True

    def close_panels(self):
        self.closed += 1


def _lab_with(view, switch_works=True):
    lab = S.SandboxLab.__new__(S.SandboxLab)
    lab.sb = S.LAYOUT
    lab.cap = type("C", (), {"still": lambda *a, **k: None})()
    lab.g = _FakeGame({"tower": _img("tower_panel.jpg"), "bloons": _img("empty_field.jpg")})
    lab.g.view = view

    def click(centre):
        if switch_works and centre == S.LAYOUT.view_switch:
            lab.g.view = "bloons" if lab.g.view == "tower" else "tower"
        lab.clicked.append(centre)
    lab.clicked = []
    lab._click = click
    return lab


def test_screen_ok_accepts_both_views():
    for view in ("tower", "bloons"):
        assert _lab_with(view).screen_ok()


def test_bloon_view_switches_back_from_the_tower_shop():
    S.time.sleep = lambda s: None
    lab = _lab_with("tower")
    lab.bloon_view()
    assert lab.clicked == [S.LAYOUT.view_switch] and lab.g.view == "bloons"
    lab.bloon_view()                                   # already there: no click
    assert lab.clicked == [S.LAYOUT.view_switch]


def test_bloon_view_aborts_when_the_button_does_nothing():
    S.time.sleep = lambda s: None
    lab = _lab_with("tower", switch_works=False)
    try:
        lab.bloon_view()
    except S.LabAbort:
        return
    raise AssertionError("expected LabAbort")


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
