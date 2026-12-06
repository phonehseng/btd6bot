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
a retry); a CHIMPS_WATCH line is played once per version as before, now
including the code version (runner.Bot.watched_chimps_pick).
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
PLAY_CODE_MODULES = (
    "strategy.py", "match.py", "game.py", "reinforce.py", "dps_model.py",
    "forecast.py", "gamemodel.py", "placement.py", "mapgeom.py",
    "abilities.py", "boosts.py",
)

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


class StaleCheck:
    """The stale-build rule for the live runner: one object per pick, with
    the play code hashed once and logs/results.jsonl read once.

    strats: the loaded strategies (load_all) the bot plays with now."""

    def __init__(self, strats: Mapping[str, Mapping], results: Path | str | None = None,
                 folder: Path | str | None = None, limit: int = STREAK_LIMIT):
        self.strats = strats
        self.folder = folder
        self.limit = limit
        self.code = code_fingerprint(folder)
        self.rows = read_results(results)
        self._versions: dict[str, str] = {}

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
        .mode and .s.id), each list in the order given."""
        streaks = self.stale((c.map, c.mode, c.s.id) for c in cands)
        fresh = [c for c in cands if (c.map, c.mode, c.s.id) not in streaks]
        stale = [c for c in cands if (c.map, c.mode, c.s.id) in streaks]
        return fresh, stale, streaks
