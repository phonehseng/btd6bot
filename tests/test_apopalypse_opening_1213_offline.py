"""Apopalypse losses of 2026-12-13: the opening build ran while the game ran.

Apopalypse sends bloons from the moment the match loads: the Play button
already shows fast forward (Sanctuary still game_002.jpg, loss case
20261213_052418: bloons on the track, round 15/60, before any Play click).
The opening build (MatchSetupMixin.setup) treated the time as "before
Play": on a Fast Track start (round 15) it may take 150 s, and it held the
platforms as in the round before.

* Geared (06:10, journal 20261213_061058): 80 s of opening, 150 -> 111
  lives during it and -100 at round 16 to greens and yellows at the end of
  the track; the game was lost at round 44 with the last 11.
* Sanctuary (05:22, case 20261213_052418): 110 s of opening, platform
  spots refused one after another because the platforms "stood" as in
  round 14 while the game moved them, and all 150 lives went before the
  match loop started (round never recorded).

Fix: under rules `continuous` the opening build stops after
CONTINUOUS_SETUP_SECONDS and treats the game as running
(ex.play_running = True), and the match loop buys the rest.

Geared, the same 06:10 game, after the opening: from round 22 every click
on ac2 opened ac1's panel (wrong_panel, the aces fly over each other on the
turning gear), so the plan stood on "upgrade ac2 2-3-0" until round 41 with
$6-23k unspent, and the round-44 zebra rush took the last lives. The build
keeps its one ace (bought and upgraded at once) and spends the rest on
snipers, which stand still and are selected every time.

Run: python tests/test_apopalypse_opening_1213_offline.py
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from btd6bot import match_setup as MS     # noqa: E402


class _Clock:
    """time.time() that moves 3 s per executor tick (a live purchase)."""
    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now


def _fake_match(rules, clock, rnd=15):
    """A match whose plan never runs out: every tick buys something."""
    seen = {"ticks": 0, "running": []}

    def tick(cash, r):
        seen["ticks"] += 1
        seen["running"].append(ex.play_running)
        clock.now += 3.0
        return True

    ex = SimpleNamespace(rules=rules, tick=tick, surplus=lambda c, r: False,
                         defended=lambda: True, play_running=None,
                         plan_exhausted=lambda: False)
    m = SimpleNamespace(
        ex=ex,
        g=SimpleNamespace(round=lambda: rnd, cash_stable=lambda: 6500, screen_lost=False),
        _follow_track=lambda r: None,
        _follow_platforms=lambda r: None,
        _opener_reserve=lambda: 0,
        _place_starter=lambda *a, **k: None,
        _lone_opener=lambda: False,
        _place_free_openers=lambda r: None,
    )
    for name in ("_setup_screen_check", "_opening_surplus_ok"):
        setattr(m, name, getattr(MS.MatchSetupMixin, name).__get__(m))
    return m, seen


def _run_setup(rules):
    clock = _Clock()
    orig = MS.time
    MS.time = clock
    try:
        m, seen = _fake_match(rules, clock)
        start = clock.now
        MS.MatchSetupMixin.setup(m)
        return clock.now - start, seen
    finally:
        MS.time = orig


def test_continuous_opening_is_short_and_running():
    took, seen = _run_setup({"continuous": True, "lives": 150})
    assert took <= MS.CONTINUOUS_SETUP_SECONDS + 3.0, took
    assert seen["running"] and all(r is True for r in seen["running"]), seen["running"]


def test_paused_opening_unchanged():
    """A Fast Track start in a paused mode still builds up to 150 s, before Play."""
    took, seen = _run_setup({"lives": 100})
    assert took >= 100, took
    assert all(r is False for r in seen["running"])


def test_geared_apopalypse_one_ace_only():
    strat = yaml.safe_load((ROOT / "strategies" / "maps" / "geared_apopalypse.yaml").read_text(encoding="utf-8"))
    plan = strat["plan"]
    aces = [s["id"] for s in plan if s.get("do") == "place" and s.get("kind") == "ace"]
    assert aces == ["ac1"], aces
    ups = [s["to"] for s in plan if s.get("do") == "upgrade" and s.get("id") == "s3"]
    assert "0-2-4" in ups, "Full Auto rifle for the rushes"
    # every upgrade names a tower the plan places, on at most two paths
    placed = {s["id"] for s in plan if s.get("do") == "place"}
    for s in plan:
        if s.get("do") == "upgrade":
            assert s["id"] in placed, s
            assert sum(1 for t in s["to"].split("-") if t != "0") <= 2, s


def test_sanctuary_apopalypse_is_benched():
    """06:55 ran with the 15 s opening and still lost R18: two snipers by R15."""
    strat = yaml.safe_load((ROOT / "strategies" / "maps" / "sanctuary_apopalypse.yaml").read_text(encoding="utf-8"))
    assert strat["bot_ready"] is False and strat["bot_ready_reason"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
