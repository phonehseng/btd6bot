"""The planner counts a build's games only on the version it has now.

Why: the Impoppable map builds rebuilt on 2026-12-06 kept their ids, and the
old versions' losses (2-4 each, plus the x0.3 calibration they fed) held
them at p 0.005-0.09 (patspond_impoppable: prior 0.68, record 0-4, x0.3), so the new
plans would rarely be picked. runner.planner_specs now stamps each build
with its version's birth (retry.version_stamps: the newest modification of
the play code and of the build's files) as `revised`, and build_record /
_Calibration count only the games after it - as retry.py counts only the
current version's losses.
Run: python tests/test_version_record_offline.py"""
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_achievement_strats_offline as F   # noqa: E402  (full_account)
from btd6bot import planner as P              # noqa: E402
from btd6bot import retry                     # noqa: E402
from btd6bot.runner import planner_specs      # noqa: E402

# Muddy Puddles: no model ceiling caps its Impoppable prior
MAP, MODE, SID = "Muddy Puddles", "impoppable", "muddy_test_impoppable"


def stamp(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t))


def account_with_losses(n, at):
    """A full account whose history holds `n` losses of the build on Mesa
    Impoppable at unix time `at` (and the stats every game adds)."""
    a = F.full_account()
    a.medals = {MAP: {"abr": True}}           # Impoppable unlocked there
    for i in range(n):
        a.record_result(MAP, MODE, SID, False, round_reached=60)
        a.history[-1]["t"] = stamp(at + i)
    return a


def spec(revised=None):
    return P.StrategySpec.from_any({"id": SID, "towers": {"ninja": [2, 0, 4]}, "modes": [MODE],
                                    "base_success": {MODE: 0.6}, "heroes": ["obyn"], "maps": [MAP],
                                    "revised": revised})


def p_of(account, s):
    specs = {s.id: s}
    calib = P._Calibration(account, specs)
    return P.win_probability(account, s, MAP, MODE, calib=calib)


def test_a_new_version_starts_from_its_prior():
    old = time.time() - 3 * 86400
    a = account_with_losses(10, old)
    p_old, n_old = p_of(a, spec())                       # no stamp: all ten losses count
    p_new, n_new = p_of(a, spec(revised=stamp(old + 86400)))   # a new version since
    prior = P.prior_win_probability(a, spec(), MAP, MODE)
    assert n_old == 10 and n_new == 0, (n_old, n_new)
    assert p_old < 0.1, p_old
    assert p_new > 5 * p_old, (p_old, p_new)
    # the record and its calibration both gone: the prior, under the usual caps
    assert abs(p_new - min(prior, P.UNTESTED_HARD_P)) < 0.05, (p_new, prior)


def test_games_on_the_same_version_still_count():
    born = time.time() - 86400
    a = account_with_losses(10, born - 86400)         # an old version's
    for i in range(2):                                 # and two on this one
        a.record_result(MAP, MODE, SID, False, round_reached=70)
        a.history[-1]["t"] = stamp(born + 60 + i)
    p, n = p_of(a, spec(revised=stamp(born)))
    assert n == 2, n
    p_fresh, _ = p_of(a, spec(revised=stamp(born + 3600)))
    assert p < p_fresh


def test_the_one_life_bars_are_unchanged():
    assert P.p_threshold("impoppable") == 0.8 and P.p_threshold("chimps") == 0.8


def test_planner_specs_stamp_every_build_with_its_version():
    """A build file edited after the play code: its own time; otherwise the
    play code's. A later hand-set `revised` stays."""
    from btd6bot.strategy import load_all
    strats = load_all()
    with tempfile.TemporaryDirectory() as tmp:
        code = Path(tmp)
        for i, name in enumerate(retry.PLAY_CODE_MODULES):
            (code / name).write_text("x", encoding="utf-8")
            os.utime(code / name, (1_800_000_000, 1_800_000_000))
        build = Path(tmp) / "b.yaml"
        build.write_text("id: x", encoding="utf-8")
        os.utime(build, (1_800_000_500, 1_800_000_500))
        files = {sid: [] for sid in strats}
        files["chimps_ninja_sun"] = [build]
        with mock.patch.object(retry, "PACKAGE_DIR", code), \
                mock.patch.object(retry, "_strategy_files", lambda: files):
            stamps = retry.version_stamps(strats)
            specs = {s.id: s for s in planner_specs(strats, F.full_account())}
    assert stamps["chimps_ninja_sun"] == stamp(1_800_000_500)
    others = [sid for sid in stamps if sid != "chimps_ninja_sun"]
    assert all(stamps[sid] == stamp(1_800_000_000) for sid in others)
    assert specs["chimps_ninja_sun"].revised == stamp(1_800_000_500)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
