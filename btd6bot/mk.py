"""Monkey Knowledge: find out what the account has learned, then spend points.

The screens (1920x1200; calibrated v57.3, to be re-checked on the current
version by the capture files of the first discovery run):

* Main menu KNOWLEDGE -> the Knowledge home: one tile per tree (Primary,
  Military, Magic, Support, Heroes, Powers) and the unspent point count at
  the top right (POINTS).
* A tile opens its tree: icon nodes with no names on them, connected by
  lines, rows of tiers from the top; deep trees may need scrolling.
* Clicking a node opens a panel at the bottom with its NAME, its effect and
  one of: an "ASSIGN +1" button (a point can be spent on it now), an
  "Enable" checkbox (already learned), "Needs <parent>" or "Requires at
  least N more point(s) invested in <tree>".

What this module does (Knowledge.run, called by the runner at the main menu
once per session and whenever the Knowledge button shows its "!" badge):

1. Reads the unspent point count from the screen. The account file's
   mk_points used to be a counter the bot kept itself (+1 per level-up);
   points the owner spent by hand made it wrong, so it is now only ever set
   from this reading.
2. Discovery (first run, after a catalogue change and then weekly): opens
   every tree, finds the node icons (find_nodes; a grid of candidate spots
   when the icons cannot be told from the background), clicks each one and
   reads its panel (parse_panel). The result is a truth table in
   account.mk_nodes (tree, screen position, learned or not, what blocks it)
   and account.mk_unlocked becomes the list of learned nodes the screen
   showed. Every tree view and every panel is saved under logs/mk_capture/
   so positions and readings can be checked by hand.
3. Spending: unspent points go to free nodes in mk_catalog.priority_order()
   (Monkey Money and XP first, then help for the hard modes, then the
   rest). A point is assigned only when the panel's name matches the node
   the bot meant to click, the catalogue knows the node as free, and the
   panel shows no Monkey Money price: Monkey Knowledge never spends Monkey
   Money. A node that "Needs" a parent gets its parent first; one that
   "Requires N more points" in its tree gets N other free nodes of that
   tree first, if the points allow.

Never presses Esc: every way out is the screen's back arrow (BACK).
"""
from __future__ import annotations

import difflib
import json
import logging
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import mk_catalog as cat
from .vision import norm

log = logging.getLogger("mk")

ROOT_DIR = Path(__file__).resolve().parents[1]
CAPTURE_DIR = ROOT_DIR / "logs" / "mk_capture"
CAPTURES_KEPT = 6               # newest capture folders kept

# -- screen positions (fractions of the game window) ---------------------------
KNOWLEDGE_BUTTON = (0.868, 0.88)
# Tile centres on the Knowledge home. Used only when OCR does not find the
# tree's name on the tile (Knowledge._tile_positions); powers is a guess
# (the free spot beside Heroes), the capture of the first run will show it.
TREES = {"primary": (0.222, 0.40), "military": (0.41, 0.40), "magic": (0.597, 0.40),
         "support": (0.785, 0.40), "heroes": (0.41, 0.73), "powers": (0.597, 0.73)}
BACK = (0.044, 0.055)
POINTS = (0.925, 0.115, 0.965, 0.165)
# The node panel. The tree's own row labels ("Requires 8 points") sit at the
# left edge and just below the panel, so the region must not reach them:
# reading them made every learned node look locked.
PANEL = (0.17, 0.81, 0.92, 0.96)
ASSIGN = (0.804, 0.884)       # "ASSIGN +1"; the "Enable" checkbox sits in the same place
# Where node icons can be: below the header (back arrow, point counter) and
# above the panel.
TREE_AREA = (0.06, 0.10, 0.98, 0.78)
# Fallback when no icons are found: the tier rows measured in v57.3 (the old
# PLAN's nodes sat on 0.175 / 0.338 / 0.498; the next row follows the step)
# and columns a bit closer than the closest two nodes seen (0.046 apart).
GRID_ROWS = (0.175, 0.338, 0.498, 0.66)
GRID_COLS = tuple(round(0.12 + 0.041 * i, 3) for i in range(21))
SCROLL_CLICKS = 5             # mouse-wheel notches per tree view
MAX_VIEWS = 4                 # tree views (scroll steps) per tree at most
MIN_ICONS = 3                 # fewer icons than this in a view: use the grid

POLL = 0.2                    # seconds between screen reads while waiting
PANEL_TIMEOUT = 1.5           # seconds to wait for a node's panel
REDISCOVER_DAYS = 7           # full discovery again after this long (hand spending)
RETRY_HOURS = 12              # an unfinished discovery waits this long before a retry
DISCOVERY_BUDGET = 25 * 60    # seconds; a discovery pass stops after this
SPEND_BUDGET = 10 * 60
MAX_BUYS = 60                 # points assigned in one run at most
# Bump when the catalogue or the discovery changes in a way that makes old
# truth tables stale: the next run then discovers again.
DISCOVERY_VERSION = 1

# Text near which discovery never clicks (safe_spots) and the buttons that
# close a dialog a stray click opened (Knowledge._popup).
RISKY_WORDS = ("respec", "reset", "buy", "store", "shop", "unlock", "purchase", "confirm")
RISKY_EXACT = ("ok", "yes")
CLOSE_WORDS = ("cancel", "no", "close", "back")
POPUP_DIFF = 25.0             # mean grey change over the tree area that means "not a node click"

# Monkey Money prices a node can have (bloonswiki): a panel showing one of
# these that its own effect text does not contain is taken as a price.
MM_PRICES = (250, 500, 1000, 2500)


# =============================================================================
# Panel reading (pure, tested offline)
# =============================================================================
@dataclass
class Panel:
    """What one node panel says.

    name: the catalogue name the title matched (None: no match).
    title: the line the name was read from (raw OCR).
    state: "available" (ASSIGN +1), "learned" (Enable checkbox), "needs"
        (a parent first), "requires" (more points in the tree), "unknown".
    needs: catalogue names after "Needs".
    requires: N of "Requires at least N more point(s)".
    mm_seen: a Monkey Money price on the panel (not part of the effect).
    text: every line, top to bottom.
    """
    name: str | None = None
    title: str = ""
    state: str = "unknown"
    needs: list[str] = field(default_factory=list)
    requires: int | None = None
    mm_seen: int | None = None
    text: list[str] = field(default_factory=list)

    def as_dict(self):
        return {"name": self.name, "title": self.title, "state": self.state, "needs": self.needs,
                "requires": self.requires, "mm_seen": self.mm_seen, "text": self.text}


def panel_lines(words, tol=0.012):
    """OCR words -> text lines, top to bottom, words left to right. `words`
    may be vision.Word objects or (text, x, y) tuples; a plain string is
    split on newlines."""
    if isinstance(words, str):
        return [ln.strip() for ln in words.splitlines() if ln.strip()]
    items = []
    for w in words:
        text, x, y = (w.text, w.x, w.y) if hasattr(w, "text") else (w[0], w[1], w[2])
        items.append((y, x, text))
    items.sort()
    lines = []
    for y, x, text in items:
        if lines and abs(lines[-1][0] - y) <= tol:
            lines[-1][1].append((x, text))
        else:
            lines.append([y, [(x, text)]])
    return [" ".join(t for _, t in sorted(parts)) for _, parts in lines]


def match_name(line, fuzzy=0.86):
    """The catalogue node named in one OCR line, or None. The longest exact
    (normalised) name inside the line wins, so "Hard Tacks" does not match
    "Hard Press" and "More Cash" not a longer name containing it; a near
    miss of the whole line (OCR slips: "Mo Monkey Maney") is accepted at
    `fuzzy` similarity."""
    ln = norm(line)
    if len(ln) < 3:
        return None
    best = None
    for key, node in cat.BY_NORM.items():
        if key and key in ln and (best is None or len(key) > len(norm(best))):
            best = node.name
    if best:
        return best
    scored = []
    for key, node in cat.BY_NORM.items():
        if abs(len(key) - len(ln)) <= max(3, len(key) // 4):
            r = difflib.SequenceMatcher(None, key, ln).ratio()
            if r >= fuzzy:
                scored.append((r, node.name))
    return max(scored)[1] if scored else None


def _names_in(text):
    """Every catalogue name inside `text` (normalised), longest first and
    without names that are only part of a longer match."""
    t = norm(text)
    found = sorted((k for k in cat.BY_NORM if k and k in t), key=len, reverse=True)
    out = []
    for k in found:
        if not any(k in longer for longer in out):
            out.append(k)
    return [cat.BY_NORM[k].name for k in out]


_REQUIRES = re.compile(r"requires?\s*(?:at\s*least\s*)?(\d+)\s*more\s*points?", re.I)
_NUMBER = re.compile(r"\d[\d,]*")


def parse_panel(words):
    """Read a node panel (OCR words of PANEL, or text lines) into a Panel.

    The name is the topmost line that names a catalogue node and is not a
    "Needs ..." / "Requires ..." line (those name other nodes or the tree)."""
    lines = panel_lines(words)
    p = Panel(text=lines)
    for line in lines:
        low = norm(line)
        if low.startswith(("needs", "requires", "assign")):
            continue
        name = match_name(line)
        if name:
            p.name, p.title = name, line
            break
    full = norm(" ".join(lines))
    raw = " ".join(lines)
    m = _REQUIRES.search(raw)
    if "assign" in full:
        p.state = "available"
    elif "enable" in full or "disable" in full:
        p.state = "learned"
    elif m:
        p.state, p.requires = "requires", int(m.group(1))
    elif "needs" in full:
        p.state = "needs"
    if "needs" in full:
        after = raw[raw.lower().find("needs") + len("needs"):] if "needs" in raw.lower() else ""
        p.needs = [n for n in _names_in(after) if n != p.name]
    effect = cat.BY_NAME[p.name].effect if p.name else ""
    in_effect = {int(x.replace(",", "")) for x in _NUMBER.findall(effect)}
    for x in _NUMBER.findall(raw):
        value = int(x.replace(",", ""))
        if value in MM_PRICES and value not in in_effect:
            p.mm_seen = value
            break
    return p


# =============================================================================
# Finding node icons (pure, tested offline)
# =============================================================================
def find_nodes(img, area=TREE_AREA):
    """Centres (fx, fy) of the node icons in a tree screenshot (BGR).

    Icons are solid pictures on a smooth background; the lines between them
    and the text are thin. So: the difference from a heavily blurred copy of
    the screen marks everything that is not background, an opening with a
    kernel wider than a line but narrower than an icon removes lines and
    text strokes, and what is left are icon blobs, kept when they are about
    as wide as tall and icon-sized (2-9% of the window width)."""
    import cv2
    h0, w0 = img.shape[:2]
    scale = 960.0 / w0
    small = cv2.resize(img, (960, max(1, int(h0 * scale))), interpolation=cv2.INTER_AREA)
    h, w = small.shape[:2]
    x0, y0, x1, y1 = int(area[0] * w), int(area[1] * h), int(area[2] * w), int(area[3] * h)
    roi = small[y0:y1, x0:x1]
    if roi.size == 0:
        return []
    k = max(31, (w // 20) | 1)
    bg = cv2.medianBlur(roi, k)
    diff = cv2.absdiff(roi, bg).max(axis=2)
    mask = (diff > 28).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    n, _, stats, cents = cv2.connectedComponentsWithStats(mask)
    out = []
    for i in range(1, n):
        x, y, bw, bh, area_px = stats[i]
        if not (0.02 * w <= bw <= 0.09 * w and 0.02 * w <= bh <= 0.09 * w):
            continue
        if not (0.6 <= bw / bh <= 1.6) or area_px < 0.4 * bw * bh:
            continue
        cx, cy = cents[i]
        out.append((round((cx + x0) / w, 4), round((cy + y0) / h, 4)))
    return merge_close(sorted(out, key=lambda p: (round(p[1], 2), p[0])))


def merge_close(points, dist=0.02):
    """Drop points within `dist` of one already kept (one click per icon)."""
    kept = []
    for p in points:
        if all(abs(p[0] - q[0]) > dist or abs(p[1] - q[1]) > dist for q in kept):
            kept.append(p)
    return kept


def safe_spots(spots, words, dist=0.05):
    """Drop click spots near on-screen text that is not a node: buttons such
    as Respec (costs Monkey Money), toggles or shop links. Node icons carry
    no text; the tree's row labels ("Requires 8 points") are harmless but
    nothing to click either."""
    risky = [w for w in words
             if any(r in norm(w.text) for r in RISKY_WORDS) or norm(w.text) in RISKY_EXACT]
    return [p for p in spots
            if all(abs(p[0] - w.x) > max(dist, w.w / 2 + 0.02) or abs(p[1] - w.y) > dist for w in risky)]


def _area(img, region):
    h, w = img.shape[:2]
    return img[int(region[1] * h):int(region[3] * h), int(region[0] * w):int(region[2] * w)]


def grid_points():
    """The fallback click grid: every GRID_COLS x GRID_ROWS spot."""
    return [(x, y) for y in GRID_ROWS for x in GRID_COLS]


def frames_differ(a, b, threshold=2.0):
    """True when two screenshots differ (did a scroll move the tree?)."""
    import cv2
    if a is None or b is None or a.shape != b.shape:
        return True
    sa = cv2.resize(cv2.cvtColor(a, cv2.COLOR_BGR2GRAY), (160, 100))
    sb = cv2.resize(cv2.cvtColor(b, cv2.COLOR_BGR2GRAY), (160, 100))
    return float(np.abs(sa.astype(int) - sb.astype(int)).mean()) > threshold


# =============================================================================
# Spending order (pure, tested offline)
# =============================================================================
def spend_candidates(nodes, unlocked):
    """Names to try, in buying order: free catalogue nodes the discovery saw
    on screen and not learned. `nodes` is account.mk_nodes."""
    learned = set(unlocked)
    return [n for n in cat.priority_order()
            if cat.spendable(n) and n not in learned
            and n in nodes and not nodes[n].get("learned") and nodes[n].get("pos")]


def fillers(nodes, unlocked, tree, exclude=()):
    """Free, unlearned nodes of one tree that were available (ASSIGN) when
    last seen, best first: what to buy to reach a tree's point gate."""
    return [n for n in spend_candidates(nodes, unlocked)
            if nodes[n].get("tree") == tree and n not in exclude
            and nodes[n].get("state") == "available"]


def discovery_due(account, now=None):
    """Discover again when it never ran, the discovery changed, or the last
    one is older than REDISCOVER_DAYS (the owner may have spent by hand).
    A pass that started but did not finish (an error, the bot stopped) is
    not retried for RETRY_HOURS, so a broken pass cannot eat every session."""
    now = time.time() if now is None else now
    at = getattr(account, "mk_discovered_at", None)
    tried = getattr(account, "mk_discovery_tried_at", None)
    if tried and (not at or float(tried) > float(at)) and now - float(tried) < RETRY_HOURS * 3600:
        return False
    if not at or getattr(account, "mk_discovery_version", 0) != DISCOVERY_VERSION:
        return True
    return now - float(at) > REDISCOVER_DAYS * 86400


# =============================================================================
# Capture files
# =============================================================================
class Capture:
    """logs/mk_capture/<time>/: screenshots of the Knowledge screens, an
    overlay of the icons found, each panel's crop and OCR (panels.jsonl), and
    every spending step (spend.jsonl). Keeps the newest CAPTURES_KEPT runs."""

    def __init__(self, root=CAPTURE_DIR, enabled=True):
        self.enabled = enabled
        self.dir = Path(root) / time.strftime("%Y%m%d_%H%M%S")
        if enabled:
            self.dir.mkdir(parents=True, exist_ok=True)
            self._prune(Path(root))

    @staticmethod
    def _prune(root):
        runs = sorted(p for p in root.iterdir() if p.is_dir())
        for old in runs[:-CAPTURES_KEPT]:
            shutil.rmtree(old, ignore_errors=True)

    def image(self, name, img, points=()):
        if not self.enabled or img is None:
            return
        import cv2
        from .vision import save
        save(img, self.dir / f"{name}.jpg")
        if points:
            over = img.copy()
            h, w = over.shape[:2]
            for i, (x, y) in enumerate(points):
                c = (int(x * w), int(y * h))
                cv2.circle(over, c, int(0.02 * w), (0, 255, 255), 2)
                cv2.putText(over, str(i), (c[0] + 6, c[1] - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
            save(over, self.dir / f"{name}_nodes.jpg")

    def line(self, file, record):
        if not self.enabled:
            return
        with open(self.dir / file, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    def json(self, file, obj):
        if self.enabled:
            (self.dir / file).write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf-8")


# =============================================================================
# The live routine
# =============================================================================
class Knowledge:
    """Monkey Knowledge at the main menu: read points, discover, spend."""

    def __init__(self, screen, inp, menus, account, capture_root=CAPTURE_DIR):
        self.s, self.inp, self.menus, self.account = screen, inp, menus, account
        self.capture_root = capture_root
        self.cap = Capture(capture_root, enabled=False)
        self.tiles = dict(TREES)
        self.where = None           # (tree, view) on screen, None = Knowledge home
        self._stop = False          # set when spending must end at once (an unexpected dialog)
        self._home_frame = None     # the Knowledge home as last seen (did a tile open a tree?)
        self.opened = False         # did KNOWLEDGE open the Knowledge home?
        self._panel_text = None     # the last panel read (to see a new one appear)

    # -- small screen helpers ----------------------------------------------------
    def _words(self, region):
        return self.menus.v.read(region)

    def _read(self, region):
        return " ".join(w.text for w in self._words(region))

    def _points(self, timeout=0.0):
        """Unspent points shown at the top right; waits up to `timeout` s for
        the counter to appear (the screen fades in)."""
        from .hud import parse_int
        end = time.time() + timeout
        while True:
            pts = parse_int(self._read(POINTS))
            if pts is not None or time.time() >= end:
                return pts
            time.sleep(POLL)

    def _panel(self, want=None, timeout=None):
        """Read the node panel until it changes from the last one read (a new
        node was clicked) or names `want`; returns (Panel, words). On timeout
        (PANEL_TIMEOUT s by default) returns the last reading."""
        end = time.time() + (PANEL_TIMEOUT if timeout is None else timeout)
        while True:
            words = self._words(PANEL)
            text = " ".join(w.text for w in words)
            p = parse_panel(words)
            fresh = text != self._panel_text
            if (want and p.name == want) or (not want and fresh and p.name) or time.time() >= end:
                self._panel_text = text
                return p, words
            time.sleep(POLL)

    def _popup(self, base, where):
        """After a discovery click: did something other than a node panel
        answer (a dialog dimming the screen, another screen)? Compares the
        tree area with the view's screenshot; a node click changes only a
        highlight, a dialog changes most of it. Closes a dialog with its own
        Cancel / No / Close button (never Esc) and returns True."""
        now = self.s.grab()
        if not frames_differ(_area(base, TREE_AREA), _area(now, TREE_AREA), threshold=POPUP_DIFF):
            return False
        words = self._words((0, 0, 1, 1))
        self.cap.image(f"popup_{where}", now)
        self.cap.json(f"popup_{where}_words.json", [[w.text, round(w.x, 4), round(w.y, 4)] for w in words])
        log.warning("MK: a click changed the screen (%s): %r", where,
                    [w.text for w in words][:12])
        for w in words:
            if norm(w.text) in CLOSE_WORDS:
                self.inp.click(w.x, w.y)
                time.sleep(0.8)
                break
        return True

    def _assign_point(self, words):
        """Where to click ASSIGN: the OCR'd button if it was read, else ASSIGN."""
        for w in words:
            if norm(w.text).startswith("assign"):
                return w.x, w.y
        return ASSIGN

    # -- navigation ---------------------------------------------------------------
    def _open_home(self):
        """Main menu -> Knowledge home. Reads the tile positions from the tree
        names on the tiles. Returns the unspent points (None: unread)."""
        self.inp.click(*KNOWLEDGE_BUTTON)
        pts = self._points(timeout=3.0)
        words = self._words((0, 0, 1, 1))
        labels = 0
        for w in words:
            key = norm(w.text)
            if key in self.tiles:
                self.tiles[key] = (w.x, w.y)
                labels += 1
        self.opened = pts is not None or labels >= 3
        self.where = None
        self._home_frame = self.s.grab()
        self.cap.image("home", self._home_frame)
        self.cap.json("home_words.json", [[w.text, round(w.x, 4), round(w.y, 4)] for w in words])
        return pts

    def _home(self):
        """Back to the Knowledge home from a tree (back arrow, never Esc)."""
        if self.where is not None:
            self.inp.click(*BACK)
            time.sleep(1.0)
            self.where = None

    def _open_tree(self, tree):
        self._home()
        self.inp.click(*self.tiles[tree])
        time.sleep(1.2)               # the tree slides in
        self.where = (tree, 0)
        self._panel_text = None

    def _scroll(self, notches):
        self.inp.scroll(notches, 0.5, 0.45)
        time.sleep(0.6)

    def _goto(self, tree, view):
        """Show tree `tree` scrolled down `view` steps."""
        if self.where is None or self.where[0] != tree:
            self._open_tree(tree)
        if self.where[1] != view:
            self._scroll(SCROLL_CLICKS * MAX_VIEWS * 2)       # to the top
            if view:
                self._scroll(-SCROLL_CLICKS * view)
            self.where = (tree, view)

    def _leave(self):
        """Back to the main menu with the back arrow (never Esc)."""
        for _ in range(4):
            if self.menus.identify() == "main_menu":
                return
            self.inp.click(*BACK)
            time.sleep(0.8)

    # -- the routine -------------------------------------------------------------
    def run(self, force_discovery=False):
        """From the main menu: read points, discover when due, spend. Returns
        the names bought."""
        if self.menus.identify() != "main_menu":
            return []
        due = force_discovery or discovery_due(self.account)
        self.cap = Capture(self.capture_root, enabled=due)
        bought = []
        try:
            pts = self._open_home()
            if not self.opened:
                # neither a point count nor the tree tiles: this is not the
                # Knowledge screen, and clicking tile spots elsewhere is unsafe
                log.warning("MK: the Knowledge screen did not open (screen words: %r)",
                            [w.text for w in self._words((0, 0, 1, 1))][:12])
                return []
            self._note_points(pts)
            if due:
                self.discover()
            if pts is None or pts > 0:
                bought = self.spend(pts)
        finally:
            self._leave()
            self.account.save()
        return bought

    def _note_points(self, pts):
        """The screen's count replaces the account file's counter."""
        old = self.account.mk_points
        if pts is not None:
            self.account.mk_points = pts
            self.account.mk_points_read_at = time.time()
        log.info("Monkey Knowledge: %s unspent point(s) on screen (account file said %s)", pts, old)
        self.cap.json("points.json", {"screen": pts, "account_file_before": old})

    # -- discovery ---------------------------------------------------------------
    def discover(self):
        """Click every node of every tree and record what its panel says.
        Fills account.mk_nodes (the truth table) and account.mk_unlocked."""
        t0 = time.time()
        self.account.mk_discovery_tried_at = t0
        self.account.save()
        seen = {}                  # name -> record
        unnamed = 0
        for tree in cat.TREES:
            if tree not in self.tiles or time.time() - t0 > DISCOVERY_BUDGET:
                continue
            self._open_tree(tree)
            if not frames_differ(self._home_frame, self.s.grab(), threshold=POPUP_DIFF):
                log.warning("MK discovery: the %s tile at %s did not open a tree", tree, self.tiles[tree])
                self.where = None
                continue
            prev = None
            for view in range(MAX_VIEWS):
                if view:
                    self._scroll(-SCROLL_CLICKS)
                    self.where = (tree, view)
                frame = self.s.grab()
                if view and not frames_differ(prev, frame):
                    break           # the tree did not scroll: all of it was seen
                prev = frame
                icons = find_nodes(frame)
                spots = icons if len(icons) >= MIN_ICONS else grid_points()
                view_words = self._words(TREE_AREA)
                spots = safe_spots(spots, view_words)
                self.cap.image(f"{tree}_v{view}", frame, spots)
                self.cap.json(f"{tree}_v{view}_words.json",
                              [[w.text, round(w.x, 4), round(w.y, 4)] for w in view_words])
                log.info("MK discovery: %s view %d: %d icons found%s", tree, view, len(icons),
                         "" if len(icons) >= MIN_ICONS else ", clicking the grid")
                stop = False
                for pos in spots:
                    if time.time() - t0 > DISCOVERY_BUDGET:
                        log.warning("MK discovery: out of time in %s", tree)
                        break
                    # checked before every click, so a dialog that took a
                    # moment to open after the last click is never clicked into
                    if self._popup(frame, f"{tree}_v{view}"):
                        stop = True         # something other than a node answered: leave this tree
                        break
                    self.inp.click(*pos)
                    p, words = self._panel()
                    rec = {"tree": tree, "view": view, "pos": [round(pos[0], 4), round(pos[1], 4)],
                           "via": "icon" if len(icons) >= MIN_ICONS else "grid", **p.as_dict()}
                    self.cap.line("panels.jsonl", rec)
                    if p.name is None:
                        if p.text:
                            unnamed += 1
                            log.info("MK discovery: unknown panel at %s: %r", pos, p.text[:2])
                        continue
                    if p.name in seen:
                        continue                 # the same node again (a second blob)
                    self.cap.image(f"panel_{tree}_{len(seen):03d}", self.s.grab(PANEL))
                    seen[p.name] = {
                        "tree": tree, "view": view, "pos": rec["pos"], "state": p.state,
                        "learned": p.state == "learned" or (p.state == "unknown" and p.name in self.account.mk_unlocked),
                        "needs": p.needs, "requires": p.requires,
                        "mm_seen": p.mm_seen, "seen_at": time.time(),
                    }
                    log.info("MK %s: %-28s %s%s", tree, p.name, p.state,
                             f" (needs {', '.join(p.needs)})" if p.needs else
                             f" (requires {p.requires})" if p.requires else "")
                if stop:
                    break
        self._record(seen)
        log.info("MK discovery: %d nodes read (%d learned), %d unreadable panels, %.0f s",
                 len(seen), sum(r["learned"] for r in seen.values()), unnamed, time.time() - t0)
        return seen

    def _record(self, seen):
        """Store a discovery: mk_nodes is the truth table (every catalogue node;
        "unseen" for ones the screens did not show), mk_unlocked the learned
        names. A node the screens did not show keeps its earlier state."""
        acc = self.account
        old = dict(getattr(acc, "mk_nodes", {}) or {})
        table = {}
        for node in cat.NODES:
            if node.name in seen:
                table[node.name] = seen[node.name]
            elif node.name in old:
                table[node.name] = {**old[node.name], "state": old[node.name].get("state", "unseen"),
                                    "stale": True}
            else:
                table[node.name] = {"tree": node.tree, "state": "unseen",
                                    "learned": node.name in acc.mk_unlocked}
        learned = [n for n, r in table.items() if r.get("learned")]
        acc.mk_nodes = table
        acc.mk_unlocked = learned
        acc.mk_discovered_at = time.time()
        acc.mk_discovery_version = DISCOVERY_VERSION
        self.cap.json("truth.json", {"learned": learned, "nodes": table})

    # -- spending ----------------------------------------------------------------
    def spend(self, pts):
        """Assign unspent points by priority (see the module docstring).
        `pts` is the screen's count (None: unread - then try, and stop at the
        first assign that changes nothing). Returns the names bought."""
        nodes = getattr(self.account, "mk_nodes", {}) or {}
        if not nodes:
            log.info("MK: no discovery yet, nothing to spend on")
            return []
        t0, bought, failed = time.time(), [], set()
        self._stop = False
        left = pts if pts is not None else MAX_BUYS
        while left > 0 and len(bought) < MAX_BUYS and time.time() - t0 < SPEND_BUDGET:
            progress = False
            for name in spend_candidates(nodes, self.account.mk_unlocked):
                if self._stop:
                    break
                if name in failed or (nodes.get(name) or {}).get("mm_seen"):
                    continue
                result = self._buy(name, left)
                if isinstance(result, list):         # bought this node (and maybe parents/fillers)
                    bought += result
                    left -= len(result)
                    progress = True
                    break                           # start again from the top of the order
                failed.add(name)
            if not progress:
                break
        self.cap.json("spent.json", {"bought": bought, "points_left": left if pts is not None else None})
        if bought:
            self.account.mk_points = max(0, left) if pts is not None else self.account.mk_points
        return bought

    def _buy(self, name, left, depth=0):
        """Try to learn `name`. Returns the list of names bought (its parents
        or fillers first) or a reason string."""
        rec = self.account.mk_nodes.get(name) or {}
        if not rec.get("pos"):
            return "not seen"
        self._goto(rec["tree"], rec.get("view", 0))
        self.inp.click(*rec["pos"])
        p, words = self._panel(want=name)
        step = {"want": name, "read": p.as_dict(), "depth": depth}
        if p.name != name:
            log.warning("MK: expected %r at %s, the panel says %r - skipping", name, rec["pos"], p.text[:2])
            self.cap.line("spend.jsonl", {**step, "result": "name mismatch"})
            return "name mismatch"
        rec.update(state=p.state, needs=p.needs, requires=p.requires, mm_seen=p.mm_seen, seen_at=time.time())
        if p.state == "learned":
            self._learned(name)
            return "already learned"
        if p.mm_seen or not cat.spendable(name):
            log.info("MK: %s shows a Monkey Money price (%s) - never bought", name, p.mm_seen)
            self.cap.line("spend.jsonl", {**step, "result": "monkey money"})
            return "monkey money"
        if p.state == "available":
            ok = self._assign(name, words)
            self.cap.line("spend.jsonl", {**step, "result": "bought" if ok else "assign failed"})
            return [name] if ok else "assign failed"
        # A parent or a filler is bought even when the points run out before
        # the target itself: it is progress toward the best node, and the
        # next level-ups finish the chain.
        if p.state == "needs" and depth < 4:
            got = []
            for parent in p.needs:
                if left - len(got) <= 0 or not cat.spendable(parent) or parent in self.account.mk_unlocked:
                    continue
                r = self._buy(parent, left - len(got), depth + 1)
                if isinstance(r, list):
                    got += r
            if got and left - len(got) > 0:
                again = self._buy(name, left - len(got), depth + 1)
                return got + again if isinstance(again, list) else got
            return got or "needs " + ", ".join(p.needs)
        if p.state == "requires" and p.requires:
            got = []
            for filler in fillers(self.account.mk_nodes, self.account.mk_unlocked, rec["tree"], exclude={name}):
                if len(got) >= p.requires or left - len(got) <= 0:
                    break
                r = self._buy(filler, left - len(got), depth + 1)
                if isinstance(r, list):
                    got += r
            if len(got) >= p.requires and left - len(got) > 0:
                again = self._buy(name, left - len(got), depth + 1)
                return got + again if isinstance(again, list) else got
            return got or f"requires {p.requires}"
        self.cap.line("spend.jsonl", {**step, "result": p.state})
        return p.state

    def _assign(self, name, words):
        """Click ASSIGN and confirm: the panel turns to "Enable" (learned) or
        the point counter drops."""
        before = self._points()
        base = self.s.grab()
        self.inp.click(*self._assign_point(words))
        if self._popup(base, f"assign_{norm(name)}"):
            # a confirmation the bot did not expect (a Monkey Money price the
            # panel did not show): it was cancelled; stop spending this run
            log.warning("MK: assigning %s asked for a confirmation - cancelled, spending stopped", name)
            self.account.mk_nodes.setdefault(name, {})["mm_seen"] = -1
            self._stop = True
            return False
        end = time.time() + 2.5
        while time.time() < end:
            p, _ = self._panel(want=name, timeout=0.5)
            if p.name == name and p.state == "learned":
                break
            after = self._points()
            if before is not None and after is not None and after < before:
                break
            time.sleep(POLL)
        else:
            log.warning("MK: assigning %s changed nothing", name)
            return False
        self._learned(name)
        log.info("Monkey Knowledge learned: %s", name)
        return True

    def _learned(self, name):
        if name not in self.account.mk_unlocked:
            self.account.mk_unlocked.append(name)
        rec = self.account.mk_nodes.setdefault(name, {})
        rec.update(learned=True, state="learned")
