"""Heavy Investment: the Paragon purchase (btd6bot/paragon.py), the freeplay
after the win (btd6bot/freeplay.py), the `do: paragon` plan step
(strategy.Executor._try_paragon) and the build
strategies/achievements/ach_heavy_investment.yaml.

Everything with fakes - no game, no screen:
- which Paragon: the cheapest owned one whose cash slider reaches the
  goal under both readings of the one slider figure known (ice on Easy);
- the calibration stages: nothing confirmed -> only the panel is captured,
  the dialog is never opened without its calibrated close button, and the
  purchase happens only once every stage is confirmed;
- the build: legal, not bot-ready while uncalibrated (and why), the ice
  trio stands before round 40 (so a capture game sees the Paragon button),
  and an offline cash walk reaches price + slider within the freeplay
  rounds the forecast knows (<= 100) with the farms counted once;
- freeplay: normal builds never see it; before calibration the Victory
  screen is only saved and the game ends as usual.
Run: python tests/test_heavy_investment_offline.py (also collectable by pytest)."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as N
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_achievement_strats_offline as F   # noqa: E402  (the fakes)
from btd6bot import freeplay as FP            # noqa: E402
from btd6bot import paragon as PG             # noqa: E402
from btd6bot import strategy as S             # noqa: E402
from btd6bot import towers as T               # noqa: E402
from btd6bot.game import Placed               # noqa: E402
from btd6bot.vision import Word               # noqa: E402

ACCOUNT = Path(__file__).resolve().parents[1] / "data" / "accounts" / "SFYOSHHYV.json"
OWNED = {"dart": True, "boomerang": True, "tack": True, "ice": True, "sniper": True, "sub": True,
         "buccaneer": True, "ace": True, "wizard": True, "ninja": True, "druid": True, "spike": True,
         "engineer": True}

# calibrations, stage by stage (the points are made up: fakes only)
SLIDER = {"left": [0.30, 0.60], "right": [0.70, 0.60]}
FULL = {"panel": {"confirmed": True}, "buy": {"confirmed": True},
        "dialog": {"confirmed": True, "words": ["paragon"], "close": [0.8, 0.2], "slider": SLIDER,
                   "amount_region": [0.4, 0.65, 0.6, 0.7], "confirm": [0.5, 0.8]}}


def calib(stage):
    c = json.loads(json.dumps(FULL))
    if stage in ("panel", "dialog", "slider"):
        c["buy"]["confirmed"] = False
    if stage in ("panel", "dialog"):
        c["dialog"]["confirmed"] = False
    if stage == "panel":
        c["panel"]["confirmed"] = False
    return c


# -- which Paragon ---------------------------------------------------------------------

def test_goal_and_prices_come_from_data():
    assert PG.heavy_investment_goal() == 401_626            # the game's own achievement data
    assert PG.paragon_price("dart", "easy") == 127_500      # = the community table's Easy column
    assert PG.paragon_price("ice", "hard") == 324_000
    assert PG.paragon_price("farm") is None                 # no Paragon
    assert abs(PG.slider_factor() - 3.15) < 1e-9


def test_dart_on_easy_cannot_do_it_and_ice_is_the_cheapest_that_surely_can():
    """The goal is a dollar over the dart Paragon's slider figure on Easy,
    so dart is out under either reading; tack only reaches it if the figure
    is the slider alone; ice reaches it either way and is the cheapest such."""
    assert PG.slider_max_bounds("dart", "easy")[1] < PG.heavy_investment_goal()
    low, high = PG.slider_max_bounds("tack", "easy")
    assert low < PG.extra_target() <= high
    kind, info = PG.plan_choice(OWNED, "easy")
    assert kind == "ice", (kind, info)
    assert info["slider_low"] >= PG.extra_target()
    assert info["total"] == info["price"] + info["trio"] + info["extra"]
    if ACCOUNT.exists():         # the live account (untracked) agrees
        acct = json.loads(ACCOUNT.read_text(encoding="utf-8"))
        assert PG.plan_choice(acct["paragons"], "easy")[0] == "ice"


# -- the calibration stages ---------------------------------------------------------------

def test_stages_need_every_stage_before_them():
    assert PG.stage({}) == "panel"
    assert PG.stage(calib("panel")) == "panel"
    no_close = calib("dialog")
    no_close["dialog"]["close"] = None
    assert PG.stage(no_close) == "panel"          # never open a dialog it cannot close
    assert PG.stage(calib("dialog")) == "dialog"
    assert PG.stage(calib("slider")) == "slider"
    assert PG.stage(FULL) == "buy"
    shipped = PG.load_calibration()
    assert PG.stage(shipped) == "panel" and not shipped.get("allow_capture_games")


def test_readiness_says_why_until_calibrated():
    reasons = PG.readiness_reasons({}, freeplay_wanted=True)
    assert any("paragon purchase not calibrated" in r for r in reasons)
    assert any("freeplay continuation not calibrated" in r for r in reasons)
    assert PG.readiness_reasons({"allow_capture_games": True}, True) == []
    full = dict(FULL, freeplay={"confirmed": True}, leave={"confirmed": True})
    assert PG.readiness_reasons(full, True) == []
    assert PG.readiness_reasons(FULL, True) != []       # freeplay still unconfirmed


# -- reading the screen ----------------------------------------------------------------

def w(text, x, y):
    return Word(text, x, y, 0.05, 0.02, 0.95)


BOX = (0.625, 0.03, 0.85, 0.90)


def test_finds_the_paragon_button_by_word_or_price():
    price = PG.paragon_price("ice", "easy")
    assert PG.find_paragon_button([w("PARAGON", 0.7, 0.5)], BOX, "ice", price)["via"] == "word"
    assert PG.find_paragon_button([w("Herald of Everfrost", 0.7, 0.5)], BOX, "ice", price)["via"] == "word"
    hit = PG.find_paragon_button([w("$255,000", 0.8, 0.5)], BOX, "ice", price)
    assert hit["via"] == "price" and hit["price"] == 255_000
    assert PG.find_paragon_button([w("$21,250", 0.8, 0.5)], BOX, "ice", price) is None  # a tier 5
    assert PG.find_paragon_button([w("PARAGON", 0.3, 0.5)], BOX, "ice", price) is None   # off the panel
    assert PG.find_paragon_button([w("Paragon pack $9.99", 0.7, 0.5)], BOX, "ice", price) is None


def test_parse_amount():
    assert PG.parse_amount("$401,626") == 401_626
    assert PG.parse_amount("Cash: $ 548.250") == 548_250
    assert PG.parse_amount("") is None and PG.parse_amount("Degree") is None


# -- the purchase on a fake game ------------------------------------------------------------

class ParagonGame(F.FakeGame):
    """A tier-5 ice panel with a Paragon button; the button opens the
    dialog; the dialog's slider shows max_amount x the handle's position."""

    def __init__(self, max_amount=548_250, cash=800_000, button=True):
        super().__init__(hero="obyn")
        self.max_amount, self.cash, self.button = max_amount, cash, button
        self.screen = "map"
        self.frac = 0.0
        self.clicks, self.drags = [], []
        for tid, tiers in (("i1", [5, 2, 0]), ("i2", [0, 5, 2]), ("i3", [2, 0, 5])):
            self.towers[tid] = Placed(tid, "ice", 0.3, 0.4, tiers=tiers)
        self.inp = N(click=self._click, drag=self._drag)
        self.hud = N(total_rounds=40)

    # what the fake screen shows
    def _vision(self):
        return N(read=self._read)

    def _read(self, region=(0, 0, 1, 1), img=None):
        if self.screen == "panel":
            return [w("Super Brittle", 0.7, 0.07)] + ([w("PARAGON", 0.74, 0.47)] if self.button else [])
        if self.screen == "dialog":
            if region == tuple(FULL["dialog"]["amount_region"]):
                return [w(f"${round(self.frac * self.max_amount):,}", 0.5, 0.67)]
            return [w("Paragon Upgrade", 0.5, 0.2), w("Degree 1", 0.5, 0.3)]
        return []

    def fresh(self):
        return None

    def screen_ok(self):
        return True

    def select(self, p):
        self.screen = "panel"
        return True

    def panel(self, p):
        return {"box": BOX}

    def deselect(self, p):
        self.screen = "map"

    def close_panels(self):
        self.screen = "map"

    def path_costs(self, p, f=None):
        return [(None, None)] * 3

    def cash_stable(self):
        return self.cash

    def _click(self, fx, fy):
        self.clicks.append((round(fx, 3), round(fy, 3), self.screen))
        if self.screen == "panel" and (fx, fy) == (0.74, 0.47):
            self.screen = "dialog"
        elif self.screen == "dialog" and [fx, fy] == FULL["dialog"]["close"]:
            self.screen = "map"
        elif self.screen == "dialog" and [fx, fy] == FULL["dialog"]["confirm"]:
            self.cash -= PG.paragon_price("ice", "easy") + round(self.frac * self.max_amount)
            self.screen = "map"

    def _drag(self, x0, y0, x1, y1):
        (lx, _), (rx, _) = SLIDER["left"], SLIDER["right"]
        self.frac = min(1.0, max(0.0, (x1 - lx) / (rx - lx)))
        self.drags.append(round(self.frac, 3))


def buyer(game, stage, tmp):
    return PG.ParagonBuyer(game, calib(stage), sleep=lambda s: None, capture_dir=tmp)


def run(game, stage, extra=None, cash=None):
    with tempfile.TemporaryDirectory() as tmp:
        b = buyer(game, stage, tmp)
        r = b.run(game.towers["i1"], PG.paragon_price("ice", "easy"), extra or PG.extra_target(),
                  game.cash if cash is None else cash)
        saved = sorted(p.name.split("_2")[0] for p in Path(tmp).glob("*.json"))
    return r, b, saved


def test_panel_stage_only_looks():
    g = ParagonGame()
    r, _, saved = run(g, "panel")
    assert r == "captured" and saved == ["paragon_panel"]
    assert g.clicks == [] and g.drags == [] and g.screen == "map"


def test_no_button_is_reported_and_closed():
    g = ParagonGame(button=False)
    r, _, saved = run(g, "buy")
    assert r == "no_button" and g.screen == "map" and g.clicks == []


def test_dialog_stage_opens_and_closes_with_its_own_button():
    g = ParagonGame()
    r, _, saved = run(g, "dialog")
    assert r == "captured" and g.screen == "map" and g.drags == []
    assert [c[2] for c in g.clicks] == ["panel", "dialog"]     # the button, then the close
    assert saved == ["paragon_dialog", "paragon_panel"]


def test_slider_stage_sets_the_amount_and_buys_nothing():
    g = ParagonGame()
    r, b, _ = run(g, "slider")
    assert r == "captured" and g.cash == 800_000 and g.screen == "map"
    assert PG.extra_target() <= b.amount <= 1.02 * PG.extra_target(), b.amount


def test_buy_stage_buys_with_the_slider_over_the_goal():
    g = ParagonGame()
    r, b, _ = run(g, "buy")
    assert r == "bought", r
    paid = 800_000 - g.cash
    assert paid - PG.paragon_price("ice", "easy") >= PG.heavy_investment_goal()
    PG.sacrifice_others(g, g.towers["i1"])
    assert list(g.towers) == ["i1"] and g.towers["i1"].paragon


def test_a_slider_short_of_the_goal_never_buys():
    g = ParagonGame(max_amount=274_125)            # the dart Paragon's end on Easy
    r, _, _ = run(g, "buy", cash=5_000_000)
    assert r == "short" and g.cash == 800_000 and g.screen == "map"
    g = ParagonGame(max_amount=300_000)            # stopped by the cash in hand: later
    r, _, _ = run(g, "buy", cash=PG.paragon_price("ice", "easy") + 300_000)
    assert r == "wait" and g.screen == "map"


# -- the plan step ------------------------------------------------------------------

def paragon_strat():
    plan = [{"do": "place", "id": f"i{n}", "kind": "ice"} for n in (1, 2, 3)]
    plan += [{"do": "upgrade", "id": "i1", "to": "5-2-0"}, {"do": "upgrade", "id": "i2", "to": "0-5-2"},
             {"do": "upgrade", "id": "i3", "to": "2-0-5"}, {"do": "paragon", "kind": "ice"}]
    return {"id": "t", "hero": "obyn", "modes": ["easy"], "plan": plan}


def test_validate_wants_the_trio_before_the_step():
    assert S.validate(paragon_strat()) == []
    s = paragon_strat()
    s["plan"] = [st for st in s["plan"] if st.get("to") != "0-5-2"]
    assert any("tier 5 on path 2" in p for p in S.validate(s))
    s = paragon_strat()
    s["plan"][-1] = {"do": "paragon", "kind": "farm"}
    assert any("has no Paragon" in p for p in S.validate(s))
    s = paragon_strat()
    s["fill"] = [s["plan"].pop()]
    assert any("belongs in the plan" in p for p in S.validate(s))


def test_executor_step_captures_then_buys():
    step = {"do": "paragon", "kind": "ice"}
    g = ParagonGame()
    ex = S.Executor(g, F.FakeModel(), paragon_strat(), "easy", F.full_account())
    with mock.patch.object(PG, "load_calibration", lambda path=None: calib("panel")), \
            mock.patch.object(PG, "CAPTURE_DIR", Path(tempfile.mkdtemp())):
        assert ex.try_step(step, 1_000, 30) == "skip"          # captured: the game goes on
    assert g.cash == 800_000
    g = ParagonGame()
    ex = S.Executor(g, F.FakeModel(), paragon_strat(), "easy", F.full_account())
    with mock.patch.object(PG, "load_calibration", lambda path=None: FULL), \
            mock.patch.object(PG, "CAPTURE_DIR", Path(tempfile.mkdtemp())):
        assert ex.try_step(step, 100_000, 60) == "wait"        # cash for price + slider first
        assert ex.wait_cost == PG.paragon_price("ice", "easy") + PG.extra_target()
        assert ex.try_step(step, 800_000, 90) == "done"
    assert list(t for t in g.towers if g.towers[t].kind == "ice") == ["i1"]


def test_no_fourth_ice_tower_is_bought():
    g = ParagonGame()
    ex = S.Executor(g, F.FakeModel(), paragon_strat(), "easy", F.full_account())
    assert ex.paragon_kinds == {"ice": 3}
    assert not ex.kind_allowed("ice") and ex.kind_allowed("ninja")
    g.towers.pop("i3")
    assert ex.kind_allowed("ice")


# -- the build ---------------------------------------------------------------------------

def build():
    return S.load_all()["ach_heavy_investment"]


def test_build_is_legal_but_not_ready_until_calibrated():
    b = build()
    assert S.validate(b) == [], S.validate(b)
    assert not b["bot_ready"]
    assert any("not calibrated" in r for r in b["bot_ready_reasons"]), b["bot_ready_reasons"]
    assert S.coverage(b, "easy", F.full_account())[0]
    fresh = {k: v for k, v in b.items() if k not in ("bot_ready", "bot_ready_reasons")}
    with mock.patch.object(PG, "load_calibration", lambda path=None: {"allow_capture_games": True}):
        assert S.readiness(fresh) == [], S.readiness(fresh)
    kind = next(st["kind"] for st in b["plan"] if st["do"] == "paragon")
    assert kind == PG.plan_choice(OWNED, S.PRICE_FAMILY["easy"])[0]
    assert sum(1 for st in b["plan"] if st["do"] == "place" and st["kind"] == kind) == 3


def walk(b, farm_mult=1.0, last_round=100):
    """The plan bought in order as the cash allows, on the account's economy
    (Easy, Double Cash, Fast Track: tools/optimize_builds.economy) plus the
    farms' own pay (economy.tower_income, times farm_mult: whether Double
    Cash doubles it was never checked). Returns ({step index: round}, the
    round the paragon step's price + slider was in hand, or None)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import optimize_builds as OB
    from btd6bot import economy as E
    econ = OB.economy("easy", {"double_cash": True, "fast_track": True})
    cash, kinds, tiers, bought, i = econ.start_cash, {}, {}, {}, 0
    steps = b["plan"]
    for rnd in range(econ.start_round, last_round + 1):
        while i < len(steps):
            st = steps[i]
            if st["do"] == "paragon":
                need = PG.paragon_price(st["kind"], econ.family) + PG.extra_target()
                if cash >= need:
                    return bought, rnd
                break
            if st["do"] == "place":
                cost = (T.hero_cost(b["hero"], econ.family) if st["kind"] == "hero"
                        else T.tower_cost(st["kind"], econ.family))
            else:
                cost = OB.upgrade_cost(kinds[st["id"]], tiers[st["id"]], S.parse_cross(st["to"]), econ.family)
            if cost > cash:
                break
            cash -= cost
            if st["do"] == "place":
                kinds[st["id"]], tiers[st["id"]] = st["kind"], (0, 0, 0)
            else:
                tiers[st["id"]] = tuple(max(a, c) for a, c in zip(tiers[st["id"]], S.parse_cross(st["to"])))
            bought[i] = rnd
            i += 1
        farms = sum(E.tower_income("farm", tiers[t]) for t, k in kinds.items() if k == "farm")
        cash += econ.income(rnd) + farm_mult * farms
    return bought, None


def test_cash_walk_reaches_the_paragon_within_freeplay():
    """The ice trio stands well before the money is in (the capture stages
    act on it), and price + slider is in hand before the last round the
    forecast knows (FREEPLAY_END_ROUND) even if Double Cash does not touch
    the farms. A normal 40-round game cannot pay for the trio: every stage
    happens in freeplay."""
    b = build()
    bought, paragon_round = walk(b)
    trio = [i for i, st in enumerate(b["plan"]) if st.get("id") in ("i1", "i2", "i3") and st["do"] == "upgrade"]
    assert all(i in bought and 40 < bought[i] <= 70 for i in trio), {i: bought.get(i) for i in trio}
    assert paragon_round is not None and paragon_round <= FP.FREEPLAY_END_ROUND, paragon_round
    _, doubled = walk(b, farm_mult=2.0)
    assert doubled is not None and doubled < paragon_round
    print(f"  paragon cash in hand: round {paragon_round} (farms x1), round {doubled} (farms x2)")


# -- freeplay ----------------------------------------------------------------------------

def test_normal_builds_never_go_into_freeplay():
    assert FP.Freeplay.for_strategy({"id": "x", "plan": []}) is None
    assert FP.Freeplay.for_strategy(build()) is not None


class Menus:
    def __init__(self):
        self.words, self.clicked = [w("VICTORY", 0.5, 0.2), w("Freeplay", 0.3, 0.8)], []

    def click_word(self, *keys, dy=0.0, region=None):
        self.clicked.append(keys)
        return True

    def read(self):
        return self.words


def test_uncalibrated_victory_is_only_captured():
    fp = FP.Freeplay({"max_minutes": 60}, calib={}, sleep=lambda s: None)
    g, m = ParagonGame(), Menus()
    ex = N(plan=paragon_strat()["plan"], idx=6, rules={"end_round": 40})
    with mock.patch.object(PG, "CAPTURE_DIR", Path(tempfile.mkdtemp())) as d:
        assert fp.turn(g, m, ex, 200) is False
        assert [p.name.split("_2")[0] for p in Path(d).glob("*.json")] == ["paragon_victory"]
    assert m.clicked == [] and ex.rules["end_round"] == 40
    stats = {}
    assert fp.final_outcome("victory", stats) == "victory" and stats == {}


def test_freeplay_leaves_when_the_step_is_finished_or_lives_fall():
    t = [1000.0]
    fp = FP.Freeplay({"max_minutes": 30, "min_lives_share": 0.5}, calib={}, clock=lambda: t[0])
    fp.active, fp.entered_at, fp.lives_at_win = True, t[0], 200
    plan = paragon_strat()["plan"]
    pending = N(plan=plan, idx=len(plan) - 1)
    assert not fp.should_leave(pending, 200)
    assert fp.should_leave(N(plan=plan, idx=len(plan)), 200)    # bought or given up
    assert fp.should_leave(pending, 90)                           # under half the lives
    t[0] += 31 * 60
    assert fp.should_leave(pending, 200)                          # time up
    stats = {}
    assert fp.final_outcome("defeat", stats) == "victory" and stats["freeplay"]["minutes"] == 31.0
    fp.active = False                 # left: the Victory check after it never enters again
    assert fp.turn(None, None, pending, 200) is False


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except Exception as e:      # noqa: BLE001
                fails += 1
                import traceback
                traceback.print_exc()
                print("FAIL", name, e)
    sys.exit(1 if fails else 0)
