"""Frame budget (btd6bot/framebudget.py): sparse frames are bit-identical to
full frames for every crop a reader cuts, region grabs fall back to the full
grab when they cannot be trusted, a shared frame dies at the next input or
with age, cash_stable never shares, the flags gate everything, and a region
grab that disagrees with the full grab switches itself off.
Run: python tests/test_framebudget_offline.py"""
import sys
import time
from pathlib import Path
from types import SimpleNamespace as N

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btd6bot import framebudget as FB  # noqa: E402
from btd6bot import layout as L  # noqa: E402
from btd6bot import perception  # noqa: E402
from btd6bot.vision import crop  # noqa: E402

H, W = 1200, 1920
LAY = L.get(W, H)
RNG = np.random.default_rng(3)
FRAME = RNG.integers(1, 255, (H, W, 3), dtype=np.uint8)


class Screen:
    """Counts grabs; grab_box can be told to fail, be covered or be black."""
    width, height = W, H

    def __init__(self):
        self.full = self.boxes = 0
        self.fail = self.covered = self.black = False
        self.frame = FRAME

    def grab(self):
        self.full += 1
        return self.frame.copy()

    def grab_box(self, box):
        self.boxes += 1
        y0, y1, x0, x1 = box
        if self.fail:
            return None
        return np.zeros((y1 - y0, x1 - x0, 3), np.uint8) if self.black else self.frame[y0:y1, x0:x1].copy()

    def obscured_by(self):
        return "Some window" if self.covered else None


class Inp:
    def __init__(self):
        self.sent = []

    def click(self, fx, fy):
        self.sent.append(("click", fx, fy))

    def press(self, key):
        self.sent.append(("press", key))


class FakeGame:
    """The methods framebudget wraps, each doing one fresh() read."""
    lay = LAY

    def __init__(self):
        self.s, self.inp = Screen(), Inp()

    def fresh(self):
        return self.s.grab()

    def panel(self, p):
        return LAY["upg_right"]

    def _read(self, *a, **k):
        return self.fresh()

    cash = cash_stable = lives = round = _read
    panel_open = _open_side = close_panels = _read
    path_costs = path_pips = _upgrade_verdict = _read_pops = _read


def attached(**kw):
    g = FakeGame()
    return g, FB.attach(g, **kw)


class Clock:
    def __init__(self):
        self.t = 100.0

    def time(self):
        return self.t

    def perf_counter(self):
        return time.perf_counter()


def with_clock():
    clock = Clock()
    FB.time = clock
    return clock


def teardown():
    FB.time = time


def same_crops(sparse, regions):
    return all(np.array_equal(crop(sparse, r), crop(FRAME, r)) for r in regions)


def test_sparse_frames_are_bit_identical_for_every_region():
    g, _ = attached()
    for dx in (0.0, 0.23):
        hud = [FB.pixel_box(FRAME.shape, r) for r in FB.hud_regions(LAY)]
        box = hud[0]
        for b in hud[1:]:
            box = FB.union(box, b)
        sparse = FB.sparse_frame(FRAME.shape, box, FRAME[box[0]:box[1], box[2]:box[3]])
        x0, y0, x1, y1 = LAY["cash"]
        regions = [(x0 + dx, y0, x1 + dx, y1), LAY["lives"], LAY["round"], LAY["round_shifted"],
                   (x0 - FB.CASH_LEFT_EXTEND + dx, y0, x1 + dx, y1)]
        assert same_crops(sparse, regions), dx
    got = g.cash()                  # through the wrapper: a sparse frame, same crops
    assert same_crops(got, [LAY["lives"], LAY["round"]])
    assert g.s.boxes == 1 and g.s.full == 0
    for side in ("upg_right", "upg_left"):
        got = g.panel_open(N(), None)
        assert same_crops(got, FB.sell_regions(LAY))
        break
    panel = LAY["upg_right"]
    got = g.path_costs(N())
    assert same_crops(got, panel["cost_rows"])
    got = g.path_pips(N(), 1)
    assert same_crops(got, panel["tier_pips"])
    got = g._upgrade_verdict(N(), 1, None, None, None, 0.0)
    assert same_crops(got, panel["cost_rows"] + panel["tier_pips"] + [panel["pop_line"]])


def test_unwrapped_callers_keep_the_full_grab():
    g, _ = attached()
    f = g.fresh()
    assert g.s.full == 1 and np.array_equal(f, FRAME)


def test_fallbacks_to_the_full_grab():
    for what in ("fail", "covered", "black"):
        g, b = attached()
        setattr(g.s, what, True)
        out = g.cash()
        assert np.array_equal(out, FRAME) and g.s.full == 1, what
        assert b.stats.fallbacks == 1 and b.stats.region == 0


def test_an_input_ends_the_share_and_so_does_age():
    clock = with_clock()
    try:
        g, b = attached()
        a = g.lives()
        assert g.lives() is a and b.stats.shared == 1          # nothing sent, no time passed
        g.inp.click(0.5, 0.5)
        assert g.lives() is not a                              # a click: new grab
        c = g.lives()
        clock.t += FB.SHARE_MAX_AGE + 0.01
        assert g.lives() is not c                              # too old
        assert g.s.boxes == 3
        assert g.inp.sent == [("click", 0.5, 0.5)]             # what is sent is untouched
    finally:
        teardown()


def test_a_wider_box_is_not_served_from_a_narrower_one():
    with_clock()
    try:
        g, b = attached()
        g.lives()                       # HUD strip
        g.path_costs(N())               # panel rows: not covered by the strip
        assert b.stats.shared == 0 and g.s.boxes == 2
    finally:
        teardown()


def test_cash_stable_never_shares():
    with_clock()
    try:
        g, b = attached()
        g.cash_stable()
        g.cash_stable()                 # same instant, no input: still two grabs
        assert b.stats.shared == 0 and g.s.boxes == 2
    finally:
        teardown()


def test_share_without_region_shares_full_frames():
    with_clock()
    try:
        g, b = attached(region=False)
        a = g.lives()
        assert g.cash() is a and g.s.full == 1 and b.stats.shared == 1
    finally:
        teardown()


def test_flags_off_attach_nothing():
    perception.reset()
    g = FakeGame()
    original = g.__dict__.copy()
    assert FB.maybe_attach(g) is None
    assert g.__dict__ == original and not hasattr(g, "frame_stats")
    flags = {"REGION_GRAB"}
    real = perception.flag
    perception.flag = lambda name: name in flags
    try:
        g2 = FakeGame()
        assert FB.maybe_attach(g2) is not None and g2.frame_stats is not None
        assert g2.frame_budget.region and not g2.frame_budget.share
    finally:
        perception.flag = real


def test_self_check_switches_region_mode_off_after_repeated_mismatch():
    with_clock()
    logged = []
    real = perception.append
    perception.append = logged.append
    try:
        g, b = attached(share=False)
        g.s.frame = FRAME
        real_box = g.s.grab_box
        # the region grab shows something else than the full grab (an overlay)
        g.s.grab_box = lambda box: np.full((box[1] - box[0], box[3] - box[2], 3), 7, np.uint8)
        for _ in range(FB.SELF_CHECK_EVERY * FB.SELF_CHECK_FAILS):
            g.lives()
        assert b.stats.region_off and b.stats.check_fails == FB.SELF_CHECK_FAILS
        assert logged and logged[-1]["kind"] == "grab_check" and logged[-1].get("region_off")
        full_before = g.s.full
        out = g.lives()                 # now: full grabs
        assert g.s.full == full_before + 1 and np.array_equal(out, FRAME)
        # a clean grab does not trip it
        g2, b2 = attached(share=False)
        for _ in range(FB.SELF_CHECK_EVERY * 2):
            g2.lives()
        assert b2.stats.checks == 2 and not b2.stats.region_off
    finally:
        perception.append = real
        teardown()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("all tests passed")
