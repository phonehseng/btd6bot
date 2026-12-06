"""Offline checks for Monkey Knowledge (btd6bot/mk.py, btd6bot/mk_catalog.py).

No frame of the current game version's Knowledge screens exists yet (the
first live discovery run saves them to logs/mk_capture/), so:
  * the panel texts below are written the way the v57.3 calibration and the
    game's text table describe them ("ASSIGN +1", "Enable", "Needs <parent>",
    "Requires at least N more point(s) invested in <tree>"), with OCR-like
    slips;
  * the icon finder is checked on drawn trees (icons, connecting lines, a
    row label) - it must find the icons and nothing else;
  * the whole routine runs against a scripted fake game.

Run: python tests/test_mk_offline.py
"""
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btd6bot import mk as M  # noqa: E402
from btd6bot import mk_catalog as C  # noqa: E402
from btd6bot.account import AccountState  # noqa: E402
from btd6bot.vision import Word  # noqa: E402


def W(text, x, y):
    return Word(text, x, y, 0.05, 0.02, 0.9)


# ---------------------------------------------------------------- catalogue
def test_catalogue_names_are_unique_and_trees_known():
    names = [n.name for n in C.NODES]
    assert len(names) == len(set(names))
    assert len(C.BY_NORM) == len(names), "two names normalise alike"
    assert all(n.tree in C.TREES for n in C.NODES)
    assert all(n.mm in (None, 0, 250, 500, 1000, 2500) for n in C.NODES)
    for name in (*C.FARMING, *C.HARD_MODES):
        assert name in C.BY_NAME, name


def test_priority_order_farming_first_then_hard_modes():
    order = C.priority_order()
    assert len(order) == len(set(order)) == len(C.NODES)
    assert order[0] == "Mo' Monkey Money"
    assert order[:len(C.FARMING)] == list(C.FARMING)
    hard = order.index("Veteran Monkey Training")
    assert all(order.index(n) < hard for n in C.FARMING)
    # everything else comes after every hard-mode node; legacy names last
    last_hard = max(order.index(n) for n in C.HARD_MODES)
    assert order.index("Laser Beam Sharks") > last_hard
    assert C.BY_NAME[order[-1]].legacy
    assert [C.priority_class(n) for n in ("Monkey Education", "Hot Magic", "Fit Farmers")] == [1, 2, 3]


def test_never_spends_monkey_money_or_unknown_costs():
    assert C.spendable("Mo' Monkey Money")
    assert not C.spendable("More Cash")              # 1,000 MM
    assert not C.spendable("Hero Favors")            # 250 MM
    assert not C.spendable("Quick Hands")            # sources disagree: unknown
    assert not C.spendable("Elite Tutors")           # legacy
    assert not C.spendable("Not A Node")
    assert all(n.mm == 0 and not n.legacy for n in C.NODES if C.spendable(n.name))


def test_stat_nodes_for_the_damage_model():
    got = [n.name for n in C.stat_nodes(["Mo' Monkey Money", "One More Spike", "Speedy Brewing", "Nope"])]
    assert got == ["One More Spike", "Speedy Brewing"]


# ---------------------------------------------------------------- panel OCR
def test_panel_available():
    p = M.parse_panel([W("Mo' Monkey Money", 0.30, 0.83),
                       W("Earn 10% extra Monkey Money from game wins on any difficulty.", 0.45, 0.87),
                       W("ASSIGN +1", 0.80, 0.884)])
    assert p.name == "Mo' Monkey Money" and p.state == "available" and p.mm_seen is None


def test_panel_learned_enable_checkbox():
    p = M.parse_panel("Monkey Education\nAll Monkeys XP earn rate increased by 8%.\nEnable")
    assert p.name == "Monkey Education" and p.state == "learned"


def test_panel_needs_parent_is_not_the_name():
    # words given out of order; the "Needs" line names another node
    p = M.parse_panel([W("Needs Crossbow Reach", 0.75, 0.885),
                       W("4 and 4", 0.25, 0.83),
                       W("Dart Monkey's triple shot gets 4 darts every 4th shot.", 0.45, 0.86)])
    assert p.name == "4 and 4", p
    assert p.state == "needs" and p.needs == ["Crossbow Reach"]


def test_panel_needs_two_parents():
    p = M.parse_panel("Hero Favors\nHeroes' base cost reduced by 10%.\nNeeds Quick Hands and Self Taught Heroes")
    assert p.state == "needs" and set(p.needs) == {"Quick Hands", "Self Taught Heroes"}


def test_panel_requires_points():
    p = M.parse_panel("Monkey Education\nAll Monkeys XP earn rate increased by 8%.\n"
                      "Requires at least 2 more point(s) invested in Support")
    assert p.state == "requires" and p.requires == 2 and p.name == "Monkey Education"


def test_panel_monkey_money_price_seen():
    p = M.parse_panel("Cheaper Solution\nBloon Liquefier cost reduced by 1000.\n500\nASSIGN +1")
    assert p.name == "Cheaper Solution" and p.state == "available" and p.mm_seen == 500
    # a number of the effect itself is not a price
    p = M.parse_panel("Elite Military Training\nAll Military Monkeys get a one-off +1000xp and earn "
                      "xp in-game 5% faster permanently.\nASSIGN +1")
    assert p.mm_seen is None
    p = M.parse_panel("Bigger Banks\nMonkey Banks can hold 2500 extra money.\n250\nASSIGN +1")
    assert p.mm_seen == 250


def test_panel_ocr_slips_and_lookalikes():
    assert M.match_name("Mo Monkey Maney") == "Mo' Monkey Money"
    assert M.match_name("HARD TACKS") == "Hard Tacks"
    assert M.match_name("Hard Press") == "Hard Press"
    assert M.match_name("Supa-Thrive") == "Supa-Thrive"
    assert M.match_name("So... Cold...") == "So... Cold..."
    assert M.match_name("Bonus Monkey!") == "Bonus Monkey!"
    assert M.match_name("Valuable Bananas upgrade increases to 30%.") is None
    assert M.match_name("") is None
    p = M.parse_panel("")
    assert p.name is None and p.state == "unknown"


# ---------------------------------------------------------------- icon finder
def _tree_frame(icons, w=1920, h=1200, seed=1):
    """A drawn tree: a smooth blue gradient, grey lines joining the icons, a
    row label, and the icons (filled circles with a darker ring)."""
    rng = np.random.default_rng(seed)
    yy = np.linspace(0, 1, h)[:, None]
    img = np.zeros((h, w, 3), np.uint8)
    img[..., 0] = (120 + 60 * yy).astype(np.uint8)
    img[..., 1] = (70 + 30 * yy).astype(np.uint8)
    img[..., 2] = 40
    img = cv2.add(img, rng.integers(0, 6, img.shape, dtype=np.uint8))
    pts = [(int(x * w), int(y * h)) for x, y in icons]
    for a, b in zip(pts, pts[1:]):
        cv2.line(img, a, b, (200, 200, 200), 4)
    cv2.putText(img, "Requires 8 points", (40, int(0.58 * h)), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
    for i, (x, y) in enumerate(pts):
        colour = (40 + 50 * (i % 4), 200 - 30 * (i % 5), 230)
        cv2.circle(img, (x, y), 48, (20, 20, 20), -1)
        cv2.circle(img, (x, y), 42, colour, -1)
    return img


ICONS = [(0.296, 0.175), (0.502, 0.175), (0.735, 0.175), (0.342, 0.338),
         (0.711, 0.498), (0.84, 0.338), (0.45, 0.66)]


def test_find_nodes_finds_the_icons_only():
    found = M.find_nodes(_tree_frame(ICONS))
    assert len(found) == len(ICONS), found
    for x, y in ICONS:
        assert any(abs(x - fx) < 0.01 and abs(y - fy) < 0.015 for fx, fy in found), (x, y, found)


def test_find_nodes_empty_background():
    assert M.find_nodes(_tree_frame([])) == []


def test_grid_and_merge():
    g = M.grid_points()
    assert len(g) == len(M.GRID_ROWS) * len(M.GRID_COLS)
    assert all(M.TREE_AREA[1] <= y <= M.TREE_AREA[3] for _, y in g)
    assert M.merge_close([(0.5, 0.5), (0.505, 0.51), (0.6, 0.5)]) == [(0.5, 0.5), (0.6, 0.5)]


def test_safe_spots_avoid_buttons():
    spots = [(0.10, 0.90), (0.5, 0.5), (0.92, 0.12)]
    words = [W("RESPEC", 0.10, 0.90), W("OK", 0.92, 0.12), W("Requires 8 points", 0.1, 0.58)]
    assert M.safe_spots(spots, words) == [(0.5, 0.5)]
    assert M.safe_spots(spots, [W("Spooky", 0.5, 0.5)]) == spots     # "ok" only as a whole word


# ---------------------------------------------------------------- planning
def test_spend_candidates_and_fillers():
    nodes = {
        "Mo' Monkey Money": {"tree": "magic", "pos": [0.8, 0.3], "state": "needs", "learned": False},
        "Monkey Education": {"tree": "support", "pos": [0.7, 0.5], "state": "available", "learned": False},
        "More Cash": {"tree": "primary", "pos": [0.5, 0.6], "state": "available", "learned": False},
        "Laser Beam Sharks": {"tree": "support", "pos": [0.3, 0.3], "state": "available", "learned": False},
        "One More Spike": {"tree": "support", "pos": [0.5, 0.2], "state": "learned", "learned": True},
        "Vigilant Sentries": {"tree": "support", "state": "unseen"},
    }
    c = M.spend_candidates(nodes, unlocked=["One More Spike"])
    assert c == ["Mo' Monkey Money", "Monkey Education", "Laser Beam Sharks"], c
    assert M.fillers(nodes, [], "support", exclude={"Monkey Education"}) == ["Laser Beam Sharks"]


def test_discovery_due():
    acc = AccountState()
    assert M.discovery_due(acc, now=1e9)
    acc.mk_discovered_at, acc.mk_discovery_version = 1e9, M.DISCOVERY_VERSION
    assert not M.discovery_due(acc, now=1e9 + 3600)
    assert M.discovery_due(acc, now=1e9 + 8 * 86400)
    acc.mk_discovery_version = 0
    assert M.discovery_due(acc, now=1e9 + 60)
    # an unfinished pass is not retried at once
    acc = AccountState()
    acc.mk_discovery_tried_at = 1e9
    assert not M.discovery_due(acc, now=1e9 + 3600)
    assert M.discovery_due(acc, now=1e9 + 13 * 3600)


def test_account_round_trip_and_no_counting():
    acc = AccountState(player_level=150)
    acc.mk_points = 4
    acc.apply_level(152)
    assert acc.mk_points == 4, "level-ups no longer count points"
    acc.mk_nodes = {"Monkey Education": {"tree": "support", "learned": True}}
    acc.mk_discovered_at = 123.0
    back = AccountState.from_dict(acc.to_dict())
    assert back.mk_nodes == acc.mk_nodes and back.mk_discovered_at == 123.0


# ---------------------------------------------------------------- the routine
class FakeGame:
    """A scripted Knowledge screen. Trees hold nodes at positions; clicking
    one shows its panel; ASSIGN learns it if a point is left."""

    # tree -> [(name, pos)]
    LAYOUT = {
        "magic": [("Magic Tricks", (0.735, 0.175)), ("Speedy Brewing", (0.735, 0.338)),
                  ("Mo' Monkey Money", (0.84, 0.338)), ("X-ray Ultra", (0.40, 0.498))],
        "support": [("Flat Pack Buildings", (0.296, 0.175)), ("One More Spike", (0.502, 0.175)),
                    ("Monkey Education", (0.711, 0.498)), ("Bigger Banks", (0.342, 0.498))],
        "primary": [("More Cash", (0.50, 0.66)), ("Extra Dart Pops", (0.30, 0.175))],
    }
    PARENT = {"Mo' Monkey Money": "Speedy Brewing", "Speedy Brewing": "Magic Tricks"}
    GATE = {"Monkey Education": 2}        # points needed in the tree first
    PRICE = {"X-ray Ultra": 250, "Bigger Banks": 250, "More Cash": 1000}
    CONFIRM = set()                       # nodes whose ASSIGN opens a confirmation dialog

    def __init__(self, learned, points):
        self.learned, self.points = set(learned), points
        self.screen = "main_menu"            # main_menu / home / <tree>
        self.selected = None
        self.clicks, self.keys = [], []
        self.dialog, self.dialog_clicks = False, []

    # -- input
    def click(self, fx, fy, hold=0.07):
        self.clicks.append((round(fx, 3), round(fy, 3)))
        if self.dialog:
            self.dialog_clicks.append((fx, fy))
            if (fx, fy) == (0.4, 0.6):            # its Cancel button
                self.dialog = False
            return
        if self.screen == "main_menu" and (fx, fy) == M.KNOWLEDGE_BUTTON:
            self.screen = "home"
            return
        if (fx, fy) == M.BACK:
            self.screen = "home" if self.screen in self.LAYOUT or self.screen in C.TREES else "main_menu"
            self.selected = None
            return
        if self.screen == "home":
            for tree, pos in M.TREES.items():
                if (abs(fx - pos[0]) < 0.03 and abs(fy - pos[1]) < 0.03):
                    self.screen = tree
            return
        if self.screen in C.TREES:
            if self.selected and abs(fx - M.ASSIGN[0]) < 0.02 and abs(fy - M.ASSIGN[1]) < 0.02:
                self._assign(self.selected)
                return
            for name, pos in self.LAYOUT.get(self.screen, []):
                if abs(fx - pos[0]) < 0.02 and abs(fy - pos[1]) < 0.02:
                    self.selected = name
                    return
            self.selected = None

    def _assign(self, name):
        state = self._state(name)
        assert name not in self.PRICE, f"spent Monkey Money on {name}"
        if name in self.CONFIRM:
            self.dialog = True
            return
        if state == "available" and self.points > 0:
            self.learned.add(name)
            self.points -= 1

    def scroll(self, clicks, fx=0.5, fy=0.5):
        pass

    def press(self, key, hold=0.05):
        self.keys.append(key)

    # -- what the screen shows
    def _state(self, name):
        if name in self.learned:
            return "learned"
        parent = self.PARENT.get(name)
        if parent and parent not in self.learned:
            return "needs"
        gate = self.GATE.get(name)
        tree = next(t for t, nodes in self.LAYOUT.items() if any(n == name for n, _ in nodes))
        have = sum(1 for n, _ in self.LAYOUT[tree] if n in self.learned)
        if gate and have < gate:
            return "requires"
        return "available"

    def panel_words(self):
        name = self.selected
        if not name:
            return []
        words = [W(name, 0.3, 0.83), W(C.BY_NAME[name].effect, 0.45, 0.865)]
        state = self._state(name)
        if name in self.PRICE and state != "learned":
            words.append(W(str(self.PRICE[name]), 0.74, 0.884))
        if state == "learned":
            words.append(W("Enable", 0.80, 0.884))
        elif state == "needs":
            words.append(W("Needs " + self.PARENT[name], 0.75, 0.90))
        elif state == "requires":
            tree = next(t for t, nodes in self.LAYOUT.items() if any(n == name for n, _ in nodes))
            have = sum(1 for n, _ in self.LAYOUT[tree] if n in self.learned)
            words.append(W(f"Requires at least {self.GATE[name] - have} more point(s) invested in "
                           f"{tree.title()}", 0.6, 0.90))
        else:
            words.append(W("ASSIGN +1", *M.ASSIGN))
        return words

    def frame(self):
        if self.dialog:
            return np.full((600, 960, 3), 5, np.uint8)
        if self.screen in ("home", "main_menu"):
            return np.full((600, 960, 3), 30 if self.screen == "home" else 90, np.uint8)
        icons = [pos for _, pos in self.LAYOUT.get(self.screen, [])]
        return _tree_frame(icons, w=960, h=600)


class FakeVision:
    def __init__(self, game):
        self.g = game

    def read(self, region=(0, 0, 1, 1), img=None, scale=1.0):
        if self.g.dialog:
            return [W("Spend 250 Monkey Money?", 0.5, 0.4), W("Cancel", 0.4, 0.6), W("OK", 0.6, 0.6)]
        if region == M.POINTS:
            return [W(str(self.g.points), 0.945, 0.14)] if self.g.screen != "main_menu" else []
        if region == M.PANEL:
            return self.g.panel_words()
        if self.g.screen == "home":
            return [W(t.upper(), *M.TREES[t]) for t in M.TREES]
        return []


class FakeMenus:
    def __init__(self, game):
        self.g, self.v = game, FakeVision(game)

    def identify(self, read=True):
        return "main_menu" if self.g.screen == "main_menu" else "unknown"


class FakeScreen:
    def __init__(self, game):
        self.g = game

    def grab(self, region=None):
        f = self.g.frame()
        if region:
            h, w = f.shape[:2]
            f = f[int(region[1] * h):int(region[3] * h), int(region[0] * w):int(region[2] * w)]
        return f


def _run(learned, points, account=None):
    M.POLL, M.PANEL_TIMEOUT = 0.0, 0.01
    import time as _t
    sleep = _t.sleep
    M.time.sleep = lambda s: None
    try:
        g = FakeGame(learned, points)
        acc = account or AccountState(player_level=155)
        acc.mk_points = 126                       # the wrong counter
        with tempfile.TemporaryDirectory() as tmp:
            acc.path = str(Path(tmp) / "acc.json")
            k = M.Knowledge(FakeScreen(g), g, FakeMenus(g), acc, capture_root=Path(tmp) / "cap")
            bought = k.run()
            caps = sorted((Path(tmp) / "cap").rglob("*"))
            files = {p.name for p in caps}
        return g, acc, bought, files
    finally:
        M.time.sleep = sleep


def test_discovery_reads_the_truth_and_spends_by_priority():
    g, acc, bought, files = _run(learned={"Flat Pack Buildings"}, points=4)
    # the truth table matches the screen; the account counter was replaced
    assert acc.mk_nodes["Flat Pack Buildings"]["learned"] is True
    assert acc.mk_nodes["Mo' Monkey Money"]["tree"] == "magic"
    assert acc.mk_nodes["Mo' Monkey Money"]["learned"] is True       # bought after the discovery
    assert acc.mk_nodes["X-ray Ultra"]["state"] == "available"
    assert acc.mk_nodes["X-ray Ultra"]["mm_seen"] == 250 and not acc.mk_nodes["X-ray Ultra"]["learned"]
    assert acc.mk_nodes["Vigilant Sentries"]["state"] == "unseen"
    assert acc.mk_discovered_at and acc.mk_discovery_version == M.DISCOVERY_VERSION
    # 4 points: Mo' Monkey Money needs Speedy Brewing needs Magic Tricks (3),
    # then Monkey Education (requires 2 in support: has 1) gets One More
    # Spike as its filler - only one point left, so nothing more
    assert bought[:3] == ["Magic Tricks", "Speedy Brewing", "Mo' Monkey Money"], bought
    assert len(bought) == 4 and g.points == 0
    assert acc.mk_points == 0
    assert set(acc.mk_unlocked) == g.learned
    # never Monkey Money, never Esc, back at the main menu
    assert not ({"X-ray Ultra", "Bigger Banks", "More Cash"} & g.learned)
    assert g.keys == [] and g.screen == "main_menu"
    # the capture files of a discovery run
    assert {"home.jpg", "magic_v0.jpg", "magic_v0_nodes.jpg", "panels.jsonl", "truth.json",
            "points.json"} <= files, files


def test_gate_filler_then_target():
    g, acc, bought, _ = _run(learned={"Magic Tricks", "Speedy Brewing", "Mo' Monkey Money",
                                      "Flat Pack Buildings"}, points=3)
    # Monkey Education requires 1 more support point: One More Spike first
    assert bought == ["One More Spike", "Monkey Education", "Extra Dart Pops"], bought


def test_no_points_no_spending_but_truth_recorded():
    g, acc, bought, _ = _run(learned={"Magic Tricks"}, points=0)
    assert bought == [] and acc.mk_points == 0
    assert acc.mk_unlocked == ["Magic Tricks"]
    assert acc.mk_nodes["Speedy Brewing"]["state"] == "available"


def test_unexpected_confirmation_is_cancelled_and_spending_stops():
    FakeGame.CONFIRM = {"One More Spike"}
    try:
        g, acc, bought, files = _run(learned={"Magic Tricks", "Speedy Brewing", "Mo' Monkey Money",
                                              "Flat Pack Buildings"}, points=3)
    finally:
        FakeGame.CONFIRM = set()
    assert "One More Spike" not in g.learned and bought == [], bought
    assert g.dialog_clicks == [(0.4, 0.6)], g.dialog_clicks       # only its Cancel
    assert acc.mk_nodes["One More Spike"]["mm_seen"] == -1
    assert g.keys == [] and g.screen == "main_menu"


def test_nothing_is_clicked_when_the_knowledge_screen_does_not_open():
    class Stuck(FakeGame):
        def click(self, fx, fy, hold=0.07):
            self.clicks.append((fx, fy))          # the button does nothing
    M.time.sleep, sleep = (lambda s: None), M.time.sleep
    try:
        g = Stuck(set(), 5)
        acc = AccountState(player_level=155)
        with tempfile.TemporaryDirectory() as tmp:
            acc.path = str(Path(tmp) / "acc.json")
            bought = M.Knowledge(FakeScreen(g), g, FakeMenus(g), acc, capture_root=Path(tmp) / "cap").run()
    finally:
        M.time.sleep = sleep
    assert bought == [] and g.clicks == [M.KNOWLEDGE_BUTTON]
    assert acc.mk_discovered_at is None and acc.mk_discovery_tried_at is None


def test_second_run_skips_discovery_and_verifies_names():
    acc = AccountState(player_level=155)
    g, acc, bought, files = _run(learned=set(), points=1, account=acc)
    assert bought == ["Magic Tricks"]
    # a later run: no discovery (no capture files), spends from the table
    g2 = FakeGame(g.learned, 2)
    # Speedy Brewing moved on screen: the name check must refuse the old spot
    g2.LAYOUT = {**FakeGame.LAYOUT, "magic": [("Magic Tricks", (0.735, 0.175)),
                                              ("Speedy Brewing", (0.60, 0.338)),
                                              ("Mo' Monkey Money", (0.84, 0.338))]}
    M.time.sleep, sleep = (lambda s: None), M.time.sleep
    try:
        with tempfile.TemporaryDirectory() as tmp:
            acc.path = str(Path(tmp) / "acc.json")
            k = M.Knowledge(FakeScreen(g2), g2, FakeMenus(g2), acc, capture_root=Path(tmp) / "cap")
            bought = k.run()
            assert not list((Path(tmp) / "cap").rglob("*.jpg"))
    finally:
        M.time.sleep = sleep
    assert "Speedy Brewing" not in bought and "Mo' Monkey Money" not in bought
    assert g2.keys == []


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
