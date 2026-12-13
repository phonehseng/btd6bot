"""Mouse/keyboard input via SendInput, guarded so it only ever reaches BTD6.

Every single event re-checks that BTD6 is the foreground window right before it
is sent. If focus moved elsewhere (another app, a notification)
the bot stops instead of typing into that window. F8 aborts the bot at any time.
"""
import logging
import time

import pydirectinput as pdi
import win32api
import win32con
import win32gui

log = logging.getLogger("inputs")

pdi.PAUSE = 0.0
pdi.FAILSAFE = False

KILL_KEY = win32con.VK_F8


class FocusLost(RuntimeError):
    pass


class Aborted(RuntimeError):
    pass


_STOP_FILE = __import__("pathlib").Path(__file__).resolve().parents[1] / "STOP"


# The HUD's STOP button writes this file and GO removes it (tools/overlay.py):
# while it exists the bot sends no input at all and waits where it is.
HOLD_FILE = _STOP_FILE.with_name("HOLD")


# Touched while the HUD's button panel covers a point the bot must click: the
# panel hides while the file is fresh (tools/hud_controls.py, DUCK).
HUD_DUCK_FILE = _STOP_FILE.parent / "logs" / "hud_duck.txt"


def ask_hud_to_duck():
    """Ask the HUD's button panel to hide for a few seconds."""
    try:
        HUD_DUCK_FILE.parent.mkdir(exist_ok=True)
        HUD_DUCK_FILE.write_text(time.strftime("%Y-%m-%d %H:%M:%S\n"), encoding="utf-8")
    except OSError:
        pass                     # the ordinary pause still waits, as before


def held():
    """Has the owner pressed STOP in the HUD (and not GO yet)?"""
    return HOLD_FILE.exists()


def kill_requested():
    """Ctrl+Alt+F8 (plain F8 is too easy to hit by accident) or a STOP file."""
    down = lambda vk: bool(win32api.GetAsyncKeyState(vk) & 0x8000)  # noqa: E731
    if down(KILL_KEY) and down(win32con.VK_CONTROL) and down(win32con.VK_MENU):
        return True
    return _STOP_FILE.exists()


class Input:
    def __init__(self, screen, delay=0.07):
        self.screen = screen
        self.delay = delay
        self._held_keys = []

    # While paused for the game, say so this often in the log and status, so
    # the supervisor's watchdog sees a live bot rather than a hung one.
    PAUSE_NOTE_S = 120
    # How long the HUD's button panel gets to hide (it looks several times a
    # second) before the bot falls back to its ordinary pause.
    HUD_DUCK_WAIT_S = 3

    def _wait_for(self, ready, why):
        """Pause until ready() is true - for as long as it takes.

        The bot never raises, restores or launches the game and never moves
        other windows aside: whoever is at the PC brings BTD6 back to the
        front, and the bot carries on from where it stopped.
        """
        from .status import set_state
        self.release_all()
        log.warning("paused: %s - waiting for BTD6 to be back in front", why)
        noted = time.time()
        set_state(f"paused: {why} - waiting for BTD6 to be back in front")
        while not ready():
            if kill_requested():
                raise Aborted("stop requested")
            if not win32gui.IsWindow(self.screen.hwnd):
                # the game closed (its crash dialog's EXIT quits it): find a
                # new window, or raise GameNotFound so the runner waits for
                # the game to be opened again
                self.screen.refresh()
            time.sleep(1)
            if time.time() - noted >= self.PAUSE_NOTE_S:
                noted = time.time()
                log.info("still paused: %s", why)
                set_state(f"paused: {why} - waiting for BTD6 to be back in front")
        log.info("BTD6 is back in front - resuming")
        time.sleep(0.5)          # let the window settle before the next input
        self.screen.refresh()    # it may have moved or been resized meanwhile

    def guard(self):
        if kill_requested():
            self.release_all()
            raise Aborted("F8 pressed")
        if held():
            self._wait_for(lambda: not held() and self.screen.is_foreground(),
                           "stopped from the HUD - press GO to continue")
        if not self.screen.is_foreground():
            self._wait_for(self.screen.is_foreground, "BTD6 is not the foreground window")
        cover = self.screen.obscured_by()
        if cover:
            self._wait_for(lambda: self.screen.obscured_by() is None,
                           f"a window ({cover[:40]}) lies over the game")

    def release_all(self):
        for k in reversed(self._held_keys):
            pdi.keyUp(k)
        self._held_keys.clear()

    # -- mouse -----------------------------------------------------------
    def move(self, fx, fy, fast=False):
        """fast: for hover probes - no settling pause for UI clicks."""
        self.guard()
        x, y = self.screen.to_px(fx, fy)
        # Unity only registers hover/click if the cursor actually travels.
        win32api.SetCursorPos((x - 3, y - 3))
        time.sleep(0.012 if fast else 0.03)
        win32api.SetCursorPos((x, y))
        if not fast:
            time.sleep(self.delay)

    def guard_point(self, fx, fy):
        """Never click through another window (a notification, an overlay):
        pause while one covers the game at (fx, fy).

        When the cover is the bot's own HUD (its STOP / GO / OFF panel at
        the top of the screen), the HUD is asked to step aside first, and
        keeps being asked while the bot waits: on Underground CHIMPS
        (2026-12-13 16:49) the panel lay over the RemovableRight obstacle
        and the bot waited 30 minutes mid-game for a window that never
        moves by itself.

        Returns True when the point was covered at first: the cursor's
        hover then went to the other window, so the caller moves it again
        before pressing (Unity only registers a cursor that travels)."""
        self.guard()
        if self.screen.owns_point(fx, fy):
            return False
        if self.screen.own_hud_at(fx, fy):
            ask_hud_to_duck()
            deadline = time.time() + self.HUD_DUCK_WAIT_S
            while time.time() < deadline and not self.screen.owns_point(fx, fy):
                time.sleep(0.2)
            if self.screen.owns_point(fx, fy):
                log.info("the HUD's buttons stepped aside for a click at (%.3f, %.3f)", fx, fy)
                return True

        def ready():
            if self.screen.own_hud_at(fx, fy):
                ask_hud_to_duck()          # an older HUD that does not duck still pauses
            return self.screen.is_foreground() and self.screen.owns_point(fx, fy)
        self._wait_for(ready, f"another window covers the game at ({fx:.3f}, {fy:.3f})")
        return True

    def click(self, fx, fy, hold=0.07):
        self.move(fx, fy)
        if self.guard_point(fx, fy):
            self.move(fx, fy)            # the hover went to the window that was in the way
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        time.sleep(hold)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        time.sleep(self.delay)

    def drag(self, fx0, fy0, fx1, fy1, steps=15):
        self.move(fx0, fy0)
        covered = self.guard_point(fx0, fy0)
        if self.guard_point(fx1, fy1) or covered:
            self.move(fx0, fy0)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        try:
            for i in range(1, steps + 1):
                t = i / steps
                x, y = self.screen.to_px(fx0 + (fx1 - fx0) * t, fy0 + (fy1 - fy0) * t)
                win32api.SetCursorPos((x, y))
                time.sleep(0.015)
        finally:
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        time.sleep(self.delay)

    def scroll(self, clicks, fx=0.5, fy=0.5):
        self.move(fx, fy)
        step = 1 if clicks > 0 else -1
        for _ in range(abs(clicks)):
            self.guard_point(fx, fy)
            win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL, 0, 0, 120 * step, 0)
            time.sleep(0.03)
        time.sleep(self.delay)

    # -- keyboard --------------------------------------------------------
    def right_click(self, fx, fy):
        self.move(fx, fy)
        if self.guard_point(fx, fy):
            self.move(fx, fy)
        win32api.mouse_event(win32con.MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0)
        time.sleep(0.05)
        win32api.mouse_event(win32con.MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
        time.sleep(self.delay)

    def type_text(self, text):
        """Type into a focused game text box (letters, digits, spaces, ' and #)."""
        for ch in text:
            self.guard()
            if ch == " ":
                pdi.press("space")
            elif ch.isalnum():
                if ch.isupper():
                    pdi.keyDown("shift")
                    pdi.press(ch.lower())
                    pdi.keyUp("shift")
                else:
                    pdi.press(ch)
            elif ch == "'":
                pdi.press("'")
            elif ch == "#":
                pdi.keyDown("shift")
                pdi.press("3")
                pdi.keyUp("shift")
            time.sleep(0.03)
        time.sleep(self.delay)

    def press(self, key, hold=0.05):
        """key like 'q', 'space', 'shift+space', ','.

        Esc is refused: other programs on this machine treat a global Esc as
        "stop", so a stray Esc could end them. Use clicks instead.
        """
        keys = key.split("+") if len(key) > 1 else [key]
        if any(k.lower() in ("esc", "escape") for k in keys):
            raise ValueError("Esc is not allowed; use a click/right-click instead")
        try:
            for k in keys:
                self.guard()
                pdi.keyDown(k)
                self._held_keys.append(k)
            time.sleep(hold)
        finally:
            self.release_all()
        time.sleep(self.delay)
