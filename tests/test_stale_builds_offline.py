"""Stale builds (btd6bot/retry.py): a (map, mode, strategy) that lost
STREAK_LIMIT games in a row on the build and play code it has now is not
retried until one of them changes; with nothing else left the bot plays the
stale game with the best XP score rather than idling.

Why: from 2026-12-05 04:53 to 2026-12-06 00:13 Ravine Half Cash with
obyn_druid_poplust lost at round 26 nine times running (p=0.00, 38 losses
in all) with no change to its build or to the bot's play code in between.

Offline: temporary results files and fake planner candidates.
Run: python tests/test_stale_builds_offline.py"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import pick_policy as PP   # noqa: E402
from btd6bot import planner as P   # noqa: E402
from btd6bot import progress       # noqa: E402
from btd6bot import retry          # noqa: E402
from btd6bot import runner as R    # noqa: E402

V1, V2 = "aaaa.cccc", "bbbb.cccc"


def row(outcome, version=V1, t=1000, **kw):
    return {"t": t, "map": "Ravine", "mode": "half_cash", "strategy": "poplust",
            "outcome": outcome, "version": version, **kw}


# ---------------------------------------------------------------------------
# The rule itself
# ---------------------------------------------------------------------------

def test_the_streak_counts_losses_on_the_current_version_only():
    assert retry.loss_streak([row("defeat"), row("defeat")], V1) == 2
    # an older version ends the streak: the change since earns new games
    assert retry.loss_streak([row("defeat"), row("defeat", V2)], V2) == 1
    assert retry.loss_streak([row("defeat"), row("defeat")], V2) == 0
    # a win ends it
    assert retry.loss_streak([row("defeat"), row("victory"), row("defeat")], V1) == 1


def test_games_that_say_nothing_about_the_build_are_skipped():
    """A timeout, a game left with lives to spare, an outside cause or an
    unfinished game settled at start-up neither adds to a streak nor ends it."""
    rows = [row("defeat"), row("timeout"), row("abandoned"),
            row("defeat", outside_cause="the game went to the title screen"),
            row("defeat", unfinished=True), row("defeat")]
    assert retry.loss_streak(rows, V1) == 2


def test_rows_from_before_versions_count_after_the_versions_birth():
    """Rows written before this module carry no version: they count as the
    current version when they ended after it came into being on disk."""
    old = [row("defeat", None, t=100), row("defeat", None, t=200), row("defeat", None, t=300)]
    assert retry.loss_streak(old, V1, birth=150) == 2
    assert retry.loss_streak(old, V1, birth=400) == 0
    assert retry.loss_streak(old, V1, birth=None) == 0
    # a versioned row after them continues the same streak
    assert retry.loss_streak(old + [row("defeat", V1, t=500)], V1, birth=250) == 2


def test_two_losses_on_one_version_make_a_build_stale():
    assert retry.STREAK_LIMIT == 2
    keys = [("Ravine", "half_cash", "poplust"), ("Ravine", "half_cash", "other")]
    rows = [row("defeat"), row("defeat"),
            dict(row("defeat"), strategy="other")]
    got = retry.stale_builds(keys, rows, lambda sid: V1)
    assert got == {("Ravine", "half_cash", "poplust"): 2}, got
    # the build changes: fresh again
    assert retry.stale_builds(keys, rows, lambda sid: V2) == {}


def test_the_play_version_follows_the_build_and_the_code():
    with tempfile.TemporaryDirectory() as tmp:
        for name in retry.PLAY_CODE_MODULES:
            Path(tmp, name).write_text("# v1\n", encoding="utf-8")
        code = retry.code_fingerprint(tmp)
        assert code == retry.code_fingerprint(tmp)
        Path(tmp, "reinforce.py").write_text("# v2\n", encoding="utf-8")
        assert retry.code_fingerprint(tmp) != code
    build = {"id": "poplust", "plan": [{"do": "place", "kind": "druid"}]}
    v = retry.play_version(build, "c1")
    assert v.endswith(".c1") and v == retry.play_version(dict(build), "c1")
    assert retry.play_version(dict(build, plan=[]), "c1") != v
    assert retry.play_version(build, "c2") != v
    assert retry.version_parts(v) == (v.split(".")[0], "c1")


def test_git_blob_hash_matches_git():
    # `git hash-object` of "hello\n"
    assert retry.git_blob_hash(b"hello\n") == "ce013625030ba8dba906f756967f9e9ca394464a"


def test_the_versions_birth_is_its_newest_file():
    with tempfile.TemporaryDirectory() as tmp:
        for i, name in enumerate(retry.PLAY_CODE_MODULES):
            p = Path(tmp, name)
            p.write_text("x", encoding="utf-8")
            os.utime(p, (1000 + i, 1000 + i))
        with mock.patch.object(retry, "_strategy_files", lambda: {}):
            assert retry.version_birth("nothing", {}, tmp) == 1000 + len(retry.PLAY_CODE_MODULES) - 1


def test_a_build_is_made_of_its_file_and_what_it_extends():
    files = {"child": [Path("c.yaml")], "base": [Path("b.yaml")]}
    with mock.patch.object(retry, "_strategy_files", lambda: files):
        got = retry.build_files("child", {"child": {"extends": "base"}, "base": {}})
    assert sorted(p.name for p in got) == ["b.yaml", "c.yaml"]


def test_the_live_strategy_files_are_found_by_id():
    files = retry._strategy_files()
    assert "obyn_druid_poplust" in files and "darkdungeons_apopalypse" in files


# ---------------------------------------------------------------------------
# The runner
# ---------------------------------------------------------------------------

def cand(m, mode, sid, score, p=0.01):
    return SimpleNamespace(map=m, mode=mode, s=SimpleNamespace(id=sid, heroes=("obyn",), achievement=None),
                           p=p, score=score, tier="LAST", notes=[], minutes=10.0, first=True)


class Bench:
    """A bare Bot with its benches in a temporary folder."""

    def __init__(self, strats, benches=None, reasons=None):
        self.tmp = Path(tempfile.mkdtemp())
        bot = R.Bot.__new__(R.Bot)
        bot.bad = set()
        bot.strats = strats
        bot.account = SimpleNamespace()
        bot._bench_file = lambda: self.tmp / "b.json"
        bot._bench_why_file = lambda: self.tmp / "w.json"
        (self.tmp / "b.json").write_text(json.dumps(benches or {}))
        (self.tmp / "w.json").write_text(json.dumps(reasons or {}))
        bot.owners_pick = lambda specs: None
        bot.watched_chimps_pick = lambda specs, **kw: None
        self.bot = bot

    def results(self, rows):
        path = self.tmp / "results.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        return path


def plan_with(b, cands, rows, wider=None):
    """Bot.next_plan over fake planner candidates (`wider`: what the
    struck_too call returns, default the same) and results `rows`."""
    def rank(account, specs, below_bar=False, struck_too=False):
        got = wider if (struck_too and wider is not None) else cands
        return "LAST", ["reason"], list(got)
    with mock.patch.object(P, "rank_games", rank), \
            mock.patch.object(R, "planner_specs", lambda strats, account: []), \
            mock.patch.object(retry, "RESULTS_FILE", b.results(rows)), \
            mock.patch.object(retry, "DEATH_RATINGS_FILE", b.tmp / "death.json"), \
            mock.patch.object(retry, "rate_round", lambda *a, **k: None), \
            mock.patch.object(PP, "SNAPSHOT_DIR", b.tmp / "snaps"), \
            mock.patch("btd6bot.safety.active", lambda: False), \
            mock.patch.object(R, "_show_choice", lambda *a: None):
        return b.bot.next_plan()


STRATS = {"poplust": {"id": "poplust", "plan": [1]}, "other": {"id": "other", "plan": [2]},
          "farmer": {"id": "farmer", "plan": [3]}}


def version(sid):
    return retry.play_version(STRATS[sid], retry.code_fingerprint())


def lost(m, mode, sid, n, t0=None):
    t0 = t0 or time.time() - 3600
    return [{"t": t0 + i, "map": m, "mode": mode, "strategy": sid, "outcome": "defeat",
             "version": version(sid)} for i in range(n)]


def test_a_stale_build_gives_way_to_another_build_of_the_same_medal():
    b = Bench(STRATS)
    cands = [cand("Ravine", "half_cash", "poplust", 1300, p=0.05),
             cand("Ravine", "half_cash", "other", 900, p=0.02)]
    plan = plan_with(b, cands, lost("Ravine", "half_cash", "poplust", 2))
    assert plan is not None and plan.strategy_id == "other", plan
    assert plan.version == version("other")


def test_one_loss_on_a_version_is_retried():
    b = Bench(STRATS)
    plan = plan_with(b, [cand("Ravine", "half_cash", "poplust", 1300)],
                     lost("Ravine", "half_cash", "poplust", 1))
    assert plan is not None and plan.strategy_id == "poplust" and plan.phase == "LAST"


def test_an_edited_build_is_retried_at_once():
    b = Bench(dict(STRATS))
    rows = lost("Ravine", "half_cash", "poplust", 5)
    b.bot.strats["poplust"] = {"id": "poplust", "plan": [1, "a fix"]}
    plan = plan_with(b, [cand("Ravine", "half_cash", "poplust", 1300)], rows)
    assert plan is not None and plan.strategy_id == "poplust"


def test_struck_out_games_come_before_stale_ones():
    """The live loop of 2026-12-05: with the tiered list all benched, the
    widened list's benched retries (Ravine, #Ouch, Balance ...) were taken
    and never-retried struck-out games (Party Parade Impoppable ...) were
    not. Stale retries are gone now, so the fresh struck-out game plays."""
    now = time.time()
    b = Bench(STRATS, {"Ravine|half_cash": now + 9 * 3600},
              {"Ravine|half_cash": {"why": "defeat", "since": now - 3 * 3600}})
    first = [cand("Ravine", "half_cash", "poplust", 1300)]
    wider = first + [cand("Party Parade", "impoppable", "other", 4500)]
    plan = plan_with(b, first, lost("Ravine", "half_cash", "poplust", 3), wider=wider)
    assert plan is not None and plan.map == "Party Parade", plan


def test_with_everything_stale_the_best_xp_game_is_played():
    b = Bench(STRATS)
    cands = [cand("Ravine", "half_cash", "poplust", 1300, p=0.05),
             cand("Castle Revenge", "impoppable", "farmer", 4300, p=0.01)]
    rows = lost("Ravine", "half_cash", "poplust", 3) + lost("Castle Revenge", "impoppable", "farmer", 2)
    plan = plan_with(b, cands, rows)
    # the Impoppable build scores higher but lost twice on this very build: a one-life game is not
    # replayed unchanged (pick_policy.RetryJudge; Balance Impoppable, 15 games on one build in
    # 3 days), so the multi-life stale build is the XP game
    assert plan is not None and plan.phase == "XP" and plan.map == "Ravine", plan
    assert "stale" in plan.reason
    # ... but an edit to the Impoppable build brings it back, once its map has rested the six hours
    # a changed one-life build waits (pick_policy.WATCH_COOLDOWN_H)
    rows = lost("Ravine", "half_cash", "poplust", 3) + lost("Castle Revenge", "impoppable", "farmer", 2,
                                                            t0=time.time() - 8 * 3600)
    fixed = {"id": "farmer", "plan": [3, {"do": "upgrade", "id": "x", "to": "1-0-0"}]}
    b.bot.strats = dict(STRATS, farmer=fixed)
    plan = plan_with(b, cands, rows)
    assert plan is not None and plan.map == "Castle Revenge" and plan.phase == "LAST", plan


def test_the_xp_fallback_respects_benches():
    now = time.time()
    rows = lost("Ravine", "half_cash", "poplust", 3) + lost("Castle Revenge", "impoppable", "farmer", 2)
    cands = [cand("Ravine", "half_cash", "poplust", 1300), cand("Castle Revenge", "impoppable", "farmer", 4300)]
    # the better game lost 20 minutes ago: not yet; the other is due
    b = Bench(STRATS, {"Castle Revenge|impoppable": now + 11 * 3600, "Ravine|half_cash": now + 9 * 3600},
              {"Castle Revenge|impoppable": {"why": "defeat", "since": now - 1200},
               "Ravine|half_cash": {"why": "defeat", "since": now - 3 * 3600}})
    plan = plan_with(b, cands, rows)
    assert plan is not None and plan.map == "Ravine" and plan.phase == "XP", plan
    # nothing due at all: rather than napping (52 min on 2026-12-13), the medal whose
    # rest ends soonest - Ravine, lost 30 minutes ago - plays (pick_policy.choose_soonest_rested)
    b = Bench(STRATS, {"Castle Revenge|impoppable": now + 11 * 3600, "Ravine|half_cash": now + 11 * 3600},
              {"Castle Revenge|impoppable": {"why": "defeat", "since": now - 1200},
               "Ravine|half_cash": {"why": "defeat", "since": now - 1800}})
    plan = plan_with(b, cands, rows)
    assert plan is not None and plan.map == "Ravine" and plan.phase == "XP", plan
    assert "rest ends soonest" in plan.reason
    # a bench for something other than a loss still keeps a game out: then the bot naps
    b = Bench(STRATS, {"Castle Revenge|impoppable": now + 11 * 3600, "Ravine|half_cash": now + 11 * 3600},
              {"Castle Revenge|impoppable": {"why": "failed to start", "since": now - 1200},
               "Ravine|half_cash": {"why": "failed to start", "since": now - 1800}})
    assert plan_with(b, cands, rows) is None


def test_the_game_just_lost_unchanged_does_not_come_straight_back():
    """Erosion Impoppable (2026-12-14): round 63 lost at 01:28, 01:49 and
    02:10 on one unchanged build. It was the only open medal retry had not
    benched, so the soonest-rested fallback ("60 min left") played it again
    each time. The game just lost waits out its rest; another medal goes."""
    now = time.time()
    ero = cand("Erosion", "impoppable", "farmer", 4300)
    rav = cand("Ravine", "half_cash", "poplust", 1300)
    reasons = {"Erosion|impoppable": {"why": "defeat", "since": now - 30},
               "Ravine|half_cash": {"why": "defeat", "since": now - 1200}}
    benches = {"Erosion|impoppable": now + 12 * 3600, "Ravine|half_cash": now + 11 * 3600}
    rows = lost("Ravine", "half_cash", "poplust", 1, t0=now - 1200) + lost("Erosion", "impoppable", "farmer", 1,
                                                                          t0=now - 30)
    # alone: no immediate replay - the bot naps until the rest is over
    assert plan_with(Bench(STRATS, benches, reasons), [ero], rows) is None
    # with another resting medal, that one goes, though its rest ends later
    plan = plan_with(Bench(STRATS, benches, reasons), [ero, rav], rows)
    assert plan is not None and plan.map == "Ravine" and "rest ends soonest" in plan.reason, plan
    # once its rest is over, the only option is played again
    reasons["Erosion|impoppable"]["since"] = now - 2 * 3600
    plan = plan_with(Bench(STRATS, benches, reasons), [ero], rows)
    assert plan is not None and plan.map == "Erosion", plan
    # a changed build is not "the same game": it may take the soonest rest
    reasons["Erosion|impoppable"]["since"] = now - 30
    b = Bench(STRATS, benches, reasons)
    b.bot.strats = dict(STRATS, farmer={"id": "farmer", "plan": [3, {"do": "upgrade", "id": "x", "to": "1-0-0"}]})
    plan = plan_with(b, [ero], rows)
    assert plan is not None and plan.map == "Erosion" and "rest ends soonest" in plan.reason, plan


def test_the_owners_pick_is_never_blocked():
    b = Bench(STRATS)
    owner = P.GamePlan(map="Ravine", difficulty="hard", mode="half_cash", mode_key="half_cash",
                       strategy_id="poplust", hero="obyn", reason="[OWNER]", reasons=[], phase="OWNER",
                       p_win=0.0, expected_minutes=10, expected_xp=0, expected_mm=0, score=0,
                       first_time=True)
    b.bot.owners_pick = lambda specs: owner
    plan = plan_with(b, [], lost("Ravine", "half_cash", "poplust", 9))
    assert plan is owner and plan.version == version("poplust")


def test_the_result_row_carries_the_version():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "results.jsonl"
        plan = SimpleNamespace(map="Ravine", mode_key="half_cash", strategy_id="poplust", version=V1)
        with mock.patch.object(progress, "RESULTS_FILE", path), \
                mock.patch.object(progress.journal, "current",
                                  lambda: SimpleNamespace(active=False, event=lambda *a, **k: None)), \
                mock.patch.object(progress.journal, "close", lambda: None), \
                mock.patch.object(progress.journal, "prune", lambda: None):
            progress.record_result(plan, {"outcome": "defeat", "round": 26})
            progress.record_result(plan, {"outcome": "defeat", "unfinished": True})
        rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert rows[0]["version"] == V1 and "unfinished" not in rows[0]
    assert rows[1]["unfinished"] is True
    assert retry.loss_streak(rows, V1) == 1


# ---------------------------------------------------------------------------
# CHIMPS_WATCH now follows the play code too
# ---------------------------------------------------------------------------

def test_chimps_watch_entries_from_before_replay_nothing_and_code_edits_do_not_retry():
    """Since the second change of 2026-12-06 only the line and the build
    count: entries in either older format replay nothing, and a play code
    edit replays nothing either (CHIMPS openings came back with every
    landing that day)."""
    import test_achievement_strats_offline as F
    from btd6bot.strategy import load_all
    bot = R.Bot.__new__(R.Bot)
    bot.account = F.full_account()
    bot.account.medals = {"Alpine Run": {"impoppable": True}}
    bot.strats = load_all()
    line = "Alpine Run / chimps / alpinerun_chimps"
    fp = bot._watch_fingerprint(line, "alpinerun_chimps")
    with tempfile.TemporaryDirectory() as tmp:
        watch, state = Path(tmp) / "CHIMPS_WATCH", Path(tmp) / "tried.json"
        watch.write_text(line + "\n", encoding="utf-8")
        with mock.patch.object(R, "CHIMPS_WATCH_FILE", watch), mock.patch.object(R, "CHIMPS_WATCH_STATE", state):
            specs = R.planner_specs(bot.strats, bot.account)
            for old in (fp, fp + ".code1"):          # the line hash alone; with the code hash
                state.write_text(json.dumps({"alpine run / chimps": old}))
                assert bot.watched_chimps_pick(specs, "code1") is None
                assert bot.watched_chimps_pick(specs, "code2") is None, "a code edit retries nothing"


def test_watch_version_ignores_bot_ready_drift():
    """bot_ready / bot_ready_reasons are derived at load time from map data
    other sessions rewrite: their drift is not a new build version (Another
    Brick CHIMPS replayed its lost build unchanged at 04:02 and 07:37 on
    2026-12-12), and a state written with the old whole-content hash still
    counts as tried."""
    import test_achievement_strats_offline as F
    from btd6bot.strategy import load_all
    bot = R.Bot.__new__(R.Bot)
    bot.account = F.full_account()
    bot.account.medals = {"Alpine Run": {"impoppable": True}}
    bot.strats = load_all()
    line = "Alpine Run / chimps / alpinerun_chimps"
    fp = bot._watch_fingerprint(line, "alpinerun_chimps")
    legacy = bot._watch_fingerprint(line, "alpinerun_chimps", legacy=True)
    drifted = dict(bot.strats["alpinerun_chimps"], bot_ready=False, bot_ready_reasons=["map data missing"])
    bot.strats = dict(bot.strats, alpinerun_chimps=drifted)
    assert bot._watch_fingerprint(line, "alpinerun_chimps") == fp
    bot.strats = load_all()
    with tempfile.TemporaryDirectory() as tmp:
        watch, state = Path(tmp) / "CHIMPS_WATCH", Path(tmp) / "tried.json"
        watch.write_text(line + "\n", encoding="utf-8")
        with mock.patch.object(R, "CHIMPS_WATCH_FILE", watch), mock.patch.object(R, "CHIMPS_WATCH_STATE", state):
            specs = R.planner_specs(bot.strats, bot.account)
            state.write_text(json.dumps({"alpine run / chimps": legacy}))
            assert bot.watched_chimps_pick(specs) is None
            assert json.loads(state.read_text())["alpine run / chimps"] == fp


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
