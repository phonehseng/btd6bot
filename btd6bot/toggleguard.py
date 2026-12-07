"""Guard for the map-select toggles (Double Cash, Fast Track): is the click
about to land on the right row, and did the box flip afterwards?

Why
---
The toggles have no text, only an icon and a check box, and the bot clicks a
fixed point per toggle (boosts.TOGGLES). The 2026-12-04 update added a third
row (Mod Manager) and moved the stack: the fixed Fast Track point hit another
row and 18 games were played without the boost their build was tuned for,
unnoticed. This module finds each row by its ICON (template match, the
templates are cut by tools/build_toggle_icons.py) and compares that row with
the point the bot is about to click.

Modes (flag files in the repo root, like NO_RECORD / CHIMPS_WATCH)
------------------------------------------------------------------
* default  "log":     checks run and are written to logs/toggle_guard.jsonl;
                      the bot behaves exactly as before.
* TOGGLE_GUARD_ENFORCE present  "enforce": a click whose point is not on the
                      toggle's icon row is NOT made; the caller returns
                      False. Nothing else is pressed (never Esc).
* TOGGLE_GUARD_OFF present      "off": no check, no log.

A frame that cannot be judged (None, icon not found because the screen is not
map select) never blocks: only a found icon on a different row does. A
missing icon is logged as "icon not found".
"""
import json
import logging
import time
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger("btd6bot.toggleguard")

ROOT = Path(__file__).resolve().parents[1]
ENFORCE_FILE = ROOT / "TOGGLE_GUARD_ENFORCE"
OFF_FILE = ROOT / "TOGGLE_GUARD_OFF"
LOG_FILE = ROOT / "logs" / "toggle_guard.jsonl"
LOG_MAX_BYTES = 200_000          # when exceeded, the older half of the lines is dropped

# Where the toggle stack lives (fractions of the window): the icons sit left
# of the check boxes, below CHANGE HERO's badge, at the bottom-left.
ICON_BAND = (0.10, 0.17, 0.60, 1.0)          # x0, x1, y0, y1
CHECK_X = 0.156                              # centre of the check boxes
BOX_HALF = (0.008, 0.012)                    # half width / height of a box
MIN_SCORE = 0.80                             # normalised correlation of the template
# the click may be this far (fraction of height) from the icon's row centre;
# rows are about 0.05 apart, so this cannot reach the neighbour row
ROW_TOLERANCE = 0.02
# centre of the check box relative to the template's vertical centre, pixels
# at 1200 px height (the two icons are cut at slightly different heights)
BOX_OFFSET_PX = {"double_cash": 0, "fast_track": 2}
CHECK_GREEN = ((40, 120, 140), (85, 255, 255))
MIN_GREEN = 0.12

_templates = {}


def mode():
    """"off", "enforce" or "log" (the default)."""
    if OFF_FILE.exists():
        return "off"
    return "enforce" if ENFORCE_FILE.exists() else "log"


def _template(name):
    if name not in _templates:
        img = cv2.imread(str(ROOT / "assets" / f"toggle_{name}.png"))
        if img is None:
            raise FileNotFoundError(f"assets/toggle_{name}.png - run tools/build_toggle_icons.py")
        _templates[name] = img
    return _templates[name]


def locate(frame, name):
    """(row_y, score): the vertical centre (fraction of height) of toggle
    `name`'s check box row, found by its icon; (None, score) when the icon is
    not there. A frame of another size is scaled to 1920x1200 first."""
    if frame is None:
        return None, 0.0
    h, w = frame.shape[:2]
    if (w, h) != (1920, 1200):
        frame = cv2.resize(frame, (1920, 1200), interpolation=cv2.INTER_AREA)
    tpl = _template(name)
    x0, x1, y0, y1 = ICON_BAND
    ox, oy = int(x0 * 1920), int(y0 * 1200)
    band = frame[oy:int(y1 * 1200), ox:int(x1 * 1920)]
    res = cv2.matchTemplate(band, tpl, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(res)
    if score < MIN_SCORE:
        return None, float(score)
    cy = oy + loc[1] + tpl.shape[0] / 2 + BOX_OFFSET_PX[name]
    return cy / 1200, float(score)


def check_click(frame, name, point):
    """Verdict on clicking `point` (fx, fy) for toggle `name` in `frame`:
    {"ok": bool, "reason": str, "found_y", "click_y", "score"}. ok is False
    only when the icon was found and `point` lies on another row; an icon
    that cannot be found is reported but not held against the click."""
    row, score = locate(frame, name)
    out = {"ok": True, "reason": "on the icon's row", "found_y": row,
           "click_y": point[1], "score": round(score, 3)}
    if frame is None:
        out["reason"] = "no frame"
    elif row is None:
        out["reason"] = "icon not found"
    elif abs(row - point[1]) > ROW_TOLERANCE:
        out.update(ok=False, reason=f"click row {point[1]:.3f} is not the icon row {row:.3f}")
    return out


def box_on(frame, row_y):
    """Is the check box at height `row_y` showing its green check mark?"""
    h, w = frame.shape[:2]
    x0, x1 = int((CHECK_X - BOX_HALF[0]) * w), int((CHECK_X + BOX_HALF[0]) * w)
    y0, y1 = int((row_y - BOX_HALF[1]) * h), int((row_y + BOX_HALF[1]) * h)
    hsv = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    green = cv2.inRange(hsv, *CHECK_GREEN)
    return bool(np.count_nonzero(green) >= MIN_GREEN * green.size)


def verify_after(before, after, name, expected):
    """Did the box on `name`'s icon row end in state `expected` (bool), and
    did it change from `before`? {"ok", "reason", "before", "after"}; the row
    is the icon's, not the layout's fixed one. ok is None when the icon was
    not found in `after` (cannot judge)."""
    row, _ = locate(after, name)
    if row is None:
        return {"ok": None, "reason": "icon not found", "before": None, "after": None}
    row_before, _ = locate(before, name)
    was = box_on(before, row_before if row_before is not None else row) if before is not None else None
    now = box_on(after, row)
    ok = now == bool(expected)
    reason = "state as expected" if ok else f"box is {'on' if now else 'off'}, expected {'on' if expected else 'off'}"
    if ok and was == now:
        reason = "state as expected (it was already so)"
    return {"ok": ok, "reason": reason, "before": was, "after": now}


def _write(entry):
    """Append one JSON line to the bounded log (older half dropped past LOG_MAX_BYTES)."""
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > LOG_MAX_BYTES:
            lines = LOG_FILE.read_text(encoding="utf-8").splitlines()
            LOG_FILE.write_text("\n".join(lines[len(lines) // 2:]) + "\n", encoding="utf-8")
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except OSError:
        pass            # a log problem never stops the bot


def click_allowed(frame, name, point):
    """Check before clicking toggle `name` at `point`; True when the click
    may be made. Always True in "log" and "off" mode; in "enforce" mode False
    when the icon sits on another row (a warning is logged)."""
    m = mode()
    if m == "off":
        return True
    try:
        v = check_click(frame, name, point)
    except Exception as e:                      # a broken check must not block the bot
        log.warning("toggle guard check failed: %r", e)
        return True
    _write({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "event": "before", "mode": m,
            "toggle": name, **v})
    if not v["ok"]:
        log.warning("toggle guard: %s %s%s", name, v["reason"],
                    " - click NOT made" if m == "enforce" else " (log mode, clicking anyway)")
    return v["ok"] or m != "enforce"


def note_after(before, after, name, expected):
    """Log whether the toggle ended as wanted after a click (never blocks)."""
    if mode() == "off":
        return None
    try:
        v = verify_after(before, after, name, expected)
    except Exception as e:
        log.warning("toggle guard verify failed: %r", e)
        return None
    _write({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "event": "after", "toggle": name,
            "expected": bool(expected), **v})
    if v["ok"] is False:
        log.warning("toggle guard: %s %s", name, v["reason"])
    return v
