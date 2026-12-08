"""Drive BTD6's Sandbox as a test bench: the live side of the sandbox lab.

Why this exists
---------------
The damage model (dps_model.py), the line-of-sight and placement grids
(mapgeom.py, placement.py) and the opening plans are all estimates; the only
check so far was a lost one-life game. Sandbox (unlimited cash, no medals,
single player) lets the bot measure instead of guess. docs/sandbox_lab.md has
the experiment catalogue; this module is the machinery under it:

  * SandboxLayout   where the Sandbox panel's controls sit (measured on the
                    stills of 2026-10-21, logs/sandbox.jpg, 1920x1200)
  * ClickGuard / GuardedInput
                    every click and key of a lab run goes through a whitelist
  * Capture         stills and notes of what the lab saw, kept for review
  * panel_visible, BloonPresence, icon checks
                    seeing the Sandbox screen and the bloons on it, from
                    pixels only (tested offline on the stills)
  * UiState         what the first live run learned about the screen
  * SandboxLab      the session: enter a map's Sandbox, place towers, send
                    rounds or custom bloons, watch pop counts, leave

How the Sandbox screen works (read from the stills and from the game's code,
the il2cpp dump under ~/.btd6bot_cache/il2cpp_1204 - BloonMenu)
-------------------------------------------------------------------
On the right a panel replaces the tower shop: SET ROUND field with a green
send button (CheatSpawnRound: sets the round counter to the number typed,
deletes every bloon on the field and starts that round), SPACING and COUNT
fields, three toggles (camo, regrow, fortified), and one button per bloon
type (clicking it sends COUNT of them SPACING apart). Left of the panel are
four red/blue/orange buttons: reset damage, reset ability cooldowns, destroy
all bloons, destroy all monkeys, and a lightning button (Powers: never
clicked here). Cash starts near $20,000,000 and lives at 999,999; a tower
costs what its price says but the cash never runs out. Towers are picked up
with their hotkeys as in a normal game.

Safety (the owner's rules for the lab)
--------------------------------------
Never Esc, never the Store, never Monkey Money, never a password. Inside the
Sandbox screen every click must land in a region of the whitelist
(ClickGuard); menu navigation re-uses the bot's own proven code
(tracklearn._enter_sandbox, Bot.to_main_menu) behind a guard that refuses a
click on anything menus.forbidden() knows. Any screen the lab does not
recognise makes it stop (LabAbort) and walk back to the main menu with the
on-screen buttons.
"""
from __future__ import annotations

import json
import logging
import time
from contextlib import contextmanager
from dataclasses import dataclass, field, asdict
from pathlib import Path

import cv2
import numpy as np

from . import sandbox_queue as Q
from . import towers as T

log = logging.getLogger("sandbox")

ROOT = Path(__file__).resolve().parents[1]
CAPTURE_DIR = ROOT / "logs" / "sandbox_capture"


class LabAbort(RuntimeError):
    """The lab stops: an unrecognised screen, a refused click, a medal game
    that became playable, the SANDBOX_LAB file removed, ..."""


class Blocked(LabAbort):
    """The experiment cannot run on this account now (Sandbox locked on its
    map, an upgrade locked, ...). Not a failure of the lab."""


# ---------------------------------------------------------------------------
# Where the Sandbox panel's controls are
# ---------------------------------------------------------------------------

# Bloon buttons in the panel's grid, row by row (3 columns), as in the still
# logs/sandbox.jpg of 2026-10-21: the two dashed outlines are the Sandbox-only
# Test Bloon and MOAB Test Bloon (999,999 health), then the bloons in the
# order of the game's own bloon list. Ids as in data/bloons.json.
BLOON_GRID = (
    ("test", "moab_test", "red"),
    ("blue", "green", "yellow"),
    ("pink", "white", "black"),
    ("purple", "lead", "zebra"),
    ("rainbow", "ceramic", "moab"),
    ("bfb", "zomg", "ddt"),
    ("bad", None, None),
)


@dataclass(frozen=True)
class SandboxLayout:
    """Control positions as fractions of the game window (16:10).

    Measured by eye on logs/sandbox.jpg (1920x1200, 2026-10-21, Monkey
    Meadow): the round field at pixel (1733, 119), its send button (1848,
    103), the spacing and count fields (1845, 182) and (1845, 243), the
    toggle row at y 315 (x 1692, 1777, 1863), the bloon grid's columns at x
    1695, 1778, 1862 and rows at y 405, 488, 570, 653, 735, 820, 903, the
    side buttons at x 1592 (y 675, 770, 867, 965, 1083). The round field and
    send button agree with tracklearn.SandboxPanel's fallbacks, which have
    run live. The side buttons' order is taken from the game's code (reset
    damage, reset cooldowns, destroy bloons, destroy monkeys, powers) and
    confirmed by probe_ui's first run (stills in logs/sandbox_capture)."""
    round_field: tuple = (0.9026, 0.0992)
    send: tuple = (0.9625, 0.0858)
    spacing_field: tuple = (0.9609, 0.1517)
    count_field: tuple = (0.9609, 0.2025)
    toggles: tuple = (("camo", (0.8813, 0.2625)), ("regrow", (0.9255, 0.2625)),
                      ("fortified", (0.9703, 0.2625)))
    grid_cols: tuple = (0.8828, 0.9260, 0.9698)
    grid_rows: tuple = (0.3375, 0.4067, 0.4750, 0.5442, 0.6125, 0.6833, 0.7525)
    side_x: float = 0.8292
    side_y: tuple = (("reset_damage", 0.5625), ("reset_cooldowns", 0.6417),
                     ("destroy_bloons", 0.7225), ("destroy_monkeys", 0.8042),
                     ("powers", 0.9025))
    panel_box: tuple = (0.855, 0.04, 1.0, 0.84)
    # Once a tower is placed the game swaps the right panel for the tower shop
    # (still logs/sandbox_capture/20261207_172455_002_unrecognised.jpg: a green
    # UPGRADES button on top, the shop under it). The orange/blue button at the
    # panel's foot (1715, 1085 on 1920x1200) switches between the two views.
    upgrades_button: tuple = (0.927, 0.077)
    view_switch: tuple = (0.893, 0.904)
    cell_half: tuple = (0.017, 0.022)        # half width / height of a bloon button
    button_half: tuple = (0.020, 0.028)      # half size of the other buttons
    field_half: tuple = (0.030, 0.020)       # half size of a number field
    # buttons of this panel that a lab run may click (never "powers")
    clickable_side: tuple = ("reset_damage", "reset_cooldowns", "destroy_bloons", "destroy_monkeys")

    def toggle(self, name):
        return dict(self.toggles)[name]

    def side(self, name):
        return (self.side_x, dict(self.side_y)[name])

    def bloon_cell(self, bloon):
        """(x, y) of a bloon's button; KeyError for an id not in the grid."""
        for r, row in enumerate(BLOON_GRID):
            if bloon in row:
                return (self.grid_cols[row.index(bloon)], self.grid_rows[r])
        raise KeyError(f"no Sandbox button for bloon {bloon!r}")

    def bloon_cells(self):
        return {b: self.bloon_cell(b) for row in BLOON_GRID for b in row if b}


LAYOUT = SandboxLayout()


def box(center, half):
    """(x0, y0, x1, y1) around a centre."""
    return (center[0] - half[0], center[1] - half[1], center[0] + half[0], center[1] + half[1])


def inside(region, fx, fy):
    return region[0] <= fx <= region[2] and region[1] <= fy <= region[3]


# ---------------------------------------------------------------------------
# The click whitelist
# ---------------------------------------------------------------------------

def side_strip(sb=LAYOUT):
    """Region of the Sandbox's button column (reset damage ... powers) over the
    map. A tower must not be placed in it: the click would land on a button."""
    ys = [y for _, y in sb.side_y]
    return (sb.side_x - sb.button_half[0], min(ys) - sb.button_half[1],
            sb.side_x + sb.button_half[0], max(ys) + sb.button_half[1])


class ForbiddenInput(LabAbort):
    """An input outside the whitelist was asked for (and not sent)."""


class ClickGuard:
    """The regions a lab run may click, by phase.

    Phase "sandbox" (on the Sandbox screen): only regions of the whitelist -
    the map, the panel's own controls (never Powers), the open tower panel,
    the speed button and the gear. Phase "menu" (entering, leaving,
    recovering - the bot's own navigation code runs then): any click except
    one on a word menus.forbidden() knows (Store, prices, passwords, ...);
    `menu_check(fx, fy)` is that test, supplied by the lab. Phase "off":
    nothing may be clicked."""

    MENU_CLICK_BUDGET = 80      # clicks one menu phase may make before something is wrong

    def __init__(self, lay, sandbox=LAYOUT, menu_check=None):
        """lay: the bot's screen layout (layout.py), for the playfield, the
        upgrade panels and the play button."""
        self.sb = sandbox
        self.phase_name = "off"
        self.menu_check = menu_check or (lambda fx, fy: True)
        self.refused = []            # (phase, fx, fy) of every refusal, for the report
        self._menu_clicks = 0
        self.regions = self._regions(lay, sandbox)
        # The Sandbox's button column (reset damage ... powers) lies over the
        # map. Its allowed buttons are whitelisted regions; the rest of the
        # column, Powers above all, is not the map any more: a click there is
        # refused instead of falling through to "playfield".
        self.side_strip = side_strip(sandbox)

    @staticmethod
    def _regions(lay, sb):
        """name -> region of everything clickable on the Sandbox screen."""
        regions = {"playfield": tuple(lay["playfield"])}
        for side in ("upg_left", "upg_right"):
            regions[side] = tuple(lay[side]["box"])
        regions["view_switch"] = box(sb.view_switch, sb.button_half)
        regions["cancel_place"] = box(lay["cancel_place"], (0.02, 0.03))
        regions["play_button"] = box(lay["play_button"], (0.03, 0.045))
        regions["round_field"] = box(sb.round_field, sb.field_half)
        regions["send"] = box(sb.send, sb.button_half)
        regions["spacing_field"] = box(sb.spacing_field, sb.field_half)
        regions["count_field"] = box(sb.count_field, sb.field_half)
        for name, c in sb.toggles:
            regions[f"toggle_{name}"] = box(c, sb.button_half)
        for bloon, c in sb.bloon_cells().items():
            regions[f"bloon_{bloon}"] = box(c, sb.cell_half)
        for name in sb.clickable_side:
            regions[f"side_{name}"] = box(sb.side(name), sb.button_half)
        return regions

    @contextmanager
    def phase(self, name):
        old = self.phase_name
        self.phase_name = name
        self._menu_clicks = 0
        try:
            yield self
        finally:
            self.phase_name = old

    def where(self, fx, fy):
        """Name of the whitelist region a point is in, or None. The map comes
        last: the panels and buttons that overlap it win."""
        for name, r in self.regions.items():
            if name != "playfield" and inside(r, fx, fy):
                return name
        if inside(self.side_strip, fx, fy):
            return None
        return "playfield" if inside(self.regions["playfield"], fx, fy) else None

    def reachable(self, fx, fy):
        """True when a sandbox-phase click here would be allowed (cells the
        lab picks for towers must pass this)."""
        return self.where(fx, fy) is not None

    def check_click(self, fx, fy):
        """Raise ForbiddenInput unless a click here is allowed now."""
        if self.phase_name == "sandbox":
            if self.where(fx, fy) is None:
                self._refuse(fx, fy, "outside the whitelist")
        elif self.phase_name == "menu":
            self._menu_clicks += 1
            if self._menu_clicks > self.MENU_CLICK_BUDGET:
                self._refuse(fx, fy, "menu click budget used up")
            if not self.menu_check(fx, fy):
                self._refuse(fx, fy, "a forbidden word is there")
        else:
            self._refuse(fx, fy, "no phase is active")

    def _refuse(self, fx, fy, why):
        self.refused.append((self.phase_name, round(fx, 3), round(fy, 3)))
        raise ForbiddenInput(f"click at ({fx:.3f}, {fy:.3f}) refused in phase {self.phase_name}: {why}")

    # keys the lab may press: digits and backspace (number fields), the
    # towers' hotkeys and the hero's, the three upgrade hotkeys
    @staticmethod
    def allowed_keys():
        keys = {str(d) for d in range(10)} | {"backspace", T.HERO_HOTKEY, *T.UPGRADE_HOTKEYS}
        keys |= {t["hotkey"] for t in T.TOWERS.values() if t.get("hotkey")}
        return keys

    def check_key(self, key):
        parts = key.split("+") if len(key) > 1 else [key]
        if any(p.lower() in ("esc", "escape") for p in parts):
            raise ForbiddenInput("Esc is never sent")
        if self.phase_name == "off" or any(p not in self.allowed_keys() for p in parts):
            raise ForbiddenInput(f"key {key!r} is not on the lab's whitelist")


class GuardedInput:
    """The bot's Input with every click and key checked by a ClickGuard.

    Anything not defined here (screen, delay, move, ...) is the inner
    Input's own. Dragging is refused (the lab never needs it); scrolling only
    in the menu phase (the map carousel)."""

    def __init__(self, inner, guard):
        self._inner = inner
        self.guard = guard

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def click(self, fx, fy, hold=0.07):
        self.guard.check_click(fx, fy)
        return self._inner.click(fx, fy, hold)

    def right_click(self, fx, fy):
        self.guard.check_click(fx, fy)
        return self._inner.right_click(fx, fy)

    def drag(self, *a, **k):
        raise ForbiddenInput("the lab never drags")

    def scroll(self, clicks, fx=0.5, fy=0.5):
        if self.guard.phase_name != "menu":
            raise ForbiddenInput("scrolling outside the menu phase")
        return self._inner.scroll(clicks, fx, fy)

    def press(self, key, hold=0.05):
        self.guard.check_key(key)
        return self._inner.press(key, hold)

    def type_text(self, text):
        """Digits on the Sandbox screen (round, count, spacing fields); in the
        menu phase only a map name (letters, spaces, an apostrophe), which
        `Bot.open_map` types into the map search box. Anything else is refused.
        The first live run (2026-12-07) aborted here on 'Monkey Meadow'."""
        text = str(text)
        if self.guard.phase_name == "sandbox":
            allowed = text.isdigit()
        elif self.guard.phase_name == "menu":
            allowed = (0 < len(text) <= 40 and text.replace(" ", "").replace("'", "").isalpha())
        else:
            allowed = False
        if not allowed:
            raise ForbiddenInput(f"typing {text!r} is not allowed here")
        return self._inner.type_text(text)


# ---------------------------------------------------------------------------
# Stills and notes
# ---------------------------------------------------------------------------

class Capture:
    """Keeps stills and notes of a lab run in logs/sandbox_capture/ for
    review (the folder is not committed; the newest `keep` stills stay).

    The lab cannot learn every screen offline, so on the first live runs it
    logs a still at every step; the owner (or a developer session) looks at
    them and fixes the layout constants if a click missed."""

    def __init__(self, folder=None, keep=400, clock=time.time):
        self.folder = Path(folder or CAPTURE_DIR)
        self.keep = keep
        self.clock = clock
        self.made = []               # file names of this run's stills

    def still(self, frame, label):
        """Save a frame as <stamp>_<label>.jpg; returns the file name, or
        None when the frame is missing or the disk refuses."""
        if frame is None:
            return None
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in str(label))[:60]
            name = f"{time.strftime('%Y%m%d_%H%M%S', time.localtime(self.clock()))}_{len(self.made):03d}_{safe}.jpg"
            cv2.imwrite(str(self.folder / name), frame, [cv2.IMWRITE_JPEG_QUALITY, 82])
            self.made.append(name)
            self._prune()
            return name
        except OSError:
            return None

    def note(self, **fields):
        """Append one JSON line to notes.jsonl (what the lab did and saw)."""
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with (self.folder / "notes.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps({"t": round(self.clock(), 2), **fields}, default=str) + "\n")
        except OSError:
            pass

    def _prune(self):
        files = sorted(self.folder.glob("*.jpg"))
        for old in files[:-self.keep]:
            try:
                old.unlink()
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Seeing the Sandbox screen and its bloons (pixels only)
# ---------------------------------------------------------------------------

def _hsv(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2HSV)


def _crop(frame, region):
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = region
    return frame[max(0, int(y0 * h)):int(y1 * h) + 1, max(0, int(x0 * w)):int(x1 * w) + 1]


def green_share(img):
    """Share of bright green (a send button) in a BGR crop."""
    if img.size == 0:
        return 0.0
    m = cv2.inRange(_hsv(img), (40, 140, 140), (85, 255, 255))
    return float(np.count_nonzero(m)) / m.size


def panel_blue_share(img):
    """Share of the panel's blue in a BGR crop."""
    if img.size == 0:
        return 0.0
    m = cv2.inRange(_hsv(img), (100, 60, 120), (125, 255, 255))
    return float(np.count_nonzero(m)) / m.size


def panel_visible(frame, layout=LAYOUT):
    """True when the Sandbox panel is on screen: the green send button next
    to a blue panel, with the SPACING and COUNT fields under it. (A normal
    game's right side is the tower shop: no green button at that height.)"""
    send = green_share(_crop(frame, box(layout.send, (0.020, 0.026))))
    blue = panel_blue_share(_crop(frame, (0.86, 0.13, 0.995, 0.25)))
    return send > 0.30 and blue > 0.30


def tower_panel_visible(frame, layout=LAYOUT):
    """True when the right panel shows the tower shop instead of the Sandbox
    panel: a green UPGRADES button on top and no blue Sandbox panel under it
    (the SET ROUND / SPACING / COUNT block)."""
    up = green_share(_crop(frame, box(layout.upgrades_button, (0.040, 0.022))))
    blue = panel_blue_share(_crop(frame, (0.86, 0.13, 0.995, 0.25)))
    return up > 0.30 and blue < 0.15


def icon_hue(frame, centre, half=(0.008, 0.011)):
    """The dominant hue (OpenCV 0-180) of a button's icon, or None when the
    icon has no clear colour (white, black, grey, dashed outline). Only the
    middle of the balloon is looked at: a wider crop takes in the button's
    own blue background (hue ~107) and the balloon's shading (measured on
    logs/sandbox2.jpg, 2026-10-21: red 180, blue 102, green 40, yellow 25,
    pink 177 at this size; red read 170 at twice the size)."""
    hsv = _hsv(_crop(frame, box(centre, half)))
    vivid = (hsv[..., 1] > 110) & (hsv[..., 2] > 110)
    if vivid.sum() < 25:
        return None
    # circular median: red wraps around 0/180
    h = hsv[..., 0][vivid].astype(np.float32)
    angles = h * (2 * np.pi / 180.0)
    return float((np.arctan2(np.sin(angles).mean(), np.cos(angles).mean()) * 180.0 / (2 * np.pi)) % 180)


HUE_TOLERANCE = 8      # an icon's shading shifts its hue a few steps from the field bloon's range


def hue_in(hue, ranges, tol=HUE_TOLERANCE):
    """Is a hue (0-180, circular) within `tol` of any [lo, hi] range?"""
    if hue is None:
        return False
    for lo, hi in ranges:
        if lo - tol <= hue <= hi + tol or lo - tol <= hue - 180 <= hi + tol or lo - tol <= hue + 180 <= hi + tol:
            return True
    return False


def check_bloon_grid(frame, bloons_data, layout=LAYOUT):
    """{bloon id: True/False/None}: does each bloon button show the colour
    data/bloons.json gives that bloon? None for bloons without a clear hue
    (white, black, lead, the patterned ones). A False answer means the grid
    constants are off for this screen; the lab then sends only whole rounds
    (probe_ui records it)."""
    out = {}
    for bloon, centre in layout.bloon_cells().items():
        data = bloons_data.get(bloon) or {}
        ranges = data.get("hue")
        if not ranges or not data.get("bright"):
            out[bloon] = None
            continue
        hue = icon_hue(frame, centre)
        out[bloon] = None if hue is None else hue_in(hue, ranges)
    return out


class BloonPresence:
    """Are there bloons on the field? From pixels: colours that were not in
    a baseline frame of the empty field, in the bloons' own hues.

    Used to time a stream (seconds from the send to the last bloon gone)
    and to see when a round has cleared. Works on frames shrunk to
    `width` px; the HUD, the round counter and the Sandbox panel are
    masked out (they change by themselves)."""

    WIDTH = 480
    MASKED = ((0.0, 0.0, 0.36, 0.13), (0.68, 0.0, 1.0, 0.13), (0.855, 0.0, 1.0, 1.0),
              (0.80, 0.55, 0.86, 1.0), (0.0, 0.955, 1.0, 1.0))
    DIFF = 60              # BGR distance from the baseline that counts as "new"
    MIN_PIXELS = 30        # new bloon-coloured pixels (at WIDTH) that make a bloon

    def __init__(self, bloons_data=None, width=WIDTH):
        self.data = bloons_data or {}
        self.width = width
        self.base = None

    def _small(self, frame):
        h, w = frame.shape[:2]
        return cv2.resize(frame, (self.width, int(self.width * h / w)), interpolation=cv2.INTER_AREA)

    def _masks(self, shape):
        h, w = shape[:2]
        keep = np.ones((h, w), bool)
        for x0, y0, x1, y1 in self.MASKED:
            keep[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)] = False
        return keep

    def set_baseline(self, frame):
        """The empty field (no bloons): later frames are compared to it."""
        self.base = cv2.GaussianBlur(self._small(frame), (3, 3), 0).astype(np.int16)

    def score(self, frame, bloon=None):
        """Number of new, vivid pixels in `bloon`'s hue ranges (any bloon
        colour when None). 0 without a baseline."""
        if self.base is None:
            return 0
        small = cv2.GaussianBlur(self._small(frame), (3, 3), 0)
        diff = np.abs(small.astype(np.int16) - self.base).sum(axis=2) > self.DIFF
        hsv = _hsv(small)
        vivid = (hsv[..., 1] > 90) & (hsv[..., 2] > 90)
        mask = diff & vivid & self._masks(small.shape)
        ranges = self._ranges(bloon)
        if ranges:
            hue = hsv[..., 0]
            in_hue = np.zeros(hue.shape, bool)
            for lo, hi in ranges:
                in_hue |= (hue >= lo) & (hue <= hi)
            mask &= in_hue
        return int(np.count_nonzero(mask))

    def _ranges(self, bloon):
        if bloon is None:
            return None
        return (self.data.get(bloon) or {}).get("hue")

    def present(self, frame, bloon=None):
        return self.score(frame, bloon) >= self.MIN_PIXELS


# ---------------------------------------------------------------------------
# What the first live run learns
# ---------------------------------------------------------------------------

@dataclass
class UiState:
    """What probe_ui found out about this game's Sandbox screen. Saved in
    data/sandbox/ui_state.json with the version stamp it was learned on;
    every other procedure reads it (and refuses to start without it when it
    needs a fact it holds). Unknown facts stay None."""
    game: dict = field(default_factory=dict)
    probed_at: float = 0.0
    grid_ok: bool | None = None            # the bloon buttons show the expected colours
    spacing_unit_s: float | None = None    # seconds one unit of the SPACING field lasts
    round_bonus_paid: bool | None = None   # a sent round pays its end-of-round cash
    pop_line_readable: bool | None = None  # the tower panel's pop count is read
    cash_readable: bool | None = None      # the cash text parses at $20,000,000
    lives_readable: bool | None = None     # the lives text changes visibly on a leak
    locked_tiers: dict = field(default_factory=dict)   # kind -> lowest tier index still locked
    hero_level_settable: bool | None = None
    reset_damage_works: bool | None = None  # the pop line drops to 0 after the button
    notes: list = field(default_factory=list)

    def save(self, path=None):
        path = Path(path or Q.UI_STATE_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path=None):
        try:
            raw = json.loads(Path(path or Q.UI_STATE_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        known = {k: v for k, v in raw.items() if k in cls.__dataclass_fields__}
        return cls(**known)

    def current(self, stamp=None):
        """True when this was learned on the game version now installed."""
        stamp = stamp or Q.game_version_stamp()
        return bool(self.probed_at) and Q.stamp_key(self.game) == Q.stamp_key(stamp)


# ---------------------------------------------------------------------------
# The live session
# ---------------------------------------------------------------------------

CLEAR_QUIET_S = 1.5        # no bloon seen this long = the field is clear
SETTLE_S = 0.35


class SandboxLab:
    """One Sandbox session on one map.

    Usage (what sandbox_procedures.run_experiment does):

        lab = SandboxLab(bot, capture=Capture(), should_stop=...)
        with lab.session("Monkey Meadow") as g:
            p = lab.place("s1", "sniper", (0.3, 0.7))
            lab.send_bloons("red", 40, spacing=6)
            watch = lab.watch(timeout_s=90, focus=p)

    Everything the lab clicks goes through the guard; when the screen is not
    the Sandbox screen the lab raises LabAbort instead of clicking."""

    def __init__(self, bot, capture=None, should_stop=None, ui=None, clock=time.time, bloons_data=None):
        self.bot = bot
        self.cap = capture or Capture()
        self.should_stop = should_stop or (lambda: False)
        self.ui = ui or UiState.load()
        self.clock = clock
        self.sb = LAYOUT
        self.guard = ClickGuard(bot.lay, sandbox=self.sb, menu_check=self._menu_ok)
        self.inp = GuardedInput(bot.inp, self.guard)
        self.g = None                    # the Game, once in the Sandbox
        self.map_name = None
        self.difficulty = None
        self.flags = []                  # things the report must show
        self.toggles = {"camo": False, "regrow": False, "fortified": False}   # assumed all off at entry
        self.speed = None                # "fast" / "1x" once set
        if bloons_data is None:
            from . import tracklearn
            bloons_data = tracklearn._load("bloons.json")["bloons"]
        self.presence = BloonPresence(bloons_data)
        self.bloons_data = bloons_data

    # -- guard plumbing --------------------------------------------------------
    def _menu_ok(self, fx, fy):
        """Menu phase: a click may not land on a word the bot treats as
        forbidden (Store, prices, passwords, ...)."""
        from .menus import forbidden
        for w in getattr(self.bot.menus, "words", []) or []:
            if abs(w.x - fx) < 0.06 and abs(w.y - fy) < 0.035 and forbidden(w.text):
                return False
        return True

    @contextmanager
    def _wired(self):
        """The bot and its menus click through the guard while the lab runs."""
        old = (self.bot.inp, self.bot.menus.inp)
        self.bot.inp = self.bot.menus.inp = self.inp
        try:
            yield
        finally:
            self.bot.inp, self.bot.menus.inp = old

    def flag(self, text):
        if text not in self.flags:
            self.flags.append(text)
            log.warning("sandbox lab: %s", text)

    def check(self, why=""):
        """Raise LabAbort when the lab must stop now."""
        if self.should_stop():
            raise LabAbort(f"stop requested {why}".strip())

    # -- session ---------------------------------------------------------------
    @contextmanager
    def session(self, map_name, difficulty=None):
        """Main menu -> the map's Sandbox -> (use it) -> main menu.

        Raises Blocked when no Sandbox is unlocked on the map, LabAbort when
        the screens do not go as expected (after walking back to the main
        menu through its buttons)."""
        with self._wired():
            try:
                self._enter(map_name, difficulty)
                # The whitelist for the Sandbox screen is only in force inside
                # this phase (first live run 2026-12-07: without it every click
                # on the panel was refused as "no phase is active").
                with self.guard.phase("sandbox"):
                    yield self.g
            except Exception:
                self.cap.still(self._grab(), "abort")
                raise
            finally:
                self._leave()

    def _grab(self):
        try:
            return self.bot.s.grab()
        except Exception:
            return None

    def _enter(self, map_name, difficulty):
        from . import tracklearn as TL
        from .game import Game
        diff = difficulty or TL.sandbox_difficulty(self.bot.account, map_name)
        if diff is None:
            raise Blocked(f"no Sandbox is unlocked on {map_name}")
        self.map_name, self.difficulty = map_name, diff
        with self.guard.phase("menu"):
            if not self.bot.to_main_menu():
                raise LabAbort("cannot reach the main menu to start")
            ok = TL._enter_sandbox(self.bot, map_name, diff)
        if not ok:
            raise LabAbort(f"could not open the Sandbox on {map_name} ({diff})")
        self._dismiss_intro()
        self.g = Game(self.bot.s, self.inp, self.bot.lay, difficulty=diff,
                      hero=self.bot.account_selected_hero())
        TL._wait_still(self.g)
        frame = self.g.fresh()
        self.cap.still(frame, f"entered_{map_name}_{diff}")
        if not panel_visible(frame, self.sb):
            raise LabAbort("the Sandbox panel is not on screen after entering")
        self.presence.set_baseline(frame)
        self.speed = None
        self.toggles = dict.fromkeys(self.toggles, False)
        self.cap.note(event="entered", map=map_name, difficulty=diff)

    def _dismiss_intro(self):
        """Click OK on the "SANDBOX MODE" intro popup if it is still up.
        `tracklearn._enter_sandbox` can return as soon as the HUD is lit,
        which happens behind the popup (first live run 2026-12-07, still
        `entered_Monkey_Meadow_easy`: the popup was open)."""
        with self.guard.phase("menu"):
            for _ in range(6):
                time.sleep(0.8)
                self.bot.menus.read()
                if not self.bot.menus.has("sandboxmode"):
                    return
                self.bot.menus.click_word("ok")

    def _leave(self):
        from . import tracklearn as TL
        if self.g is None:
            # entering failed half way: some menu is up. Walk back by buttons.
            try:
                with self.guard.phase("menu"):
                    self.bot.to_main_menu()
            except Exception:
                log.exception("sandbox lab: could not walk back to the main menu")
            return
        try:
            with self.guard.phase("menu"):
                TL._leave(self.bot, self.g)
                if self.bot.menus.identify() != "main_menu" and not self.bot.to_main_menu():
                    log.error("sandbox lab: could not get back to the main menu")
        except Exception:
            log.exception("sandbox lab: leaving the Sandbox failed")
        finally:
            self.g = None

    def screen_ok(self):
        """The Sandbox screen is up (HUD lit, the Sandbox panel or, with a
        tower placed, the tower shop on the right)."""
        f = self.g.fresh()
        return self.g.in_game(f) and (panel_visible(f, self.sb) or tower_panel_visible(f, self.sb))

    def bloon_view(self):
        """Make the right panel the Sandbox's bloon panel (round field, send
        button, grid). Placing a tower swaps it for the tower shop; the view
        button at the panel's foot swaps it back. LabAbort if it stays away."""
        self.require_screen()
        f = self.g.fresh()
        if panel_visible(f, self.sb):
            return
        self.g.close_panels()
        for _ in range(3):
            self._click(self.sb.view_switch)
            time.sleep(0.6)
            if panel_visible(self.g.fresh(), self.sb):
                return
        self.cap.still(self.g.fresh(), "no_bloon_panel")
        raise LabAbort("could not bring back the Sandbox bloon panel")

    def require_screen(self):
        """Raise LabAbort when the screen is not the Sandbox's. A popup the
        bot knows is closed once; anything else ends the run."""
        if self.screen_ok():
            return
        time.sleep(0.6)
        if self.screen_ok():
            return
        self.cap.still(self.g.fresh(), "unrecognised")
        with self.guard.phase("menu"):
            st = self.bot.menus.identify()
            if st not in ("main_menu", "unknown", "in_game") and self.bot.menus.dismiss_popup():
                time.sleep(0.8)
                if self.screen_ok():
                    return
        raise LabAbort("the Sandbox screen is gone")

    # -- the panel -------------------------------------------------------------
    def _click(self, centre):
        self.inp.click(*centre)

    def type_into(self, field_centre, value):
        """Click a number field, clear it and type a whole number."""
        self.bloon_view()
        self._click(field_centre)
        time.sleep(0.25)
        for _ in range(5):
            self.inp.press("backspace")
        self.inp.type_text(str(int(value)))
        time.sleep(0.2)

    def send_round(self, rnd):
        """SET ROUND = rnd and send: the game clears the field and starts
        round `rnd` (its own bloons, its own timing)."""
        self.check("before sending a round")
        self.type_into(self.sb.round_field, rnd)
        self.bloon_view()
        self._click(self.sb.send)
        time.sleep(0.4)
        self.cap.note(event="send_round", round=rnd)

    def set_toggle(self, name, want):
        """camo / regrow / fortified on or off (tracked from the clicks; the
        panel starts with all three off)."""
        if self.toggles[name] != want:
            self.bloon_view()
            self._click(self.sb.toggle(name))
            self.toggles[name] = want
            time.sleep(0.2)

    def send_bloons(self, bloon, count, spacing, camo=False, regrow=False, fortified=False):
        """COUNT bloons of one type, SPACING apart (units: ui.spacing_unit_s
        seconds; tenths of a second until probe_ui measures it), in a stream
        that does not clear the field (unlike a round)."""
        self.check("before sending bloons")
        for name, want in (("camo", camo), ("regrow", regrow), ("fortified", fortified)):
            self.set_toggle(name, want)
        self.type_into(self.sb.spacing_field, spacing)
        self.type_into(self.sb.count_field, count)
        self.bloon_view()
        self._click(self.sb.bloon_cell(bloon))
        time.sleep(0.3)
        self.cap.note(event="send_bloons", bloon=bloon, count=count, spacing=spacing,
                      camo=camo, regrow=regrow, fortified=fortified)

    def spacing_seconds(self, spacing):
        """Seconds between bloons for a SPACING value."""
        return spacing * (self.ui.spacing_unit_s or 0.1)

    def side_button(self, name):
        """Click one of the left-hand buttons (reset_damage, destroy_bloons,
        ...); only the whitelisted ones can be."""
        self.bloon_view()
        self._click(self.sb.side(name))
        time.sleep(0.5)
        self.cap.note(event="side_button", name=name)

    def destroy_bloons(self):
        self.side_button("destroy_bloons")

    def destroy_monkeys(self):
        self.side_button("destroy_monkeys")
        if self.g is not None:
            self.g.towers.clear()
            self.g.hold_panel = None

    def set_speed(self, fast):
        """1x (fast=False) or 2x: the speed button toggles in Sandbox."""
        want = "play_fast" if fast else "play_run"
        for _ in range(3):
            state = self.g.button_state()
            if state == want or (not fast and state == "play_idle"):
                break
            self._click(self.bot.lay["play_button"])
            time.sleep(0.5)
        self.speed = "fast" if fast else "1x"
        return self.g.button_state()

    @property
    def speed_factor(self):
        """Game seconds per wall second (2 at fast-forward)."""
        return 2.0 if self.speed == "fast" else 1.0

    # -- towers ----------------------------------------------------------------
    def place(self, tid, kind, at, tiers=None, target=None):
        """Place a tower at (fx, fy) by clicking there (no probe: the game's
        own answer is the measurement), upgrade it to `tiers` and set its
        targeting. Returns the Placed tower, or None when the game refused
        the spot (flagged)."""
        self.check(f"before placing {tid}")
        self.require_screen()
        p = self.g.place(tid, kind, at[0], at[1], check_valid=False)
        if p is None:
            self.flag(f"{kind} refused at ({at[0]:.3f}, {at[1]:.3f}): {self.g.fail_reason}")
            self.cap.still(self.g.fresh(), f"refused_{kind}")
            return None
        if tiers and any(tiers):
            self.upgrade_to(p, tiers)
        if target:
            if not self.g.target(p, target):
                self.flag(f"{tid}: targeting {target!r} could not be set")
        self.cap.note(event="placed", tid=tid, kind=kind, at=at, tiers=list(p.tiers))
        return p

    def upgrade_to(self, p, tiers):
        """Raise a tower to a crosspath one tier at a time, never spending
        tower XP (an XP-locked tier is recorded and the climb stops).
        True when every tier was reached."""
        for path in (1, 2, 3):
            want = int(tiers[path - 1])
            while p.tiers[path - 1] < want:
                before = list(p.tiers)
                if self.g.upgrade(p, path, allow_xp_unlock=False):
                    continue
                reason = self.g.fail_reason
                self.flag(f"{p.kind} {before} -> tier {path}.{p.tiers[path - 1] + 1} failed: {reason}")
                if reason == "xp":
                    lock = self.ui.locked_tiers.get(p.kind)
                    tier = p.tiers[path - 1] + 1
                    self.ui.locked_tiers[p.kind] = min(tier, lock) if lock else tier
                self.cap.still(self.g.fresh(), f"upgrade_failed_{p.kind}")
                return False
        return True

    def pops(self, p):
        """The tower's pop count from its panel (None when unreadable)."""
        self.require_screen()
        p.pops = None
        if not self.g.select(p):
            self.flag(f"{p.tid} could not be selected to read its pops")
            return None
        value = p.pops
        self.g.deselect(p)
        return value

    def read_open_pops(self, p, frame=None):
        """The pop count on p's panel, which must already be open (no click:
        used in a loop while a stream runs). None when it cannot be read."""
        from .vision import crop
        from .hud import rec_text
        from .popcount import read_pop_count
        frame = frame if frame is not None else self.g.fresh()
        value, _ = read_pop_count(crop(frame, self.g.panel(p)["pop_line"]), rec_text)
        return value

    # -- watching a send -------------------------------------------------------
    def watch(self, timeout_s, focus=None, bloon=None, min_s=0.0, sample_s=SETTLE_S, quiet_s=CLEAR_QUIET_S):
        """Watch the field after a send until it is clear (no bloon seen for
        `quiet_s`, and at least `min_s` passed) or `timeout_s` ran out.

        focus: a placed tower whose panel is opened first and then read in
        the loop (the pop count over time). Returns
          {"t_first_seen", "t_clear", "timed_out", "series": [(t, pops)], "speed": ..,
           "presence": [(t, score)]}
        with times in wall seconds from the call (game seconds = wall x
        speed_factor)."""
        t0 = self.clock()
        series, seen = [], []
        first_seen = None
        last_seen = None
        if focus is not None and not self.g.select(focus):
            self.flag(f"{focus.tid} could not be selected for the pop series")
            focus = None
        try:
            while True:
                self.check("while watching")
                now = self.clock() - t0
                f = self.g.fresh()
                if not self.g.in_game(f):
                    self.require_screen()
                    continue
                score = self.presence.score(f, bloon)
                seen.append((round(now, 2), score))
                if score >= BloonPresence.MIN_PIXELS:
                    first_seen = now if first_seen is None else first_seen
                    last_seen = now
                if focus is not None:
                    series.append((round(now, 2), self.read_open_pops(focus, f)))
                quiet = now - (last_seen if last_seen is not None else min_s)
                if now >= min_s and first_seen is not None and quiet >= quiet_s:
                    return self._watched(first_seen, last_seen, False, series, seen)
                if now >= timeout_s:
                    return self._watched(first_seen, last_seen, True, series, seen)
                time.sleep(sample_s)
        finally:
            if focus is not None:
                self.g.deselect(focus)

    def _watched(self, first_seen, last_seen, timed_out, series, seen):
        return {"t_first_seen": first_seen, "t_last_seen": last_seen, "timed_out": timed_out,
                "series": series, "presence": seen, "speed": self.speed_factor}

    def cash(self):
        """Cash on the HUD (None when unreadable)."""
        return self.g.cash_stable()

    # -- placement tests -------------------------------------------------------
    def probe_cells(self, kind, cells):
        """Hover a held `kind` over each cell centre and ask the game's red
        range circle (Game.probe) whether the spot is legal: {cell: bool}.
        The tower is picked up once and never dropped on the map. {} when it
        cannot be picked up (flagged)."""
        g = self.g
        self.require_screen()
        g.close_panels()
        g.cancel_hold()
        baseline = g.fresh()
        if not g.hold(kind):
            self.flag(f"{kind} could not be picked up for the placement probe")
            return {}
        out = {}
        try:
            for i, (fx, fy) in enumerate(cells):
                if i % 25 == 0:
                    self.check("while probing")
                    self.require_screen()
                out[(fx, fy)] = bool(g.probe(fx, fy, baseline))
        finally:
            g.cancel_hold()
        return out

    def click_test(self, kind, at):
        """Place a `kind` by clicking at `at`: True when the game took it
        (the tower is sold again at once), False when it refused the spot,
        None when the test could not be made (cannot pick it up, ...)."""
        self.check("before a placement click")
        self.require_screen()
        g = self.g
        p = g.place("probe", kind, at[0], at[1], check_valid=False)
        if p is None:
            return False if g.fail_reason == "spot" else None
        if not g.sell(p):
            self.destroy_monkeys()
        g.towers.pop("probe", None)
        return True


# ---------------------------------------------------------------------------
# The idle hook's adapter
# ---------------------------------------------------------------------------

MEDAL_POLL_S = 120          # how often a running experiment asks whether a medal game became playable
EXPERIMENT_SLACK = 2.5      # a run is stopped after est_minutes x this


class LabAdapter:
    """What sandbox_queue.run_idle needs from the live bot.

    medal_playable()  the planner has a game to play (Bot.next_plan() is not
                      None): the lab never starts then and steps aside at
                      once when it becomes true during a run (polled every
                      MEDAL_POLL_S);
    runnable(exp)     the Sandbox of the experiment's map is unlocked on this
                      account, and (but for probe_ui) probe_ui has run on
                      this game version;
    run(exp)          one experiment, with the stop conditions above plus the
                      SANDBOX_LAB file (removing it stops the lab) and a
                      time limit of est_minutes x EXPERIMENT_SLACK."""

    def __init__(self, bot, clock=time.time):
        self.bot = bot
        self.clock = clock
        self._ui = None

    def ui(self):
        if self._ui is None:
            self._ui = UiState.load()
        return self._ui

    def medal_playable(self):
        try:
            return self.bot.next_plan() is not None
        except Exception:
            log.exception("sandbox lab: could not ask the planner - assuming a game is playable")
            return True

    def stale(self, exp):
        """probe_ui's facts belong to one game version: after an update the
        entry runs again (and everything else waits for it, see runnable)."""
        return exp.kind == "probe_ui" and not self.ui().current(Q.game_version_stamp())

    def runnable(self, exp):
        from . import tracklearn as TL
        stamp = Q.game_version_stamp()
        if exp.kind != "probe_ui" and not self.ui().current(stamp):
            return False
        name = exp.map_name
        if not name and exp.kind == "opening":
            from .strategy import load_all
            strat = load_all().get(exp.params.get("strategy")) or {}
            name = strat.get("map")
        return bool(name) and TL.sandbox_difficulty(self.bot.account, name) is not None

    def run(self, exp):
        from . import sandbox_procedures as SP
        started = self.clock()
        limit = started + exp.est_minutes * 60 * EXPERIMENT_SLACK
        polled = [started]

        def should_stop():
            now = self.clock()
            if not Q.enabled():
                return True
            if now > limit:
                log.warning("sandbox lab: %s ran over its time limit", exp.id)
                return True
            if now - polled[0] >= MEDAL_POLL_S:
                polled[0] = now
                if self.medal_playable():
                    return True
            return False

        cap = Capture()
        outcome, measurements, flags, stills = SP.run_experiment(self.bot, exp, capture=cap, should_stop=should_stop)
        self._ui = None                 # probe_ui may have rewritten it
        return outcome, measurements, flags, stills
