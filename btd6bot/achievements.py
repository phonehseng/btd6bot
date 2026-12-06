"""Achievements screen: read every card's status and claim finished rewards.

Main menu -> ribbon badge (left column) -> a two-column grid of cards:
  yellow card + COLLECT   finished, reward (Monkey Money) not yet claimed
  "COMPLETE"              finished and claimed
  blue card + NN%         in progress
The list is scrolled with the mouse wheel (one tick ~ 3.5% of the screen,
one card row ~ 29%). Results go to data/achievements_state.json so the planner
can aim for what is missing. Collecting is a free reward, never a purchase.

The game sorts the list by completion: in-progress cards by percentage, highest
first, and claimed ("COMPLETE") cards at the bottom (both saved scans show it:
VXORVHFCB 80, 77, 55, 40, 25 ... 0 %; SFYOSHHYV 96, 92, 90 ... 0 %, then 55
COMPLETE cards). A finished card waiting for its COLLECT click is at 100 %, so
it sits at the top - which is what claim() relies on.
"""
import json
import logging
import math
import re
import time
from pathlib import Path

from .vision import norm

log = logging.getLogger("achievements")

STATE = Path(__file__).resolve().parents[1] / "data" / "achievements_state.json"
CATALOG = Path(__file__).resolve().parents[1] / "data" / "achievements.json"

SCAN_DUMP = Path(__file__).resolve().parents[1] / "logs" / "achievement_scan"

BADGE = (0.044, 0.32)      # achievements ribbon on the main menu (left column)
LIST_POINT = (0.5, 0.6)    # where to hover while scrolling
WHEEL_TICK = 0.035         # one mouse-wheel tick scrolls ~3.5% of the screen
ROW_PITCH = 0.288          # vertical distance between card rows
# How far one page may scroll. A card row is only parsed when its title,
# description and status line are all on screen, which the part of the
# screen the list shows (LIST_VISIBLE) allows over a scroll range of
# LIST_VISIBLE - CARD_HEIGHT. A page step longer than that lets a row go
# from "cut off at the bottom" on one read to "cut off at the top" on the
# next, and it is never read whole. 15 ticks (0.525) did exactly that: the
# 2026-12-05 scan, which reached the end of the list, has no You've Got the
# Power, Decorated Hero, Red and Blue Makes..., Infrared, Superior Bloons
# Master, Super BAD, Team Player, Side Quest, World League Training or Life
# Experience (the account holds 188,405 Beast Handler XP, over WLT's
# 150,000) - claimed cards lost one row in every few - and a few rows came
# back as garbled duplicates read with their titles half under the header
# ("eRLeAGL", "seAsoneD"). Both heights are estimates (no capture of the
# list is kept yet: the scan now saves its pages to SCAN_DUMP, which
# settles them); TICK_SLACK allows for ticks that scroll further than
# WHEEL_TICK. That gives 10 ticks (0.35 of the screen) a page.
LIST_VISIBLE = 0.75        # share of the screen height the card list shows
CARD_HEIGHT = 0.26         # one card, title to status line and its frame
TICK_SLACK = 1.3
SCROLL_TICKS = int((LIST_VISIBLE - CARD_HEIGHT) / (WHEEL_TICK * TICK_SLACK))
COLLECT_WORDS = ("collect", "collegt", "colleci")
CLAIM_PAGES = 4            # claim(): pages it may scroll through at most
# The screen's own title ("ACHIEVEMENTS", OCR'd "AcHlevements"): never a card
# title. In the 2026-12-05 scan it was filed as a COMPLETE card with the tail
# of Sapper's description under it.
HEADER_WORDS = ("achievements",)
# Matching a card to the catalog by its description (_desc_match), for a
# title the OCR garbled: the best catalog description must score at least
# DESC_MATCH and beat the next best by DESC_MARGIN (siblings such as "Pop
# 100 / 500 Golden Bloons" differ in their numbers only, and a tie between
# them is no answer). Calibrated on the 2026-12-05 scan's real OCR
# (tests/test_achievement_scan_offline.py): every card whose title was read
# right resolves by its description alone to the same name.
DESC_MATCH = 0.75
DESC_MARGIN = 0.03
DESC_PARTIAL_MIN = 15      # a description this long may be a cut-off part of the card's text

# scan(): when the walk down the list ends. It used to end after two pages
# in a row that brought no new card, or after 40 pages. The 2026-11-08 scan
# read 107 cards and stopped at "What is this new Bloonery?", although the
# claimed cards are listed in catalog order and about a dozen more came
# after it (Who's the Boss?, Apotheosis, World League Training...): a
# stretch of cards it could not tell apart or read at all ("???" hidden
# cards, near-identical Boss cards) looks just like the end of the list.
# Now the end is where scrolling stops moving the list - the same page read
# twice more after a refocus - and a run of pages without anything new only
# ends the walk after STALE_PAGES of them.
STALE_SCREENS = 3.15       # list scrolled without a new card before giving up (6 pages of 15 ticks)
STALE_PAGES = math.ceil(STALE_SCREENS / (SCROLL_TICKS * WHEEL_TICK))
END_REPEATS = 2            # unchanged pages in a row (the list no longer moves) = its end
PAGE_SLACK = 1.5           # page limit: the pages the catalog needs, times this


def page_limit(n_cards):
    """Pages scan() may read for a list of n_cards cards (two per row,
    ROW_PITCH apart, SCROLL_TICKS x WHEEL_TICK of the screen per page),
    with PAGE_SLACK for wheel ticks the game drops, plus the first page and
    the END_REPEATS reads that find the end. 162 cards: 104 pages."""
    rows_per_page = SCROLL_TICKS * WHEEL_TICK / ROW_PITCH
    return math.ceil(math.ceil(n_cards / 2) / rows_per_page * PAGE_SLACK) + 1 + END_REPEATS + 1


def _page_key(words):
    """What a page shows, to tell whether a scroll moved the list: every
    word's text with its height on the screen."""
    return frozenset((norm(w.text), round(w.y, 2)) for w in words if norm(w.text))


def _is_collect(text):
    """The COLLECT button: one word. A description that starts with
    "Collect" is not one - "Our Powers Combined" ("Collect at least 12
    different Powers") was read as claimable in every scan and its text
    clicked as if it were the button."""
    n = norm(text)
    return " " not in text.strip() and any(n.startswith(c) for c in COLLECT_WORDS)


def _catalog_entries():
    """The catalog's entries (data/achievements.json), [] when unreadable."""
    try:
        data = json.loads(CATALOG.read_text(encoding="utf-8"))
        return [a for a in data if isinstance(a, dict) and a.get("name")]
    except (OSError, ValueError, TypeError):
        return []


def _catalog_names():
    """{normalised name: name} of every catalog achievement."""
    return {norm(a["name"]): a["name"] for a in _catalog_entries()}


def _catalog_descs():
    """{name: in-game description} of every catalog achievement, for cards
    whose title the OCR garbled (_desc_match)."""
    return {a["name"]: a["description"] for a in _catalog_entries() if a.get("description")}


def _is_header(text):
    """The list screen's own title, "ACHIEVEMENTS" (however the OCR spells
    it, e.g. "AcHlevements"), which is never a card's title."""
    import difflib
    n = norm(text)
    return any(len(n) <= len(h) + 2 and difflib.SequenceMatcher(None, n, h).ratio() >= 0.8
               for h in HEADER_WORDS)


def _past_finished(cards, claimed):
    """Does this page reach below the finished cards? True when it shows an
    in-progress card, or a COMPLETE one this claim pass did not just claim
    (claimed cards may keep their place until the list is reopened)."""
    return any(c["status"] == "progress" or (c["status"] == "complete" and c["name"] not in claimed)
               for c in cards)


def _numbers(text):
    """The numbers of a text: "Win 50 times..." -> ("50",). Thousands
    separators are dropped and an o/O the OCR read inside a number is a 0,
    as on the real cards: "Rope in 3,0o0 MoAB-Class" -> ("3000",),
    "Redeploy1,oo0 monkey" -> ("1000",)."""
    t = text or ""
    while True:      # each pass turns an o right after a digit or separator; "oo" takes two
        fixed = re.sub(r"(?<=[\d,])[oO]", "0", t)
        if fixed == t:
            break
        t = fixed
    t = re.sub(r"(?<=\d),(?=\d{3})", "", t)
    return tuple(re.findall(r"\d+", t))


def _partial_ratio(short, long):
    """How well `short` matches its best-aligned stretch of `long` (0..1):
    a description cut off by the card's edge or the screen is part of the
    catalog text ("Complete a game of CHiMPS with more than")."""
    import difflib
    if not short or not long:
        return 0.0
    if len(short) >= len(long):
        return difflib.SequenceMatcher(None, short, long, autojunk=False).ratio()
    best = 0.0
    sm = difflib.SequenceMatcher(None, short, long, autojunk=False)
    for block in sm.get_matching_blocks():
        start = max(0, min(block.b - block.a, len(long) - len(short)))
        r = difflib.SequenceMatcher(None, short, long[start:start + len(short)], autojunk=False).ratio()
        best = max(best, r)
    return best


def _desc_match(desc, descs):
    """The catalog name whose description this OCR'd card description is,
    or None. Scored by similarity (the whole text, or for a long enough
    piece its best-aligned stretch of the catalog text), plus a little for
    a shared number and a lot off when they share none: siblings like "Pop
    100 / 500 Golden Bloons" differ only there. The best must reach
    DESC_MATCH and lead the runner-up by DESC_MARGIN."""
    import difflib
    d = norm(desc)
    if len(d) < 10 or not descs:
        return None
    nums = set(_numbers(desc))
    scored = []
    for name, text in descs.items():
        c = norm(text)
        if not c:
            continue
        score = difflib.SequenceMatcher(None, d, c, autojunk=False).ratio()
        if len(d) >= DESC_PARTIAL_MIN:
            score = max(score, 0.95 * _partial_ratio(d, c))
        cn = set(_numbers(text))
        if nums and cn:
            # a shared number counts, none shared rules it out ("Complete 50
            # 0ayss-ys": the garbled "Od" adds a "0" that is no number)
            score += 0.05 if nums & cn else -0.25
        elif nums:
            score -= 0.05          # the card has a number its catalog text lacks
        scored.append((score, name))
    scored.sort(reverse=True)
    if not scored or scored[0][0] < DESC_MATCH:
        return None
    if len(scored) > 1 and scored[0][0] - scored[1][0] < DESC_MARGIN:
        return None
    return scored[0][1]


def resolve_card(card, catalog, descs=None):
    """(catalog name, how) for an OCR'd card: how is "name" when its title
    matches a catalog name, "desc" when only its description does
    (_desc_match), or (None, None). A title match wins over the
    description: the text under a title may belong to the card below when
    the row is cut off."""
    import difflib
    if not catalog:
        return None, None
    n = norm(card.get("name") or "")
    if n in catalog:
        return catalog[n], "name"
    if n:
        hit = difflib.get_close_matches(n, list(catalog), n=1, cutoff=0.8)
        if hit:
            return catalog[hit[0]], "name"
    name = _desc_match(card.get("desc") or "", descs or {})
    return (name, "desc") if name else (None, None)


def _same_card(card, seen, catalog):
    """Key of an already-seen card that is this one under another OCR spelling.

    The description fallback only joins two cards whose descriptions carry
    the same numbers: sibling achievements differ in little but their count
    ("Win 25 times with Monkey Teams" / "Win 50 times ...", "Defeat a Tier 1
    Boss" / "Tier 5", "Pop 100 Golden Bloons" / "500"), and their texts are
    0.92-0.96 alike - above the 0.85 bar - so a garbled title made the scan
    file one under the other and count the page as "nothing new" (the
    2026-11-08 scan has no Team Player, Glittering Gold, Superior/Ultimate
    Bloons Master, Who's the Boss?, Challenger, Challenge Apprentice)."""
    import difflib
    n = norm(card["name"])
    if catalog:
        hit = difflib.get_close_matches(n, list(catalog), n=1, cutoff=0.8)
        if hit:
            return catalog[hit[0]]
    d = norm(card["desc"])
    nums = _numbers(card["desc"])
    for key, rec in seen.items():
        if difflib.SequenceMatcher(None, n, norm(key)).ratio() > 0.8:
            return key
        if (len(d) > 12 and _numbers(rec["desc"]) == nums
                and difflib.SequenceMatcher(None, d, norm(rec["desc"])).ratio() > 0.85):
            return key
    return None


def _catalog_title(text, catalog):
    """A title the OCR read with its spaces ("Power User"): the catalog key
    it closely matches, or None. Without this a spaced title was dropped -
    parse_cards took only single tokens as titles - and the card was lost:
    the 2026-11-08 scan has no Power User card although Empowered read 8 %
    (8 Power uses, so Power User was at 32 %), nor Kali Maaaaaaaa or 12 Tasks
    of Monk-ules (Modysseus Rises read 4 %: two Odysseys done)."""
    import difflib
    if not catalog:
        return None
    hit = difflib.get_close_matches(norm(text), list(catalog), n=1, cutoff=0.85)
    return hit[0] if hit else None


def parse_cards(words, catalog=None):
    """Group OCR words into cards: [{name, desc, status, progress, collect_xy}]."""
    catalog = catalog if catalog is not None else {}
    cards = []
    # the screen title: no card title sits on or above it (a card scrolled
    # half under it shows a garbled title)
    header_y = max((w.y for w in words if _is_header(w.text)), default=None)
    # card titles: single tokens (OCR glues bold title words together) that are
    # immediately followed by a sentence-like description just below them
    for w in words:
        if _is_header(w.text) or (header_y is not None and w.y <= header_y + 0.02):
            continue
        n = norm(w.text)
        if " " in w.text.strip():
            # a title read with its spaces counts when it is a catalog name
            # (descriptions are sentences and match none)
            n = _catalog_title(w.text, catalog)
            if n is None:
                continue
        if len(n) < 4 or _is_collect(w.text) or n in ("complete", "search"):
            continue
        if re.fullmatch(r"[0-9$%/]+", n):
            continue
        col = 0 if w.x < 0.5 else 1
        desc = [d for d in words if " " in d.text.strip() and (d.x < 0.5) == (col == 0)
                and 0.015 < d.y - w.y < 0.09]
        if not desc:
            continue
        name = catalog.get(n, w.text)
        below = [d for d in words if (d.x < 0.5) == (col == 0) and 0.0 < d.y - w.y < ROW_PITCH - 0.04]
        status, progress, collect_xy = "unknown", None, None
        for d in below:
            dn = norm(d.text)
            if _is_collect(d.text):
                status, collect_xy = "collect", (d.x, d.y)
            elif dn == "complete" and " " not in d.text.strip():
                status = "complete"  # the status label, not "Complete a race..." text
            elif d.text.strip().endswith("%"):
                m = re.search(r"(\d+)\s*%", d.text)
                if m and status == "unknown":
                    status, progress = "progress", int(m.group(1))
        cards.append({"name": name, "desc": " ".join(d.text for d in sorted(desc, key=lambda d: d.y)),
                      "status": status, "progress": progress, "collect_xy": collect_xy, "y": w.y})
    return cards


class Achievements:
    def __init__(self, screen, inp, menus):
        self.s = screen
        self.inp = inp
        self.menus = menus

    def open(self):
        """From the main menu. Returns True when the achievements list shows."""
        if self.menus.identify() != "main_menu":
            return False
        self.inp.click(*BADGE)
        end = time.time() + 6
        while time.time() < end:
            self.menus.read()
            if self.menus.has("achievements", "achlevements", "achievement"):
                return True
            time.sleep(0.3)
        return False

    def close(self):
        self.inp.click(0.044, 0.055)  # back arrow
        self.menus.wait_for("main_menu", timeout=5)

    def _focus_list(self):
        """The list only takes mouse-wheel input after a press inside it: a
        tiny drag on description text (no buttons there) does that."""
        self.inp.drag(0.25, 0.86, 0.25, 0.85, steps=2)
        time.sleep(0.2)

    def _claim(self, xy):
        self.inp.click(*xy)
        time.sleep(1.0)
        # reward popups: "20 / Monkey Money" (any click) or "CLAIMED" with an OK
        # button (bigger rewards, e.g. Monkey Money + an Insta Monkey)
        for _ in range(5):
            self.menus.read()
            if self.menus.has("achievements", "achlevements") and not self.menus.has("claimed"):
                return
            ok = self.menus.find("ok")
            if ok and ok.y > 0.8:
                self.inp.click(ok.x, ok.y)
            else:
                self.inp.click(0.5, 0.6)
            time.sleep(0.9)

    def claim(self, max_pages=CLAIM_PAGES):
        """Claim finished rewards without reading the whole list - for when
        the ribbon shows its "!" badge. Ends on the main menu; returns the
        names claimed.

        Log evidence (2026-10-22): the badge used to start the full scan,
        204 s (01:58:40-02:02:04, 97 cards read for 4 rewards) and 192 s
        (02:26:52-02:30:04, 92 cards for 1) only 28 minutes apart. As the
        list is sorted by completion (module notes), the COLLECT buttons are
        on the first page; the walk stops at the first page that also shows
        an unfinished or claimed card, since everything below is the same."""
        if not self.open():
            log.warning("could not open achievements")
            return []
        catalog = _catalog_names()
        claimed = []
        try:
            for _ in range(max_pages):
                cards = self._claim_visible(catalog, claimed)
                if not cards or _past_finished(cards, claimed):
                    break  # below the finished cards (or nothing readable at all)
                self._focus_list()  # every card on this page was finished: look further
                self.inp.scroll(-SCROLL_TICKS, *LIST_POINT)
                time.sleep(0.5)
        finally:
            self.close()
        log.info("achievements: %d rewards claimed %s", len(claimed), claimed)
        self._mark_claimed(claimed, catalog)
        return claimed

    def _claim_visible(self, catalog, claimed, most=8):
        """Claim every COLLECT button on the current page, one at a time with
        a fresh read before each: a claimed card may move to the bottom of
        the list, shifting the others, so positions from an older read could
        miss. Returns the page's cards as last read; `claimed` collects the
        names."""
        cards = []
        for _ in range(most):  # bounded, like everything that clicks in a loop
            cards = parse_cards(self.menus.read(), catalog)
            todo = [c for c in cards if c["status"] == "collect"]
            if not todo or todo[0]["name"] in claimed:
                break  # nothing (more) to claim, or a button that did not take
            self._claim(todo[0]["collect_xy"])
            claimed.append(todo[0]["name"])
        return cards

    @classmethod
    def _mark_claimed(cls, names, catalog):
        """Mark claimed cards COMPLETE in the saved progress, so the planner
        stops aiming at them before the next full scan."""
        if not names:
            return
        try:
            data = json.loads(STATE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return  # no full scan saved yet: the next one records everything
        cards = data.get("cards", {})
        for name in names:
            key = _same_card({"name": name, "desc": ""}, cards, catalog) or name
            cards.setdefault(key, {"desc": "", "progress": None}).update(status="complete", progress=None)
        extra = {k: v for k, v in data.items() if k not in ("scanned_at", "cards")}
        cls.save(cards, scanned_at=data.get("scanned_at"), extra=extra)

    def _dump_page(self, page, words, cards):
        """Save what one page of the scan saw - the frame (JPEG) and every
        OCR word with its position, plus the cards parsed from them - to
        SCAN_DUMP/page_NNN.*, so a card the scan missed can be looked up
        and the reader replayed offline. Only with the real menu reader
        (it keeps the frame it read); a failure never stops the scan."""
        frame = getattr(self.menus, "last_frame", None)
        if frame is None:
            return
        try:
            import cv2
            SCAN_DUMP.mkdir(parents=True, exist_ok=True)
            stem = SCAN_DUMP / f"page_{page:03d}"
            cv2.imwrite(str(stem.with_suffix(".jpg")), frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
            stem.with_suffix(".json").write_text(json.dumps({
                "words": [[w.text, round(w.x, 4), round(w.y, 4), round(w.w, 4), round(w.h, 4),
                           round(w.conf, 3)] for w in words],
                "cards": [{k: c.get(k) for k in ("name", "desc", "status", "progress", "y", "resolved", "how")}
                          for c in cards]}, ensure_ascii=False, indent=0), encoding="utf-8")
        except Exception as e:      # the dump is evidence, never a reason to stop
            log.warning("achievements: page %d not saved (%r)", page, e)

    @staticmethod
    def _clear_dump():
        """Keep only the latest scan's pages in SCAN_DUMP."""
        if not SCAN_DUMP.is_dir():
            return
        for f in SCAN_DUMP.glob("page_*.*"):
            try:
                f.unlink()
            except OSError:
                pass

    @staticmethod
    def _better(new, old):
        """Is reading `new` of a card better than `old`? A card matched by
        its title beats one matched only by its description (the text under
        a title cut off at the edge may be another card's), then a reading
        with a status beats an "unknown" one; between two equal readings the
        later one stands (it is the more recent screen)."""
        def rank(r):
            return (r.get("how") != "desc", r.get("status") != "unknown")
        return rank(new) >= rank(old)

    def scan(self, collect=True, max_pages=None):
        """Walk the whole list; claim rewards; return {name: card}. Ends on main menu.

        Every card is filed under its catalog name: by its title, or by its
        description when the OCR garbled the title (resolve_card). A card
        neither matches is kept aside in the saved file's "unmatched" list
        (a new achievement, or a fragment) and does not count as a card
        read; without a catalog (offline fakes) cards keep their OCR'd
        titles as before. Each page's frame and OCR words go to SCAN_DUMP.

        The walk ends at the bottom of the list: a page read the same as the
        one before it, again after a refocus and another scroll
        (END_REPEATS) - or after STALE_PAGES pages in a row without a new
        card, or at max_pages (default: page_limit of the catalog). The log
        names every single-player catalog card the walk did not read."""
        if not self.open():
            log.warning("could not open achievements")
            return {}
        catalog = _catalog_names()
        descs = _catalog_descs() if catalog else {}
        if max_pages is None:
            max_pages = page_limit(len(catalog) or 160)
        seen, unmatched, stale, claimed = {}, {}, 0, 0
        prev_key, repeats, pages, why = None, 0, 0, f"the {max_pages}-page limit"
        self._clear_dump()
        self._focus_list()
        try:
            for page in range(max_pages):
                pages = page + 1
                words = self.menus.read()
                cards = parse_cards(words, catalog)
                if collect:
                    for c in [c for c in cards if c["status"] == "collect"]:
                        self._claim(c["collect_xy"])
                        c["status"] = "complete"
                        claimed += 1
                    if claimed:
                        cards = parse_cards(self.menus.read(), catalog) or cards
                        words = self.menus.words
                new = 0
                for c in cards:
                    name, how = resolve_card(c, catalog, descs)
                    c["resolved"], c["how"] = name, how
                    rec = {k: c[k] for k in ("desc", "status", "progress")}
                    if catalog and name is None:
                        unmatched[norm(c["name"]) + "|" + norm(c["desc"])] = {"name": c["name"], **rec}
                        continue
                    key = name or _same_card(c, seen, catalog) or c["name"]
                    rec["how"] = how or "name"
                    prev = seen.get(key)
                    if prev is None:
                        new += 1
                    elif not self._better(rec, prev):
                        if len(rec["desc"]) > len(prev.get("desc", "")):
                            prev["desc"] = rec["desc"]
                        continue
                    else:
                        if prev.get("status") in ("complete", "collect") and rec["status"] == "unknown":
                            rec["status"] = prev["status"]  # keep the better reading
                        if len(prev.get("desc", "")) > len(rec["desc"]):
                            rec["desc"] = prev["desc"]
                    seen[key] = rec
                self._dump_page(pages, words, cards)
                stale = stale + 1 if new == 0 else 0
                key = _page_key(words)
                # an unchanged page of readable cards: the scroll did not move
                # the list (pages of unreadable "???" cards can look alike)
                repeats = repeats + 1 if (cards and key == prev_key) else 0
                prev_key = key
                if repeats >= END_REPEATS:
                    why = "the end of the list"
                    break
                if stale >= STALE_PAGES:
                    why = f"{stale} pages without a new card"
                    break
                if claimed or repeats:
                    self._focus_list()  # popups (or a stray click) take the list's focus away
                self.inp.scroll(-SCROLL_TICKS, *LIST_POINT)
                time.sleep(0.5)
        finally:
            self.close()
        total = self._total_text()
        log.info("achievements: %d cards read on %d pages (stopped at %s), %d rewards claimed %s",
                 len(seen), pages, why, claimed, total)
        missed = self.not_read(seen)
        if missed:
            log.info("achievements: %d single-player cards not read (hidden ones show as \"???\" "
                     "until earned): %s", len(missed), ", ".join(missed))
        if unmatched:
            log.info("achievements: %d cards matched no catalog entry: %s", len(unmatched),
                     "; ".join(f"{u['name']!r} ({u['desc'][:40]!r}, {u['status']})" for u in unmatched.values()))
        self.save(seen, extra={"ended": why, "pages": pages, "total": total.strip("()") or None,
                               "unmatched": list(unmatched.values())})
        return seen

    @staticmethod
    def not_read(seen):
        """Single-player catalog achievements (no DLC) the scan did not
        read, in catalog order."""
        return [a["name"] for a in _catalog_entries()
                if a.get("category") == "single_player" and not a.get("dlc") and a["name"] not in seen]

    def _total_text(self):
        for w in self.menus.words:
            if re.fullmatch(r"\d+/\d+", w.text.strip()):
                return f"({w.text.strip()})"
        return ""

    @staticmethod
    def save(cards, scanned_at=None, extra=None):
        """scanned_at: when the cards were last all read (default: now).
        extra: more top-level keys (scan(): "ended" - why the walk ended,
        "pages", "total" - the game's own "done/all" count, "unmatched")."""
        STATE.parent.mkdir(parents=True, exist_ok=True)
        data = {"scanned_at": scanned_at or time.strftime("%Y-%m-%d %H:%M:%S"), "cards": cards,
                **(extra or {})}
        tmp = STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(STATE)

    @staticmethod
    def load():
        try:
            return json.loads(STATE.read_text(encoding="utf-8")).get("cards", {})
        except (OSError, ValueError):
            return {}
