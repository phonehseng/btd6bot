"""The pick policy in the runner (Bot.watched_chimps_pick with a judge,
_watch_or_better, _idle_fallback): a CHIMPS_WATCH line is played only when
the retry judge allows it and no other game has more medals per hour, and
a bot with nothing in the normal order plays an allowed alternative instead
of napping (and leaves the clicking idle work to run(), so the Sandbox lab
that polls next_plan() is not disturbed). docs/pick_policy.md.

Offline: temporary watch/state files, a fake judge, fake candidates.
Run: python tests/test_pick_policy_runner_offline.py"""
import json
import logging
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_achievement_strats_offline as F   # noqa: E402  (the fakes)
from btd6bot import pick_policy as PP         # noqa: E402
from btd6bot import planner as P              # noqa: E402
from btd6bot import runner as R               # noqa: E402
from btd6bot.strategy import load_all         # noqa: E402

logging.getLogger("runner").setLevel(logging.CRITICAL)
LINE = "Alpine Run / chimps / alpinerun_chimps"


class FakeJudge:
    """Answers with the verdict it is given and records what it was asked."""
    def __init__(self, code, allow):
        self.verdict = PP.Verdict(allow, code, f"fake {code}")
        self.asked = []

    def judge(self, m, mode, sid, **kw):
        self.asked.append((m, mode, sid, kw))
        return self.verdict

    def blocks(self, m, mode, sid, **kw):
        return not self.judge(m, mode, sid, **kw).allow


def _bot():
    bot = R.Bot.__new__(R.Bot)
    bot.account = F.full_account()
    bot.account.medals = {"Alpine Run": {"impoppable": True}}   # unlocks its CHIMPS
    bot.strats = load_all()
    return bot


def _watch_files(tmp):
    watch, state = Path(tmp) / "CHIMPS_WATCH", Path(tmp) / "tried.json"
    watch.write_text(LINE + "\n", encoding="utf-8")
    return watch, state, mock.patch.object(R, "CHIMPS_WATCH_FILE", watch), \
        mock.patch.object(R, "CHIMPS_WATCH_STATE", state)


def test_the_watch_uses_the_judge_and_a_cooldown_does_not_use_the_version_up():
    bot = _bot()
    specs = R.planner_specs(bot.strats, bot.account)
    with tempfile.TemporaryDirectory() as tmp:
        watch, state, p1, p2 = _watch_files(tmp)
        with p1, p2:
            rest = FakeJudge("cooldown", False)
            assert bot.watched_chimps_pick(specs, judge=rest) is None
            assert rest.asked and rest.asked[0][3] == {"line_changed": True}
            assert not state.exists(), "a rest that ends is not a used-up version"
            ok = FakeJudge("fix", True)
            plan = bot.watched_chimps_pick(specs, judge=ok)
            assert plan is not None and "fix" in plan.reason and plan.strategy_id == "alpinerun_chimps"
            assert json.loads(state.read_text())            # played: recorded
            assert bot.watched_chimps_pick(specs, judge=ok) is None, "the same version is not played twice"
            # a judge that says "no" for good (unchanged, rating low) uses the version up
            watch.write_text(LINE + "  # rev 2\n", encoding="utf-8")
            assert bot.watched_chimps_pick(specs, judge=FakeJudge("unchanged", False)) is None
            assert bot.watched_chimps_pick(specs, judge=ok) is None


def test_a_first_attempt_with_a_weak_opening_is_not_played_and_the_version_is_used_up():
    bot = _bot()
    specs = R.planner_specs(bot.strats, bot.account)
    with tempfile.TemporaryDirectory() as tmp:
        watch, state, p1, p2 = _watch_files(tmp)
        with p1, p2:
            weak = FakeJudge("opening-low", False)
            assert bot.watched_chimps_pick(specs, judge=weak) is None
            assert json.loads(state.read_text()), "tried: it comes back when the build changes"
            assert bot.watched_chimps_pick(specs, judge=FakeJudge("first-try", True)) is None
            watch.write_text(LINE + "  # rev 2\n", encoding="utf-8")
            assert bot.watched_chimps_pick(specs, judge=FakeJudge("first-try", True)) is not None


def test_a_peeked_watch_game_is_recorded_only_when_it_is_played():
    bot = _bot()
    specs = R.planner_specs(bot.strats, bot.account)
    with tempfile.TemporaryDirectory() as tmp:
        watch, state, p1, p2 = _watch_files(tmp)
        with p1, p2:
            ok = FakeJudge("fix", True)
            plan = bot.watched_chimps_pick(specs, judge=ok, peek=True)
            assert plan is not None and not state.exists()
            again = bot.watched_chimps_pick(specs, judge=ok, peek=True)
            assert again is not None, "a game that waited is offered again"
            bot.commit_watch(again)
            assert bot.watched_chimps_pick(specs, judge=ok, peek=True) is None


def _rival(map_name, mode, sid, mph):
    return SimpleNamespace(map=map_name, mode=mode, s=SimpleNamespace(id=sid), mph=mph)


def _arbiter(bot):
    bot.benched = lambda m, mode: False
    bot.commit_watch = mock.Mock()
    bot.strats = {"alpinerun_chimps": {"id": "alpinerun_chimps"}}
    check = SimpleNamespace(rows=[], version=lambda sid: "v1.code")
    return check, mock.Mock()


def test_a_watch_game_waits_for_a_game_with_more_medals_per_hour():
    bot = R.Bot.__new__(R.Bot)
    bot.account = F.full_account()
    check, store = _arbiter(bot)
    watch = SimpleNamespace(map="Alpine Run", mode_key="chimps", strategy_id="alpinerun_chimps", reason="r",
                            reasons=["r"], version=None)
    judge = FakeJudge("fix", True)
    with mock.patch.object(PP, "plan_medals_per_hour", lambda *a, **k: 1.0):
        better = [_rival("Cargo", "impoppable", "cargo_imp", 2.5)]
        assert bot._watch_or_better(watch, better, judge, check, store) is None
        bot.commit_watch.assert_not_called()
        worse = [_rival("Cargo", "impoppable", "cargo_imp", 0.1)]
        got = bot._watch_or_better(watch, worse, judge, check, store)
        assert got is watch and "1.00 medals/h" in got.reason and got.version == "v1.code"
        bot.commit_watch.assert_called_once_with(watch)
        store.save.assert_called_once()
        assert bot._watch_or_better(watch, [], judge, check, store) is watch


def _fallback_bot(wider):
    bot = R.Bot.__new__(R.Bot)
    bot.account = F.full_account()
    bot.strats = {}
    bot.bad = set()
    bot._benches = lambda: {}
    bot._bench_reasons = lambda: {}
    bot._idle_work = mock.Mock()
    check = SimpleNamespace(rows=[], version=lambda sid: "v.code",
                            split=lambda cands: (list(cands), [], {}))
    return bot, check


def _spec_cand(map_name, mode, sid, mph, tier="LAST"):
    s = SimpleNamespace(id=sid, heroes=(), achievement=None)
    return SimpleNamespace(map=map_name, mode=mode, s=s, p=0.3, mph=mph, tier=tier, first=True, notes=[],
                           minutes=10.0, fail_minutes=5.0, score=1.0, achievements=())


def test_with_everything_benched_the_bot_plays_an_allowed_alternative_not_a_nap():
    wider = [_spec_cand("Ravine", "half_cash", "ravine_hc", 0.4)]
    bot, check = _fallback_bot(wider)
    judge = FakeJudge("fix", True)
    with mock.patch.object(P, "rank_games", lambda *a, **k: ("LAST", ["r"], list(wider))), \
            mock.patch.object(R, "_show_choice", lambda *a: None):
        plan = bot._idle_fallback([], [], None, [], judge, check, ["r"])
    assert plan is not None and plan.map == "Ravine" and plan.phase == "FALLBACK", plan
    assert "fallback (easy)" in " ".join(wider[0].notes)


def test_with_nothing_allowed_the_bot_keeps_its_candidates_for_the_idle_work():
    wider = [_spec_cand("Cargo", "impoppable", "cargo_imp", 2.0)]
    bot, check = _fallback_bot(wider)
    judge = FakeJudge("unchanged", False)
    with mock.patch.object(P, "rank_games", lambda *a, **k: ("LAST", ["r"], list(wider))), \
            mock.patch.object(R, "_show_choice", lambda *a: None):
        plan = bot._idle_fallback([], [], None, [], judge, check, ["r"])
    # the judge refuses it, but the bot never naps with an open medal: xp-retry
    assert plan is not None and plan.map == "Cargo" and plan.phase == "FALLBACK", plan
    # a benched-for-an-error game is never a fallback; the idle work then keeps the pool
    bot, check = _fallback_bot(wider)
    bot.bad = {("Cargo", "impoppable")}
    with mock.patch.object(P, "rank_games", lambda *a, **k: ("LAST", ["r"], list(wider))):
        assert bot._idle_fallback([], [], None, [], FakeJudge("fix", True), check, ["r"]) is None
        assert bot._idle_pool, 'the idle work knows what to unlock'


def test_idle_work_is_left_to_run_so_the_sandbox_lab_is_not_disturbed():
    """The lab calls next_plan() every couple of minutes during an
    experiment: next_plan must click nothing."""
    wider = [_spec_cand("Cargo", "impoppable", "cargo_imp", 2.0)]
    bot, check = _fallback_bot(wider)
    bot._idle_work = mock.Mock()
    bot.bad = {("Cargo", "impoppable")}       # not startable: the only reason left to idle
    with mock.patch.object(P, "rank_games", lambda *a, **k: ("LAST", ["r"], list(wider))):
        assert bot._idle_fallback([], [], None, [], FakeJudge("unchanged", False), check, ["r"]) is None
    bot._idle_work.assert_not_called()
    assert [c.s.id for c in bot._idle_pool] == ["cargo_imp"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
