"""Frame budget: fewer, smaller screen grabs for the same values read.

Today every Game.fresh() is a full 1920x1200 PrintWindow (33-52 ms), and one
upgrade makes 12-14 of them (docs/perception_audit.md, section 3) although
most reads look at a few hundred pixels: the HUD strip (cash, lives, round),
the "sell" word of the upgrade panel, its price rows and tier pips.

attach(game) changes nothing in game.py. It shadows a few methods of ONE Game
instance:

  * the reading methods (cash, cash_stable, lives, round, panel_open,
    _open_side, close_panels, path_costs, path_pips, _upgrade_verdict, _read_pops) announce which pixel box
    they will read while they run;
  * Game.fresh, called inside them, then grabs only that box (Screen.grab_box,
    an mss region grab) and returns a SPARSE FRAME: a full-size array of
    zeros with the box's pixels pasted in. The box is computed with the same
    integer arithmetic as vision.crop, so every crop a reader cuts from it is
    bit-identical to the crop of a full frame; no reader needs to know;
  * a frame is reused (FrameShare) by the next read when no input was sent
    since it was grabbed, it is at most SHARE_MAX_AGE old and it covers the
    box asked for. cash_stable never shares: its two-reads-agree test is the
    guard against an OCR blip and must see two observations.

Anything that is not a wrapped read keeps the full grab. Region grabs fall
back to the full grab when mss fails, the game is covered by another window
(Screen.obscured_by), or the box is black. A region grab is the desktop as
composed on screen and PrintWindow is the game's own surface, so every
SELF_CHECK_EVERY-th region grab is compared with a full grab; after
SELF_CHECK_FAILS differences above SELF_CHECK_MAX_DIFF (an overlay lying over
the HUD strip, say) region mode switches itself off for the session.

Switches (flag files, see perception.py): REGION_GRAB and FRAME_SHARE; with
neither present maybe_attach() does nothing. The hook, once, where the Game is
built:    framebudget.maybe_attach(game)
Stats of a game: game.frame_stats.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np

from . import perception

SHARE_MAX_AGE = 0.05            # s; the same as Game.frame()'s default
SELF_CHECK_EVERY = 25           # region grabs between two checks against a full grab
SELF_CHECK_MAX_DIFF = 6.0       # mean absolute pixel difference that counts as a mismatch
SELF_CHECK_FAILS = 3            # mismatches after which region mode is switched off
# the panel's 'sell' word is read from a box this much wider/taller (game._expand)
SELL_PAD = (0.04, 0.025)
# the glyph reader's cash crop starts further left (glyphhud.CASH_LEFT_EXTEND)
CASH_LEFT_EXTEND = 0.012

# wrapped Game methods -> what box they read
HUD_METHODS = ("cash", "cash_stable", "lives", "round")
SELL_METHODS = ("panel_open", "_open_side", "close_panels")
COST_METHODS = ("path_costs",)
PIPS_METHODS = ("path_pips",)
VERDICT_METHODS = ("_upgrade_verdict", "_read_pops")   # one frame feeds path_costs, path_pips (and the pop line)
INPUT_METHODS = ("move", "click", "drag", "scroll", "right_click", "type_text", "press")


def pixel_box(shape, region):
    """(y0, y1, x0, x1) of a region (fractions) in a frame of `shape`, with
    exactly the arithmetic of vision.crop."""
    h, w = shape[:2]
    fx0, fy0, fx1, fy1 = region
    return int(fy0 * h), int(fy1 * h), int(fx0 * w), int(fx1 * w)


def union(a, b):
    """The smallest pixel box holding both (None: nothing)."""
    if a is None:
        return b
    if b is None:
        return a
    return min(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), max(a[3], b[3])


def covers(outer, inner):
    """Does pixel box `outer` hold `inner`?"""
    return (outer[0] <= inner[0] and outer[1] >= inner[1]
            and outer[2] <= inner[2] and outer[3] >= inner[3])


def sparse_frame(shape, box, pixels):
    """A full-size zero frame with `pixels` pasted at pixel box `box`."""
    frame = np.zeros(shape, np.uint8)
    y0, y1, x0, x1 = box
    frame[y0:y1, x0:x1] = pixels
    return frame


def hud_regions(lay):
    """Every region (fractions) the HUD readers cut: cash (with the glyph
    reader's extension, and shifted right by the widest panel shift), lives,
    round, round_shifted."""
    shifts = [lay[s].get("hud_shift", 0.0) for s in ("upg_left", "upg_right") if s in lay]
    far = max(shifts + [0.0])
    x0, y0, x1, y1 = lay["cash"]
    return [(x0 - CASH_LEFT_EXTEND, y0, x1 + far, y1), lay["lives"], lay["round"], lay["round_shifted"]]


def sell_regions(lay):
    """The boxes in which Game reads the panel's "sell" word, both sides."""
    out = []
    for side in ("upg_right", "upg_left"):
        x, y = lay[side]["sell"]
        out.append((x - SELL_PAD[0], y - SELL_PAD[1], x + SELL_PAD[0], y + SELL_PAD[1]))
    return out


@dataclass
class FrameStats:
    """What the frame budget did for one Game."""
    requested: int = 0          # fresh() calls inside wrapped reads
    shared: int = 0             # served from the previous frame
    region: int = 0             # region grabs
    full: int = 0               # full grabs (fallbacks and unwrapped callers' not counted)
    fallbacks: int = 0          # region wanted, full grab done
    checks: int = 0
    check_fails: int = 0
    region_off: bool = False    # switched off by the self-check
    region_ms: float = 0.0
    full_ms: float = 0.0
    log: list = field(default_factory=list)


class FrameBudget:
    """The state of one attached Game: the purpose of the read in progress,
    the shared frame, the input counter and the stats."""

    def __init__(self, game, region=True, share=True):
        self.game = game
        self.region, self.share = region, share
        self.stats = FrameStats()
        self.need = None            # pixel box of the read in progress (None: full frame)
        self.depth = 0              # nesting of wrapped reads
        self.bypass = 0             # inside cash_stable: no sharing
        self.inputs = 0             # input events so far
        self._cached = None         # (frame, box, input count, time)
        self._full_fresh = game.fresh   # the real Game.fresh, bound to the instance
        self._since_check = 0

    # -- the replacement of Game.fresh ------------------------------------------
    def fresh(self):
        """Game.fresh for reads inside wrapped methods: a shared or region
        frame; outside them (or with no known box) the real full grab."""
        game = self.game
        if self.depth == 0 or self.need is None:
            return self._full_fresh()
        self.stats.requested += 1
        now = time.time()
        if self.share and not self.bypass and self._cached:
            frame, box, count, t = self._cached
            if count == self.inputs and now - t <= SHARE_MAX_AGE and covers(box, self.need):
                self.stats.shared += 1
                return frame
        frame, box = self._grab(self.need)
        self._cached = (frame, box, self.inputs, now)
        return frame

    def _grab(self, box):
        """(frame, box held) for the wanted pixel box."""
        screen = self.game.s
        t0 = time.perf_counter()
        if self.region and not self.stats.region_off:
            pixels = self._region_pixels(screen, box)
            if pixels is not None:
                self.stats.region += 1
                self.stats.region_ms += 1000 * (time.perf_counter() - t0)
                shape = (screen.height, screen.width, 3)
                frame = sparse_frame(shape, box, pixels)
                self._self_check(box, pixels)
                return frame, box
            self.stats.fallbacks += 1
        frame = self._full_fresh()
        self.stats.full += 1
        self.stats.full_ms += 1000 * (time.perf_counter() - t0)
        h, w = frame.shape[:2]
        return frame, (0, h, 0, w)

    @staticmethod
    def _region_pixels(screen, box):
        """The box's pixels by region grab, or None when it cannot be trusted
        (grab failed, the game is covered, the box is black)."""
        try:
            if screen.obscured_by() is not None:
                return None
        except Exception:
            return None
        pixels = screen.grab_box(box)
        if pixels is None or not pixels.size or pixels.max() == 0:
            return None
        return pixels

    def _self_check(self, box, pixels):
        """Every SELF_CHECK_EVERY-th region grab: compare with the full grab
        of the same moment; repeated mismatches switch region mode off."""
        self._since_check += 1
        if self._since_check < SELF_CHECK_EVERY:
            return
        self._since_check = 0
        t0 = time.perf_counter()
        full = self._full_fresh()
        full_ms = 1000 * (time.perf_counter() - t0)
        y0, y1, x0, x1 = box
        diff = float(np.abs(full[y0:y1, x0:x1].astype(np.int16) - pixels.astype(np.int16)).mean())
        self.stats.checks += 1
        entry = {"kind": "grab_check", "mean_abs_diff": round(diff, 2),
                 "region_ms": round(self.stats.region_ms / max(1, self.stats.region), 2),
                 "full_ms": round(full_ms, 2), "box": list(box)}
        if diff > SELF_CHECK_MAX_DIFF:
            self.stats.check_fails += 1
            if self.stats.check_fails >= SELF_CHECK_FAILS:
                self.stats.region_off = True
                entry["region_off"] = True
        self.stats.log.append(entry)
        perception.append(entry)

    # -- the wrappers -------------------------------------------------------------
    def reading(self, method, box_of):
        """Wrap Game.<method>: while it runs, fresh() may grab `box_of(args)`
        (a pixel box) only. A read entered inside another one takes its own box for
        its duration (a union of a HUD box and a panel box would be most of the
        screen)."""
        original = getattr(self.game, method)
        budget = self

        def wrapped(*args, **kwargs):
            box = box_of(*args, **kwargs)
            saved = budget.need
            budget.need = box
            budget.depth += 1
            budget.bypass += method == "cash_stable"
            try:
                return original(*args, **kwargs)
            finally:
                budget.bypass -= method == "cash_stable"
                budget.depth -= 1
                budget.need = saved

        setattr(self.game, method, wrapped)

    def counting(self, obj, name):
        """Wrap input method obj.<name> so that every call is counted (a
        shared frame dies at the next input); what it sends is untouched."""
        original = getattr(obj, name)
        budget = self

        def counted(*args, **kwargs):
            budget.inputs += 1
            try:
                return original(*args, **kwargs)
            finally:
                budget.inputs += 1

        setattr(obj, name, counted)


def attach(game, region=True, share=True):
    """Put the frame budget on this Game instance (see the module docstring)
    and return it; game.frame_stats is its FrameStats."""
    budget = FrameBudget(game, region, share)
    shape = lambda: (game.s.height, game.s.width)          # noqa: E731
    lay = game.lay
    hud = [pixel_box(shape(), r) for r in hud_regions(lay)]
    hud_box = hud[0]
    for b in hud[1:]:
        hud_box = union(hud_box, b)
    sell_box = None
    for r in sell_regions(lay):
        sell_box = union(sell_box, pixel_box(shape(), r))
    for name in HUD_METHODS:
        budget.reading(name, lambda *a, _b=hud_box, **k: _b)
    for name in SELL_METHODS:
        budget.reading(name, lambda *a, _b=sell_box, **k: _b)

    def rows(key):
        def box_of(p, *a, **k):
            box = None
            for r in game.panel(p)[key]:
                box = union(box, pixel_box(shape(), r))
            return box
        return box_of
    for name in COST_METHODS:
        budget.reading(name, rows("cost_rows"))
    for name in PIPS_METHODS:
        budget.reading(name, rows("tier_pips"))
    def panel_box(p, *a, **k):
        box = union(rows("cost_rows")(p), rows("tier_pips")(p))
        return union(box, pixel_box(shape(), game.panel(p)["pop_line"]))
    for name in VERDICT_METHODS:
        budget.reading(name, panel_box)
    for name in INPUT_METHODS:
        if hasattr(game.inp, name):
            budget.counting(game.inp, name)
    game.fresh = budget.fresh
    game.frame_stats = budget.stats
    game.frame_budget = budget
    return budget


def maybe_attach(game):
    """attach() when a flag file asks for it (REGION_GRAB: region grabs,
    FRAME_SHARE: shared frames); otherwise nothing is touched. Never raises."""
    try:
        region, share = perception.flag("REGION_GRAB"), perception.flag("FRAME_SHARE")
        if region or share:
            return attach(game, region=region, share=share)
    except Exception:
        pass
    return None
