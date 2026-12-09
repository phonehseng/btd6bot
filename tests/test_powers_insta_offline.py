"""Offline checks for the Insta placement path and the hardened Powers run in
btd6bot/powers.py (plus achtasks.power_cards_wanted and Match._block_extras).

Fixtures (from the bot's own live captures, 1920x1200):
  insta_tiers_live.jpg        logs/achievement_captures/insta_tower_20261111_073658.png
                              from x = 0.62 rightwards: the Dart Monkey's tier list
                              (a 3x5 grid of tiles LEFT of the side panel) and the
                              Insta view of the side panel (count badges 9 .. 21)
  insta_tiers_live_words.json what OCR (vision.Vision.read) reads on that capture in
                              powers.TIER_GRID and powers.SIDEBAR
  powers_panel_live.jpg       the Powers tab (2026-11-08 00:26), as in
                              tests/test_achievement_tasks_offline.py

Run: python tests/test_powers_insta_offline.py
"""
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btd6bot import achtasks as A  # noqa: E402
from btd6bot import powers as P  # noqa: E402
from btd6bot.vision import Word  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"
BIG = (1200, 1920)
TIERS_CROP_X = 0.62
NOW = 1_794_100_000.0
FULL = (0.0, 0.0, 1.0, 1.0)


def _place(img, x_frac):
    f = np.zeros((*BIG, 3), np.uint8)
    x0 = int(x_frac * BIG[1])
    f[:, x0:x0 + img.shape[1]] = img[:BIG[0], :BIG[1] - x0]
    return f


def _tiers_frame():
    img = cv2.imread(str(FIX / "insta_tiers_live.jpg"))
    assert img is not None
    return _place(img, TIERS_CROP_X)


def _powers_frame():
    img = cv2.imread(str(FIX / "powers_panel_live.jpg"))
    assert img is not None
    return _place(img, 0.84)


def _closed_frame():
    """The tower list: the Powers button's yellow bolt lit (closed panel)."""
    f = np.zeros((*BIG, 3), np.uint8)
    x0, y0, x1, y1 = P.POWERS_BUTTON_BOX
    f[int(y0 * BIG[0]):int(y1 * BIG[0]), int(x0 * BIG[1]):int(x1 * BIG[1])] = (0, 220, 255)   # BGR yellow
    return f


def _words(key):
    data = json.loads((FIX / "insta_tiers_live_words.json").read_text(encoding="utf-8"))
    return [Word(d["text"], d["x"], d["y"], d["w"], d["h"], d["conf"]) for d in data[key]]


GRID_WORDS = _words("tier_grid")
SIDE_WORDS = _words("sidebar")
DART = (0.911, 0.618)                       # the "21" badge's word: the Dart Monkey Instas


def _inside(w, region):
    return region[0] <= w.x <= region[2] and region[1] <= w.y <= region[3]


class Inp:
    def __init__(self):
        self.clicks = []

    def click(self, fx, fy, *a, **kw):
        self.clicks.append((round(fx, 3), round(fy, 3)))

    def drag(self, *a, **kw):
        raise AssertionError("no drag expected")


class FakeGame:
    """Closed tower list until POWERS_BUTTON is clicked, then `panel` (a
    function of the number of panel frames grabbed so far); the next
    POWERS_BUTTON click closes it. `holding`: answers for is_holding()."""

    def __init__(self, panel, holding=(False,), closed=None):
        self.inp = Inp()
        self.panel = panel
        self.holding = list(holding)
        self.closed_frame = _closed_frame() if closed is None else closed
        self.cancelled = self.close_calls = self.grabs = 0

    def _open(self):
        return self.inp.clicks.count(P.POWERS_BUTTON) % 2 == 1

    def fresh(self):
        if not self._open():
            return self.closed_frame
        self.grabs += 1
        return self.panel(self.grabs)

    def is_holding(self, f=None):
        return self.holding.pop(0) if len(self.holding) > 1 else self.holding[0]

    def cancel_hold(self):
        self.cancelled += 1

    def close_panels(self):
        self.close_calls += 1
        return False


class FakeMenus:
    """OCR by region: the side panel, the tier grid, the whole screen, or
    the words of the live capture inside a small region (badge counts, a
    tier label read again). `grid`: tier-grid words (the live ones by
    default); `relabel`: text a re-read label returns instead."""

    def __init__(self, side=None, grid=None, full=(), relabel=None):
        self.side = SIDE_WORDS if side is None else side
        self.grid = GRID_WORDS if grid is None else grid
        self.full = list(full)
        self.relabel = relabel
        self.v = self
        self.regions = []

    def read(self, region=None, img=None, scale=1.0):
        self.regions.append(region)
        if region == P.SIDEBAR:
            return list(self.side)
        if region == P.TIER_GRID:
            return list(self.grid)
        if region == FULL:
            return list(self.full)
        hits = [w for w in self.side + self.grid if _inside(w, region)]
        if self.relabel is not None and any(P.parse_tier(w.text) for w in hits):
            return [Word(self.relabel, w.x, w.y, w.w, w.h, 0.9) for w in hits]
        return hits


class SpotModel:
    """Ten spots in a row, the first covering the most track; score_spots
    honours `avoid` (cells within r of a placed thing score 0)."""

    def __init__(self, n=10):
        self.n = n

    def score_spots(self, r, avoid=()):
        c = np.zeros((40, 64), np.float32)
        for i in range(self.n):
            cx, cy = 5 + 5 * i, 10
            if all((cx - ax) ** 2 + (cy - ay) ** 2 > ar ** 2 for ax, ay, ar in avoid):
                c[cy, cx] = 10.0 - i
        return c

    def best_spots(self, cover, n=30):
        ys, xs = np.nonzero(cover > 0)
        spots = sorted(((int(x), int(y), float(cover[y, x])) for x, y in zip(xs, ys)), key=lambda s: -s[2])
        return spots[:n]

    def cell_to_frac(self, cx, cy):
        return round(cx / 64 * 0.85, 4), round(cy / 40, 4)

    def frac_to_cell(self, fx, fy):
        return int(round(fx / 0.85 * 64)), int(round(fy * 40))


def _extras(tmp, **kw):
    b = A.Budget("ACC", path=Path(tmp) / "tasks.json", clock=lambda: NOW)
    kw.setdefault("want_powers", False)
    kw.setdefault("want_instas", True)
    return P.InGameExtras(b, sleep=lambda s: None, capture_dir=Path(tmp) / "cap", **kw), b


def _tiers_game(holding=(False,)):
    frame = _tiers_frame()
    return FakeGame(lambda n: frame, holding=holding)


def _tile_of(tier):
    w = next(w for w, t in P.tier_words(GRID_WORDS, P.TIER_GRID) if t == tier)
    x, y = P.tier_tile(w)
    return round(x, 3), round(y, 3)


# -- reading the tier list -------------------------------------------------------------
def test_parse_tier_takes_only_tiers_a_tower_can_have():
    assert P.parse_tier("0-2-4") == (0, 2, 4)
    assert P.parse_tier("0-2-41") == (0, 2, 4)         # the tile edge read as a trailing 1 (live)
    assert P.parse_tier("O-2-4") == (0, 2, 4)
    assert P.parse_tier("1-5-0") == (1, 5, 0) and P.parse_tier("0-0-0") == (0, 0, 0)
    for bad in ("4-4-0", "3-3-0", "1-1-1", "0-0-6", "21", "ROund", "", None, "0-2"):
        assert P.parse_tier(bad) is None, bad


def test_live_tier_labels_are_read_left_of_the_side_panel():
    """The live capture: 15 tiers in TIER_GRID - none in the side panel,
    which is all the first version read (and so never placed an Insta)."""
    tiers = P.tier_words(GRID_WORDS, P.TIER_GRID)
    got = sorted(t for _, t in tiers)
    assert len(tiers) == 15, got
    assert (0, 2, 4) in got and (1, 5, 0) in got and (0, 0, 0) in got
    assert P.tier_words(SIDE_WORDS) == []
    assert all(P.TIER_GRID[2] < P.SIDEBAR[0] + 1e-9 and w.x < P.SIDEBAR[0] for w, _ in tiers)
    assert P.classify_panel(GRID_WORDS) == "tiers"
    assert P.pick_tier(tiers, want_t5=False)[1] == (0, 0, 0)
    assert P.pick_tier(tiers, want_t5=True)[1] == (1, 5, 0)
    # the 1-5-0 tile's middle, measured on the capture: (1550, 140) of 1920x1200
    x, y = _tile_of((1, 5, 0))
    assert abs(x - 1550 / 1920) < 0.01 and abs(y - 140 / 1200) < 0.012, (x, y)


def test_live_insta_view_badges_and_the_dart_has_the_most():
    f = _tiers_frame()
    towers = P.insta_badges(f)
    assert len(towers) == 9, towers                    # 10 badges, the gold Totem "9" is a Power
    assert len(P.power_badges(f)) == 1
    near = [b for _, b in towers if abs(b[0] - DART[0]) < 0.015 and abs(b[1] - DART[1]) < 0.015]
    assert len(near) == 1, towers


# -- the placement path -------------------------------------------------------------------
def test_first_held_insta_is_captured_put_back_and_recorded():
    """Capture first: the held Insta has never been seen - saved with its
    OCR words, put back with the red X, nothing placed, the layout flag set."""
    with tempfile.TemporaryDirectory() as tmp:
        ex, b = _extras(tmp)
        assert not ex.layout_confirmed("insta_hold") and ex.layout_confirmed("insta_tiers")
        g = _tiers_game(holding=[True, False])
        res = ex.run(g, FakeMenus(full=[Word("UPGRADES", 0.9, 0.1, 0.1, 0.03, 0.9)]), SpotModel(), [])
        assert res["result"] == "done" and res["instas"] == [] and res["placed_at"] == [], res
        assert g.cancelled == 1 and b.used("insta_uses") == 0
        assert ex.layout_confirmed("insta_hold") and b.flag("layout_insta_hold")["tier"] == "0-0-0"
        caps = Path(tmp) / "cap"
        assert list(caps.glob("unseen_insta_hold_*.png")) and list(caps.glob("unseen_insta_hold_*.json"))
        clicks = g.inp.clicks
        assert clicks[0] == P.POWERS_BUTTON and clicks[1] == P.INSTA_TAB, clicks
        assert _tile_of((0, 0, 0)) in clicks and clicks[-1] == P.POWERS_BUTTON
        assert all(c[0] >= TIERS_CROP_X for c in clicks), clicks       # never a click on the map


def test_insta_placed_on_spare_spots_once_the_hold_was_seen():
    with tempfile.TemporaryDirectory() as tmp:
        ex, b = _extras(tmp)
        b.set_flag("layout_insta_hold", {"at": NOW, "tier": "0-0-0"})
        g = _tiers_game(holding=[True, False, True, False])
        model = SpotModel()
        res = ex.run(g, FakeMenus(), model, [])
        assert res["instas"] == ["0-0-0", "0-0-0"], res
        assert b.used("insta_uses") == 2 and len(res["placed_at"]) == 2
        best = [model.cell_to_frac(cx, cy) for cx, cy, _ in model.best_spots(model.score_spots(6))]
        assert all(pt not in best[:len(best) // 2] for pt in res["placed_at"]), res["placed_at"]
        assert res["placed_at"][0] != res["placed_at"][1]
        assert g.cancelled == 0


def test_one_tier_5_for_instant_gratification_then_the_lowest():
    with tempfile.TemporaryDirectory() as tmp:
        ex, b = _extras(tmp, want_t5=True)
        b.set_flag("layout_insta_hold", {"at": NOW})
        g = _tiers_game(holding=[True, False, True, False])
        res = ex.run(g, FakeMenus(), SpotModel(), [])
        assert res["instas"] == ["1-5-0", "0-0-0"], res
        assert not ex.want_t5


def test_no_tier_labels_is_captured_and_nothing_placed():
    with tempfile.TemporaryDirectory() as tmp:
        ex, b = _extras(tmp)
        b.set_flag("layout_insta_hold", {"at": NOW})
        g = _tiers_game(holding=[True])
        res = ex.run(g, FakeMenus(grid=[]), SpotModel(), [])
        assert res["instas"] == [] and b.used("insta_uses") == 0, res
        assert list((Path(tmp) / "cap").glob("unseen_insta_tower_no_tiers_*.json"))
        assert all(c[0] >= P.SIDEBAR[0] for c in g.inp.clicks), g.inp.clicks   # no tile click


def test_tier_label_that_reads_differently_before_its_click_bails():
    with tempfile.TemporaryDirectory() as tmp:
        ex, b = _extras(tmp)
        b.set_flag("layout_insta_hold", {"at": NOW})
        g = _tiers_game(holding=[True])
        res = ex.run(g, FakeMenus(relabel="2-2-0"), SpotModel(), [])
        assert res["result"].startswith("bailed"), res
        assert _tile_of((0, 0, 0)) not in g.inp.clicks
        assert b.used("powers_failures") == 1 and g.inp.clicks[-1] == P.POWERS_BUTTON


def test_nothing_held_after_the_tier_click_is_captured_not_recorded():
    with tempfile.TemporaryDirectory() as tmp:
        ex, b = _extras(tmp)
        g = _tiers_game(holding=[False])
        res = ex.run(g, FakeMenus(full=[Word("SOMETHING", 0.5, 0.5, 0.1, 0.03, 0.9)]), SpotModel(), [])
        assert res["instas"] == [] and not ex.layout_confirmed("insta_hold"), res
        assert list((Path(tmp) / "cap").glob("unseen_insta_tier_after_*.png"))


def test_unseen_screen_after_the_tier_click_gets_a_second_hover_capture():
    """The mouse is moved over open ground (no click) and one more frame kept,
    so the next live run shows whether the Insta follows the cursor."""
    with tempfile.TemporaryDirectory() as tmp:
        ex, b = _extras(tmp)
        g = _tiers_game(holding=[False])
        before = len(g.inp.clicks)
        ex.run(g, FakeMenus(full=[Word("SOMETHING", 0.5, 0.5, 0.1, 0.03, 0.9)]), SpotModel(), [])
        assert list((Path(tmp) / "cap").glob("unseen_insta_tier_after_hover_*.png"))
        assert ex.HOVER_POINT not in g.inp.clicks[before:]      # moved, never clicked


def test_purchase_question_after_the_tier_click_is_declined():
    with tempfile.TemporaryDirectory() as tmp:
        ex, b = _extras(tmp)
        no = Word("NO", 0.4, 0.6, 0.05, 0.03, 0.9)
        question = [Word("Buy for", 0.5, 0.4, 0.1, 0.03, 0.9), Word("Monkey Money", 0.5, 0.45, 0.1, 0.03, 0.9),
                    Word("YES", 0.6, 0.6, 0.05, 0.03, 0.9), no]
        g = _tiers_game(holding=[False])
        res = ex.run(g, FakeMenus(full=question), SpotModel(), [])
        assert res["result"].startswith("bailed") and (0.4, 0.6) in g.inp.clicks
        assert (0.6, 0.6) not in g.inp.clicks


def test_insta_without_a_spot_skips_its_tower_for_the_day():
    with tempfile.TemporaryDirectory() as tmp:
        ex, b = _extras(tmp)
        b.set_flag("layout_insta_hold", {"at": NOW})
        g = _tiers_game(holding=[True])
        res = ex.run(g, FakeMenus(), SpotModel(n=0), [])
        assert res["instas"] == [] and g.cancelled >= 1, res
        refused = b.flag("insta_refused_tiles")["tiles"]
        assert len(refused) == 1 and abs(refused[0][0] - DART[0]) < 0.015
        # the next game picks another tower (the 20)
        ex2, _ = _extras(tmp)
        g2 = _tiers_game(holding=[False])
        ex2.run(g2, FakeMenus(), SpotModel(n=0), [])
        dart_icon = [P.icon_of(bd) for _, bd in P.insta_badges(_tiers_frame())
                     if abs(bd[0] - DART[0]) < 0.015 and abs(bd[1] - DART[1]) < 0.015][0]
        assert (round(dart_icon[0], 3), round(dart_icon[1], 3)) not in g2.inp.clicks


def test_spare_spots_leave_the_best_half_to_the_plan():
    m = SpotModel()
    spots = P.spare_spots(m, [])
    best = [m.cell_to_frac(cx, cy) for cx, cy, _ in m.best_spots(m.score_spots(6))]
    assert len(spots) == P.TARGET_TRIES and spots[0] == best[5], (spots, best)
    assert P.spare_spots(SpotModel(n=2), []) == [m.cell_to_frac(5, 10), m.cell_to_frac(10, 10)]
    assert P.spare_spots(SpotModel(n=0), []) == []


# -- powers: wanted cards, gating, the in-round run -------------------------------------------
def test_empowered_is_wanted_while_power_user_runs_or_it_is_unread():
    w = A.power_cards_wanted
    assert w({"Power User": "progress"}) == ["Power User", "Empowered"]        # the 2026-12-05 scan
    assert w({"Power User": "complete"}) == ["Empowered"]                       # unread: wanted
    assert w({"Power User": "progress", "Empowered": "progress"}) == ["Power User", "Empowered"]
    assert w({"Power User": "complete", "Empowered": "complete"}) == []
    assert w({"Power User": "progress", "Empowered": "collect"}) == ["Power User"]


def _plan(mode="easy", p=0.9):
    return SimpleNamespace(mode_key=mode, p_win=p)


def test_plan_extras_modes():
    st = {"Power User": "progress", "Insta Century": "progress", "Instant Gratification": "progress"}
    with tempfile.TemporaryDirectory() as tmp:
        b = A.Budget("ACC", path=Path(tmp) / "t.json", clock=lambda: NOW)
        for mode in ("easy", "medium", "hard", "half_cash", "abr", "apopalypse", "double_hp",
                     "deflation", "reverse"):
            ex = P.plan_extras(_plan(mode, 0.01), {}, "ACC", st, budget=b)
            assert ex and ex.want_powers and ex.want_instas, mode
        # one life: Powers yes, an Insta's ground no; a build of exact spots likewise
        ex = P.plan_extras(_plan("impoppable", 0.01), {}, "ACC", st, budget=b)
        assert ex.want_powers and not ex.want_instas
        exact = {"plan": [{"do": "place", "id": "d1", "kind": "dart", "at": [0.4, 0.5]}]}
        ex = P.plan_extras(_plan("hard"), exact, "ACC", st, budget=b)
        assert ex.want_powers and not ex.want_instas
        assert P.instas_in_the_way(exact, {}) == "the build places towers on exact spots"
        for mode in ("primary_only", "military_only", "magic_only"):
            ex = P.plan_extras(_plan(mode), {}, "ACC", st, budget=b)
            assert ex.want_powers and not ex.want_instas, mode
        assert P.plan_extras(_plan("chimps"), {}, "ACC", st, budget=b) is None
        assert P.plan_extras(_plan("nosuchmode"), {}, "ACC", st, budget=b) is None
        assert P.plan_extras(_plan(), {"constraints": {"no_powers": True}}, "ACC", st, budget=b) is None
        ex = P.plan_extras(_plan(), {"constraints": {"allowed_towers": ["dart"]}}, "ACC", st, budget=b)
        assert ex.want_powers and not ex.want_instas
        # the live scan: Power User read, Empowered not - Powers still wanted
        ex = P.plan_extras(_plan("hard"), {}, "ACC", {"Power User": "progress"}, budget=b)
        assert ex.want_powers and not ex.want_instas


def test_in_round_run_with_the_button_unlit_tries_again_later():
    """An upgrade panel over the button (or a popup) made the in-round run
    click nothing: it is tried in a later round, at most IN_ROUND_TRIES."""
    with tempfile.TemporaryDirectory() as tmp:
        ex, b = _extras(tmp, want_powers=True, want_instas=False, powers_in_round=True)
        g = FakeGame(lambda n: None, closed=np.zeros((*BIG, 3), np.uint8))
        ex._clicked = True                                   # an earlier (pre-round) run clicked the button
        for i in range(P.IN_ROUND_TRIES):
            assert ex.wants_in_round(), i
            res = ex.run(g, FakeMenus(), SpotModel(), [], phase="round")
            assert res["result"] == "button not lit" and g.inp.clicks == []
        assert not ex.wants_in_round()
        assert g.close_calls == P.IN_ROUND_TRIES            # an upgrade panel closed each time


def test_in_round_run_that_reached_the_panel_is_the_games_last():
    with tempfile.TemporaryDirectory() as tmp:
        ex, b = _extras(tmp, want_powers=True, want_instas=False, powers_in_round=True)
        frame = _powers_frame()                              # the Storm greyed: nothing usable
        g = FakeGame(lambda n: frame)
        res = ex.run(g, FakeMenus(side=[Word("POWERS", 0.924, 0.077, 0.05, 0.03, 0.9)]), SpotModel(), [],
                     phase="round")
        assert res["result"] == "done" and not ex.wants_in_round(), res


def _vivid(frame, at=(0.958, 0.711)):
    f = frame.copy()
    x, y = at
    f[int((y - 0.016) * BIG[0]):int((y + 0.016) * BIG[0]), int((x - 0.012) * BIG[1]):int((x + 0.012) * BIG[1])] = \
        (200, 80, 20)
    return f


def test_power_that_greys_before_its_click_is_not_clicked():
    """The panel is read with the Storm in colour; the fresh frame right
    before the click shows it greyed: no click, a bail-out."""
    with tempfile.TemporaryDirectory() as tmp:
        ex, b = _extras(tmp, want_powers=True, want_instas=False, powers_in_round=True)
        vivid, grey = _vivid(_powers_frame()), _powers_frame()
        g = FakeGame(lambda n: vivid if n == 1 else grey)
        words = [Word("POWERS", 0.924, 0.077, 0.05, 0.03, 0.9), Word("InsTAMonKeYs", 0.925, 0.78, 0.1, 0.03, 0.9)]
        res = ex.run(g, FakeMenus(side=words), SpotModel(), [], phase="round")
        assert res["result"].startswith("bailed"), res
        assert (0.958, 0.711) not in g.inp.clicks and b.used("power_uses") == 0


def test_power_still_in_colour_is_clicked_and_counted():
    with tempfile.TemporaryDirectory() as tmp:
        ex, b = _extras(tmp, want_powers=True, want_instas=False, powers_in_round=True)
        vivid = _vivid(_powers_frame())
        g = FakeGame(lambda n: vivid, holding=[False])
        words = [Word("POWERS", 0.924, 0.077, 0.05, 0.03, 0.9), Word("InsTAMonKeYs", 0.925, 0.78, 0.1, 0.03, 0.9)]
        counts = iter([22, 21, 21, 20])

        class Menus(FakeMenus):
            def read(self, region=None, img=None, scale=1.0):
                if region not in (P.SIDEBAR, P.TIER_GRID, FULL):
                    return [Word(str(next(counts)), 0.97, 0.68, 0.02, 0.03, 0.9)]
                return super().read(region, img, scale)

        res = ex.run(g, Menus(side=words), SpotModel(), [], phase="round")
        assert res["result"] == "done" and len(res["powers"]) == 2, res
        assert b.used("power_uses") == 2 and not ex.wants_in_round()


# -- the match keeps the plan off an Insta's cells ------------------------------------------------
def test_match_blocks_the_cells_of_placed_instas():
    from btd6bot.match import Match
    m = Match.__new__(Match)
    blocked = []
    m.m = SpotModel()
    m.ex = SimpleNamespace(_block=lambda cx, cy, r: blocked.append((cx, cy, r)))
    m._block_extras({"placed_at": [(0.4, 0.25)]})
    m._block_extras({"phase": "round"})
    m._block_extras(None)
    assert blocked == [(*m.m.frac_to_cell(0.4, 0.25), 3)]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
