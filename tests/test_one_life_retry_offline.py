"""One-life retries (CHIMPS, Impoppable) rate the round the last game died
on before playing it again (retry.DeathRoundCheck); CHIMPS_WATCH retries on
a build or line edit only, never on a play code edit.

Why (model-calibration review, 2026-12-06): most early CHIMPS losses were the
same opening replayed, each rated lost by the model on the round it died -
Bazaar round 9 (0.22) and 14 (0.84), Rake round 15 (0.65-0.77), Moon Landing
round 8 (0.69) - and with the play code counted in the watch version every
code landing brought them all back.
Offline: fake ratings, temporary files. Run: python tests/test_one_life_retry_offline.py"""
import json
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from btd6bot import pick_policy as PP   # noqa: E402
from btd6bot import planner as P   # noqa: E402
from btd6bot import retry          # noqa: E402
from btd6bot import runner as R    # noqa: E402

KEY = ("Bazaar", "chimps", "bazaar_chimps")


def row(outcome, rnd, **kw):
    return {"t": 1, "map": KEY[0], "mode": KEY[1], "strategy": KEY[2], "outcome": outcome, "round": rnd, **kw}


def test_the_death_round_is_the_last_counted_loss():
    assert retry.death_round([row("defeat", 14), row("defeat", 9)], KEY) == 9
    assert retry.death_round([row("defeat", 9), row("victory", 100)], KEY) is None
    assert retry.death_round([row("defeat", 9), row("timeout", 50)], KEY) == 9          # says nothing
    assert retry.death_round([row("defeat", 9), row("defeat", 3, unfinished=True)], KEY) == 9
    assert retry.death_round([], KEY) is None


def _check(rate, rows, versions, tmp):
    return retry.DeathRoundCheck({KEY[2]: {"id": KEY[2]}}, lambda sid: versions[sid], rows=rows,
                                 path=Path(tmp) / "death.json", rate=rate)


def test_a_retry_that_still_dies_where_it_died_is_skipped():
    asked = []

    def rate(strat, m, mode, rnd, account):
        asked.append(rnd)
        return {9: 0.22, 14: 0.84}.get(rnd)
    with tempfile.TemporaryDirectory() as tmp:
        versions = {KEY[2]: "v1"}
        check = _check(rate, [row("defeat", 9)], versions, tmp)
        assert check.blocks(*KEY)
        assert check.blocks(*KEY) and asked == [9], "rated once per version and round"
        # the build changes and now holds round 9: played
        versions[KEY[2]] = "v2"
        check = _check(lambda *a: 1.3, [row("defeat", 9)], versions, tmp)
        assert not check.blocks(*KEY)
        saved = json.loads((Path(tmp) / "death.json").read_text())
        assert saved == {"Bazaar|chimps|bazaar_chimps|v1|9": 0.22, "Bazaar|chimps|bazaar_chimps|v2|9": 1.3}


def test_a_build_that_cannot_be_rated_or_last_won_is_not_blocked():
    with tempfile.TemporaryDirectory() as tmp:
        assert not _check(lambda *a: None, [row("defeat", 9)], {KEY[2]: "v"}, tmp).blocks(*KEY)
        assert not _check(lambda *a: 0.1, [row("victory", 100)], {KEY[2]: "v"}, tmp).blocks(*KEY)


def test_a_general_build_without_spots_is_not_rated():
    assert retry.rate_round({"id": "g", "plan": [{"do": "place", "kind": "ninja"}]}, "Bazaar", "chimps", 9) is None


def test_the_real_bazaar_opening_still_rates_round_9_lost():
    """The live build and model: Bazaar CHIMPS lost round 9 three times."""
    from btd6bot.strategy import load_all
    strats = load_all()
    if "bazaar_chimps" not in strats:
        return
    m = retry.rate_round(strats["bazaar_chimps"], "Bazaar", "chimps", 9)
    assert m is not None and m < retry.DEATH_ROUND_BAR, m


def _cand(m, mode, sid, score):
    return SimpleNamespace(map=m, mode=mode, s=SimpleNamespace(id=sid, heroes=("obyn",), achievement=None),
                           p=0.01, score=score, tier="LAST", notes=[], minutes=20.0, first=True)


def test_next_plan_skips_a_one_life_game_rated_lost_at_its_death_round():
    tmp = Path(tempfile.mkdtemp())
    bot = R.Bot.__new__(R.Bot)
    bot.bad, bot.account = set(), SimpleNamespace()
    bot.strats = {"a_imp": {"id": "a_imp"}, "b_imp": {"id": "b_imp"}}
    bot._bench_file = lambda: tmp / "b.json"
    bot._bench_why_file = lambda: tmp / "w.json"
    (tmp / "b.json").write_text("{}")
    (tmp / "w.json").write_text("{}")
    bot.owners_pick = lambda specs: None
    bot.watched_chimps_pick = lambda specs, **kw: None
    rows = [{"t": time.time() - 3600, "map": "Mesa", "mode": "impoppable", "strategy": "a_imp",
             "outcome": "defeat", "round": 63}]
    (tmp / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    cands = [_cand("Mesa", "impoppable", "a_imp", 5000), _cand("Quad", "impoppable", "b_imp", 4000)]
    with mock.patch.object(P, "rank_games", lambda *a, **k: ("LAST", ["r"], list(cands))), \
            mock.patch.object(R, "planner_specs", lambda strats, account: []), \
            mock.patch.object(retry, "RESULTS_FILE", tmp / "results.jsonl"), \
            mock.patch.object(retry, "DEATH_RATINGS_FILE", tmp / "death.json"), \
            mock.patch.object(PP, "SNAPSHOT_DIR", tmp / "snaps"), \
            mock.patch.object(retry, "rate_round", lambda strat, m, mode, rnd, acc: 0.06 if rnd == 63 else None), \
            mock.patch("btd6bot.safety.active", lambda: False), \
            mock.patch.object(R, "_show_choice", lambda *a: None):
        plan = bot.next_plan()
    assert plan is not None and plan.map == "Quad", plan


def test_a_changed_watch_line_that_still_dies_where_it_died_is_not_played():
    import test_achievement_strats_offline as F
    from btd6bot.strategy import load_all
    bot = R.Bot.__new__(R.Bot)
    bot.account = F.full_account()
    bot.account.medals = {"Alpine Run": {"impoppable": True}}
    bot.strats = load_all()
    line = "Alpine Run / chimps / alpinerun_chimps"

    class Dies:
        def blocks(self, m, mode, sid):
            return True

    class Holds:
        def blocks(self, m, mode, sid):
            return False
    with tempfile.TemporaryDirectory() as tmp:
        watch, state = Path(tmp) / "CHIMPS_WATCH", Path(tmp) / "tried.json"
        watch.write_text(line + "\n", encoding="utf-8")
        with mock.patch.object(R, "CHIMPS_WATCH_FILE", watch), mock.patch.object(R, "CHIMPS_WATCH_STATE", state):
            specs = R.planner_specs(bot.strats, bot.account)
            assert bot.watched_chimps_pick(specs, death=Dies()) is None
            assert bot.watched_chimps_pick(specs, death=Holds()) is None, "that version is done"
            watch.write_text(line + "  # rev 2\n", encoding="utf-8")
            plan = bot.watched_chimps_pick(specs, death=Holds())
            assert plan is not None and plan.strategy_id == "alpinerun_chimps"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
