"""A refused SetCursorPos (lock screen, UAC prompt) pauses the bot instead of
counting as a game error.

On 2026-12-01 22:58 every mouse move raised pywintypes.error while another
desktop had the input; the runner took it for a code bug and slept ten
minutes at a time. Input.move must now wait, work the position out again
and carry on. No real cursor is moved: SetCursorPos is replaced by a fake.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import win32api  # noqa: E402

from btd6bot import inputs  # noqa: E402


class FakeScreen:
    """Just enough of Screen for Input.move: a fixed 1000x500 window."""
    def to_px(self, fx, fy):
        return int(fx * 1000), int(fy * 500)


def main():
    moves, waits = [], []
    refusals = {"left": 2}          # the first two moves are refused

    def fake_set(pos):
        if refusals["left"]:
            refusals["left"] -= 1
            raise win32api.error(0, "SetCursorPos", "No error message is available")
        moves.append(tuple(pos))

    inp = inputs.Input(FakeScreen(), delay=0)
    inp.guard = lambda: None                              # no window checks offline
    inp._wait_for = lambda ready, why: waits.append(why)  # do not really wait
    real = win32api.SetCursorPos
    inputs.win32api.SetCursorPos = fake_set
    try:
        inp.move(0.5, 0.5, fast=True)
    finally:
        inputs.win32api.SetCursorPos = real

    assert len(waits) == 2, waits
    assert "mouse input" in waits[0], waits
    # after the pauses the move is done in full: the nudge, then the target
    assert moves == [(497, 247), (500, 250)], moves
    print("cursor pause: OK")


if __name__ == "__main__":
    main()
