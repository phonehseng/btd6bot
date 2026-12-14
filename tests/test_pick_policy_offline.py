"""The pick policy (btd6bot/pick_policy.py): when a one-life retry is worth
its minutes, what a game is worth per hour, and what to play instead of
idling. docs/pick_policy.md has the reasoning.

Offline: fake ratings and replays, temporary files, no game.
Run: python tests/test_pick_policy_offline.py"""
import copy
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import pick_policy as PP   # noqa: E402
from btd6bot import retry               # noqa: E402
from btd6bot.runner import build_fingerprint   # noqa: E402

KEY = ("Bazaar", "chimps", "bazaar_chimps")
HOUR = 3600.0
NOW = 1_800_000_000.0


def build(*steps, rating=1.2, **extra):
    """A fake loaded strategy: its plan, and the rating the fake model gives
    the death round (kept under `planner`, which the diff ignores)."""
    return {"id": KEY[2], "hero": "rosalia", "plan_first": True, "modes": ["chimps"],
            "plan": list(steps), "planner": {"rating": rating, "revised": "x"}, **extra}


def place(sid, kind, at):
    return {"do": "place", "id": sid, "kind": kind, "role": "dps", "at": at}


def up(sid, to):
    return {"do": "upgrade", "id": sid, "to": to}


OLD = build(place("x1", "dart", [0.7, 0.5]), place("x2", "dart", [0.7, 0.55]), up("x2", "0-1-0"),
            place("r1", "boomerang", [0.1, 0.4]), up("x2", "0-2-0"), rating=0.84)


def fake_buys(strat, m, mode, rnd):
    """Each step is bought before round 6 + its index * 3."""
    return {i: 6 + 3 * i for i in range(len(strat["plan"]))}


def fake_rate(strat, m, mode, rnd, account):
    return strat["planner"]["rating"]


def judge_for(strats, rows, tmp, snapshots=(), now=NOW, opening_source=None):
    """A RetryJudge over fake builds: snapshots are the builds kept per version."""
    store = PP.SnapshotStore(Path(tmp) / "snaps")
    for s in snapshots:
        store.save(s)
    death = retry.DeathRoundCheck(strats, lambda sid: f"{build_fingerprint(strats[sid])}.code", rows=rows,
                                  path=Path(tmp) / "death.json", rate=fake_rate)
    return PP.RetryJudge(strats, rows, lambda sid: f"{build_fingerprint(strats[sid])}.code", death, store,
                         buys=fake_buys, now=now, opening_source=lambda *a: opening_source,
                         opening_rounds=lambda mode: [6, 7, 8])


def loss(strat, rnd, hours_ago, **kw):
    return {"t": NOW - hours_ago * HOUR, "map": KEY[0], "mode": KEY[1], "strategy": KEY[2],
            "outcome": "defeat", "round": rnd, "minutes": 3.0,
            "version": f"{build_fingerprint(strat)}.code", **kw}


# -- the build diff ---------------------------------------------------------------------------

def test_the_diff_names_added_removed_and_moved_steps():
    new = copy.deepcopy(OLD)
    new["plan"][0] = place("x1", "dart", [0.43, 0.496])            # a moved dart
    new["plan"].insert(3, place("x4", "dart", [0.2, 0.2]))         # a new dart
    d = PP.diff_builds(OLD, new)
    kinds = sorted((c.kind, c.side) for c in d.steps)
    assert kinds == [("added", "new"), ("added", "new"), ("removed", "old")], kinds
    assert not d.settings and not d.empty
    assert PP.diff_builds(OLD, copy.deepcopy(OLD)).empty


def test_notes_and_planner_metadata_are_not_a_change_but_the_hero_is():
    new = copy.deepcopy(OLD)
    new["planner"]["base_success"] = {"chimps": 0.9}
    new["notes"] = "anything"
    new["source"] = "elsewhere"
    assert PP.diff_builds(OLD, new).empty
    new["hero"] = "quincy"
    assert PP.diff_builds(OLD, new).settings == ["hero"]


def test_only_steps_bought_by_the_death_round_touch_it():
    new = copy.deepcopy(OLD)
    new["plan"][4] = up("x2", "0-3-0")            # the last step, bought before round 18
    new["plan"][3] = place("r1", "boomerang", [0.2, 0.4])   # bought before round 15
    d = PP.with_rounds(PP.diff_builds(OLD, new), fake_buys(OLD, 0, 0, 0), fake_buys(new, 0, 0, 0))
    assert d.touching(14) == [], d.touching(14)
    assert len(d.touching(15)) == 2 and any("boomerang" in t for t in d.touching(15))
    assert len(d.touching(30)) == 4
    # a step the replay never bought cannot touch any round
    d = PP.with_rounds(PP.diff_builds(OLD, new), {}, {})
    assert d.touching(100) == []
    # a build the model cannot replay keeps its changes as "may matter"
    d = PP.with_rounds(PP.diff_builds(OLD, new), None, None)
    assert len(d.touching(1)) == 4


# -- the retry judge ----------------------------------------------------------------------------

def test_a_first_game_and_a_won_game_need_no_checks():
    with tempfile.TemporaryDirectory() as tmp:
        strats = {KEY[2]: dict(OLD, planner={"rating": 1.2})}
        assert judge_for(strats, [], tmp).judge(*KEY).code == "first-try"
        won = dict(loss(OLD, 0, 1), outcome="victory")
        assert judge_for(strats, [won], tmp).judge(*KEY).allow


def test_a_first_attempt_needs_a_trusted_opening_or_rated_opening_rounds():
    """X Factor CHIMPS was played blind and lost round 6, opening rated 0.18."""
    weak = build(place("x1", "dart", [0.7, 0.5]), rating=0.18)
    strong = build(place("x1", "dart", [0.7, 0.5]), rating=1.4)
    with tempfile.TemporaryDirectory() as tmp:
        v = judge_for({KEY[2]: weak}, [], tmp).judge(*KEY)
        assert not v.allow and v.code == "opening-low" and v.death_round == 6 and v.rating_now == 0.18, v
        assert judge_for({KEY[2]: strong}, [], tmp).judge(*KEY).allow
        # a live-proven opening is trusted whatever the model says; a guide opening
        # only from PP.GUIDE_FLOOR, which since 2026-12-13 is the full bar (11 of
        # 13 guide first attempts rated 0.35-1.03 died in rounds 6-15); a
        # model-only one needs the bar too
        got = judge_for({KEY[2]: weak}, [], tmp, opening_source="proven").judge(*KEY)
        assert got.allow and "trusted" in got.reason, got
        assert PP.GUIDE_FLOOR == retry.DEATH_ROUND_BAR
        assert not judge_for({KEY[2]: weak}, [], tmp, opening_source="guide").judge(*KEY).allow
        middling = build(place("x1", "dart", [0.7, 0.5]), rating=0.45)
        v = judge_for({KEY[2]: middling}, [], tmp, opening_source="guide").judge(*KEY)
        assert not v.allow and v.code == "opening-low", v
        assert not judge_for({KEY[2]: middling}, [], tmp, opening_source="model").judge(*KEY).allow
        assert judge_for({KEY[2]: strong}, [], tmp, opening_source="guide").judge(*KEY).allow
        # Impoppable first attempts are not checked (the opening rule is CHIMPS's)
        assert judge_for({KEY[2]: weak}, [], tmp).judge(KEY[0], "impoppable", KEY[2]).allow
        # a build the replay cannot rate (no spots) is not blocked; a won game needs no check
        assert judge_for({KEY[2]: dict(weak, planner={"rating": None})}, [], tmp).judge(*KEY).allow
        won = dict(loss(weak, 0, 1), outcome="victory")
        assert judge_for({KEY[2]: weak}, [won], tmp).judge(*KEY).allow


def test_the_opening_check_stops_at_the_first_weak_round():
    asked = []

    def rate(strat, m, mode, rnd, account):
        asked.append(rnd)
        return {6: 1.5, 7: 0.4}.get(rnd, 2.0)
    with tempfile.TemporaryDirectory() as tmp:
        strats = {KEY[2]: OLD}
        j = judge_for(strats, [], tmp)
        j.death.rate = rate
        v = j.judge(*KEY)
        assert not v.allow and v.death_round == 7 and asked == [6, 7], (v, asked)


def test_a_build_that_lost_unchanged_is_not_replayed_by_the_watch():
    """Bazaar round 14, four games on one build (2026-12-06)."""
    with tempfile.TemporaryDirectory() as tmp:
        strats = {KEY[2]: build(*OLD["plan"], rating=1.5)}
        rows = [loss(strats[KEY[2]], 14, 10)]
        j = judge_for(strats, rows, tmp)
        v = j.judge(*KEY, line_changed=False)
        assert not v.allow and v.code == "unchanged", v
        # the line was edited ("# rev 2"): played once the map has rested
        assert j.judge(*KEY, line_changed=True).code == "line-edit"
        rows = [loss(strats[KEY[2]], 14, 1)]
        assert judge_for(strats, rows, tmp).judge(*KEY, line_changed=True).code == "cooldown"
        # the planner's own second game on an unchanged build is its own rule
        rows = [loss(strats[KEY[2]], 14, 10)]
        assert judge_for(strats, rows, tmp).judge(*KEY, allow_unchanged_once=True).code == "second-try"
        rows = [loss(strats[KEY[2]], 14, 20), loss(strats[KEY[2]], 14, 10)]
        assert not judge_for(strats, rows, tmp).judge(*KEY, allow_unchanged_once=True).allow
        # a play code edit between the two games does not give the build a third
        later = dict(rows[1], version=rows[1]["version"].replace(".code", ".code2"))
        assert not judge_for(strats, [rows[0], later], tmp).judge(*KEY, allow_unchanged_once=True).allow


def test_a_line_edit_does_not_bring_back_a_build_that_lost_twice_unchanged():
    """Another Brick CHIMPS lost round 7 four times on one build (2026-12-07
    to 2026-12-12): the watch read its untouched line as edited after bot
    restarts, and each "line edit" bought another game."""
    with tempfile.TemporaryDirectory() as tmp:
        strats = {KEY[2]: build(*OLD["plan"], rating=1.5)}
        once = [loss(strats[KEY[2]], 7, 10)]
        assert judge_for(strats, once, tmp).judge(*KEY, line_changed=True).code == "line-edit"
        twice = [loss(strats[KEY[2]], 7, 20), loss(strats[KEY[2]], 7, 10)]
        v = judge_for(strats, twice, tmp).judge(*KEY, line_changed=True)
        assert not v.allow and v.code == "unchanged-repeat", v


def test_a_retry_must_pass_the_opening_check_too():
    """2026-12-13 12:32-12:37: Sunken Columns, Cargo, Cornfield, Mesa and
    Enchanted Glade CHIMPS guide builds were let back by a line edit that
    rated only their death round (1.01-1.66), while their opening rounds
    rated as low as 0.43-0.96. All five lost round 6 within seconds."""
    def rate(strat, m, mode, rnd, account):
        return {6: 1.66, 7: 1.45, 8: 0.96}.get(rnd, 2.0)     # Sunken Columns: died at 6, weak at 8
    with tempfile.TemporaryDirectory() as tmp:
        strats = {KEY[2]: build(*OLD["plan"], rating=1.66)}
        rows = [dict(loss(strats[KEY[2]], 6, 7.6), map=KEY[0])]
        j = judge_for(strats, rows, tmp, opening_source="guide")
        j.death.rate = rate
        v = j.judge(*KEY, line_changed=True)
        assert not v.allow and v.code == "opening-low" and v.death_round == 8, v
        assert "retry (line-edit)" in v.reason, v.reason
        # a live-proven opening still skips the check, and Impoppable has none
        j = judge_for(strats, rows, tmp, opening_source="proven")
        j.death.rate = rate
        assert j.judge(*KEY, line_changed=True).code == "line-edit"


def test_the_death_round_replay_rates_the_order_the_executor_plays():
    """Cargo CHIMPS guide (2026-12-13 12:33): the file opens with Sauda, the
    executor puts the boomerang first and cannot afford Sauda by round 6.
    The replay rated the hero-first file order (1.35) instead of the one
    boomerang the bot played (0.81)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import optimize_builds as OB
    seen = {}

    def fake_replay(plan, rounds, account=None, live_sight=False, bought=None):
        seen["kinds"] = [st.get("kind") for st in plan["plan"] if st.get("do") == "place"]
        for i in range(len(plan["plan"]) if bought is not None else 0):
            bought[i] = 6 + i
        return {r: 1.0 for r in rounds}
    cargo = {"id": "cargo_chimps_guide", "hero": "sauda", "starter": "none", "plan_first": True,
             "plan": [place("hero", "hero", [0.62, 0.37]), place("b1", "boomerang", [0.61, 0.44]),
                      place("s1", "sniper", [0.72, 0.69])]}
    real = OB.replay_plan
    OB.replay_plan = fake_replay
    try:
        bought = {}
        retry.rate_round(cargo, "Cargo", "chimps", 6, bought=bought)
        assert seen["kinds"] == ["boomerang", "hero", "sniper"], seen
        # the buy rounds keep the file's step indices: the boomerang (file step 1) first
        assert bought == {1: 6, 0: 7, 2: 8}, bought
        retry.rate_round(dict(cargo, hero_opens=True), "Cargo", "chimps", 6)
        assert seen["kinds"] == ["hero", "boomerang", "sniper"], seen
    finally:
        OB.replay_plan = real


def test_a_loss_without_a_round_is_judged_on_the_build_alone():
    with tempfile.TemporaryDirectory() as tmp:
        strats = {KEY[2]: build(*OLD["plan"], rating=0.5)}       # no death round to rate
        row = loss(strats[KEY[2]], 14, 10)
        del row["round"]
        # a proven opening: the opening check (rated 0.5 here) is a separate rule
        j = judge_for(strats, [row], tmp, opening_source="proven")
        assert j.judge(*KEY, allow_unchanged_once=True).code == "second-try"
        assert j.judge(*KEY).code == "unchanged"
        assert j.judge(*KEY).rating_now is None


def test_a_round_the_model_still_rates_lost_stays_lost():
    with tempfile.TemporaryDirectory() as tmp:
        strats = {KEY[2]: build(*OLD["plan"], rating=0.84)}
        v = judge_for(strats, [loss(strats[KEY[2]], 14, 10)], tmp).judge(*KEY, line_changed=True)
        assert not v.allow and v.code == "rating-low" and v.rating_now == 0.84


def test_a_fix_touching_the_death_round_is_played_after_the_cooldown():
    with tempfile.TemporaryDirectory() as tmp:
        lost = copy.deepcopy(OLD)                       # rated 0.84 at the death round
        fixed = copy.deepcopy(OLD)
        fixed["plan"][0] = place("x1", "dart", [0.43, 0.496])    # bought before round 6
        fixed["planner"]["rating"] = 1.2
        strats = {KEY[2]: fixed}
        rows = lambda hours: [loss(lost, 14, hours)]               # noqa: E731
        v = judge_for(strats, rows(8), tmp, snapshots=[lost]).judge(*KEY, line_changed=True)
        assert v.allow and v.code == "fix", v
        assert v.rating_then == 0.84 and v.rating_now == 1.2 and v.touched
        # the same fix two hours after the loss rests - the rise is 0.36, material, so it goes
        v = judge_for(strats, rows(2), tmp, snapshots=[lost]).judge(*KEY, line_changed=True)
        assert v.allow, "a rating that rose by MATERIAL_RISE ends the rest"
        fixed["planner"]["rating"] = 1.0                     # +0.16 only: it waits
        v = judge_for(strats, rows(2), tmp, snapshots=[lost]).judge(*KEY, line_changed=True)
        assert not v.allow and v.code == "cooldown", v


def test_a_fix_need_not_rate_the_lost_round_higher():
    """A round lost while the model rated it held: the edit that answers it
    may rate lower and is still played if it touches the round (Another Brick
    CHIMPS, 2026-12-12: round 7 lost four times rated 1.27, the new opening
    rates 1.13; Encrypted CHIMPS round 22 rated 2.2, the fix 2.07)."""
    with tempfile.TemporaryDirectory() as tmp:
        lost = copy.deepcopy(OLD)
        lost["planner"]["rating"] = 1.27
        fixed = copy.deepcopy(lost)
        fixed["plan"][0] = place("x1", "ninja", [0.43, 0.496])     # bought on round 6
        fixed["planner"]["rating"] = 1.13
        strats = {KEY[2]: fixed}
        for rnd in (7, 22):
            v = judge_for(strats, [loss(lost, rnd, 8)], tmp, snapshots=[lost]).judge(*KEY, line_changed=True)
            assert v.allow and v.code == "fix", (rnd, v)


def test_an_edit_after_the_death_round_or_without_a_better_rating_is_not_a_retry():
    with tempfile.TemporaryDirectory() as tmp:
        lost = copy.deepcopy(OLD)
        lost["planner"]["rating"] = 1.1
        late = copy.deepcopy(lost)
        late["plan"][4] = up("x2", "0-3-0")                 # bought before round 18, after round 14
        strats = {KEY[2]: late}
        v = judge_for(strats, [loss(lost, 14, 20)], tmp, snapshots=[lost]).judge(*KEY, line_changed=True)
        assert not v.allow and v.code == "no-touch", v        # same rating (1.1 = 1.1), bought later
        late["planner"]["rating"] = 1.3
        v = judge_for(strats, [loss(lost, 14, 20)], tmp, snapshots=[lost]).judge(*KEY, line_changed=True)
        assert not v.allow and v.code == "no-touch", v        # better, but by something bought later
        # a late death round is touched by the same edit
        v = judge_for(strats, [loss(lost, 30, 20)], tmp, snapshots=[lost]).judge(*KEY, line_changed=True)
        assert v.allow and v.code == "fix", v


def test_a_lost_version_that_was_not_kept_falls_back_to_the_bar_and_the_rest():
    with tempfile.TemporaryDirectory() as tmp:
        old = copy.deepcopy(OLD)
        new = copy.deepcopy(OLD)
        new["plan"][0] = place("x1", "dart", [0.43, 0.496])
        new["planner"]["rating"] = 1.4
        strats = {KEY[2]: new}
        v = judge_for(strats, [loss(old, 14, 8)], tmp).judge(*KEY, line_changed=True)
        assert v.allow and v.code == "unknown-baseline", v
        v = judge_for(strats, [loss(old, 14, 2)], tmp).judge(*KEY, line_changed=True)
        assert not v.allow and v.code == "cooldown", v


def test_the_cooldown_counts_from_the_last_game_on_the_map_whatever_the_build():
    with tempfile.TemporaryDirectory() as tmp:
        lost = copy.deepcopy(OLD)
        new = copy.deepcopy(OLD)
        new["plan"][0] = place("x1", "dart", [0.43, 0.496])
        new["planner"]["rating"] = 1.0
        other = dict(loss(lost, 9, 1), strategy="bazaar_other")     # another build played an hour ago
        rows = [loss(lost, 14, 20), other]
        v = judge_for({KEY[2]: new}, rows, tmp, snapshots=[lost]).judge(*KEY, line_changed=True)
        assert not v.allow and v.code == "cooldown", v


# -- snapshots --------------------------------------------------------------------------------

def test_snapshots_keep_a_build_once_and_seed_from_the_current_one():
    with tempfile.TemporaryDirectory() as tmp:
        store = PP.SnapshotStore(Path(tmp) / "s")
        h = store.save(OLD)
        assert h == build_fingerprint(OLD) and store.load(h) == json.loads(json.dumps(OLD))
        assert store.load("nothere") is None and store.save(None) is None
        # a build whose last game was played on exactly its current version is kept
        other = build(place("z", "dart", [0.1, 0.1]))
        other["id"] = "other"
        rows = [dict(loss(other, 5, 1), strategy="other")]
        assert store.seed_from_current({"other": other, KEY[2]: OLD}, rows) == 1
        assert store.load(build_fingerprint(other)) is not None
        assert store.seed_from_current({"other": other}, rows) == 0       # already kept


# -- medals per hour --------------------------------------------------------------------------

def account_with(medals=()):
    """A real AccountState holding medals as (map, mode) pairs."""
    from btd6bot.account import AccountState
    acc = AccountState()
    for m, mode in medals:
        acc.medals.setdefault(m, {})[mode] = True
    return acc


def test_an_impoppable_win_that_opens_chimps_is_worth_more_than_a_chimps_win():
    acc = account_with()
    imp, why = PP.medal_value(acc, "Bazaar", "impoppable")
    chimps, _ = PP.medal_value(acc, "Bazaar", "chimps")
    assert imp == 1 + PP.UNLOCK_CREDIT and "unlocks chimps" in why
    assert chimps == 1.0
    # equal win chance and length: the Impoppable fix outranks the CHIMPS retry
    assert PP.medals_per_hour(0.3, imp, 25, 15) > PP.medals_per_hour(0.3, chimps, 25, 15)
    # a map's last medal is a black border
    from btd6bot.planner import BB_MODES
    acc = account_with(("Bazaar", m) for m in BB_MODES if m != "chimps")
    last, why = PP.medal_value(acc, "Bazaar", "chimps")
    assert last == 1.0 + PP.BLACK_BORDER_BONUS and "black border" in why


def test_medals_per_hour_charges_a_loss_what_its_rounds_cost():
    cheap_loss = PP.medals_per_hour(0.1, 1.0, 25, 1)
    dear_loss = PP.medals_per_hour(0.1, 1.0, 25, 20)
    assert cheap_loss > dear_loss > 0
    assert PP.medals_per_hour(0.0, 1.0, 25, 20) == 0.0
    assert PP.medals_per_hour(0.5, 1.0, 0, 0) == 0.0
    assert abs(PP.medals_per_hour(1.0, 1.0, 30, 10) - 2.0) < 1e-9


# -- the idle fallback ------------------------------------------------------------------------

def cand(map_name, mode, sid, p, mph, tier="LAST", first=True, ach=None):
    return SimpleNamespace(map=map_name, mode=mode, s=SimpleNamespace(id=sid, achievement=ach), p=p, mph=mph,
                           tier=tier, first=first, achievements=())


def _fallback(pool, **kw):
    args = dict(unstartable=lambda c: False, fresh_since_loss=lambda c: True,
                one_life_ok=lambda c: PP.Verdict(True, "fix", "changed"))
    args.update(kw)
    return PP.choose_fallback(pool, **args)


def test_the_fallback_prefers_easier_medals_then_achievements_then_changed_one_life_games():
    pool = [cand("A", "impoppable", "a", 0.3, 2.0), cand("B", "half_cash", "b", 0.2, 0.5),
            cand("C", "medium", "c", 0.5, 1.0, tier="ACH", first=False, ach="x"),
            cand("D", "chimps", "d", 0.9, 9.0)]
    got = _fallback(pool)
    assert got.kind == "easy" and got.cand.map == "B", "multi-life first, even at fewer medals/h"
    got = _fallback([pool[0], pool[2], pool[3]])
    assert got.kind == "achievement" and got.cand.map == "C"
    got = _fallback([pool[0], pool[3]])
    assert got.kind == "one-life" and got.cand.map == "A"
    # CHIMPS is never a fallback
    got = _fallback([pool[3]])
    assert got.kind == "idle-work"


def test_the_fallback_respects_benches_losses_and_the_judge():
    pool = [cand("A", "impoppable", "a", 0.3, 2.0), cand("B", "half_cash", "b", 0.2, 0.5)]
    assert _fallback(pool, unstartable=lambda c: c.map == "B").cand.map == "A"
    assert _fallback(pool, fresh_since_loss=lambda c: False).kind in ("one-life", "idle-work")
    stop = lambda c: PP.Verdict(False, "unchanged", "still the lost build")        # noqa: E731
    got = _fallback(pool, fresh_since_loss=lambda c: False, one_life_ok=stop)
    assert got.kind == "xp-retry" and got.cand.map == "A", "never idle while a medal is open"
    assert _fallback(pool, unstartable=lambda c: True).kind == "idle-work"


def test_with_nothing_rested_the_medal_whose_rest_ends_soonest_plays():
    """2026-12-13 15:29: every open medal had lost within the hour and the
    bot napped 52 min. The least recently lost one goes instead."""
    pool = [cand("A", "impoppable", "a", 0.3, 2.0), cand("B", "half_cash", "b", 0.2, 0.5),
            cand("C", "chimps", "c", 0.9, 9.0), cand("D", "medium", "d", 0.9, 9.0, tier="LAST", first=False)]
    left = {"A": 1800.0, "B": 300.0, "C": 0.0, "D": 0.0}
    got = PP.choose_soonest_rested(pool, rest_left=lambda c: left[c.map])
    assert got.kind == "soonest-rested" and got.cand.map == "B", "soonest rest first; never CHIMPS or a replay"
    got = PP.choose_soonest_rested(pool, rest_left=lambda c: None if c.map == "B" else left[c.map])
    assert got.cand.map == "A"
    assert PP.choose_soonest_rested(pool, rest_left=lambda c: None) is None
    # an achievement plan on a beaten map/mode is allowed (owner rule)
    ach = cand("E", "medium", "e", 0.9, 1.0, tier="ACH", first=False)
    assert PP.choose_soonest_rested([pool[0], ach], rest_left=lambda c: 0.0 if c is ach else 60.0).cand is ach
    # the game just lost on its unchanged build waits out its rest; another medal goes
    got = PP.choose_soonest_rested(pool, rest_left=lambda c: left[c.map], just_lost=lambda c: c.map == "B")
    assert got.cand.map == "A"
    assert PP.choose_soonest_rested([pool[1]], rest_left=lambda c: 300.0, just_lost=lambda c: True) is None
    assert PP.choose_soonest_rested([pool[1]], rest_left=lambda c: 0.0, just_lost=lambda c: True).cand is pool[1]

if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
