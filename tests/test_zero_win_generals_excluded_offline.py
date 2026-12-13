"""General builds are kept off the map/mode pairs where logs/results.jsonl
shows them 3+ losses and no win (2026-12-12), the same way 5f8352de took
chimps_ninja_sun off Party Parade and Spillway Impoppable
(tests/test_excluded_by_mode_offline.py style).

The trigger: chimps_sub_druid_water was 0-30 on Bloody Puddles Impoppable
(rounds 11-59, 8-16 minutes a game; r51 at 08:11 and r30 at 09:21 on
12-12). The sweep found the other pairs listed in EXCLUDED. Every pair
keeps another candidate (usually the map's own build), so the bot never
idles on an open medal, and every build keeps its other modes there."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btd6bot import planner as P  # noqa: E402
from btd6bot.account import AccountState  # noqa: E402

# (build, mode) -> maps where it lost 3+ games and never won
EXCLUDED = {
    ("chimps_sub_druid_water", "impoppable"): ["Bloody Puddles", "Cargo", "Peninsula", "Sunken Columns"],
    ("chimps_ninja_sun", "impoppable"): [
        "Balance", "Bloonarius Prime", "Cargo", "Castle Revenge", "Covered Garden", "Dark Path",
        "Enchanted Glade", "Erosion", "Firing Range", "Last Resort", "Mesa", "Midnight Mansion",
        "Muddy Puddles", "Quad", "Ship Capture", "Sunken Columns", "Sunset Gulch"],
    ("apopalypse_ninja_sniper", "apopalypse"): ["Bloody Puddles", "Firing Range", "Sunset Gulch"],
    ("obyn_druid_poplust", "half_cash"): ["#Ouch", "Bazaar", "Ravine", "Sunset Gulch", "Water Park"],
    ("solo_ace", "half_cash"): ["#Ouch", "Ravine", "Water Park"],
    ("hard_ninja_alch_sun", "half_cash"): ["Sunset Gulch"],
    ("solo_heli", "abr"): ["Bloody Puddles"],
}
# a mode the build still plays on that map
KEPT_MODE = {"chimps_sub_druid_water": "chimps", "chimps_ninja_sun": "chimps", "obyn_druid_poplust": "hard",
             "solo_ace": "hard", "solo_heli": "hard"}


def _live_specs():
    """Planner specs of the strategy files, as runner.planner_specs builds them."""
    from btd6bot import strategy as S
    return {sid: P.StrategySpec.from_any(dict(s, id=sid, **(s.get("planner") or {})))
            for sid, s in S.load_all().items() if not s.get("achievement")}


def test_zero_win_pairs_are_excluded_and_others_stay():
    specs, acct = _live_specs(), AccountState()
    for (sid, mode), maps in EXCLUDED.items():
        for m in maps:
            cat = acct.map_category(m)
            assert not P._strategy_fits(specs[sid], m, cat, mode), (sid, m, mode)
            others = [o for o, s in specs.items() if P._strategy_fits(s, m, cat, mode)]
            assert others, (m, mode)


def test_the_builds_keep_their_other_modes():
    specs, acct = _live_specs(), AccountState()
    kept = [("chimps_sub_druid_water", "Bloody Puddles"), ("chimps_ninja_sun", "Balance"),
            ("obyn_druid_poplust", "Ravine"), ("solo_ace", "Ravine"), ("solo_heli", "Bloody Puddles")]
    for sid, m in kept:
        assert P._strategy_fits(specs[sid], m, acct.map_category(m), KEPT_MODE[sid]), (sid, m)


def test_bloody_puddles_impoppable_keeps_its_own_builds():
    specs = _live_specs()
    cat = AccountState().map_category("Bloody Puddles")
    others = [s for s, sp in specs.items() if P._strategy_fits(sp, "Bloody Puddles", cat, "impoppable")]
    assert "bloodypuddles_impoppable" in others, others
    assert "chimps_sub_druid_water" not in others and "chimps_ninja_sun" not in others, others


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
