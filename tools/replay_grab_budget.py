"""Offline replay of one upgrade's call pattern: how many screen grabs, and
are the values read the same with the frame budget (btd6bot/framebudget.py)?

A real Game runs Game.upgrade() on a tower whose panel is a stored live frame
(tests/fixtures/spillway_apop_n2_203_panel.jpg: Ninja 2-0-3, cash $5,309, the
Sticky Bomb button at $5,000); a click on the path-3 button switches the
screen to the next stored frame (..._204_panel.jpg: the tier bought, cash
$463). Screen, input and clock are fakes:

  * the fake Screen counts full grabs (grab) and region grabs (grab_box, with
    the pixel area) and serves slices of the stored frame;
  * the fake input records clicks and key presses;
  * time.sleep and time.time are a virtual clock that also advances by the
    modelled cost of every grab and every OCR line (OCR is the real RapidOCR).

Runs: (a) baseline, (b) framebudget.attach with region grabs and frame
sharing. Both must produce identical clicks and identical values from
cash_stable, path_costs, _upgrade_verdict and upgrade().

THE TIMES ARE MODELLED, NOT MEASURED LIVE: a full PrintWindow grab is
FULL_GRAB_MS (33-52 ms measured offline, the middle is used, see
docs/perception_audit.md section 3) and an mss region grab costs REGION_BASE_MS
plus the full-frame mss cost times the share of the pixels (6 ms for the HUD
cash box measured). Run: python tools/replay_grab_budget.py
"""
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from btd6bot import framebudget as FB  # noqa: E402
from btd6bot import game as GM  # noqa: E402
from btd6bot import hud as HUD  # noqa: E402
from btd6bot import layout as L  # noqa: E402
from btd6bot import perception  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
BEFORE, AFTER = "spillway_apop_n2_203_panel.jpg", "spillway_apop_n2_204_panel.jpg"
FULL_GRAB_MS = 45.0          # PrintWindow of the whole client area (33-52 ms)
REGION_BASE_MS = 4.0         # fixed cost of an mss region grab
FULL_MSS_MS = 51.0           # mss of the whole frame; a box costs its pixel share of it
OCR_MS = 23.0                # one RapidOCR line


class Clock:
    """A virtual clock: sleep and the modelled costs advance it."""

    def __init__(self):
        self.t = 1000.0

    def now(self):
        return self.t

    def advance(self, s):
        self.t += s


class FakeScreen:
    """Serves the stored frame in force; counts grabs."""

    def __init__(self, clock, frames):
        self.clock, self.frames, self.which = clock, frames, 0
        self.height, self.width = frames[0].shape[:2]
        self.full = 0
        self.regions = []            # pixel areas of region grabs

    def grab(self, region=None):
        self.full += 1
        self.clock.advance(FULL_GRAB_MS / 1000)
        return self.frames[self.which].copy()

    def grab_box(self, box):
        y0, y1, x0, x1 = box
        self.regions.append((y1 - y0) * (x1 - x0))
        share = self.regions[-1] / (self.width * self.height)
        self.clock.advance((REGION_BASE_MS + FULL_MSS_MS * share) / 1000)
        return self.frames[self.which][y0:y1, x0:x1].copy()

    def obscured_by(self):
        return None

    def region_ms(self):
        return sum(REGION_BASE_MS + FULL_MSS_MS * a / (self.width * self.height) for a in self.regions)


class FakeInput:
    """Records every event; a click on the path-3 button 'buys' the tier."""

    def __init__(self, screen, button):
        self.screen, self.button, self.events = screen, button, []

    def click(self, fx, fy, hold=0.07):
        self.events.append(("click", round(fx, 4), round(fy, 4)))
        if abs(fx - self.button[0]) < 0.02 and abs(fy - self.button[1]) < 0.02:
            self.screen.which = 1

    def press(self, key, hold=0.05):
        self.events.append(("press", key))

    def move(self, fx, fy, fast=False):
        self.events.append(("move", fx, fy))


def run(budget, frames=None):
    """One upgrade on the replay; budget: None or (region, share). Returns a
    dict with the trace of values, the events and the grab counts."""
    frames = frames or [cv2.imread(str(FIX / n)) for n in (BEFORE, AFTER)]
    clock = Clock()
    real = (time.sleep, time.time, GM.rec_text, HUD.rec_text, perception.flag)

    def counted(fn):
        def wrapper(*a, **k):
            clock.advance(OCR_MS / 1000)
            return fn(*a, **k)
        return wrapper
    time.sleep, time.time = clock.advance, clock.now
    GM.rec_text, HUD.rec_text = counted(real[2]), counted(real[3])
    try:
        lay = L.get(1920, 1200)
        screen = FakeScreen(clock, frames)
        game = GM.Game(screen, None, lay)
        game.inp = FakeInput(screen, lay["upg_right"]["paths"][2])
        game.screen_ok = lambda: True
        game.is_holding = lambda: False
        p = GM.Placed("n2", "ninja", 0.3, 0.5, tiers=[2, 0, 3])
        p.panel_side = "upg_right"
        trace = []
        for name in ("cash_stable", "path_costs", "_upgrade_verdict"):
            original = getattr(game, name)

            def logged(*a, _o=original, _n=name, **k):
                out = _o(*a, **k)
                trace.append((_n, out))
                return out
            setattr(game, name, logged)
        if budget:
            FB.attach(game, region=budget[0], share=budget[1])
        t0 = clock.now()
        result = game.upgrade(p, 3)
        trace.append(("upgrade", result, game.fail_reason, p.tiers))
        stats = getattr(game, "frame_stats", None)
        return {"trace": trace, "events": game.inp.events, "full": screen.full,
                "regions": len(screen.regions), "shared": stats.shared if stats else 0,
                "region_ms": screen.region_ms(), "seconds": clock.now() - t0, "stats": stats}
    finally:
        time.sleep, time.time, GM.rec_text, HUD.rec_text, perception.flag = real


def main():
    base = run(None)
    both = run((True, True))
    share = run((False, True))
    assert base["trace"] == both["trace"] == share["trace"], "values read differ"
    assert base["events"] == both["events"] == share["events"], "clicks differ"
    print("upgrade result:", base["trace"][-1])
    print(f"{'':30}{'full grabs':>11}{'region':>8}{'shared':>8}{'modelled grab ms':>18}")
    for label, r in (("baseline", base), ("frame sharing only", share), ("region grabs + sharing", both)):
        ms = r["full"] * FULL_GRAB_MS + r["region_ms"]
        print(f"{label:30}{r['full']:>11}{r['regions']:>8}{r['shared']:>8}{ms:>18.0f}")
    saved = base["full"] * FULL_GRAB_MS - (both["full"] * FULL_GRAB_MS + both["region_ms"])
    print(f"values read and clicks identical in all three runs; modelled saving per upgrade: {saved:.0f} ms "
          f"(MODELLED from FULL_GRAB_MS={FULL_GRAB_MS}, not measured live)")


if __name__ == "__main__":
    main()
