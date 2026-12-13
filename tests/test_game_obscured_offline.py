"""The bot pauses while another program's window lies over the game.

Luminous Cove CHIMPS (2026-11-12 16:04, loss case 20261112_160448): BTD6
was the foreground window, so the bot played on, while the Claude app's
window covered the right third of the map; round 8 was lost. Screen.obscured_by
samples points of the game area with WindowFromPoint; python windows (the
bot's own HUD overlays) do not count."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import screen as S  # noqa: E402

GAME, HUD, OTHER = 100, 200, 300          # pids


def _screen(owner_at):
    """A Screen whose WindowFromPoint returns a window owned by
    owner_at(fx, fy) - a pid - at each sampled point."""
    sc = S.Screen.__new__(S.Screen)
    sc.left, sc.top, sc.width, sc.height = 0, 0, 1000, 1000
    sc._pid = lambda: GAME
    pts = {}

    def wfp(pt):
        fx, fy = pt[0] / 1000, pt[1] / 1000
        pid = owner_at(fx, fy)
        h = len(pts) + 1
        pts[h] = pid
        return h
    S.win32gui = SimpleNamespace(WindowFromPoint=wfp, GetAncestor=lambda h, f: h,
                                 GetWindowText=lambda h: "Claude")
    S.win32process = SimpleNamespace(GetWindowThreadProcessId=lambda h: (0, pts[h]))
    S._is_python = lambda pid: pid == HUD
    return sc


def test_an_app_window_over_the_right_third_pauses():
    sc = _screen(lambda fx, fy: OTHER if fx > 0.65 else GAME)
    assert sc.obscured_by() == "Claude"


def test_the_bots_own_hud_does_not_pause():
    assert _screen(lambda fx, fy: HUD if fy < 0.6 else GAME).obscured_by() is None


def test_a_single_point_is_not_enough():
    assert _screen(lambda fx, fy: OTHER if (fx, fy) == (0.85, 0.85) else GAME).obscured_by() is None


def test_a_hud_titled_window_does_not_pause_when_its_process_is_unknown():
    """Ravine Half Cash (2026-12-13, case 20261213_014027): the process
    lookup failed for the HUD overlay, and its 'field' window paused the bot
    before round 40. The title alone now keeps it from counting."""
    sc = _screen(lambda fx, fy: OTHER if fy < 0.6 else GAME)
    S.win32gui.GetWindowText = lambda h: "BTD6 bot HUD - field"
    assert sc.obscured_by() is None


def test_a_failed_process_lookup_is_not_cached():
    """One failed OpenProcess must not mark a pid as 'not python' for good."""
    import importlib
    importlib.reload(S)
    calls = []

    def open_process(access, inherit, pid):
        calls.append(pid)
        if len(calls) == 1:
            raise OSError("access denied")      # the first look fails
        return 1
    S.win32api = SimpleNamespace(OpenProcess=open_process, CloseHandle=lambda h: None)
    S.win32process = SimpleNamespace(GetModuleFileNameEx=lambda h, m: r"C:\Python312\pythonw.exe")
    assert S._is_python(HUD) is False             # failed look: answered False ...
    assert S._is_python(HUD) is True              # ... but asked again, and read this time
    assert S._is_python(HUD) is True and len(calls) == 2   # a read answer is cached


if __name__ == "__main__":
    import importlib
    for name in ("test_an_app_window_over_the_right_third_pauses", "test_the_bots_own_hud_does_not_pause",
                 "test_a_single_point_is_not_enough",
                 "test_a_hud_titled_window_does_not_pause_when_its_process_is_unknown",
                 "test_a_failed_process_lookup_is_not_cached"):
        importlib.reload(S)
        globals()[name]()
    print("all tests passed")
