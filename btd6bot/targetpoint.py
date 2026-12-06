"""Target points: aim a Mortar's reticle, or lock a Dartling on a point.

Three achievement builds need a tower to fire at a chosen point instead of
at bloons or at the cursor:

  * 2TC (Resort CHIMPS): the M.A.D. Dartling locked just above the track
    entrance;
  * They call me Cave Monkey! (Frozen Over): Mortars aimed at the Cave
    Monkey's collision marker (CAVE_MONKEY below);
  * any build may lock a Dartling on the busiest track (`point: track`).

A plan asks for it with a `do: target` step:

    {do: target, id: m1, point: cave_monkey}          # a Mortar's reticle
    {do: target, id: dg1, mode: locked, point: [0.05, 0.08], needs_confirmed: true}

`point` is [fx, fy] (screen fractions), or a name: "track" (the densest
track point, match.densest_track_point) or a map's named point
(NAMED_POINTS). `mode` is the targeting word to cycle to first (a Dartling's
"Locked"); `needs_confirmed: true` says the build cannot win without the
point, so it is not bot-ready until the flow is confirmed live
(strategy.readiness).

The flow has never been seen live (strategy.Executor.MORTAR_AIM /
DARTLING_LOCK stayed off for that reason). What is believed: the tower's
upgrade panel shows a "Set Target" button in or near its targeting row;
after pressing it the next click on the map is the point. So the flow is
CAPTURE-FIRST: until data/target_point_calibration.json says
`"confirmed": true` for the tower kind, every try saves what it saw under
logs/achievement_captures/target_<kind>_<tid>_<step>_<time>.png with an
OCR .json beside it (a few a day), and a Dartling is put back on the
targeting it had (it follows the cursor, which the match parks on the
track). A Mortar keeps the click: its reticle has no better place to be.
Nothing here can break a game: no click is made on the map unless a button
whose label reads "target" was found and pressed first, no map click lands
under the open upgrade panel (it would press a panel button), and every
error is caught by the caller (Executor._target_point).

What a human checks in the captures before setting "confirmed": the panel
frame shows the button (its OCR word and position are in the .json); the
"armed" frame shows the game waiting for a point (a banner, a reticle,
whether the panel hid); the "after" frame shows the reticle or the lock
where it was clicked; the "check" frame shows the tower's panel again with
the targeting word it ended on.
"""
import json
import logging
import time
from datetime import datetime
from pathlib import Path

from .vision import norm

log = logging.getLogger("targetpoint")

ROOT_DIR = Path(__file__).resolve().parents[1]
CALIBRATION_FILE = ROOT_DIR / "data" / "target_point_calibration.json"
CAPTURE_DIR = ROOT_DIR / "logs" / "achievement_captures"
CAPTURES_PER_DAY = 3        # capture sets per tower kind per day (one set = up to 4 frames)

# Tower kinds that take a point -> the targeting word to cycle to before
# the point is set (None: the button is there whatever the targeting).
POINT_KINDS = {"mortar": None, "dartling": "lock"}

# Named points in world units (x, z) of a map's geometry, read from the
# game's own map bundle (gamefiles: the scene object's world position):
# Frozen Over's "CaveMonkeyCollisionMarker" is the centre of the
# CaveMonkeyAchievementTracker event (data/map_geometry/frozenover.json,
# mechanics: OnProjectileHitTrigger, collisionMarker 80, radius 24): every
# Mortar shell landing within 24 units of it counts one hit.
CAVE_MONKEY = (116.2, -58.3)
CAVE_MONKEY_RADIUS = 24.0
NAMED_POINTS = {"Frozen Over": {"cave_monkey": CAVE_MONKEY}}

ARM_S = 0.4         # after the button click, before looking / clicking the map
AFTER_S = 0.35      # after the map click, before looking
CYCLE_MAX = 8       # targeting labels tried at most when cycling


# -- calibration -----------------------------------------------------------------
def calibration(path=None):
    """{kind: {...}} from the calibration file ({} when there is none).
    Per kind: confirmed (bool), and optionally panel_hides_when_armed
    (bool: the upgrade panel slides away once the button is pressed, so a
    point under it may be clicked)."""
    path = Path(path or CALIBRATION_FILE)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)}


def confirmed(kind, calib=None):
    """Has the target-point flow of this tower kind been confirmed live?"""
    calib = calibration() if calib is None else calib
    return bool((calib.get(kind) or {}).get("confirmed"))


# -- points ------------------------------------------------------------------------
def valid_point(value, map_name=None):
    """Is `value` a point a step may name? [fx, fy] inside the screen,
    "track", or a named point (of map_name, or of any map when None)."""
    if isinstance(value, (list, tuple)):
        return len(value) == 2 and all(isinstance(v, (int, float)) and 0.0 <= v <= 1.0 for v in value)
    if value == "track":
        return True
    if map_name is not None:
        return value in NAMED_POINTS.get(map_name, {})
    return any(value in pts for pts in NAMED_POINTS.values())


def world_to_frac(xz, playfield=None):
    """Screen fractions of a world point at ground height (mapgeom.Projection)."""
    from . import mapgeom as G
    from .layout import LAYOUTS
    proj = G.Projection(playfield or LAYOUTS["16:10"]["playfield"])
    fx, fy = proj.to_frac([[xz[0], xz[1], 0.0]])[0]
    return float(fx), float(fy)


def resolve_point(value, map_name, model=None):
    """(fx, fy) for a step's `point`, or None when it cannot be told."""
    if isinstance(value, (list, tuple)) and valid_point(value):
        return float(value[0]), float(value[1])
    if value == "track":
        if model is None:
            return None
        from .match import densest_track_point
        return densest_track_point(model)
    from .account import canonical_map
    for name, pts in NAMED_POINTS.items():
        try:
            same = map_name is not None and canonical_map(name) == canonical_map(map_name)
        except KeyError:
            same = False
        if same and value in pts:
            return world_to_frac(pts[value], getattr(model, "playfield", None))
    return None


# -- captures ----------------------------------------------------------------------
def captured(kind, capture_dir=None):
    """Has a capture-first try of this tower kind's flow been saved (any
    day)? Then the frames wait for a person to confirm them, and a build
    that only tries the point (Cave Monkey) waits too: every game played on
    an unconfirmed flow before that may aim nowhere, and its win still
    counts against the build's wins_needed (strategy._point_readiness)."""
    return any(Path(capture_dir or CAPTURE_DIR).glob(f"target_{kind}_*_panel_*.png"))


def _captures_today(kind, capture_dir):
    day = datetime.now().strftime("%Y%m%d")
    return len(list(Path(capture_dir).glob(f"target_{kind}_*_panel_{day}_*.png")))


def _save(game, frame, words, kind, tid, step, stamp, capture_dir, extra=None):
    """One frame and its OCR words; never lets saving break the game."""
    try:
        from .vision import save
        base = Path(capture_dir) / f"target_{kind}_{tid}_{step}_{stamp}"
        save(frame, str(base) + ".png")
        info = {"kind": kind, "tid": tid, "step": step,
                "words": [{"text": w.text, "x": round(w.x, 4), "y": round(w.y, 4),
                           "w": round(w.w, 4), "h": round(w.h, 4)} for w in (words or ())]}
        info.update(extra or {})
        Path(str(base) + ".json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    except Exception:
        log.exception("target capture %s failed", step)


# -- the flow ----------------------------------------------------------------------
def _label(game, pan, frame):
    """The targeting label of the open panel, normalised ("first", "locked"...)."""
    x0, y0, x1, y1 = pan["target_text"]
    words = game._vision().read(region=(x0, y0 - 0.012, x1, y1 + 0.012), img=frame)
    return norm(" ".join(w.text for w in words))


def find_button(words, box, sell=None):
    """The OCR word of the panel's Set Target button: inside the panel box,
    reading "target" (never a word that also reads "sell"), or None."""
    x0, y0, x1, y1 = box
    for w in words:
        t = norm(w.text)
        if "target" in t and "sell" not in t and x0 <= w.x <= x1 and y0 <= w.y <= y1:
            if sell is not None and abs(w.x - sell[0]) < 0.02 and abs(w.y - sell[1]) < 0.02:
                continue
            return w
    return None


def under_panel(point, box):
    """Is the point inside the open upgrade panel (a click there hits it)?"""
    x0, y0, x1, y1 = box
    return x0 <= point[0] <= x1 and y0 <= point[1] <= y1


def _cycle_to(game, pan, want, seen, budget=CYCLE_MAX):
    """Click the targeting arrow until the label holds `want`; every label
    read is appended to `seen`. True when it was reached."""
    for _ in range(budget):
        label = _label(game, pan, game.fresh())
        seen.append(label)
        if want in label:
            return True
        game.inp.click(*pan["target_next"])
        time.sleep(0.2)
    return False


def _restore(game, p, label):
    """Select p again and cycle its targeting back to `label` (the one it
    had before a capture-first try): a Dartling then follows the cursor as
    before, which the match parks on the track."""
    if not label or not game.select(p):
        return
    try:
        _cycle_to(game, game.panel(p), label, [])
    finally:
        game.close_panels()


def set_point(game, p, point, mode=None, calib=None, capture_dir=None, sleep=time.sleep):
    """Give tower p the point (fx, fy). Returns one of:

    "set"           confirmed flow, clicks made and the tower's panel read
                    back as expected (a Dartling's label holds `mode`);
    "unconfirmed"   capture-first try: the clicks were made and frames kept;
                    a Dartling was put back on the targeting it had;
    "no_button"     no Set Target button was read (nothing clicked on the map);
    "no_mode"       the targeting never showed `mode` (put back as it was);
    "under_panel"   the point lies under the open panel (not clicked);
    "failed"        the tower could not be selected, or the confirmed flow
                    did not read back.
    Every outcome but "set" leaves the game going on as before."""
    kind = p.kind
    calib = calibration() if calib is None else calib
    sure = confirmed(kind, calib)
    capture_dir = capture_dir or CAPTURE_DIR
    keep = not sure and _captures_today(kind, capture_dir) < CAPTURES_PER_DAY
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    info = {"point": [round(point[0], 4), round(point[1], 4)], "mode": mode, "confirmed": sure,
            "tiers": list(getattr(p, "tiers", []) or [])}
    if not game.screen_ok():
        return "failed"
    if game.is_holding():
        game.cancel_hold()           # a map click while holding would place a tower
    if not game.select(p):
        return "failed"
    seen, first, outcome = [], "", None
    try:
        pan = game.panel(p)
        first = _label(game, pan, game.fresh())
        if mode and not _cycle_to(game, pan, mode, seen):
            _cycle_to(game, pan, first, seen)       # back to where it was
            log.warning("%s: targeting never read %r (labels %s) - left as it was", p.tid, mode, seen)
            return "no_mode"
        frame = game.fresh()
        words = game._vision().read(region=pan["box"], img=frame)
        button = find_button(words, pan["box"], pan.get("sell"))
        if keep:
            _save(game, frame, words, kind, p.tid, "panel", stamp, capture_dir,
                  dict(info, labels=seen or [first], button=button.text if button else None))
        hides = bool((calib.get(kind) or {}).get("panel_hides_when_armed"))
        covered = under_panel(point, pan["box"]) and not hides
        if button is None:
            log.info("%s: no Set Target button on its panel (%s) - aim left as it was",
                     p.tid, [w.text for w in words][:20])
            outcome = "no_button"
        elif covered and sure:
            # known flow, and the panel stays where the point is: nothing pressed
            log.warning("%s: point %s lies under the open panel - not set", p.tid, info["point"])
            outcome = "under_panel"
        else:
            game.inp.click(button.x, button.y)
            sleep(ARM_S)
            armed = game.fresh()
            if keep:
                _save(game, armed, game._vision().read(img=armed), kind, p.tid, "armed", stamp,
                      capture_dir, info)
            if covered:
                # Capture-first, and the point may lie under the panel:
                # whether the panel hides once armed is what the armed frame
                # shows. The armed state is ended on the tower's own spot (a
                # harmless point) instead of on the panel.
                log.warning("%s: point %s may lie under the open panel - the tower's own spot was "
                            "clicked instead (see the armed capture)", p.tid, info["point"])
                game.inp.click(p.x, p.y)
                outcome = "under_panel"
            else:
                game.inp.click(*point)
            sleep(AFTER_S)
            if keep:
                after = game.fresh()
                _save(game, after, game._vision().read(img=after), kind, p.tid, "after", stamp,
                      capture_dir, info)
    finally:
        game.close_panels()
    if outcome is not None:
        if mode and not sure and mode not in first:
            _restore(game, p, first)
        return outcome
    # read the panel back: the tower is still there and (Dartling) locked
    if not game.select(p):
        return "failed" if sure else "unconfirmed"
    label = ""
    try:
        frame = game.fresh()
        pan = game.panel(p)
        label = _label(game, pan, frame)
        if keep:
            _save(game, frame, game._vision().read(region=pan["box"], img=frame), kind, p.tid, "check",
                  stamp, capture_dir, dict(info, label=label))
    finally:
        game.close_panels()
    if not sure:
        if mode and first and mode not in first:
            _restore(game, p, first)     # capture-first: back to its own targeting
        log.info("%s: target point %s tried capture-first (%s); label after: %r",
                 p.tid, info["point"], "frames kept" if keep else "capture cap reached", label)
        return "unconfirmed"
    if mode and mode not in label:
        log.warning("%s: target point set but the label reads %r, not %r", p.tid, label, mode)
        return "failed"
    log.info("%s: target point %s set (%s)", p.tid, info["point"], label or kind)
    return "set"
