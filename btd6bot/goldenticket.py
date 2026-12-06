"""Golden Ticket (hidden achievement, reward: Small Monkeys mode).

Candy Falls hides eight "Monkey Loompas" in its scenery. Clicking them in
the right order plays their song and unlocks the achievement:

    1 top-right corner          5 right side of the chocolate river,
    2 door of the house           between the middle and lower lanes
    3 chocolate waterfall       6 bottom-right corner
    4 top-left corner           7 watermill (the wafer wheel left of the house)
                                8 bottom-left corner

A wrong spot or a pause resets the sequence (guides say a pause of more
than about one second), so the eight clicks go out back to back with a short
fixed gap (CLICK_GAP_S) and no OCR between them.

When: Match.play() runs this before the opening build (match._pre_round), so
no tower or hero stands on the map yet, nothing can be selected by a click
on the scenery and nothing is on the cursor. Only builds whose YAML says
`pre_round: {routine: golden_ticket, ...}` run it
(strategies/achievements/ach_golden_ticket*.yaml).

Capture first. The eight spots are hand-calibrated screen fractions in
CALIBRATION_FILE (data/golden_ticket.json). Until that file says
`confirmed: true`, the routine clicks nothing: it saves a full screenshot of
Candy Falls before round 1, the same picture with the current points drawn
on it, and the screen's OCR, to logs/achievement_captures/golden_ticket_*,
for the owner to check (tools/golden_ticket_points.py turns a capture into
confirmed points). The capture build (`capture_only: true`) is bot-ready only
while the points are unconfirmed, the clicking build only once they are
confirmed (readiness_problems, called by strategy.readiness).

Safety: before any click the routine checks, on a fresh frame, that the
match HUD is up, that the screen shows Candy Falls' pink track where the map
model has its track (track_share), that the round counter reads and the
Play button is idle (the first round has not started), that nothing is
held and that no upgrade panel is open. Every point must lie in the play
field and clear of the HUD's buttons (point_problems, derived from the
layout). Any failed check aborts with a log line and no click.
"""
import json
import logging
import time
from pathlib import Path

import cv2
import numpy as np

from . import layout as L
from .vision import crop, norm, save

log = logging.getLogger("goldenticket")

ROOT_DIR = Path(__file__).resolve().parents[1]
CALIBRATION_FILE = ROOT_DIR / "data" / "golden_ticket.json"
CAPTURE_DIR = ROOT_DIR / "logs" / "achievement_captures"

MAP_NAME = "Candy Falls"
ROUTINE = "golden_ticket"

# The click order (the song). Names are the keys of the calibration file.
LANDMARKS = (
    "top_right_corner",
    "house_door",
    "chocolate_waterfall",
    "top_left_corner",
    "river_right_middle_to_lower_lane",
    "bottom_right_corner",
    "watermill",
    "bottom_left_corner",
)

# -- timing ---------------------------------------------------------------------
# Guides: a pause of more than ~1 s resets the sequence. A click itself
# takes ~0.15 s (inputs.Input.click: hold + delay); the gap is measured
# from one click to the next, so a slow frame check eats into it rather
# than adding to it.
RESET_PAUSE_S = 1.0
CLICK_GAP_S = 0.35
assert CLICK_GAP_S < RESET_PAUSE_S / 2
# After the eighth click: how long to look for the achievement's toast.
RESULT_WATCH_S = 8.0
RESULT_LOOKS = 4
RESULT_WORDS = ("goldenticket", "achievement", "bloompa")

# -- is this Candy Falls? ---------------------------------------------------------
# Share of the map model's track cells (MapModel.heat > 0, eroded by one
# cell so the track's edge does not count) that show Candy Falls' light pink
# track. Measured on the bot's bloon-watch pictures (logs/bloonwatch,
# 2026-10-22 .. 11-08): 0.33-0.45 on Candy Falls in play (bloons cover some
# of the track), 0.00-0.07 on 25 pictures of other maps.
TRACK_PINK_HSV = ((125, 40, 180), (179, 150, 255))
TRACK_PINK_MIN = 0.25

# -- where clicks must not land ----------------------------------------------------
# Around each HUD point of the layout (gear, Play) and inside each HUD box
# (lives, cash, round) plus this margin: no landmark may be there.
HUD_MARGIN = 0.03
# The round blue "v" button at the bottom left of the play field (it is
# not in layout.py): measured on the bloon-watch pictures at screen
# fraction (0.035, 0.924), ~0.03 across.
BOTTOM_LEFT_BUTTON = (0.035, 0.924)


def hud_zones(lay=None):
    """Boxes (x0, y0, x1, y1, name) the landmark clicks must stay out of,
    from the layout: the lives / cash / round readouts (where the HUD draws
    its icons and buttons), the gear, the Play button, the tower panel and
    the bottom-left HUD button, each grown by HUD_MARGIN."""
    lay = lay or L.LAYOUTS["16:10"]
    m = HUD_MARGIN
    zones = []
    for name in ("lives", "cash", "round", "tower_panel"):
        x0, y0, x1, y1 = lay[name]
        zones.append((x0 - m, y0 - m, x1 + m, y1 + m, name))
    for name, (x, y) in (("gear", lay["gear"]), ("play_button", lay["play_button"]),
                         ("bottom_left_button", BOTTOM_LEFT_BUTTON)):
        zones.append((x - m, y - m, x + m, y + m, name))
    return zones


def point_problems(points, lay=None):
    """Why these landmark points may not be clicked (empty: they may).
    points: {landmark: (fx, fy)} screen fractions."""
    lay = lay or L.LAYOUTS["16:10"]
    px0, py0, px1, py1 = lay["playfield"]
    probs = []
    for name in LANDMARKS:
        p = points.get(name)
        if p is None or len(p) != 2 or not all(isinstance(v, (int, float)) for v in p):
            probs.append(f"{name}: no point")
            continue
        x, y = p
        if not (px0 <= x <= px1 and py0 <= y <= py1):
            probs.append(f"{name}: ({x:.3f}, {y:.3f}) is outside the play field")
            continue
        for x0, y0, x1, y1, zone in hud_zones(lay):
            if x0 <= x <= x1 and y0 <= y <= y1:
                probs.append(f"{name}: ({x:.3f}, {y:.3f}) is on the HUD ({zone})")
                break
    extra = set(points) - set(LANDMARKS)
    if extra:
        probs.append(f"unknown landmarks {sorted(extra)}")
    return probs


# -- calibration --------------------------------------------------------------------
def load_calibration(path=None):
    """The calibration file as a dict: {"confirmed": bool, "points":
    {landmark: (fx, fy)}, ...}. A missing or broken file reads as
    unconfirmed with no points (so the routine only captures)."""
    path = Path(path or CALIBRATION_FILE)
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        log.info("golden ticket: no usable calibration in %s (%s)", path, e)
        return {"confirmed": False, "points": {}}
    pts = {k: tuple(v) for k, v in (d.get("points") or {}).items()
           if isinstance(v, (list, tuple))}
    d["points"] = pts
    d["confirmed"] = d.get("confirmed") is True
    return d


def calibrated(cal):
    """Confirmed by the owner, and every point clickable."""
    return bool(cal.get("confirmed")) and not point_problems(cal.get("points") or {})


def readiness_problems(strat, cal=None):
    """Reasons a `pre_round: {routine: golden_ticket}` build must not be
    auto-played (strategy.readiness). The capture build is honest only while
    the points are unconfirmed (it earns no achievement, only a picture),
    the clicking build only once they are confirmed."""
    spec = strat.get("pre_round") or {}
    if not isinstance(spec, dict) or spec.get("routine") != ROUTINE:
        return [f"unknown pre_round routine {spec!r}"]
    probs = []
    if strat.get("map") != MAP_NAME:
        probs.append(f"pre_round golden_ticket needs map: {MAP_NAME}")
    cal = load_calibration() if cal is None else cal
    ok = calibrated(cal)
    if spec.get("capture_only"):
        if ok:
            probs.append("Golden Ticket points are confirmed: the clicking build plays instead")
    elif not ok:
        why = "; ".join(point_problems(cal.get("points") or {})) if cal.get("confirmed") else \
            f"not confirmed in {CALIBRATION_FILE.name}"
        probs.append(f"needs calibrated Golden Ticket points ({why})")
    return probs


# -- reading the screen ------------------------------------------------------------
def track_share(frame, model):
    """Share of the map model's track cells that show Candy Falls' pink
    track on this frame (see TRACK_PINK_MIN). None without a track model."""
    heat = getattr(model, "heat", None)
    if heat is None or not np.any(heat > 0):
        return None
    track = cv2.erode((heat > 0).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    if not track.any():
        return None
    field = crop(frame, model.playfield)
    small = cv2.resize(field, (heat.shape[1], heat.shape[0]), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    lo, hi = TRACK_PINK_HSV
    pink = cv2.inRange(hsv, lo, hi) > 0
    return float(pink[track].mean())


def draw_points(frame, points, zones=True):
    """A copy of frame with each landmark drawn as a numbered circle (and the
    no-click HUD zones as grey boxes), for the owner to check by eye."""
    img = frame.copy()
    h, w = img.shape[:2]
    if zones:
        for x0, y0, x1, y1, _ in hud_zones():
            cv2.rectangle(img, (int(x0 * w), int(y0 * h)), (int(x1 * w), int(y1 * h)), (128, 128, 128), 1)
    for i, name in enumerate(LANDMARKS, 1):
        p = points.get(name)
        if p is None:
            continue
        c = (int(p[0] * w), int(p[1] * h))
        cv2.circle(img, c, 14, (0, 0, 0), 4)
        cv2.circle(img, c, 14, (0, 255, 255), 2)
        cv2.putText(img, str(i), (c[0] - 6, c[1] + 6), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 3)
        cv2.putText(img, str(i), (c[0] - 6, c[1] + 6), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
    return img


class Abort(Exception):
    """A pre-click check failed: nothing was clicked."""


class GoldenTicket:
    """One run of the routine in one game (see the module notes).

    game: game.Game; menus: menus.Menus (its .v reads text); model: the
    map's MapModel. sleep/clock are injectable for the offline tests."""

    def __init__(self, game, menus, model, spec=None, calibration=None,
                 capture_dir=CAPTURE_DIR, sleep=time.sleep, clock=time.monotonic):
        self.g = game
        self.menus = menus
        self.m = model
        self.spec = spec or {}
        self.cal = load_calibration() if calibration is None else calibration
        self.capture_dir = Path(capture_dir)
        self.sleep = sleep
        self.clock = clock
        self.summary = {"result": None, "clicks": 0, "unlocked": None, "capture": None}

    # -- checks ------------------------------------------------------------------
    def _check_map(self):
        name = getattr(self.m, "name", None)
        if name != MAP_NAME:
            raise Abort(f"map is {name!r}, not {MAP_NAME}")

    def _check_screen(self):
        """The pre-click checks on one fresh frame (module notes). Returns
        (frame, round read) or raises Abort."""
        f = self.g.fresh()
        if f is None or not self.g.in_game(f):
            raise Abort("the match HUD is not on screen")
        share = track_share(f, self.m)
        self.summary["track_share"] = None if share is None else round(share, 3)
        if share is None:
            raise Abort("no track model for Candy Falls")
        if share < TRACK_PINK_MIN:
            raise Abort(f"the screen does not show Candy Falls' track (pink share {share:.2f})")
        rnd = self.g.hud.round(f)
        self.summary["round"] = rnd
        if rnd is None:
            raise Abort("the round counter does not read")
        state = self.g.button_state(f)
        if state != "play_idle":
            raise Abort(f"the round has started (Play button {state})")
        if self.g.is_holding(f):
            self.g.cancel_hold()
            if self.g.is_holding():
                raise Abort("something is held and would not drop")
        if self.g._open_side(f):
            self.g.close_panels()
            if self.g._open_side():
                raise Abort("an upgrade panel is open and would not close")
        return f, rnd

    # -- capture -----------------------------------------------------------------
    def _capture(self, frame, what):
        """Save the frame, the frame with the points drawn, and the OCR of
        the whole screen as golden_ticket_<what>_<time>.png / _points.png /
        .json. Returns the .png path."""
        stamp = time.strftime("%Y%m%d_%H%M%S")
        base = self.capture_dir / f"golden_ticket_{what}_{stamp}"
        save(frame, base.with_suffix(".png"))
        pts = self.cal.get("points") or {}
        save(draw_points(frame, pts), base.parent / (base.name + "_points.png"))
        try:
            words = list(self.menus.v.read((0, 0, 1, 1), img=frame))
        except Exception as e:      # the picture is what matters
            log.info("golden ticket: OCR of the capture failed: %s", e)
            words = []
        h, w = frame.shape[:2]
        info = {
            "what": what, "time": stamp, "map": getattr(self.m, "name", None),
            "frame_size": [w, h], "round": self.summary.get("round"),
            "track_share": self.summary.get("track_share"),
            "confirmed": bool(self.cal.get("confirmed")),
            "points": {k: list(v) for k, v in pts.items()},
            "order": list(LANDMARKS),
            "words": [{"text": x.text, "x": round(x.x, 4), "y": round(x.y, 4), "conf": round(x.conf, 2)}
                      for x in words],
        }
        base.with_suffix(".json").write_text(json.dumps(info, indent=1), encoding="utf-8")
        log.info("golden ticket: capture saved to %s", base.with_suffix(".png"))
        return str(base.with_suffix(".png")), words

    # -- the sequence ------------------------------------------------------------
    def _click_sequence(self, points):
        """The eight clicks, CLICK_GAP_S apart. Between clicks only a cheap
        look (HUD up, nothing held) - a slow OCR would reset the song."""
        last = None
        for i, name in enumerate(LANDMARKS):
            if last is not None:
                wait = CLICK_GAP_S - (self.clock() - last)
                if wait > 0:
                    self.sleep(wait)
            if i:
                f = self.g.fresh()
                if not self.g.in_game(f) or self.g.is_holding(f):
                    raise Abort(f"the screen changed after click {i} ({LANDMARKS[i - 1]})")
            fx, fy = points[name]
            last = self.clock()          # click start to click start
            self.g.inp.click(fx, fy)
            self.summary["clicks"] += 1

    def _watch_result(self):
        """Look for the achievement's toast; True when its words were read."""
        f = None
        for _ in range(RESULT_LOOKS):
            self.sleep(RESULT_WATCH_S / RESULT_LOOKS)
            f = self.g.fresh()
            try:
                words = list(self.menus.v.read((0, 0, 1, 1), img=f))
            except Exception:
                continue
            text = norm(" ".join(w.text for w in words))
            if any(k in text for k in RESULT_WORDS):
                log.info("golden ticket: achievement text on screen: %s",
                         " | ".join(w.text for w in words if any(k in norm(w.text) for k in RESULT_WORDS)))
                return True, f
        return False, f

    def run(self):
        """Check, then capture or click. Returns the summary dict (also
        logged); never raises for a failed check."""
        try:
            self._check_map()
            frame, rnd = self._check_screen()
            pts = self.cal.get("points") or {}
            if self.spec.get("capture_only") or not calibrated(self.cal):
                why = "capture build" if self.spec.get("capture_only") else "points not confirmed"
                path, _ = self._capture(frame, "before_r1")
                self.summary.update(result=f"captured ({why})", capture=path)
                log.info("golden ticket: %s - captured Candy Falls before round %s, no clicks", why, rnd)
                return self.summary
            log.info("golden ticket: clicking the eight landmarks (round %s)", rnd)
            self._click_sequence(pts)
            unlocked, after = self._watch_result()
            self.summary["unlocked"] = unlocked
            if after is not None:
                self.summary["capture"], _ = self._capture(after, "after_clicks")
            self.summary["result"] = "unlocked" if unlocked else "clicked, no achievement text seen"
            (log.info if unlocked else log.warning)("golden ticket: %s", self.summary["result"])
        except Abort as e:
            self.summary["result"] = f"aborted: {e}"
            log.warning("golden ticket: aborted before/while clicking - %s (%d clicks made)",
                        e, self.summary["clicks"])
        return self.summary


def run_pre_round(spec, game, menus, model, **kw):
    """Match's entry point for `pre_round: {routine: golden_ticket, ...}`."""
    return GoldenTicket(game, menus, model, spec=spec, **kw).run()
