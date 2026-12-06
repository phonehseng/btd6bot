"""Paragon purchases (achievement Heavy Investment), written capture-first.

What the game asks for (bloonswiki/community research, 2026-12-06; never
seen live by this bot):
  * a Paragon can be bought once all three tier-5 upgrades of one tower kind
    stand on the map (5-x-x, x-5-x and x-x-5 - three towers, since the game
    allows one of each tier 5) and the account owns that tower's Paragon
    (data/accounts/<id>.json `paragons`);
  * selecting one of the tier-5 towers shows a Paragon upgrade on its panel,
    with the Paragon's price (data/paragons.json);
  * since v39 buying it opens a dialog with a cash slider: cash put on the
    slider on top of the price raises the Paragon's degree. Heavy Investment
    wants at least $401,626 on that slider ("extra"), in one purchase;
  * every other tower of the kind on the map is sacrificed into it.

Nothing of the button or the dialog was ever captured, so this module only
does what the calibration file (data/paragon_ui.json, CALIBRATION) says has
been confirmed. Its stages, each needing the one before:

  "panel"   (nothing confirmed): select a tier-5 tower, save the panel's
            frame and OCR words, close the panel. Nothing else is clicked.
  "dialog"  (panel.confirmed and dialog.close known): also click the Paragon
            button, save the dialog, close it with its own close button.
  "slider"  (dialog.confirmed, slider ends and amount region known): also
            move the slider to the wanted amount, save, close the dialog.
  "buy"     (buy.confirmed): move the slider and confirm the purchase.

Every capture lands in logs/achievement_captures/paragon_<what>_<time>.png
with a .json of the words read (CAPTURE_DIR), for the next calibration
step. Every screen is read before the next click; anything unexpected
closes what is open and gives up for the game.

Which Paragon (plan_choice): the slider's end was given as 3.15x the
Paragon's price for the Apex Plasma Master on Easy ($127,500 -> $401,625),
but not whether that is the total paid or the slider amount alone. The
achievement's $401,626 is one dollar over that figure, so the dart Paragon
on Easy cannot do it either way. The cheapest owned Paragon whose slider
reaches $401,626 under BOTH readings is chosen (slider_max_bounds).
"""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path

from . import towers as T
from .vision import norm

log = logging.getLogger("paragon")

ROOT_DIR = Path(__file__).resolve().parents[1]
PARAGONS_FILE = ROOT_DIR / "data" / "paragons.json"
CALIBRATION = ROOT_DIR / "data" / "paragon_ui.json"
ACHIEVEMENTS_FILE = ROOT_DIR / "data" / "game_data" / "achievements.json"
CAPTURE_DIR = ROOT_DIR / "logs" / "achievement_captures"

STAGES = ("panel", "dialog", "slider", "buy")
# The slider is set this much over the achievement's goal: the dialog shows
# a rounded amount, and the game may count a dollar less than it shows.
EXTRA_MARGIN = 1000
# A price word within this share of the table price is taken for the
# Paragon's price (the table is a community one; the game may round).
PRICE_TOLERANCE = 0.12
# Slider moves while looking for the wanted amount (bisection steps).
SLIDER_STEPS = 9
# The slider's end is "cash-limited" when the price plus the amount it gives
# is within this share of the cash in hand: the game stopped it there.
CASH_LIMIT_SHARE = 0.03
DIALOG_WAIT_S = 0.8          # after a click, before reading the screen
CHEAP_PROBE_WORDS = ("paragon",)


# -- data -------------------------------------------------------------------------
def _json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def paragon_table():
    """{tower kind: {"name", "medium"}} from data/paragons.json."""
    return _json(PARAGONS_FILE).get("paragons") or {}


def paragon_name(kind):
    return (paragon_table().get(kind) or {}).get("name")


def paragon_price(kind, family="easy"):
    """The Paragon's price on a price family (easy/medium/hard/impoppable),
    from its Medium cost with the game's upgrade-price rounding; None for a
    tower without a Paragon."""
    entry = paragon_table().get(kind)
    if not entry:
        return None
    return T.price(entry["medium"], family, kind="upgrade")


def heavy_investment_goal():
    """The achievement's goal ($401,626 extra), from the game's own data
    (data/game_data/achievements.json, type AchievementHeavyInvestment)."""
    for a in _json(ACHIEVEMENTS_FILE) or []:          # a list of the game's achievement entries
        if isinstance(a, dict) and a.get("type") == "AchievementHeavyInvestment":
            return int(a["goal"])
    raise KeyError("AchievementHeavyInvestment not in data/game_data/achievements.json")


def extra_target():
    """Slider amount the bot aims for: the goal plus EXTRA_MARGIN."""
    return heavy_investment_goal() + EXTRA_MARGIN


def slider_factor():
    """The slider's end as a multiple of the Paragon's price, from the one
    reference figure in data/paragons.json (Apex Plasma Master on Easy:
    $401,625 at the slider's end for a $127,500 Paragon -> 3.15)."""
    ref = _json(PARAGONS_FILE).get("slider_reference") or {}
    return ref["with_slider_max"] / ref["price"]


def slider_max_bounds(kind, family="easy"):
    """(low, high): the most the slider can take for this Paragon, under the
    two readings of the reference figure - the total paid at the slider's
    end (slider = factor - 1 times the price) or the slider amount alone
    (factor times the price). Assumes no other tower of the kind is
    sacrificed: their cash shares the slider's cap (community calculators,
    v39+), so the build keeps exactly the three tier-5 towers."""
    price = paragon_price(kind, family)
    if price is None:
        return None
    f = slider_factor()
    return round(price * (f - 1)), round(price * f)


def tier5_trio_cost(kind, family="easy"):
    """Table price of the cheapest three tier-5 towers of `kind`: 5-0-0,
    0-5-0 and 0-0-5 (the build's crosspaths add their own tiers)."""
    return sum(T.total_cost(kind, c, family) for c in ("5-0-0", "0-5-0", "0-0-5"))


def plan_choice(owned, family="easy", extra=None):
    """The owned Paragon that gets Heavy Investment for the least cash,
    as (kind, {"price", "trio", "extra", "total", "slider_low", "slider_high"}).
    Only Paragons whose slider takes `extra` under both readings
    (slider_max_bounds low end) are considered. None when none fits."""
    extra = extra_target() if extra is None else extra
    best = None
    for kind in paragon_table():
        if not owned.get(kind):
            continue
        low, high = slider_max_bounds(kind, family)
        if low < extra:
            continue
        price = paragon_price(kind, family)
        trio = tier5_trio_cost(kind, family)
        info = {"price": price, "trio": trio, "extra": extra, "total": price + trio + extra,
                "slider_low": low, "slider_high": high}
        if best is None or info["total"] < best[1]["total"]:
            best = (kind, info)
    return best


# -- calibration --------------------------------------------------------------------
def load_calibration(path=None):
    """data/paragon_ui.json as a dict ({} when missing: stage "panel")."""
    return _json(path or CALIBRATION)


def stage(calib):
    """How far the purchase may go (STAGES), from what the calibration file
    says was confirmed live. Each stage needs every one before it."""
    panel = calib.get("panel") or {}
    dialog = calib.get("dialog") or {}
    if not panel.get("confirmed") or not dialog.get("close"):
        return "panel"
    if not dialog.get("confirmed") or not dialog.get("slider") or not dialog.get("amount_region"):
        return "dialog"
    if not (calib.get("buy") or {}).get("confirmed") or not dialog.get("confirm"):
        return "slider"
    return "buy"


def readiness_reasons(calib, freeplay_wanted):
    """Why a build with a `do: paragon` step may not be auto-played yet
    (strategy.readiness). Capture games are allowed only when the owner
    switched them on (allow_capture_games): each one is a normal Easy win
    that also saves screens, and costs ~30 minutes."""
    reasons = []
    st = stage(calib)
    capture_ok = bool(calib.get("allow_capture_games"))
    if st != "buy" and not capture_ok:
        reasons.append(f"paragon purchase not calibrated (stage {st}: the Paragon button and dialog were "
                       f"never captured; data/paragon_ui.json, docs in btd6bot/paragon.py)")
    if freeplay_wanted:
        fp = calib.get("freeplay") or {}
        if not (fp.get("confirmed") and (calib.get("leave") or {}).get("confirmed")) and not capture_ok:
            reasons.append("freeplay continuation not calibrated (Victory screen's Freeplay button and the "
                           "pause menu's Home never captured; data/paragon_ui.json freeplay/leave)")
    return reasons


# -- screen reading (pure: tested offline) ---------------------------------------------
def parse_amount(text):
    """Dollars in an OCR text ("$401,626", "401.626", "$1.2M" is not read):
    the longest digit run with its thousands separators, or None."""
    if not text:
        return None
    t = text.replace("O", "0").replace("o", "0")
    runs = re.findall(r"\d[\d,. ]*\d|\d", t)
    if not runs:
        return None
    best = max(runs, key=lambda r: len(re.sub(r"\D", "", r)))
    digits = re.sub(r"\D", "", best)
    return int(digits) if digits else None


def _inside(w, box):
    x0, y0, x1, y1 = box
    return x0 <= w.x <= x1 and y0 <= w.y <= y1


def find_paragon_button(words, box, kind, price):
    """Where the Paragon upgrade sits on an open upgrade panel, as
    {"at": (fx, fy), "via": "word" | "price", "text", "price"} or None.

    "word": a word reading "paragon" or the Paragon's own name (data/
    paragons.json) inside the panel box; "price": a price within
    PRICE_TOLERANCE of the table price (a tier-5 upgrade never costs that
    much). A word wins over a price. Real-money text is never a button."""
    from .achtasks import real_money
    name = norm(paragon_name(kind) or "")
    found = None
    for w in words:
        if not _inside(w, box) or real_money(w.text):
            continue
        n = norm(w.text)
        if "paragon" in n or (name and len(n) >= 6 and (n in name or name in n)):
            return {"at": (w.x, w.y), "via": "word", "text": w.text, "price": None}
        v = parse_amount(w.text) if "$" in w.text or n.isdigit() else None
        if price and v and abs(v - price) <= PRICE_TOLERANCE * price and found is None:
            found = {"at": (w.x, w.y), "via": "price", "text": w.text, "price": v}
    return found


def dialog_shown(words, calib):
    """Is the Paragon dialog on screen? One of its confirmed words
    (calibration dialog.words, default "paragon") and no real-money text."""
    from .achtasks import real_money
    keys = [norm(k) for k in ((calib.get("dialog") or {}).get("words") or CHEAP_PROBE_WORDS)]
    if any(real_money(w.text) for w in words):
        return False
    return any(k in norm(w.text) for w in words for k in keys)


# -- captures -----------------------------------------------------------------------
def capture(img, words, what, extra=None, folder=None):
    """Save a frame and the words read on it (paragon_<what>_<time>.png and
    .json) for calibration. Never raises: a failed save must not break a
    game. Returns the png path (None when nothing was saved)."""
    try:
        from .vision import save
        folder = Path(folder or CAPTURE_DIR)
        stem = f"paragon_{what}_{time.strftime('%Y%m%d_%H%M%S')}"
        png = folder / f"{stem}.png"
        if img is not None:
            save(img, png)
        record = {"what": what, "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                  "words": [{"text": w.text, "x": round(w.x, 4), "y": round(w.y, 4),
                             "w": round(w.w, 4), "h": round(w.h, 4), "conf": round(w.conf, 3)}
                            for w in (words or [])],
                  **(extra or {})}
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{stem}.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
        log.info("paragon capture saved: %s (%d words)", png, len(words or []))
        return png
    except Exception:
        log.exception("paragon capture %s failed", what)
        return None


# -- the purchase ---------------------------------------------------------------------
class ParagonBuyer:
    """One attempt at the Paragon purchase on a live Game (see the module
    doc for the stages). run() returns:
      "captured"   the stage's screens were saved and everything closed again;
      "bought"     the Paragon was bought with the slider at >= the target;
      "wait"       the slider stops short only for want of cash: later;
      "short"      the slider's end is under the target whatever the cash;
      "no_button"  the panel shows no Paragon upgrade (kept as a capture);
      "unexpected" something else was on screen: closed, given up;
      "refused"    the match screen is not showing: nothing clicked."""

    def __init__(self, game, calib=None, sleep=time.sleep, capture_dir=None):
        self.g = game
        self.calib = calib if calib is not None else load_calibration()
        self.stage = stage(self.calib)
        self.sleep = sleep
        self.capture_dir = capture_dir
        self.amount = None        # slider amount last read
        self.seen = []            # what was seen, step by step, for the log

    # small helpers over Game ------------------------------------------------------
    def _read(self, region=(0, 0, 1, 1)):
        f = self.g.fresh()
        return f, self.g._vision().read(region=region, img=f)

    def _save(self, f, words, what, **extra):
        capture(f, words, what, dict(extra, stage=self.stage), folder=self.capture_dir)

    def _close_dialog(self):
        """Close the dialog with its own close button (calibrated point) and
        check it is gone. True when it is."""
        at = (self.calib.get("dialog") or {}).get("close")
        if not at:
            return False
        self.g.inp.click(*at)
        self.sleep(DIALOG_WAIT_S)
        f, words = self._read()
        if dialog_shown(words, self.calib):
            self._save(f, words, "dialog_not_closed")
            log.error("paragon: the dialog is still open after its close button - left as it is")
            return False
        return True

    # the flow ---------------------------------------------------------------------
    def run(self, p, price, extra, cash):
        """Try the purchase from tier-5 tower p (Placed). price: the
        Paragon's table price; extra: slider amount wanted; cash: in hand."""
        if not self.g.screen_ok():
            return "refused"
        if not self.g.select(p):
            log.info("paragon: %s's panel did not open", p.tid)
            return "unexpected"
        box = self.g.panel(p)["box"]
        f, words = self._read(box)
        button = find_paragon_button(words, box, p.kind, price)
        self._save(f, words, "panel", tower=p.tid, kind=p.kind, cross=p.crosspath, price=price,
                   cash=cash, button=button, costs=self._costs(p, f))
        if button is None:
            log.warning("paragon: no Paragon upgrade on %s's panel (%s) - words: %s", p.tid, p.crosspath,
                        " | ".join(w.text for w in words[:30]))
            self.g.deselect(p)
            return "no_button"
        log.info("paragon: %s's panel shows the Paragon upgrade (%s: %r)", p.tid, button["via"], button["text"])
        if self.stage == "panel":
            self.g.deselect(p)
            return "captured"
        # the confirmed button opens the dialog; where to click comes from the
        # calibration when it has a point, else the word itself
        at = (self.calib.get("panel") or {}).get("button_offset")
        click = (button["at"][0] + at[0], button["at"][1] + at[1]) if at else button["at"]
        self.g.inp.click(*click)
        self.sleep(DIALOG_WAIT_S)
        f, words = self._read()
        if not dialog_shown(words, self.calib):
            self._save(f, words, "after_button")
            log.error("paragon: no Paragon dialog after the button - words: %s",
                      " | ".join(w.text for w in words[:30]))
            self.g.close_panels()
            return "unexpected"
        self._save(f, words, "dialog", price=price, cash=cash)
        if self.stage == "dialog":
            return "captured" if self._close_dialog() else "unexpected"
        got = self._set_slider(extra, price, cash)
        f, words = self._read()
        self._save(f, words, "slider", wanted=extra, amount=self.amount, result=got)
        if got != "ok" or self.stage == "slider":
            closed = self._close_dialog()
            if not closed:
                return "unexpected"
            return "captured" if got == "ok" else got
        return self._confirm(p, price, cash)

    def _costs(self, p, f):
        try:
            return self.g.path_costs(p, f)
        except Exception:
            return None

    def _amount(self):
        region = tuple((self.calib.get("dialog") or {})["amount_region"])
        f, words = self._read(region)
        text = " ".join(w.text for w in sorted(words, key=lambda w: w.x))
        self.amount = parse_amount(text)
        return self.amount

    def _slide_to(self, frac, frm):
        """Drag the slider's handle from fraction `frm` of its track to
        `frac` (0 = left end, 1 = right end) and read the amount."""
        s = self.calib["dialog"]["slider"]
        (lx, ly), (rx, ry) = s["left"], s["right"]
        pos = lambda t: (lx + (rx - lx) * t, ly + (ry - ly) * t)    # noqa: E731
        self.g.inp.drag(*pos(frm), *pos(frac))
        self.sleep(0.3)
        return self._amount()

    def _set_slider(self, extra, price, cash):
        """Move the slider to the least position that shows >= extra.
        Returns "ok", "wait" (cash stops it short), "short" (its end is short
        of extra whatever the cash) or "unexpected" (no amount read)."""
        top = self._slide_to(1.0, 0.0)
        if top is None:
            log.error("paragon: the slider amount could not be read at the slider's end")
            return "unexpected"
        if top < extra:
            limited = cash is not None and price + top >= (1 - CASH_LIMIT_SHARE) * cash
            log.warning("paragon: the slider's end gives $%s, under the $%s wanted (%s)", top, extra,
                        "cash-limited: waits" if limited else "the Paragon's own cap")
            return "wait" if limited else "short"
        lo, hi, at = 0.0, 1.0, 1.0
        guess = min(1.0, extra / top * 1.02)          # a linear slider lands here
        for _ in range(SLIDER_STEPS):
            frac = guess if guess is not None else (lo + hi) / 2
            guess = None
            amount = self._slide_to(frac, at)
            at = frac
            if amount is not None and amount >= extra:
                hi = frac
                if amount <= extra * 1.01:
                    break
            else:
                lo = frac
        if at != hi:
            self._slide_to(hi, at)
        if (self.amount or 0) < extra:
            self._slide_to(1.0, hi)                   # fall back to the end, read above as enough
        return "ok" if (self.amount or 0) >= extra else "unexpected"

    def _confirm(self, p, price, cash):
        """Press the dialog's confirm button and check the purchase: the
        cash fell by about the price plus the slider amount."""
        before = self.g.cash_stable()
        self.g.inp.click(*self.calib["dialog"]["confirm"])
        self.sleep(1.5)
        f, words = self._read()
        self._save(f, words, "after_confirm", amount=self.amount, cash_before=before)
        after = self.g.cash_stable()
        paid = None if before is None or after is None else before - after
        want = price + (self.amount or 0)
        if paid is not None and paid >= 0.9 * want:
            log.info("paragon: bought %s from %s, slider $%s (cash %s -> %s)", paragon_name(p.kind),
                     p.tid, self.amount, before, after)
            return "bought"
        log.error("paragon: confirm pressed, cash %s -> %s against $%s expected - not counted as bought",
                  before, after, want)
        return "unexpected"


def sacrifice_others(game, p):
    """After a purchase: the Paragon stands where p stood, every other tower
    of its kind went into it. Drops them from game.towers and marks p."""
    for tid in [t for t, q in game.towers.items() if q.kind == p.kind and t != p.tid]:
        game.towers.pop(tid, None)
    p.paragon = True
