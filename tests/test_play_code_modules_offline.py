"""retry.PLAY_CODE_MODULES covers every part of the split strategy module.

A (map, mode, build) that keeps losing is retried when "the play code"
changes (btd6bot/retry.py). strategy.py is now several files
(strategy_tables.py, executor_*.py): an edit to any of them must change the
code hash, and the bot's reload stamp (runner._code_stamp, which globs
btd6bot/*.py) must see them too. Run: python tests/test_play_code_modules_offline.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from btd6bot import retry  # noqa: E402

PACKAGE = ROOT / "btd6bot"


def test_every_executor_part_is_play_code():
    parts = ({p.name for p in PACKAGE.glob("executor_*.py")} | {"strategy_tables.py"}
             | {p.name for p in PACKAGE.glob("match_*.py")})
    assert len(parts) > 10, parts
    assert parts <= set(retry.PLAY_CODE_MODULES), parts - set(retry.PLAY_CODE_MODULES)


def test_the_parts_are_where_the_reload_stamp_looks():
    """runner._code_stamp globs btd6bot/*.py, not sub-folders."""
    for name in retry.PLAY_CODE_MODULES:
        assert (PACKAGE / name).is_file(), name
        assert "/" not in name


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except Exception as e:  # noqa: BLE001
                fails += 1
                print("FAIL", name, e)
    print("all passed" if not fails else f"{fails} failed")
    sys.exit(1 if fails else 0)
