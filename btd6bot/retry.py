"""Stale builds: a (map, mode, strategy) that keeps losing unchanged is not
played again until its build or the code that plays it changes.

Why
---
Since the BTD6 update of 2026-12-04 the bot won 2 of 111 games. With every
open medal under its bar it looped through the same last resorts every
12 hours (Bot._retry_benched): Ravine Half Cash with obyn_druid_poplust lost
at round 26 nine times running from 2026-12-05 04:53 to 2026-12-06 00:13
(38 losses in all, p=0.00), #Ouch Half Cash with the same build at round 40
nine times, Dark Dungeons Apopalypse nine times, Balance Impoppable nine
times - and not one line of the build or of the bot's play code changed in
between (the last commit to btd6bot/strategy.py, reinforce.py or
dps_model.py was 2026-11-14). Each of those games could only repeat the one
before it. The CHIMPS watch list (runner.CHIMPS_WATCH_FILE, 2026-11-13) had
already solved this for CHIMPS: a lost game is played again once per
version of its build. This module is that idea for every mode, without a
list to keep by hand.

The rule
--------
A (map, mode, strategy) is *stale* when its last STREAK_LIMIT finished games
were all losses played on the version it has now. A version is
play_version(): a hash of the build's loaded content
(runner.build_fingerprint) and a hash of the play code (PLAY_CODE_MODULES).
An edit to either makes the build fresh again at once: it gets
STREAK_LIMIT games on the new version before it can go stale again. A win
ends the streak. A different strategy on the same map/mode is not touched.

STREAK_LIMIT is 2. In logs/results.jsonl up to 2026-12-06, splitting every
(map, mode, strategy) record by the git version of its strategy file and of
strategy.py, reinforce.py and dps_model.py at the time of each game: after
one loss on an unchanged version the next game won 6 of 28 times (21 %),
after two losses 0 of 15, after three 0 of 15. The second game is worth
playing (X Factor Impoppable won on 2026-12-05 08:00 right after a round-98
loss with the same chimps_ninja_sun); the third never was. With it, 45 of
the 59 games played between the Fast Track fix (2026-12-04 16:53) and
2026-12-06 01:00 would have been skipped.

Games that say nothing about the build do not count either way (they
neither add to a streak nor end one): timeouts, abandoned games, games
lost to an outside cause (a crash, the game closing) and unfinished games
settled at start-up.

Games recorded before this module existed carry no version. Such a game
counts as played on the current version when it ended after the current
version came into being on disk - the newest modification time of the
play code modules and of the build's own files (version_birth). That is
conservative: an edit only ever makes a build fresh sooner.

The owner's NEXT file is never blocked (an owner's pick is a decision, not
a retry); a CHIMPS_WATCH line is played once per version of its line and
build, never again for a play code edit (runner.Bot.watched_chimps_pick).
A one-life retry is also checked against the round it died on (see
DeathRoundCheck at the end), and since 2026-12-07 by pick_policy.RetryJudge:
the edit must touch a step bought by that round and rate it better than the
version that lost, the map rests between games, and an unchanged one-life
build gets one second game at most (docs/pick_policy.md).
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from collections import defaultdict
from pathlib import Path
from typing import Callable, Iterable, Mapping

log = logging.getLogger("retry")

PACKAGE_DIR = Path(__file__).resolve().parent
ROOT_DIR = PACKAGE_DIR.parent
STRAT_DIR = ROOT_DIR / "strategies"
RESULTS_FILE = ROOT_DIR / "logs" / "results.jsonl"

# Losses in a row on one version after which a (map, mode, strategy) is not
# retried (module docstring: the third game on an unchanged version never won).
STREAK_LIMIT = 2

# The code that decides how a game is played once it is picked - the
# executor and the match loop, the damage model they consult, where towers
# go, abilities and the boosts set on map select. An edit to any of them may
# change how an unchanged build plays, so it makes every stale build fresh.
# The owner named strategy.py, reinforce.py and dps_model.py (2026-12-06);
# the others are where loss fixes landed too: match.py and game.py are the
# second and seventh most edited modules of November 2026, and the
# 2026-12-04 Fast Track fix (4047d14) that turned Dark Dungeons Apopalypse
# from round-13 losses into round 35-47 ones was in boosts.py. Picking the
# game (runner.py, planner.py), menus and the HUD reader are left out: a fix
# there does not change how a build plays. A fix elsewhere is retried with
# the NEXT file (never blocked).
# strategy.py is split into strategy_tables.py and executor_*.py, match.py
# into match_*.py (docs/consolidation_plan.md): they are the same code, so
# they count too -
# found by name, so a part added later is covered without editing this list
# (tests/test_play_code_modules_offline.py).
PLAY_CODE_MODULES = (
    "strategy.py", "match.py", "game.py", "reinforce.py", "dps_model.py",
    "forecast.py", "gamemodel.py", "placement.py", "mapgeom.py",
    "abilities.py", "boosts.py",
) + tuple(sorted(
    ["strategy_tables.py"] + [p.name for p in PACKAGE_DIR.glob("executor_*.py")]
    + [p.name for p in PACKAGE_DIR.glob("match_*.py")]))

LOSS_OUTCOMES = frozenset({"defeat", "loss"})
WIN_OUTCOMES = frozenset({"victory"})


def git_blob_hash(data: bytes) -> str:
    """The hash git gives a file with these bytes (`git hash-object`), so a
    version can be compared with the repository by hand."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def code_fingerprint(folder: Path | str | None = None,
                     modules: Iterable[str] = PLAY_CODE_MODULES) -> str:
    """A short hash of the play code: the git blob hashes of `modules` in
    `folder` (the btd6bot package by default). A module that cannot be read
    counts as missing, which is a version of its own."""
    folder = Path(folder) if folder else PACKAGE_DIR
    digest = hashlib.sha1()
    for name in modules:
        try:
            blob = git_blob_hash((folder / name).read_bytes())
        except OSError:
            blob = "missing"
        digest.update(f"{name}:{blob}\n".encode("utf-8"))
    return digest.hexdigest()[:12]


def play_version(strat: Mapping | None, code: str) -> str:
    """The version a game of build `strat` (its loaded dict) is played on:
    "<build hash>.<code hash>" (`code` from code_fingerprint)."""
    from .runner import build_fingerprint
    return f"{build_fingerprint(strat)}.{code}"


def version_parts(version: str | None) -> tuple[str | None, str | None]:
    """(build hash, code hash) of a play_version string; (None, None) for
    none."""
    if not version or "." not in version:
        return None, None
    build, code = version.split(".", 1)
    return build, code


# ---------------------------------------------------------------------------
# Games recorded before versions were (legacy rows)
# ---------------------------------------------------------------------------

_ID_LINE = re.compile(r"^id:\s*['\"]?([\w.-]+)", re.M)
_files_by_id: dict[str, list[Path]] | None = None


def _strategy_files() -> dict[str, list[Path]]:
    """{strategy id: [its YAML file(s)]} over strategies/ (an `id:` line, or
    the file name when there is none). Built once per process."""
    global _files_by_id
    if _files_by_id is None:
        out: dict[str, list[Path]] = defaultdict(list)
        for f in STRAT_DIR.rglob("*.yaml"):
            try:
                m = _ID_LINE.search(f.read_text(encoding="utf-8", errors="ignore"))
            except OSError:
                continue
            out[m.group(1) if m else f.stem].append(f)
        _files_by_id = dict(out)
    return _files_by_id


def build_files(sid: str, strats: Mapping[str, Mapping] | None = None) -> list[Path]:
    """The files build `sid` is made of: its own YAML file and those of the
    builds it `extends`, transitively."""
    files: list[Path] = []
    seen: set[str] = set()
    todo = [sid]
    while todo:
        cur = todo.pop()
        if cur in seen:
            continue
        seen.add(cur)
        files += _strategy_files().get(cur, [])
        parent = ((strats or {}).get(cur) or {}).get("extends")
        if isinstance(parent, str):
            todo.append(parent)
    return files


def version_birth(sid: str, strats: Mapping[str, Mapping] | None = None,
                  folder: Path | str | None = None) -> float:
    """When the version build `sid` is played on now came into being: the
    newest modification time of the play code modules and of the build's
    files. 0.0 when none can be read."""
    folder = Path(folder) if folder else PACKAGE_DIR
    paths = [folder / m for m in PLAY_CODE_MODULES] + build_files(sid, strats)
    times = []
    for p in paths:
        try:
            times.append(p.stat().st_mtime)
        except OSError:
            pass
    return max(times, default=0.0)


def version_stamps(strats: Mapping[str, Mapping], folder: Path | str | None = None) -> dict[str, str]:
    """{strategy id: version_birth as a history time ("YYYY-MM-DDTHH:MM:SS",
    local)} for every build in `strats` - the stamp from which the planner
    counts a build's games (runner.planner_specs sets it as the build's
    `revised`, planner.build_record). The play code's newest modification
    time is read once; each build adds its own files."""
    import time as _time
    folder = Path(folder) if folder else PACKAGE_DIR
    code = 0.0
    for m in PLAY_CODE_MODULES:
        try:
            code = max(code, (folder / m).stat().st_mtime)
        except OSError:
            pass
    out = {}
    for sid in strats:
        t = code
        for f in build_files(sid, strats):
            try:
                t = max(t, f.stat().st_mtime)
            except OSError:
                pass
        out[sid] = _time.strftime("%Y-%m-%dT%H:%M:%S", _time.localtime(t)) if t else ""
    return out


# ---------------------------------------------------------------------------
# The rule
# ---------------------------------------------------------------------------

def counts(row: Mapping) -> bool:
    """Does a results row say anything about its build: a win, or a loss the
    build itself lost (not an outside cause, not an unfinished game settled
    at start-up)?"""
    outcome = row.get("outcome")
    if outcome in WIN_OUTCOMES:
        return True
    return outcome in LOSS_OUTCOMES and not row.get("outside_cause") and not row.get("unfinished")


def loss_streak(rows: Iterable[Mapping], version: str,
                birth: float | None = None) -> int:
    """Losses in a row, newest first, that `rows` (one (map, mode, strategy)'s
    results, oldest first) end with on `version`. A row with a version
    counts when it is that version; a row without one (recorded before
    versions were) when it ended at or after `birth` (version_birth; None:
    never). Rows that say nothing about the build (counts) are skipped; a
    win or another version ends the streak."""
    n = 0
    for row in reversed(list(rows)):
        if not counts(row):
            continue
        if row.get("outcome") in WIN_OUTCOMES:
            break
        rv = row.get("version")
        same = rv == version if rv else (birth is not None and float(row.get("t") or 0) >= birth)
        if not same:
            break
        n += 1
    return n


def read_results(path: Path | str | None = None) -> list[dict]:
    """logs/results.jsonl as a list of rows, oldest first ([] when missing);
    a broken line is skipped."""
    path = Path(path) if path else RESULTS_FILE
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def by_build(rows: Iterable[Mapping]) -> dict[tuple[str, str, str], list[Mapping]]:
    """{(map, mode, strategy): its rows, oldest first}."""
    out: dict[tuple[str, str, str], list[Mapping]] = defaultdict(list)
    for r in rows:
        out[(str(r.get("map")), str(r.get("mode")), str(r.get("strategy")))].append(r)
    return dict(out)


def stale_builds(keys: Iterable[tuple[str, str, str]], rows: Iterable[Mapping],
                 version_of: Callable[[str], str],
                 birth_of: Callable[[str], float | None] | None = None,
                 limit: int = STREAK_LIMIT) -> dict[tuple[str, str, str], int]:
    """{(map, mode, strategy): losses in a row on its current version} for
    the `keys` that are stale (STREAK_LIMIT or more).

    version_of(sid): the version the build would be played on now
    (play_version). birth_of(sid): version_birth, for rows without a
    version; it is only asked for builds that have such rows."""
    grouped = by_build(rows)
    out = {}
    for key in set(keys):
        mine = grouped.get(key)
        if not mine:
            continue
        sid = key[2]
        birth = None
        if birth_of is not None and any(not r.get("version") for r in mine[-(limit + 5):]):
            birth = birth_of(sid)
        n = loss_streak(mine, version_of(sid), birth)
        if n >= limit:
            out[key] = n
    return out


# ---------------------------------------------------------------------------
# Round-stuck builds: the same death round, whatever the play code does
# ---------------------------------------------------------------------------
#
# The stale rule above resets on every play-code edit, and the play code
# changes several times a day. From 2026-12-10 to 12-12 Ravine and #Ouch
# Half Cash (ravine_half_cash, ouch_half_cash, obyn_druid_poplust) were lost
# about 45 times at round 26 or 36-40, Dark Dungeons Impoppable at round 6:
# each play-code edit made them fresh, they lost twice more on the same round,
# and they came back as xp-retry / LAST fallback picks in between. A build
# whose last ROUND_STUCK_LOSSES losses on its current *build* hash (the code
# hash ignored) all died within ROUND_STUCK_SPREAD rounds of each other is
# benched outright - not even a fallback - until its build changes or it wins.
# A play-code edit does not lift it: those edits demonstrably did not move
# the death round. The owner's NEXT file still plays it (never blocked).

ROUND_STUCK_LOSSES = 3
ROUND_STUCK_SPREAD = 2


def stuck_rounds(rows: Iterable[Mapping], build: str | None,
                 losses: int = ROUND_STUCK_LOSSES,
                 spread: int = ROUND_STUCK_SPREAD) -> list[int] | None:
    """The death rounds (newest first) when one (map, mode, strategy)'s
    `rows` (oldest first) end with `losses` counted losses on build hash
    `build` (version_parts, any code hash) whose rounds lie within `spread`
    of each other; else None. A win, a row on another build hash, a row
    without a version or a loss without a round ends the run."""
    if not build:
        return None
    found: list[int] = []
    for row in reversed(list(rows)):
        if not counts(row):
            continue
        if row.get("outcome") in WIN_OUTCOMES:
            break
        if version_parts(row.get("version"))[0] != build:
            break
        try:
            rnd = int(row.get("round") or 0)
        except (TypeError, ValueError):
            rnd = 0
        if rnd <= 0:
            break
        found.append(rnd)
        if len(found) == losses:
            return found if max(found) - min(found) <= spread else None
    return None


# ---------------------------------------------------------------------------
# Long same-round losing records: survive a build edit only with a replay
# ---------------------------------------------------------------------------
#
# stuck_rounds above ends its run at the first row on another build hash, so
# any edit to the build lifts the bench. On 2026-12-12 that let Ravine Half
# Cash back in twice: ravine_half_cash lost round 40 five times on build
# 18efba9d, a re-pin (cb09efd0) made build 7ae34440, and that lost round 40
# again at 04:04, 05:16 and 06:02 - each time picked as a fallback because
# two losses on the new hash were under ROUND_STUCK_LOSSES. solo_ace lost ten
# games on one build at rounds 28-63, mostly 40-47, never three within two
# rounds, so it was never benched at all.
#
# A build whose last RECORD_LOSSES counted losses (no win between, any build
# hash) hold RECORD_MIN_IN_BAND within RECORD_BAND rounds of each other has a
# long same-round record. It is picked again only when both hold:
#   - its build hash now is none of the hashes that lost in that band (the
#     build really changed), and
#   - the offline replay of the current build (rate_round, cached per version
#     by DeathRoundCheck) rates every death round in the band at
#     DEATH_ROUND_BAR or more (the change addresses the death round).
# A build the replay cannot rate stays benched: nothing says the change helps.

RECORD_LOSSES = 5
RECORD_MIN_IN_BAND = 3
RECORD_BAND = 4


def losing_record(rows: Iterable[Mapping], losses: int = RECORD_LOSSES,
                  min_in_band: int = RECORD_MIN_IN_BAND,
                  band: int = RECORD_BAND) -> list[Mapping] | None:
    """The losing rows (newest first) of one (map, mode, strategy)'s `rows`
    (oldest first) that make a long same-round record, or None.

    The last `losses` counted losses with a round, stopping at a win, are
    looked at; the window of `band` rounds holding most of them must hold at
    least `min_in_band` and the newest loss (the round it dies on now: #Ouch
    Half Cash got past its round-40 wall and then lost round 60, which is a
    new problem, not the old record). The rows in that window are returned
    (the earliest window on a tie, as the first wall is the one to beat)."""
    recent: list[Mapping] = []
    for row in reversed(list(rows)):
        if not counts(row):
            continue
        if row.get("outcome") in WIN_OUTCOMES:
            break
        try:
            rnd = int(row.get("round") or 0)
        except (TypeError, ValueError):
            rnd = 0
        if rnd > 0:
            recent.append(row)
        if len(recent) == losses:
            break
    if len(recent) < min_in_band:
        return None
    best: list[Mapping] = []
    newest = int(recent[0]["round"])
    for start in sorted({int(r["round"]) for r in recent}):
        inside = [r for r in recent if start <= int(r["round"]) <= start + band]
        if len(inside) > len(best) and start <= newest <= start + band:
            best = inside
    return best if len(best) >= min_in_band else None


def record_blocks(record: Sequence[Mapping], build: str | None,
                  rate: Callable[[int], float | None],
                  bar: Callable[[int], float] | None = None) -> str | None:
    """Why a build with the long same-round losing `record` (losing_record)
    may not be picked on build hash `build`, or None when it may.

    rate(rnd): the replay margin of the current build at round rnd, or None
    when it cannot be rated. bar(rnd): the margin the replay must reach
    there (DeathRoundCheck.bar_for; DEATH_ROUND_BAR without one)."""
    rounds = sorted({int(r["round"]) for r in record})
    lost_on = {version_parts(r.get("version"))[0] for r in record}
    shown = "/".join(str(int(r["round"])) for r in record)
    if not build or build in lost_on:
        return f"lost round {shown} and its build has not changed since"
    for rnd in rounds:
        margin = rate(rnd)
        if margin is None:
            return f"lost round {shown}; its new build cannot be replayed to show round {rnd} is fixed"
        need = bar(rnd) if bar is not None else DEATH_ROUND_BAR
        if margin < need:
            return (f"lost round {shown}; its new build still replays round {rnd} at "
                    f"{margin:.2f} (under {need:.1f})")
    return None


class StaleCheck:
    """The stale-build rule for the live runner: one object per pick, with
    the play code hashed once and logs/results.jsonl read once.

    strats: the loaded strategies (load_all) the bot plays with now.
    After split(), `stuck` holds {(map, mode, strategy): death rounds} of
    the round-stuck builds it left out (stuck_rounds)."""

    def __init__(self, strats: Mapping[str, Mapping], results: Path | str | None = None,
                 folder: Path | str | None = None, limit: int = STREAK_LIMIT):
        self.strats = strats
        self.folder = folder
        self.limit = limit
        self.code = code_fingerprint(folder)
        self.rows = read_results(results)
        self._versions: dict[str, str] = {}
        self._grouped: dict[tuple[str, str, str], list[Mapping]] | None = None
        self.stuck: dict[tuple[str, str, str], list[int]] = {}
        # the planner candidates behind self.stuck, in the order split() met
        # them: the idle fallback's last option (pick_policy.choose_stuck_xp)
        self.stuck_cands: list = []
        # why a long same-round record keeps a build out (record_blocks)
        self.record_why: dict[tuple[str, str, str], str] = {}
        # the runner's DeathRoundCheck, set after both exist; it replays an
        # edited build at its death round (losing_record)
        self.death = None

    def round_stuck(self, key: tuple[str, str, str]) -> list[int] | None:
        """stuck_rounds of (map, mode, strategy) `key` on its current build."""
        if self._grouped is None:
            self._grouped = by_build(self.rows)
        mine = self._grouped.get(key)
        if not mine:
            return None
        build = version_parts(self.version(key[2]))[0]
        rounds = stuck_rounds(mine, build)
        if rounds is not None:
            return rounds
        # the long same-round record (losing_record): an edited build comes
        # back only when the replay says the death round is now held
        record = losing_record(mine)
        if record is None:
            return None
        bar_for = getattr(self.death, "bar_for", None)
        bar = (lambda rnd: bar_for(*key, rnd)[0]) if bar_for is not None else None
        why = record_blocks(record, build, lambda rnd: self._replay_margin(key, rnd), bar)
        if why is None:
            return None
        self.record_why[key] = why
        return [int(r["round"]) for r in record]

    def _replay_margin(self, key: tuple[str, str, str], rnd: int) -> float | None:
        """The replay margin of round `rnd` on the current build of `key`,
        through the runner's DeathRoundCheck (self.death, cached per
        version); None without one."""
        if self.death is None:
            return None
        map_name, mode, sid = key
        return self.death.rating_at(map_name, mode, sid, self.version(sid), rnd, self.strats.get(sid))

    def version(self, sid: str) -> str:
        """play_version of build `sid` as it stands now."""
        if sid not in self._versions:
            self._versions[sid] = play_version(self.strats.get(sid), self.code)
        return self._versions[sid]

    def stale(self, keys: Iterable[tuple[str, str, str]]) -> dict[tuple[str, str, str], int]:
        """stale_builds for `keys` against the current versions."""
        return stale_builds(keys, self.rows, self.version,
                            lambda sid: version_birth(sid, self.strats, self.folder), self.limit)

    def split(self, cands: list) -> tuple[list, list, dict]:
        """(fresh, stale, streaks) of planner candidates (objects with .map,
        .mode and .s.id), each list in the order given. Round-stuck builds
        are in neither list: they are recorded in self.stuck and logged."""
        kept = []
        for c in cands:
            key = (c.map, c.mode, c.s.id)
            rounds = self.round_stuck(key)
            if rounds is None:
                kept.append(c)
            elif key not in self.stuck:
                self.stuck[key] = rounds
                self.stuck_cands.append(c)
                if key in self.record_why:
                    log.info("benched: %s/%s/%s %s", *key, self.record_why[key])
                else:
                    log.info("benched until its build changes: %s/%s/%s lost round %s on this build",
                             *key, "/".join(map(str, rounds)))
        cands = kept
        streaks = self.stale((c.map, c.mode, c.s.id) for c in cands)
        fresh = [c for c in cands if (c.map, c.mode, c.s.id) not in streaks]
        stale = [c for c in cands if (c.map, c.mode, c.s.id) in streaks]
        return fresh, stale, streaks


# ---------------------------------------------------------------------------
# One-life retries: the round that killed the last game, rated first
# ---------------------------------------------------------------------------
#
# Most early CHIMPS losses are the same opening played again, and the damage
# model already rated each as lost on the round it died (model-calibration
# review, 2026-12-06): Bazaar round 9 (rated 0.22) and 14 (0.84), three or
# four games each; Rake round 15 (0.65-0.77), four games; Moon Landing round
# 8 (0.69), two. A one-life game (CHIMPS, Impoppable) whose build lost round R
# is played again only when the build's own plan board, replayed with the
# current model (optimize_builds.replay_plan, live sight; status effects on
# in CHIMPS), rates round R at DEATH_ROUND_BAR or more. A build that cannot be
# rated that way (a general build without `at` spots: replay_plan leaves its
# towers off the board) is left to the stale rule above.

DEATH_ROUND_BAR = 1.0
DEATH_RATINGS_FILE = ROOT_DIR / "logs" / "death_round_ratings.json"

# When the replay has been wrong about a death round: a build whose versions
# the replay rated at DEATH_ROUND_BAR or more at the round they died on, and
# that lost there REPLAY_MISS_LIMIT times in a row anyway, needs
# DISTRUSTED_DEATH_BAR at that round before it is picked again (the
# optimizer's SAFETY_MARGIN, where the calibration's rounds leak 0.5% of the
# time). bloodypuddles_impoppable lost round 63 twenty times in three days
# (2026-12-10..12) on builds replayed at 1.07-4.51 there, each time let back
# in by the 1.0 bar (loss case 20261212_120755).
#
# The owner can let such a build back in by hand: data/replay_overrides.json
# maps "map|mode|strategy" to {"misses": n, "why": "..."}; the normal bar is
# used again while the misses on record are n or fewer (a new miss after
# that brings the higher bar back).
REPLAY_MISS_LIMIT = 3
DISTRUSTED_DEATH_BAR = 2.0
REPLAY_OVERRIDES_FILE = ROOT_DIR / "data" / "replay_overrides.json"


def replay_misses(rows: Iterable[Mapping], key: tuple[str, str, str], rnd: int,
                  rated: Callable[[str, int], float | None], band: int = RECORD_BAND) -> int:
    """Losses in a row of (map, mode, strategy) `key` within `band` rounds of
    round `rnd` whose own version the replay rated at DEATH_ROUND_BAR or more
    at the round it died on (rated(version, round): the cached rating, None
    when there is none). Newest first; a win or a loss elsewhere ends the
    run, a loss with no rating on record is passed over."""
    misses = 0
    mine = [r for r in rows if (r.get("map"), r.get("mode"), r.get("strategy")) == tuple(key) and counts(r)]
    for row in reversed(mine):
        if row.get("outcome") not in LOSS_OUTCOMES:
            break
        try:
            died = int(row.get("round") or 0)
        except (TypeError, ValueError):
            died = 0
        if not died or abs(died - rnd) > band:
            break
        margin = rated(str(row.get("version") or ""), died)
        if margin is not None and margin >= DEATH_ROUND_BAR:
            misses += 1
    return misses


def read_overrides(path: Path | str | None = None) -> dict:
    """data/replay_overrides.json ({} when missing or unreadable)."""
    try:
        data = json.loads(Path(path or REPLAY_OVERRIDES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def death_round(rows: Iterable[Mapping], key: tuple[str, str, str]) -> int | None:
    """The round the last counted game (counts) of (map, mode, strategy)
    `key` was lost on, or None when that game was won, gave no round, or
    there is none."""
    last = None
    for r in rows:
        if (r.get("map"), r.get("mode"), r.get("strategy")) == key and counts(r):
            last = r
    if last is None or last.get("outcome") not in LOSS_OUTCOMES:
        return None
    try:
        return int(last.get("round") or 0) or None
    except (TypeError, ValueError):
        return None


def rate_round(strat: Mapping, map_name: str, mode: str, rnd: int, account=None,
               bought: dict | None = None) -> float | None:
    """The margin the build's own plan board has at round `rnd` with the
    current model: optimize_builds.replay_plan on the account's economy
    (Double Cash and Fast Track where they apply), live sight, status
    effects on in CHIMPS (the live forecast's way there). None when the
    build places nothing at an exact spot or cannot be replayed.

    bought: a dict to fill with {plan step index: the round the replay buys
    it before} (replay_plan's own), for the diff of two versions of a build
    (pick_policy.with_rounds)."""
    import sys
    steps = [st for st in (strat or {}).get("plan") or [] if isinstance(st, Mapping)]
    if not any(st.get("do") == "place" and st.get("at") and st.get("kind") != "hero" for st in steps):
        return None
    tools = str(ROOT_DIR / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import optimize_builds as OB
    from . import dps_model as D
    boosts = dict(getattr(account, "boosts", None) or {}) if account is not None else {}
    econ = OB.economy(mode, boosts)
    from .executor_permissions import tower_before_hero
    plan = dict(strat)
    # Rate the order the executor plays, not the order the file writes.
    # `bought` keeps the file's step indices (the build diff reads them).
    raw = list((strat or {}).get("plan") or [])
    played = tower_before_hero(strat, raw) if len(steps) == len(raw) else raw
    plan["plan"] = played
    played_bought: dict | None = {} if bought is not None else None
    plan["map"], plan["modes"] = map_name, [mode]
    plan["optimizer"] = {"scenario": {"start_round": econ.start_round, "start_cash": econ.start_cash,
                                      "income_multiplier": econ.cash_mult}}
    if not econ.start_round <= rnd <= econ.end_round:
        return None
    saved = D.STATUS_RATING
    try:
        if mode == "chimps":
            D.STATUS_RATING = True
        margin = OB.replay_plan(plan, rounds={rnd}, account=account, live_sight=True,
                                bought=played_bought).get(rnd)
        if bought is not None:
            where = {id(st): i for i, st in enumerate(raw)}
            bought.update({where[id(played[i])]: r for i, r in played_bought.items()
                           if isinstance(i, int) and 0 <= i < len(played)})
        return margin
    except Exception:          # a build the replay cannot read must not stop the pick
        log.exception("death-round rating of %s on %s %s failed", strat.get("id"), map_name, mode)
        return None
    finally:
        D.STATUS_RATING = saved


def replay_buys(strat: Mapping, map_name: str, mode: str, rnd: int, account=None) -> dict[int, int] | None:
    """{plan step index: the round the replay buys it before} for the build,
    or None when it cannot be replayed (rate_round)."""
    bought: dict[int, int] = {}
    if rate_round(strat, map_name, mode, rnd, account, bought=bought) is None:
        return None
    return bought


class DeathRoundCheck:
    """The death-round rule for the live runner (see the section comment).
    Ratings are kept in logs/death_round_ratings.json by (map, mode,
    strategy, version, round), so a build is replayed offline once per
    version, not once per pick.

    version_of: sid -> play_version (StaleCheck.version)."""

    def __init__(self, strats: Mapping[str, Mapping], version_of: Callable[[str], str], account=None,
                 rows: Iterable[Mapping] | None = None, path: Path | str | None = None,
                 rate: Callable | None = None, overrides: Path | str | None = None):
        self.strats = strats
        self.version_of = version_of
        self.account = account
        self.rows = list(rows) if rows is not None else read_results()
        self.path = Path(path) if path else DEATH_RATINGS_FILE
        self.rate = rate or (lambda *a: rate_round(*a))   # looked up when used (tests patch it)
        try:
            self.cache = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.cache = {}
        self.overrides = read_overrides(overrides)

    def rating_at(self, map_name: str, mode: str, sid: str, version: str, rnd: int,
                  strat: Mapping | None, fresh: bool = False) -> float | None:
        """The margin of round `rnd` on build `strat`, which is version
        `version` of `sid`: cached by (map, mode, strategy, version, round),
        so a version is replayed once. None when it cannot be rated. The
        lost version of a retry (pick_policy.RetryJudge) is rated here too,
        from its snapshot.

        fresh: replay it with the model as it is now even if a rating is
        cached (the cache key holds the play code, not the model; the judge
        compares two versions and both must come from one model)."""
        key = f"{map_name}|{mode}|{sid}|{version}|{rnd}"
        if fresh or key not in self.cache:
            try:      # the supervisor's watchdog wants a fresh status during long work
                from .status import set_state
                set_state(f"rating {map_name} {mode} round {rnd} for {sid} before a one-life retry")
            except Exception:
                pass
            margin = self.rate(strat or {}, map_name, mode, rnd, self.account)
            self.cache[key] = None if margin is None else round(float(margin), 3)
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(json.dumps(self.cache, indent=1), encoding="utf-8")
            except OSError:
                pass
        return self.cache[key]

    def bar_for(self, map_name: str, mode: str, sid: str, rnd: int) -> tuple[float, str]:
        """(the margin round `rnd` must replay at before the build is picked
        again, why): DEATH_ROUND_BAR, or DISTRUSTED_DEATH_BAR once the replay
        has rated REPLAY_MISS_LIMIT of its losses in a row there as held
        (replay_misses) and no override in data/replay_overrides.json
        covers that many."""
        def rated(version: str, died: int) -> float | None:
            return self.cache.get(f"{map_name}|{mode}|{sid}|{version}|{died}")
        misses = replay_misses(self.rows, (map_name, mode, sid), rnd, rated)
        if misses < REPLAY_MISS_LIMIT:
            return DEATH_ROUND_BAR, ""
        allowed = (self.overrides.get(f"{map_name}|{mode}|{sid}") or {}).get("misses")
        if isinstance(allowed, (int, float)) and misses <= allowed:
            return DEATH_ROUND_BAR, f"{misses} replay misses at round {rnd}, overridden by hand"
        return DISTRUSTED_DEATH_BAR, (f"lost round {rnd} {misses} times in a row while the replay rated it "
                                      f"{DEATH_ROUND_BAR:.1f} or more")

    def rating(self, map_name: str, mode: str, sid: str) -> tuple[int, float] | None:
        """(death round, its margin now) for a one-life build whose last game
        was lost; None when it was not, or the build cannot be rated."""
        rnd = death_round(self.rows, (map_name, mode, sid))
        if rnd is None:
            return None
        margin = self.rating_at(map_name, mode, sid, self.version_of(sid), rnd, self.strats.get(sid))
        return None if margin is None else (rnd, margin)

    def blocks(self, map_name: str, mode: str, sid: str) -> bool:
        """Is this one-life retry still expected to die where it died?"""
        got = self.rating(map_name, mode, sid)
        if got is None:
            return False
        bar, why = self.bar_for(map_name, mode, sid, got[0])
        if got[1] >= bar:
            return False
        log.info("one-life retry skipped: %s %s with %s lost round %d and the model still rates "
                 "that round %.2f (under %.1f%s)", map_name, mode, sid, got[0], got[1], bar,
                 f": {why}" if why else "")
        return True
