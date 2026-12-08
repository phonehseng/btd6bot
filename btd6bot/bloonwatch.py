"""How far along the track do the bloons get? Observed on screen, not modelled.

In ideal conditions bloons die soon after they enter; a defence whose bloons
reach 90% of the route is one leak away from a lost CHIMPS game (one life),
long before the lives counter shows anything. This module watches for that.

How a look works:
  * After the setup, before round 1 starts, the empty play field is learned
    for about a second and a half (EMPTY_FRAMES looks): per pixel, the range
    of colours it shows on its own (animated water included).
  * During a round, bloon-sized blobs (MIN_BLOB) of colours the empty map
    never showed, lying on a bloon route, are bloons.
  * Their position on the route - from the game's own path data
    (dps_model.Track) - says how far they got: 0 entrance .. 1 exit. Where two
    routes cross the same ground (Balance, Adora's Temple) the lowest
    progress counts, so the depth is never overstated.
  * A look's depth is the deepest blob that was also there, nearly as deep,
    one look earlier: a one-frame flicker is not a bloon.

Not bloons, and masked out:
  * anything that stays put for STICK_S (a tower bought after the setup),
  * spots that light up often (decorations, splashes): FLICKER_MAX,
  * the towers' own footprints and attack animations (TOWER_R),
  * looks with an upgrade panel open (most of its box differs from the
    empty map),
  * the HUD numbers (lives, cash, round) and the strip under the bot's
    status overlay at the top of the screen.

Known misreading (2026-12-07, tools/bloonwatch_replay.py): the lane-marker
chevrons the game draws at a lane's entrance (green) and exit (red/orange)
between rounds move like a small stream of bloons and are not in the empty
map learned at setup (the lane of the NEXT round shows them, or they pulse), so
they read as bloons at the route's ends: on Water Park the watch read
0.85-0.97 for twenty seconds on an empty track after round 6, and the loss
cases of Water Park, Encrypted and Another Brick (and Encrypted's Impoppable
win) quote "97-100% along the route" for rounds whose bloons were popped well
inside the map. A tower's animated sprite beside the route reads as a bloon too
(0.62 on the Water Park centre float). Until the watch tells them apart, a
reading above DEEP on a map with lane markers is not evidence of a deep round.

Lane markers while Play is lit (flag file BLOONWATCH_STATIC_MASK, off unless
the file is in the repository root; _learn_markers): the markers only show
while the Play button is lit, so looks made then (Match._hold_for_clear) say
idle=True, and what lights up again and again at a lane's first 40% / last 20%
(not in the middle, where a real stream stays for seconds) is learned as
marker and ignored in idle looks. Measured by tools/bloonwatch_eval.py on
tests/fixtures/bloonwatch_labels.json: Water Park's empty track after round 6
read a bloon in 48 of 53 looks, now 13 of 53, and the hold fell from 20 s to
7 s; Encrypted 17 s to 9 s. It is OFF because the labelled recordings hold no
Play-lit look with real bloons to prove recall on: replaying a running round as
if Play were lit (a worst case) hides the real bloons that stand on a learned
marker pixel at the lane entrance. The other false readings (a hero's animated
sprite, planes, fog, a panel's colours) are not markers and are not fixed.

OBSERVE ONLY for now: Match logs each round's deepest point and saves
pictures of deep rounds in logs/bloonwatch/, and nothing is decided on it
until real games show it agrees with the lives counter. (Calibrating it on
the rolling recordings did not work: the 1280-px desktop video shows other
windows over the game and compresses small bloons away.)
"""
from __future__ import annotations

import logging
import time
from collections import deque
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger("bloonwatch")

ROOT = Path(__file__).resolve().parents[1]
SNAP_DIR = ROOT / "logs" / "bloonwatch"

WORK_SCALE = 4          # working resolution: the map grid (160 x 108) x 4 = 640 x 432
EMPTY_FRAMES = 15       # looks at the empty map after the setup
MARGIN = 28             # colour steps beyond the empty map's own range
MIN_BLOB = 25           # px at working resolution (a red bloon covers ~60-150)
STICK_S = 3.0           # a "new" spot that does not move for this long is scenery
FLICKER_TAU_S = 60.0    # how often a spot is "new", averaged over about this long ...
FLICKER_MAX = 0.08      # ... above this share it is animated scenery
TOWER_R = 0.02          # screen-width fraction masked around every tower
OVERLAY_BOTTOM = 0.05   # the status overlay (tools/overlay.py) ends above this
CONFIRM_DROP = 0.1      # a blob counts if one look earlier something was this close
PANEL_SHARE = 0.45      # this much of an upgrade panel's box changed: the panel is open
HUD_PAD = (0.06, 0.05)  # HUD boxes grow left (icons) and down (badges) by this much
DEEP = 0.8              # "deep": past this share of the route
SNAP_DEPTH = 0.9        # rounds this deep are saved as pictures ...
SNAPS_PER_GAME = 3      # ... at most this many per game
TRAIL_LOOKS = 60        # deepest-bloon positions kept (trail): ~12 s at WATCH_EVERY
MARKER_TAU_S = 4.0      # lane markers: how often a spot is lit, averaged over this long ...
MARKER_SHARE = 0.25     # ... above this share (while Play waits) it is a lane marker
MARKER_MIN_S = 5.0      # ... once Play has waited this long (markers cycle, bloons pass)
MARKER_CHECK_S = 0.5    # the marker mask is refreshed this often while Play waits
MARKER_PAD = 2          # px the learned marker mask grows (the arrows move in a band)
MARKER_ENTRANCE = 0.40  # markers lie on the route's first ... (share of the route)
MARKER_EXIT = 0.80      # ... and last stretch only; the middle is never masked


def static_mask_enabled():
    """Does the flag file BLOONWATCH_STATIC_MASK ask for the lane-marker
    learning (see BloonWatch._learn_markers)? Off unless the file exists in
    the repository root."""
    return (ROOT / "BLOONWATCH_STATIC_MASK").exists()


def route_progress(track, shape, band_cells=2):
    """Grid (shape = working resolution) of the progress (0..1) along the
    bloon routes, NaN off them; the lowest progress where routes overlap.
    Only stretches bloons can be hit on (track.paths[i]["hittable"]).

    1 is the last point of a path where a bloon can still be seen and hit,
    not the path's end in the game data. On maps whose exits run underground
    the two are far apart: every path of Quad and Dark Castle is hidden for
    its last ~30%, so measured against the full length the watch could never
    read more than 0.71 there - under DEEP and match.PLAN_YIELD_DEPTH even in
    rounds that leaked. Quad Half Cash (2026-11-10 00:58-01:04) lost 38, 60
    and 59 lives at "70% along the route at most, past 80% in 0% of looks",
    so a plan_first step kept $4-21k waiting while the game nearly ended.
    A bloon past the last visible point cannot be popped any more: it is
    leaking, which is what a reading of 1 should mean."""
    from .maplearn import GRID
    w, h = GRID
    lo = np.full((h, w), np.inf, np.float32)
    for cx, cy, f in _path_points(track):
        y0, y1 = max(cy - band_cells, 0), min(cy + band_cells + 1, h)
        x0, x1 = max(cx - band_cells, 0), min(cx + band_cells + 1, w)
        lo[y0:y1, x0:x1] = np.minimum(lo[y0:y1, x0:x1], f)
    grid = np.where(np.isfinite(lo), lo, np.nan).astype(np.float32)
    return cv2.resize(grid, (shape[1], shape[0]), interpolation=cv2.INTER_NEAREST)


def route_end_zones(track, shape, band_cells=2):
    """Grid (shape) of bool: where ANY route is within its first
    MARKER_ENTRANCE or last 1 - MARKER_EXIT (progress as in route_progress).
    route_progress keeps the lowest progress where routes cross, so a lane's
    exit that another route crosses reads as mid-route there; the lane
    markers (see BloonWatch._learn_markers) are drawn on the lane itself."""
    from .maplearn import GRID
    w, h = GRID
    zones = np.zeros((h, w), np.uint8)
    for cx, cy, f in _path_points(track):
        if f <= MARKER_ENTRANCE or f >= MARKER_EXIT:
            zones[max(cy - band_cells, 0):cy + band_cells + 1, max(cx - band_cells, 0):cx + band_cells + 1] = 1
    return cv2.resize(zones, (shape[1], shape[0]), interpolation=cv2.INTER_NEAREST) > 0


def _path_points(track):
    """(cell x, cell y, progress 0..1) of every point of every route a bloon
    can be hit on; progress as in route_progress."""
    for p in track.paths:
        cells = track.proj.to_cells(p["xyz"])
        hittable = np.asarray(p["hittable"], bool)
        dist = np.asarray(p["dist"], np.float32)
        # the visible end: where the last hittable stretch stops
        end = float(dist[hittable].max()) if hittable.any() else float(p["length"])
        frac = np.minimum(dist / max(end, 1e-6), 1.0)
        for (cx, cy), f, ok in zip(cells, frac, p["hittable"]):
            if ok:
                yield int(cx), int(cy), float(f)


class BloonWatch:
    supports_idle = True        # look() takes idle= (tools/bloonwatch_replay.py asks)

    def __init__(self, map_key, playfield, panel_boxes=(), hud_boxes=(), progress=None, static_mask=None):
        """map_key: the MapModel name ("<map>" or "<map> reverse").
        playfield: (x0, y0, x1, y1) screen fractions of the play field.
        panel_boxes: the upgrade panels' boxes, hud_boxes the HUD numbers'
        (screen fractions, layout.py). progress: a ready route-progress grid
        (tests); else built from the game's path data on first use.
        static_mask: learn the lane markers (see look); None = STATIC_MASK."""
        from .maplearn import GRID
        self.static_mask = static_mask_enabled() if static_mask is None else static_mask
        self.playfield = playfield
        self.shape = (GRID[1] * WORK_SCALE, GRID[0] * WORK_SCALE)
        self.map_key = map_key or ""
        self.panel_px = [self._box_px(b) for b in panel_boxes]
        self.hud = np.zeros(self.shape, bool)       # never a bloon: the numbers change
        for x0, y0, x1, y1 in hud_boxes:
            ys, xs = self._box_px((x0 - HUD_PAD[0], y0, x1, y1 + HUD_PAD[1]))
            self.hud[ys, xs] = True
        self._progress = progress
        self._ends = None           # lane-marker zones (from the path data); None: judged by progress
        self.off = progress is None and not map_key
        self._empty = []
        self.lo = self.hi = None
        h, w = self.shape
        self.since = np.full((h, w), np.inf)            # when each spot turned "new"
        self.flicker = np.zeros((h, w), np.float32)
        self._t_prev = None
        self._prev_depths = []
        # (time, depth, fx, fy) of the deepest confirmed bloon of the latest
        # looks: where a leak happened (trace.py reads it)
        self.trail = deque(maxlen=TRAIL_LOOKS)
        self._tower_key = None
        self._tower_mask = np.zeros((h, w), bool)
        self.snaps = 0
        self.marker = np.zeros((h, w), bool)        # learned lane markers (idle looks)
        self._marker_hits = np.zeros((h, w), np.float32)
        self._hits_used = False
        self._idle_s = 0.0
        self._marker_checked = -MARKER_CHECK_S
        self._no_markers = np.zeros((h, w), bool)
        self._marker_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * MARKER_PAD + 1,) * 2)
        self.reset_round()

    # -- set-up ---------------------------------------------------------------
    def _to_px(self, fx, fy):
        x0, y0, x1, y1 = self.playfield
        h, w = self.shape
        return int((fx - x0) / (x1 - x0) * w), int((fy - y0) / (y1 - y0) * h)

    def _box_px(self, box):
        """Rows and columns (slices, working resolution) of a screen box."""
        (x0, y0), (x1, y1) = self._to_px(box[0], box[1]), self._to_px(box[2], box[3])
        h, w = self.shape
        return slice(max(y0, 0), min(y1, h)), slice(max(x0, 0), min(x1, w))

    def progress(self):
        """The route-progress grid, or None (then the watch is off)."""
        if self._progress is None and not self.off:
            try:
                from .dps_model import Track
                rev = self.map_key.endswith(" reverse")
                track = Track(self.map_key[:-len(" reverse")] if rev else self.map_key, reverse=rev)
                grid = route_progress(track, self.shape)
                # the strip under the status overlay is never a route here
                rows = self.playfield[1] + (np.arange(self.shape[0]) + 0.5) / self.shape[0] \
                    * (self.playfield[3] - self.playfield[1])
                grid[rows < OVERLAY_BOTTOM, :] = np.nan
                self._ends = route_end_zones(track, self.shape)
                self._progress = grid
            except Exception as e:     # no geometry for this map: no watch, no harm
                log.info("bloon watch off for %s: %s", self.map_key, e)
                self.off = True
        return self._progress

    def _small(self, frame):
        x0, y0, x1, y1 = self.playfield
        h, w = frame.shape[:2]
        pf = frame[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]
        return cv2.resize(pf, (self.shape[1], self.shape[0]), interpolation=cv2.INTER_AREA).astype(np.int16)

    def learn_empty(self, frame):
        """One look at the empty map (no bloons, no panel open)."""
        if self.off or self.ready():
            return
        self._empty.append(self._small(frame))
        if len(self._empty) >= EMPTY_FRAMES:
            stack = np.stack(self._empty)
            self.lo = stack.min(axis=0) - MARGIN
            self.hi = stack.max(axis=0) + MARGIN
            self._empty = []

    def ready(self):
        return self.lo is not None and not self.off and self.progress() is not None

    # -- looking --------------------------------------------------------------
    def _towers_mask(self, towers):
        """Cells around every tower (bodies and attack animations)."""
        key = tuple(sorted((round(p.x, 3), round(p.y, 3)) for p in towers))
        if key != self._tower_key:
            self._tower_key = key
            h, w = self.shape
            r = max(1, int(TOWER_R / (self.playfield[2] - self.playfield[0]) * w))
            mask = np.zeros((h, w), np.uint8)
            for fx, fy in key:
                cv2.circle(mask, self._to_px(fx, fy), r, 1, -1)
            self._tower_mask = mask > 0
        return self._tower_mask

    def _panel_open(self, new):
        """An upgrade panel covers most of its box with colours the empty map
        never showed (a stream of bloons covers far less)."""
        return any(new[ys, xs].size and new[ys, xs].mean() > PANEL_SHARE for ys, xs in self.panel_px)

    def look(self, frame, now=None, towers=(), idle=False):
        """One look during a round. Returns the depth (0..1) of the deepest
        confirmed bloon, 0.0 when none is seen, None when this look does not
        count (not ready, a panel open). idle: the Play button is lit (the
        round's last bloon was sent, or the round is over): the game shows its
        lane markers then (see _learn_markers)."""
        if not self.ready():
            return None
        now = time.time() if now is None else now
        cur = self._small(frame)
        new = ((cur < self.lo) | (cur > self.hi)).any(axis=2)
        if self._panel_open(new):
            self._t_prev = None
            return None
        # scenery: what stays put (a tower bought later) joins the empty map
        self.since = np.where(new, np.minimum(self.since, now), np.inf)
        settled = new & (now - self.since > STICK_S)
        if settled.any():
            self.lo[settled] = np.minimum(self.lo[settled], cur[settled] - MARGIN)
            self.hi[settled] = np.maximum(self.hi[settled], cur[settled] + MARGIN)
            self.since[settled] = np.inf
            new &= ~settled
        # ... and what lights up often (decorations, splashes) is ignored
        dt = 0.2 if self._t_prev is None else min(max(now - self._t_prev, 0.0), 2.0)
        self._t_prev = now
        self.flicker += (new.astype(np.float32) - self.flicker) * (dt / FLICKER_TAU_S)
        prog = self.progress()
        bloon = new & ~np.isnan(prog) & (self.flicker <= FLICKER_MAX) & ~self._towers_mask(towers) & ~self.hud
        if self.static_mask:
            bloon &= ~self._learn_markers(new, idle, dt, prog)
        bloon = cv2.morphologyEx(bloon.astype(np.uint8), cv2.MORPH_OPEN,
                                 cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
        n, lab, stats, _ = cv2.connectedComponentsWithStats(bloon, 8)
        depths, boxes = [], []
        for k in range(1, n):
            if stats[k, cv2.CC_STAT_AREA] < MIN_BLOB:
                continue
            x, y, w, h = (int(v) for v in stats[k, :4])
            inside = lab[y:y + h, x:x + w] == k
            d = float(np.nanmax(prog[y:y + h, x:x + w][inside]))
            depths.append(d)
            boxes.append((d, (x, y, w, h)))
        # confirmed: something was nearly as deep one look earlier
        confirmed = [d for d in depths if any(p >= d - CONFIRM_DROP for p in self._prev_depths)]
        self._prev_depths = depths
        depth = max(confirmed, default=0.0)
        if confirmed:
            self._remember_deepest(now, depth, boxes)
        self._note(depth, frame, boxes)
        return depth

    def _learn_markers(self, new, idle, dt, prog):
        """The lane markers (grid of bool; all False unless this look is idle
        and has learned some).

        While Play is lit the game draws chevrons that flow along each lane's
        first and last stretch (green at the entrance, red/orange at the
        exit) and repeat all the time Play waits. They are not in the empty
        map (they pulse; on a map with alternating lanes the next round's lane
        was not there at the setup) and read as a stream of bloons at the
        route's ends. What lights up again and again while Play waits - more
        than MARKER_SHARE of the looks, averaged over MARKER_TAU_S, once Play
        has waited MARKER_MIN_S - is a marker: a bloon passes a spot once. The
        mask is kept for the game and used on idle looks only, so a round that
        runs is judged as before. Only the route's first MARKER_ENTRANCE and
        last 1 - MARKER_EXIT are ever learned: the middle, where a stream of
        bloons stays for seconds, always counts."""
        if not idle:
            self._idle_s = 0.0
            self._marker_checked = -MARKER_CHECK_S
            if self._hits_used:
                self._marker_hits[:] = 0
                self._hits_used = False
            return self._no_markers
        self._idle_s += dt
        keep = 1.0 - min(dt / MARKER_TAU_S, 1.0)
        self._marker_hits *= keep
        self._marker_hits += np.multiply(new, 1.0 - keep, dtype=np.float32)
        self._hits_used = True
        if self._idle_s >= MARKER_MIN_S and self._idle_s - self._marker_checked >= MARKER_CHECK_S:
            self._marker_checked = self._idle_s
            ends = self._ends if self._ends is not None else (prog <= MARKER_ENTRANCE) | (prog >= MARKER_EXIT)
            lit = ((self._marker_hits > MARKER_SHARE) & ends).astype(np.uint8)
            if lit.any():
                grow = cv2.dilate(lit, self._marker_kernel)
                self.marker |= grow > 0
        return self.marker

    def _remember_deepest(self, now, depth, boxes):
        """Put the screen position (fractions of the window) of the deepest
        bloon blob, whose depth is `depth`, on the trail."""
        box = next(b for d, b in boxes if d == depth)
        x0, y0, x1, y1 = self.playfield
        h, w = self.shape
        cx, cy = box[0] + box[2] / 2, box[1] + box[3] / 2
        self.trail.append((now, depth, x0 + cx / w * (x1 - x0), y0 + cy / h * (y1 - y0)))

    # -- per round ------------------------------------------------------------
    def reset_round(self):
        self.round_max = 0.0
        self.looks = 0
        self.deep_looks = 0
        self._best = None       # (depth, frame, boxes) of the round's deepest look

    def _note(self, depth, frame, boxes):
        self.looks += 1
        self.deep_looks += depth >= DEEP
        if depth > self.round_max:
            self.round_max = depth
            if depth >= SNAP_DEPTH:
                self._best = (depth, frame, boxes)

    def end_round(self, rnd, label=""):
        """The round's summary {"round", "deepest", "deep_share", "looks"} (None
        when nothing was looked at); saves a picture of a deep round."""
        if not self.looks:
            self.reset_round()
            return None
        out = {"round": rnd, "deepest": round(self.round_max, 2),
               "deep_share": round(self.deep_looks / self.looks, 2), "looks": self.looks}
        if self._best is not None and self.snaps < SNAPS_PER_GAME:
            self.snaps += 1
            try:
                self._save(rnd, label, *self._best)
            except Exception as e:
                log.debug("bloon watch picture not saved: %s", e)
        self.reset_round()
        return out

    def _save(self, rnd, label, depth, frame, boxes):
        """The deepest look of a round with every bloon blob boxed and
        labelled with its depth (red: deep), for checking by eye."""
        img = cv2.resize(frame[int(self.playfield[1] * frame.shape[0]):int(self.playfield[3] * frame.shape[0]),
                               int(self.playfield[0] * frame.shape[1]):int(self.playfield[2] * frame.shape[1])],
                         (self.shape[1] * 2, self.shape[0] * 2), interpolation=cv2.INTER_AREA)
        for d, (x, y, w, h) in boxes:
            col = (0, 0, 255) if d >= DEEP else (0, 200, 0)
            cv2.rectangle(img, (2 * x - 3, 2 * y - 3), (2 * (x + w) + 3, 2 * (y + h) + 3), col, 2)
            cv2.putText(img, f"{d:.2f}", (2 * x, 2 * y - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.5, col, 1)
        SNAP_DIR.mkdir(parents=True, exist_ok=True)
        name = "".join(ch for ch in f"{label}_{rnd}_{int(depth * 100)}" if ch.isalnum() or ch in "_-")
        cv2.imwrite(str(SNAP_DIR / f"{time.strftime('%Y%m%d_%H%M%S')}_{name}.png"), img)
