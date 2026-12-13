"""The HUD's STOP / GO / OFF panel steps aside when the bot must click under it.

Underground CHIMPS (2026-12-13 16:49): the panel - the one HUD window that
takes clicks - lay over the RemovableRight obstacle at the top edge of the
map. Input.guard_point paused "while another window covers the game", and
the panel never moves by itself, so the bot sat paused for 30 minutes
mid-game. Now the bot touches logs/hud_duck.txt and the panel hides while
that file is fresh (tools/hud_controls.py)."""
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from btd6bot import inputs as I  # noqa: E402


class _Screen:
    """A game window whose point (0.695, 0.012) is covered by the HUD's
    panel until the duck file is touched - like the real panel, which
    looks several times a second."""

    def __init__(self, ducks=True, hud=True):
        self.ducks, self.hud, self.ducked = ducks, hud, False
        self.hwnd = 1

    def _watch(self):
        if self.ducks and I.HUD_DUCK_FILE.exists():
            self.ducked = True

    def owns_point(self, fx, fy):
        self._watch()
        return self.ducked

    def own_hud_at(self, fx, fy):
        self._watch()
        return self.hud and not self.ducked

    def is_foreground(self):
        return True

    def obscured_by(self):
        return None


def _input(screen):
    inp = I.Input.__new__(I.Input)
    inp.screen, inp.delay, inp._held_keys = screen, 0, []
    return inp


def _with_temp_duck_file(test):
    def run():
        old = I.HUD_DUCK_FILE
        with tempfile.TemporaryDirectory() as d:
            I.HUD_DUCK_FILE = Path(d) / "logs" / "hud_duck.txt"
            try:
                test()
            finally:
                I.HUD_DUCK_FILE = old
    run.__name__ = test.__name__
    return run


@_with_temp_duck_file
def test_the_panel_is_asked_to_step_aside_and_the_click_goes_on():
    inp = _input(_Screen())
    waited = []
    inp._wait_for = lambda ready, why: waited.append(why)
    assert inp.guard_point(0.695, 0.012) is True      # covered at first: the caller moves again
    assert I.HUD_DUCK_FILE.exists()
    assert waited == []                               # no pause at all


@_with_temp_duck_file
def test_a_point_the_game_owns_needs_nothing():
    sc = _Screen()
    sc.ducked = True
    assert _input(sc).guard_point(0.5, 0.5) is False
    assert not I.HUD_DUCK_FILE.exists()


@_with_temp_duck_file
def test_another_programs_window_still_pauses_without_asking_the_hud():
    inp = _input(_Screen(ducks=False, hud=False))
    waited = []
    inp._wait_for = lambda ready, why: waited.append(why)
    inp.HUD_DUCK_WAIT_S = 0.3
    assert inp.guard_point(0.695, 0.012) is True
    assert waited and "covers the game" in waited[0]
    assert not I.HUD_DUCK_FILE.exists()


def test_the_panel_reads_the_duck_file():
    """hud_controls.duck_wanted: fresh file -> hide, stale or missing -> show."""
    import hud_controls as C
    old = C.DUCK
    with tempfile.TemporaryDirectory() as d:
        C.DUCK = Path(d) / "hud_duck.txt"
        try:
            assert C.duck_wanted() is False
            C.DUCK.write_text("now")
            assert C.duck_wanted() is True
            stale = time.time() - C.DUCK_S - 1
            os.utime(C.DUCK, (stale, stale))
            assert C.duck_wanted() is False
        finally:
            C.DUCK = old


def test_bot_and_hud_agree_on_the_file():
    import hud_controls as C
    assert C.DUCK.resolve() == I.HUD_DUCK_FILE.resolve()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("all tests passed")
