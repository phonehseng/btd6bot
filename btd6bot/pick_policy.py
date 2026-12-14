"""Pick policy: which game is worth its minutes, and when a one-life retry is.

Why
---
Between 2026-12-06 04:00 and 2026-12-07 01:30 the bot played 37 CHIMPS games
and won 2. Most of them were retries that could not have gone differently:
Bazaar died at round 14 four times on one build, Lost Crevasse at round 98
four times, Water Park at round 7 three times, Quiet Street at round 40
three times. Builds are edited all day (every loss is reviewed and altered),
and the CHIMPS watch (runner.Bot.watched_chimps_pick) replayed a line
whenever its text or build hash moved, whether or not the edit had anything
to do with the round the game had died on. On the same day the planner
napped 30 minutes with "every winnable first-time medal is benched after a
recent loss" while other medals were in reach.

This module holds the three rules that replace that. Each is a pure function
or small class over data (results rows, strategy dicts, ratings) so that
tests/test_pick_policy_offline.py and tools/simulate_pick_policy.py can run
them on logs/results.jsonl without the game. docs/pick_policy.md has the
reasoning and the numbers.

1. RetryJudge - may a one-life game that lost be played again?
   Yes when the build now plausibly survives the round it died on:
   * the damage model rates that round DEATH_ROUND_BAR or more (the rule of
     retry.DeathRoundCheck), and strictly better than it rates it on the
     version that lost (a snapshot of that version, kept by SnapshotStore);
   * the build diff touches a step, pin or opening that is bought at or
     before the death round (BuildDiff; the round a step is bought comes from
     the same replay that rates the round) - or the rating rose materially
     anyway (MATERIAL_RISE);
   * the map has not had a game for WATCH_COOLDOWN_H hours - unless the death
     round's rating rose by MATERIAL_RISE or more;
   * a line edited without a build change ("# rev 4", a code-only fix) waits
     REV_COOLDOWN_H and must still rate the death round at the bar; with no
     edit an unchanged build gets one free second game and then none, play
     code edits notwithstanding (losses_on_build).
   When the lost version has no snapshot (games from before this module) the
   diff and the rise cannot be known: the bar and the cooldown decide.
   A first attempt (no game on record for the build) is played only when
   its opening is live-proven (tools/opening_rule), or the build's own replay
   rates each of its first OPENING_ROUNDS rounds (CHIMPS 6-15) at
   DEATH_ROUND_BAR or more - a guide opening at GUIDE_FLOOR or more: X Factor
   CHIMPS was played blind and lost round 6 with the opening rated 0.18.

2. medals_per_hour - the one number candidates are compared by: the win
   chance on the build's current version x the value of the medal (its
   black-border share, what a win unlocks) divided by the expected minutes
   of the game, a loss costing what its rounds cost. An Impoppable win
   unlocks the map's CHIMPS, so an Impoppable fix on an open map outranks a
   CHIMPS retry of the same win chance and length.

3. choose_fallback - what to play when the normal order has nothing:
   easier medals not yet won (multi-life first), achievement replays that
   are explicitly wanted, one-life games whose build changed since the loss,
   and only then idle work and the Sandbox lab (which run() starts after
   the fallback finds nothing, btd6bot/sandbox_queue.run_idle).
   Nothing here replays a beaten map/mode other than an
   achievement plan (the planner never offers one), buys a continue, or
   plays CHIMPS except through the watch.
"""
from __future__ import annotations

import difflib
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from . import retry

log = logging.getLogger("pick_policy")

ROOT_DIR = Path(__file__).resolve().parent.parent
SNAPSHOT_DIR = ROOT_DIR / "logs" / "build_snapshots"

# A first one-life attempt must rate this many rounds from the mode's first
# round (CHIMPS 6-15) at retry.DEATH_ROUND_BAR, unless its opening is trusted.
OPENING_ROUNDS = 10
# Only CHIMPS: the opening rule and the early-round calibration are CHIMPS
# (the 2026-12-07 simulation over 200 games: the same check on Impoppable
# refused 14 first attempts, 2 of them won, 9 reached round 90 or more).
FIRST_ATTEMPT_MODES = ("chimps",)
TRUSTED_OPENING_SOURCES = ("proven", "guide")   # tools/opening_rule.opening_source
# A guide opening is trusted over the bar, but not over this floor: the model
# rated live-held rounds as low as 0.34 (tools/opening_rule calibration, Alpine
# Run), so a round under 0.3 is not noise. X Factor's guide opening, rated 0.18
# at round 6, died there on 2026-12-06; Sanctuary (0.06) and Ravine (0.15)
# rate lower still. A live-proven opening has no floor.
#
# Raised to the full bar on 2026-12-13: the 0.3 floor was tried live and the
# guide label did not hold up. A code change marked every guide build as
# changed, and the watch then gave 13 untested guide openings their first
# game between 01:45 and 05:12. 11 of them died in rounds 6-15 (Another Brick,
# Sunken Columns, Cargo, Cornfield, Peninsula, Pat's Pond, Geared, Mesa, Dark
# Path, Castle Revenge, Enchanted Glade, most within 20 seconds of round 6).
# Their opening ratings (0.35-1.03) were no lower than the two that held
# (Off The Coast 0.55, Sunset Gulch 0.71). Our builds are adapted guides that
# drop towers the model has no cell for (Geared's round-6 dart, for one), so
# "the guide's opening" is not the opening the bot plays. A guide opening now
# has to rate the same as any other; only a live-proven one skips the check.
GUIDE_FLOOR = retry.DEATH_ROUND_BAR
_SOURCE_CACHE: dict[tuple, str | None] = {}      # (map, mode, build text) -> opening source

# ---------------------------------------------------------------------------
# Retry judge constants
# ---------------------------------------------------------------------------

# Hours a map/mode rests after a game on it before a *changed* build is tried
# again, unless the death round's rating rose by MATERIAL_RISE. The December
# 6 retries of one build came 1, 2 and 3.4 hours apart (Bazaar) - with six
# hours that day would have had one attempt per version that mattered.
WATCH_COOLDOWN_H = 6.0
# A line edited with no build change (a code-only fix announced with
# "# rev N"): the same rest, shorter, because the fix is outside the build.
REV_COOLDOWN_H = 3.0
# A rating gain at the death round this large is a real fix: it ends the
# cooldown and stands in for a diff that touches nothing before the round
# (the cash a change at an earlier step frees moves later steps too). The
# model rates in 0.01 steps and a margin of 1.0 is "just holds", so 0.25 is
# a quarter of a round's worth of defence.
MATERIAL_RISE = 0.25
# Losses in a row on one unchanged build after which an edited CHIMPS_WATCH
# line ("# rev N") no longer brings the build back (RetryJudge.judge): the
# first loss may be retried once for a code fix, a second identical loss says
# the board itself has to change.
LINE_EDIT_LOSS_LIMIT = 2
# Keys of a loaded strategy that say nothing about how it plays: edits to
# them do not make a build "different" for the diff.
DIFF_IGNORED_KEYS = frozenset({"id", "planner", "bot_ready", "bot_ready_reasons", "bot_ready_reason",
                               "source", "notes", "generator"})

# The last round of the one-life modes: the death round of a loss that did
# not record one, so that every change in the plan counts as touching it.
LAST_ROUND = 100

# ---------------------------------------------------------------------------
# Medals-per-hour constants
# ---------------------------------------------------------------------------

# What a win that unlocks another unearned mode on the map adds, in medals:
# the unlocked medal is one medal, but it still has to be won, and for
# Impoppable -> CHIMPS the second game is a hard one (p ~ 0.1-0.5 on 2026-12
# data), so a quarter of a medal.
UNLOCK_CREDIT = 0.25
# The map's last medal turns its border black, the owner's target
# (btd6-final-objective): half a medal on top.
BLACK_BORDER_BONUS = 0.5


# ---------------------------------------------------------------------------
# Snapshots of the builds games were played on
# ---------------------------------------------------------------------------

class SnapshotStore:
    """The strategy dicts games were played on, by build hash
    (runner.build_fingerprint): logs/build_snapshots/<hash>.json. A result
    row only keeps the hash of the version that lost; this keeps what it
    was made of, so the next version can be diffed and rated against it.
    A build is stored once, when its game is picked."""

    def __init__(self, folder: Path | str | None = None):
        self.folder = Path(folder) if folder else SNAPSHOT_DIR

    def _file(self, build: str) -> Path:
        return self.folder / f"{build}.json"

    def save(self, strat: Mapping | None) -> str | None:
        """Keep `strat` (a loaded strategy) under its build hash; returns the
        hash, or None for no strategy. Writes nothing if it is already kept."""
        if not strat:
            return None
        from .runner import build_fingerprint
        build = build_fingerprint(strat)
        path = self._file(build)
        if not path.exists():
            try:
                self.folder.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(strat, sort_keys=True, default=str), encoding="utf-8")
            except OSError as e:
                log.warning("build snapshot %s not saved (%s)", build, e)
        return build

    def load(self, build: str | None) -> dict | None:
        """The strategy kept for `build`, or None."""
        if not build:
            return None
        try:
            return json.loads(self._file(build).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def seed_from_current(self, strats: Mapping[str, Mapping], rows: Iterable[Mapping]) -> int:
        """Keep the current build of every strategy whose last counted game
        was played on exactly that build: that game's version is then known
        although it was picked before snapshots existed. Returns how many
        were kept."""
        last: dict[str, str] = {}
        for r in rows:
            if retry.counts(r):
                build = retry.version_parts(r.get("version"))[0]
                if build:
                    last[str(r.get("strategy"))] = build
        kept = 0
        for sid, build in last.items():
            strat = strats.get(sid)
            if strat and not self._file(build).exists():
                from .runner import build_fingerprint
                if build_fingerprint(strat) == build:
                    self.save(strat)
                    kept += 1
        return kept


# ---------------------------------------------------------------------------
# What changed between two versions of a build
# ---------------------------------------------------------------------------

@dataclass
class StepChange:
    """One plan step that differs between two versions of a build."""
    kind: str                 # "added", "removed"
    side: str                 # "new" or "old": which version holds the step
    index: int                # its position in that version's plan
    label: str                # human-readable, e.g. "place x4 dart at [0.43, 0.496]"
    round: int | None = None  # the round it is bought before (None: never, or not known)


def step_label(step: Mapping) -> str:
    """A short description of one plan step for logs."""
    parts = [str(step.get("do", "?")), str(step.get("id") or step.get("kind") or "")]
    if step.get("do") == "place":
        parts.append(str(step.get("kind", "")))
    if step.get("to"):
        parts.append(f"to {step['to']}")
    if step.get("at"):
        parts.append(f"at {list(step['at'])}")
    if step.get("round"):
        parts.append(f"round>={step['round']}")
    return " ".join(p for p in parts if p)


@dataclass
class BuildDiff:
    """The difference between two versions of one build: plan steps added or
    removed (an edited step is a removal plus an addition; a moved one too),
    and top-level settings (hero, starter, plan_first, fill, answers, ...)
    that differ."""
    steps: list[StepChange] = field(default_factory=list)
    settings: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.steps and not self.settings

    def touching(self, death_round: int) -> list[str]:
        """Labels of the changes that can matter at `death_round` or before:
        every changed setting (they act at any round: hero, starter, answers
        and fill buy off-plan whenever a threat needs them), and each changed
        step bought at or before that round - or of unknown round, which is
        taken as touching."""
        out = [f"setting {s}" for s in self.settings]
        for c in self.steps:
            if c.round is None or c.round <= death_round:
                out.append(f"{c.kind} {c.label}" + (f" (round {c.round})" if c.round is not None else ""))
        return out

    def summary(self, death_round: int | None = None, limit: int = 4) -> str:
        """One log fragment: what changed, the part at or before `death_round`
        first."""
        items = self.touching(death_round) if death_round is not None else (
            [f"setting {s}" for s in self.settings] + [f"{c.kind} {c.label}" for c in self.steps])
        if not items:
            return "no change"
        return "; ".join(items[:limit]) + (f"; +{len(items) - limit} more" if len(items) > limit else "")


def _canon(step: Any) -> str:
    return json.dumps(step, sort_keys=True, default=str)


def diff_builds(old: Mapping, new: Mapping) -> BuildDiff:
    """The BuildDiff of two loaded strategies. Steps are compared as whole
    steps, in order (difflib), so inserting a step shifts nothing else into
    "changed" and a reordering shows as the steps that moved. Rounds are not
    filled in here: see with_rounds."""
    diff = BuildDiff()
    o_steps = [s for s in (old.get("plan") or []) if isinstance(s, Mapping)]
    n_steps = [s for s in (new.get("plan") or []) if isinstance(s, Mapping)]
    sm = difflib.SequenceMatcher(None, [_canon(s) for s in o_steps], [_canon(s) for s in n_steps],
                                 autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        for i in range(i1, i2):
            diff.steps.append(StepChange("removed", "old", i, step_label(o_steps[i])))
        for j in range(j1, j2):
            diff.steps.append(StepChange("added", "new", j, step_label(n_steps[j])))
    for key in sorted((set(old) | set(new)) - DIFF_IGNORED_KEYS - {"plan"}):
        if _canon(old.get(key)) != _canon(new.get(key)):
            diff.settings.append(str(key))
    return diff


def with_rounds(diff: BuildDiff, old_buys: Mapping[int, int] | None,
                new_buys: Mapping[int, int] | None) -> BuildDiff:
    """`diff` with each step's `round` set from the replays' {step index:
    round bought before} of the two versions (retry.rate_round's `bought`).
    A step the replay never bought has no round and is left out: it cannot
    change a board that never had it. With no replay of a side (a build the
    model cannot rate) its steps keep round None, which touching() takes as
    "may matter"."""
    out = BuildDiff(settings=list(diff.settings))
    for c in diff.steps:
        buys = new_buys if c.side == "new" else old_buys
        if buys is None:
            out.steps.append(c)
        elif c.index in buys:
            out.steps.append(StepChange(c.kind, c.side, c.index, c.label, int(buys[c.index])))
    return out


# ---------------------------------------------------------------------------
# The retry judge
# ---------------------------------------------------------------------------

def losses_on_build(rows: Sequence[Mapping], build: str | None) -> int:
    """Losses in a row, newest first, that `rows` (one build's counted games,
    oldest first) end with on build hash `build`, whatever play code they
    were played on. retry.loss_streak counts a version, build and code, and a
    code landing (several a day) starts it again; for a one-life game that
    would give every Impoppable build a new free try per landing - Balance
    Impoppable lost 15 games of 70 minutes on one build in three days. A
    row without a version stops the count."""
    n = 0
    for row in reversed(list(rows)):
        if row.get("outcome") in retry.WIN_OUTCOMES:
            break
        if build is None or retry.version_parts(row.get("version"))[0] != build:
            break
        n += 1
    return n


@dataclass
class Verdict:
    """The judge's answer for one one-life retry."""
    allow: bool
    code: str                 # first-try, opening-low, fix, line-edit, unknown-baseline, second-try,
                              # unchanged, rating-low, no-touch, cooldown
    reason: str               # one log line
    death_round: int | None = None
    rating_now: float | None = None
    rating_then: float | None = None
    touched: list[str] = field(default_factory=list)
    hours_since: float | None = None

    def __bool__(self) -> bool:      # `if verdict:` reads as "may be played"
        return self.allow


class RetryJudge:
    """Decides one-life retries (module docstring, rule 1). One object per
    pick: it holds the results read once and the strategies as they stand.

    strats: the loaded strategies; rows: logs/results.jsonl rows; version_of:
    sid -> play_version (retry.StaleCheck.version); death: the shared
    retry.DeathRoundCheck, whose rating cache is used; store: SnapshotStore;
    buys: callable(strat, map, mode, rnd) -> {step index: round} or None
    (default: a replay, retry.replay_buys); now: the clock (tests)."""

    def __init__(self, strats: Mapping[str, Mapping], rows: Iterable[Mapping],
                 version_of: Callable[[str], str], death: "retry.DeathRoundCheck",
                 store: SnapshotStore | None = None, account=None,
                 buys: Callable | None = None, now: float | None = None,
                 opening_source: Callable | None = None, opening_rounds: Callable | None = None,
                 cooldown_h: float = WATCH_COOLDOWN_H, rev_cooldown_h: float = REV_COOLDOWN_H):
        self.strats = strats
        self.rows = list(rows)
        self.version_of = version_of
        self.death = death
        self.store = store or SnapshotStore()
        self.account = account
        self.buys = buys or (lambda strat, m, mode, rnd: retry.replay_buys(strat, m, mode, rnd, self.account))
        self.now = time.time() if now is None else now
        self.cooldown_h = cooldown_h
        self.rev_cooldown_h = rev_cooldown_h
        self._opening_source = opening_source or self._rule_source
        self._opening_rounds = opening_rounds or self._mode_rounds

    # -- pieces -----------------------------------------------------------

    def _last_row(self, map_name: str, mode: str, sid: str | None = None) -> Mapping | None:
        """The newest counted game on the map/mode (of build `sid` if given)."""
        last = None
        for r in self.rows:
            if r.get("map") == map_name and r.get("mode") == mode and retry.counts(r) \
                    and (sid is None or r.get("strategy") == sid):
                last = r
        return last

    def diff_since(self, map_name: str, mode: str, sid: str, then_build: str | None,
                   death_round: int) -> BuildDiff | None:
        """The BuildDiff between the version that lost (its snapshot) and the
        build now, rounds filled in; None when that version was not kept."""
        old = self.store.load(then_build)
        new = self.strats.get(sid)
        if old is None or new is None:
            return None
        d = diff_builds(old, new)
        if d.empty:
            return d
        return with_rounds(d, self.buys(old, map_name, mode, death_round),
                           self.buys(new, map_name, mode, death_round))

    # -- the first attempt --------------------------------------------------

    def _rule_source(self, strat: Mapping, map_name: str, mode: str) -> str | None:
        """tools/opening_rule's source of the build's opening ("proven",
        "guide", "model") or None. Only CHIMPS has that rule; a build the rule
        cannot read counts as having no trusted source."""
        if mode != "chimps":
            return None
        key = (map_name, mode, json.dumps(strat, sort_keys=True, default=str))
        if key not in _SOURCE_CACHE:
            _SOURCE_CACHE[key] = self._read_source(strat, map_name, mode)
        return _SOURCE_CACHE[key]

    @staticmethod
    def _read_source(strat: Mapping, map_name: str, mode: str) -> str | None:
        try:
            import sys
            tools = str(ROOT_DIR / "tools")
            if tools not in sys.path:
                sys.path.insert(0, tools)
            import opening_rule
            d = dict(strat)
            d["map"], d["modes"] = map_name, [mode]
            return opening_rule.opening_source(d)[0]
        except Exception:
            log.exception("opening source of %s on %s %s could not be read", strat.get("id"), map_name, mode)
            return None

    def _mode_rounds(self, mode: str) -> list[int]:
        """The first OPENING_ROUNDS rounds of the mode on this account."""
        import sys
        tools = str(ROOT_DIR / "tools")
        if tools not in sys.path:
            sys.path.insert(0, tools)
        import optimize_builds as OB
        boosts = dict(getattr(self.account, "boosts", None) or {}) if self.account is not None else {}
        econ = OB.economy(mode, boosts)
        return [r for r in range(econ.start_round, econ.start_round + OPENING_ROUNDS) if r <= econ.end_round]

    def first_attempt(self, map_name: str, mode: str, sid: str, why: str) -> Verdict:
        """The verdict for a build with no game on record (or a won one is
        not asked): allowed when its opening is live-proven, or each of the
        first OPENING_ROUNDS rounds rates DEATH_ROUND_BAR or more on the
        build's own replay (a guide opening: GUIDE_FLOOR or more). A round the replay cannot rate (a general build
        without spots) does not count against it."""
        strat = self.strats.get(sid) or {}
        v = Verdict(True, "first-try", why)
        if mode not in FIRST_ATTEMPT_MODES:
            return v
        src = self._opening_source(strat, map_name, mode)
        if src == "proven":
            v.reason = f"{why}; opening trusted (proven live)"
            return v
        ver = self.version_of(sid)
        bar = GUIDE_FLOOR if src == "guide" else retry.DEATH_ROUND_BAR
        rated = []
        for rnd in self._opening_rounds(mode):
            m = self.death.rating_at(map_name, mode, sid, ver, rnd, strat)
            if m is None:
                continue
            rated.append(m)
            if m < bar:
                v.allow, v.code, v.death_round, v.rating_now = False, "opening-low", rnd, m
                v.reason = (f"{map_name} {mode} {sid}: no game yet, opening source "
                            f"{src or 'none'}; the model rates round {rnd} {m:.2f} (under {bar:.1f})")
                return v
        if src == "guide" and rated:
            v.reason = f"{why}; guide opening trusted (rounds rated {min(rated):.2f} or more, floor {bar:g})"
        elif rated:
            v.reason = f"{why}; opening rounds rated {min(rated):.2f} or more"
        return v

    # -- the rule ---------------------------------------------------------

    def judge(self, map_name: str, mode: str, sid: str, *, line_changed: bool = False,
              allow_unchanged_once: bool = False) -> Verdict:
        """May `sid` be played on `map_name`/`mode` again?

        line_changed: the watch line itself was edited (a "# rev N" note).
        allow_unchanged_once: the planner's own rule (retry.STREAK_LIMIT)
        lets a build that lost once play a second time unchanged; the watch
        does not.

        A retry the rules below allow must still pass the opening check of a
        first attempt (first_attempt): rating only the round it died in let
        five CHIMPS guide builds back on 2026-12-13 12:32-12:37 (Sunken
        Columns, Cargo, Cornfield, Mesa, Enchanted Glade, line edits rated
        1.01-1.66 at their death round), and all five lost round 6 within
        seconds. Their opening rounds rated 0.43-0.96 at the weakest."""
        v = self._judge_retry(map_name, mode, sid, line_changed=line_changed,
                              allow_unchanged_once=allow_unchanged_once)
        if not v.allow or v.code == "first-try" or mode not in FIRST_ATTEMPT_MODES:
            return v
        opening = self.first_attempt(map_name, mode, sid, v.reason)
        if opening.allow:
            return v
        opening.reason = opening.reason.replace("no game yet", f"a retry ({v.code})")
        opening.hours_since = v.hours_since
        return opening

    def _judge_retry(self, map_name: str, mode: str, sid: str, *, line_changed: bool = False,
                     allow_unchanged_once: bool = False) -> Verdict:
        """judge() without the opening check."""
        key = (map_name, mode, sid)
        mine = [r for r in self.rows if (r.get("map"), r.get("mode"), r.get("strategy")) == key
                and retry.counts(r)]
        last = mine[-1] if mine else None
        if last is None:
            return self.first_attempt(map_name, mode, sid, "no game on record for this build")
        if last.get("outcome") in retry.WIN_OUTCOMES:
            return Verdict(True, "first-try", "its last game was won")
        # a loss that recorded no round cannot be rated, and any change may
        # have touched it: the rating steps below are skipped, the rest apply
        known = retry.death_round(self.rows, key)
        rnd = known if known is not None else LAST_ROUND
        rest = self._last_row(map_name, mode)
        hours = (self.now - float((rest or last).get("t") or 0)) / 3600.0
        now_ver = self.version_of(sid)
        now_build = retry.version_parts(now_ver)[0]
        then_ver = last.get("version")
        then_build = retry.version_parts(then_ver)[0]
        strat = self.strats.get(sid) or {}
        r_now = (self.death.rating_at(map_name, mode, sid, now_ver, rnd, strat, fresh=True)
                 if known is not None else None)
        v = Verdict(False, "", "", death_round=rnd, rating_now=r_now, hours_since=round(hours, 1))
        tag = f"{map_name} {mode} {sid} lost " + (f"round {rnd}" if known is not None else "(no round recorded)")
        bar, distrust = (self.death.bar_for(map_name, mode, sid, rnd) if known is not None
                         else (retry.DEATH_ROUND_BAR, ""))

        if r_now is not None and r_now < bar:
            return self._no(v, "rating-low", f"{tag}; the model still rates that round {r_now:.2f} (under {bar:.1f}"
                            + (f": {distrust})" if distrust else ")"))

        if then_build is not None and then_build == now_build:
            # the build is the one that lost: nothing the diff or the rating could show
            losses_here = losses_on_build(mine, now_build)
            if allow_unchanged_once and losses_here <= 1:
                return self._yes(v, "second-try", f"{tag}; its first loss on this version, played once more")
            if not line_changed:
                return self._no(v, "unchanged", f"{tag}; the build is the one that lost, nothing edited")
            if losses_here >= LINE_EDIT_LOSS_LIMIT:
                # A "# rev N" note buys one more game for an unchanged build,
                # not one per note: the watch saw the line as edited after
                # bot restarts although nobody touched it, and Another Brick
                # CHIMPS lost round 7 four times on one build (2026-12-07 to
                # 2026-12-12). After that many losses only a build edit counts.
                return self._no(v, "unchanged-repeat", f"{tag}; {losses_here} losses in a row on this build - "
                                "a line edit no longer brings it back, only a build change does")
            if hours < self.rev_cooldown_h:
                return self._no(v, "cooldown", f"{tag}; line edited but the map played {hours:.1f} h ago "
                                f"(rests {self.rev_cooldown_h:g} h)")
            return self._yes(v, "line-edit", f"{tag}; line edited ({hours:.1f} h since), "
                             f"round rated {self._fmt(r_now)}")

        # the build changed (or the lost version is not known)
        snap = self.store.load(then_build)
        v.rating_then = (self.death.rating_at(map_name, mode, sid, then_ver, rnd, snap, fresh=True)
                         if snap is not None and known is not None else None)
        rise = (r_now - v.rating_then) if (r_now is not None and v.rating_then is not None) else None
        material = rise is not None and rise >= MATERIAL_RISE
        # No "the edit must rate the round better" gate: the rating floor above
        # already asks the round to rate as held now, and a round lost while
        # rated as held is one the model did not see leak, so an edit that
        # answers the leak need not rate higher (2026-12-12: Another Brick
        # CHIMPS lost round 7 four times rated 1.27, its new opening rates
        # 1.13; Encrypted CHIMPS lost rounds 22-23 rated 2.2 by the right
        # exit, the right-exit upgrade moved earlier rates 2.07). The edit
        # must still touch the round (below) and wait out the rest; a rise of
        # MATERIAL_RISE still ends the rest early.
        if snap is not None:
            diff = self.diff_since(map_name, mode, sid, then_build, rnd) or BuildDiff()
            v.touched = diff.touching(rnd)
            if not v.touched and not material:
                return self._no(v, "no-touch", f"{tag}; the edit ({diff.summary()}) touches no step bought "
                                f"by round {rnd}")
        if hours < self.cooldown_h and not material:
            return self._no(v, "cooldown", f"{tag}; the map played {hours:.1f} h ago, a changed build "
                            f"rests {self.cooldown_h:g} h unless the round's rating rises {MATERIAL_RISE:g}")
        if snap is None:
            return self._yes(v, "unknown-baseline", f"{tag}; the lost version was not kept - round rated "
                             f"{self._fmt(r_now)}, {hours:.1f} h since")
        return self._yes(v, "fix", f"{tag}; round {rnd} rated {self._fmt(v.rating_then)} -> {self._fmt(r_now)}; "
                         f"touching: {'; '.join(v.touched[:3])}")

    @staticmethod
    def _fmt(x: float | None) -> str:
        return "unrated" if x is None else f"{x:.2f}"

    @staticmethod
    def _no(v: Verdict, code: str, reason: str) -> Verdict:
        v.allow, v.code, v.reason = False, code, reason
        return v

    @staticmethod
    def _yes(v: Verdict, code: str, reason: str) -> Verdict:
        v.allow, v.code, v.reason = True, code, reason
        return v

    def blocks(self, map_name: str, mode: str, sid: str, **kw) -> bool:
        """judge() as a "is it stopped" question, logging a stop."""
        v = self.judge(map_name, mode, sid, **kw)
        if not v.allow:
            log.info("one-life retry skipped (%s): %s", v.code, v.reason)
        return not v.allow


# ---------------------------------------------------------------------------
# Expected medals per hour
# ---------------------------------------------------------------------------

def medal_value(account, map_name: str, mode: str, *, first: bool = True,
                achievement_points: float = 0.0, cfg=None) -> tuple[float, list[str]]:
    """What a win of `map_name`/`mode` is worth in medals, and why.

    A first-time medal is 1; a win that opens another unearned mode on the
    map adds UNLOCK_CREDIT for each (Impoppable -> CHIMPS); the map's last
    medal adds BLACK_BORDER_BONUS. A replay (an achievement plan) has no
    medal: its achievement points are turned into medals with the planner's
    own black-border weight (w_bb per map over its 14 medals), so an
    achievement is worth what the planner already thinks it is."""
    from . import planner as P
    cfg = cfg or P.DEFAULT_CONFIG
    notes: list[str] = []
    value = 0.0
    if first:
        value = 1.0
        for m in P.mode_unlocks(mode):
            if not account.mode_unlocked(map_name, m) and not account.has_medal(map_name, m):
                value += UNLOCK_CREDIT
                notes.append(f"unlocks {m}")
        if P.map_medal_count(account, map_name) >= len(P.BB_MODES) - 1:
            value += BLACK_BORDER_BONUS
            notes.append("black border")
    if achievement_points:
        value += achievement_points / (cfg.w_bb / len(P.BB_MODES))
        notes.append(f"achievement {achievement_points:,.0f} pts")
    return value, notes


def expected_game_minutes(p: float, win_minutes: float, fail_minutes: float) -> float:
    """p x the minutes of a won game + (1 - p) x those of a lost one."""
    return p * win_minutes + (1.0 - p) * fail_minutes


def medals_per_hour(p: float, value: float, win_minutes: float, fail_minutes: float) -> float:
    """Expected medals per hour of playing this game over and over:
    60 x p x value / expected minutes. 0 for no minutes."""
    minutes = expected_game_minutes(p, win_minutes, fail_minutes)
    return 60.0 * p * value / minutes if minutes > 0 else 0.0


def annotate_candidates(cands: Iterable[Any], account, cfg=None) -> None:
    """Set .medal_value and .mph on planner candidates (planner._Cand) and
    add the number to their notes. Replays (first False) are valued by
    their achievement points alone."""
    for c in cands:
        value, why = medal_value(account, c.map, c.mode, first=c.first,
                                 achievement_points=getattr(c, "ach", 0.0) if not c.first else 0.0, cfg=cfg)
        c.medal_value = value
        c.mph = medals_per_hour(c.p, value, c.minutes, c.fail_minutes or c.minutes)
        c.notes.append(f"{c.mph:.2f} medals/h (value {value:.2f}" + (f": {', '.join(why)}" if why else "") + ")")


def plan_medals_per_hour(plan, account, rows: Iterable[Mapping] = (), cfg=None) -> float:
    """medals_per_hour of a GamePlan the planner did not rank (a watched
    CHIMPS line). A lost game's minutes are the average of this build's last
    three losses when there are any - a round-7 death costs one minute, not
    seven tenths of a 25-minute game - else planner.fail_time_frac of it."""
    from . import planner as P
    cfg = cfg or P.DEFAULT_CONFIG
    value, _ = medal_value(account, plan.map, plan.mode_key, cfg=cfg)
    win = plan.expected_minutes + cfg.overhead_minutes
    lost = [float(r.get("minutes") or 0) for r in rows
            if (r.get("map"), r.get("mode"), r.get("strategy")) == (plan.map, plan.mode_key, plan.strategy_id)
            and r.get("outcome") in retry.LOSS_OUTCOMES]
    fail = (sum(lost[-3:]) / len(lost[-3:]) + cfg.overhead_minutes) if lost else win * cfg.fail_time_frac
    return medals_per_hour(plan.p_win, value, win, fail)


def top_lines(cands: Sequence[Any], n: int = 5) -> list[str]:
    """The `n` best candidates by medals per hour as log lines."""
    best = sorted(cands, key=lambda c: -getattr(c, "mph", 0.0))[:n]
    return [f"{c.map}/{c.mode}/{c.s.id} p={c.p:.2f} {getattr(c, 'mph', 0.0):.2f} medals/h"
            f" ({getattr(c, 'tier', None) or '-'})" for c in best]


# ---------------------------------------------------------------------------
# The idle fallback
# ---------------------------------------------------------------------------

@dataclass
class FallbackChoice:
    """What to play (or do) when the normal order has nothing."""
    kind: str                  # "easy", "achievement", "one-life", "xp-retry", "stuck-xp", "soonest-rested", "idle-work"
    cand: Any = None           # the planner candidate (easy / achievement / one-life)
    reason: str = ""


# A fallback plays a game the normal order refused, so it must at least be a
# real choice. Bloody Puddles Impoppable (2026-12-13 22:48 stuck-xp,
# 2026-12-14 04:43 soonest-rested): the guide build at base_success 0.15 was
# played twice while its sibling at 0.5 was benched, and lost round 63 for
# the 11th and 12th time in 12 games. Two rules keep such a build out:
FALLBACK_SIBLING_RATIO = 0.5   # its base_success at most this share of a sibling's ...
FALLBACK_SIBLING_GAP = 0.2     # ... and at least this far below it
FALLBACK_WALL_GAMES = 10       # this many counted losses on one round, no win
# Dark Dungeons Impoppable (2026-12-14 00:18 and 06:01, soonest-rested): the
# guide build has the same hand-written base_success as its sibling, and its
# eight losses spread over rounds 21-23, so neither rule above caught it -
# yet the sibling's games all reach round 30-40. A third rule compares what
# the builds actually did:
FALLBACK_BEHIND_GAMES = 5      # at least this many counted losses, no win ...
FALLBACK_BEHIND_ROUNDS = 10    # ... and its furthest round this far short of a sibling's


def _furthest_round(rows: Iterable[Mapping]) -> int:
    """The highest round any of `rows` (results rows) reached, 0 for none."""
    return max((int(r.get("round") or 0) for r in rows), default=0)


def fallback_unfit(c: Any, specs: Iterable[Any], rows: Iterable[Mapping]) -> str | None:
    """Why candidate `c` may not be played by any idle fallback, or None.

    specs: the StrategySpecs the planner knows. A sibling is another build
    whose map allowlist names c.map and that has a base_success for c.mode;
    `c` is unfit when its own base_success is far below the best sibling's
    (FALLBACK_SIBLING_RATIO and FALLBACK_SIBLING_GAP both hold). rows: the
    results rows; `c` is also unfit when its build has no win and at least
    FALLBACK_WALL_GAMES counted losses on one and the same round, and when
    it has no win in at least FALLBACK_BEHIND_GAMES counted losses and never
    got within FALLBACK_BEHIND_ROUNDS rounds of where a sibling's games went.
    An achievement plan (tier ACH) plays for its achievement, not the medal,
    so the sibling rules leave it alone."""
    from collections import Counter
    rows = list(rows)

    def counted(sid: str) -> list[Mapping]:
        """The counted results rows of build `sid` on this map and mode."""
        return [r for r in rows if (r.get("map"), r.get("mode"), r.get("strategy")) == (c.map, c.mode, sid)
                and retry.counts(r)]

    mine = counted(c.s.id)
    won = any(r.get("outcome") in retry.WIN_OUTCOMES for r in mine)
    own = float((getattr(c.s, "base_success", None) or {}).get(c.mode, 0.0))
    for s in (() if getattr(c, "tier", None) == "ACH" else specs):
        maps, bases = getattr(s, "maps", None), getattr(s, "base_success", None) or {}
        if s.id == c.s.id or not maps or c.map not in maps or c.mode not in bases:
            continue
        other = float(bases[c.mode])
        if own <= other * FALLBACK_SIBLING_RATIO and other - own >= FALLBACK_SIBLING_GAP:
            return f"base_success {own:.2f} is far below sibling {s.id}'s {other:.2f}"
        # Results: a build that keeps dying well before its sibling's games
        # end is the weaker choice, whatever the hand-written numbers say.
        if not won and len(mine) >= FALLBACK_BEHIND_GAMES:
            theirs = _furthest_round(counted(s.id))
            if _furthest_round(mine) + FALLBACK_BEHIND_ROUNDS <= theirs:
                return (f"no win in {len(mine)} games, never past round {_furthest_round(mine)};"
                        f" sibling {s.id} reached round {theirs}")
    if won:
        return None
    deaths = Counter(r.get("round") for r in mine if r.get("outcome") in retry.LOSS_OUTCOMES)
    if deaths:
        rnd, n = deaths.most_common(1)[0]
        if n >= FALLBACK_WALL_GAMES:
            return f"no win in {len(mine)} games, {n} of them lost on round {rnd}"
    return None


def drop_unfit_fallbacks(cands: Iterable[Any], specs: Iterable[Any],
                         rows: Iterable[Mapping]) -> tuple[list[Any], list[tuple[Any, str]]]:
    """`cands` split into those a fallback may play and (candidate, reason)
    pairs it may not (fallback_unfit)."""
    specs, rows = list(specs), list(rows)
    kept, dropped = [], []
    for c in cands:
        why = fallback_unfit(c, specs, rows)
        if why is None:
            kept.append(c)
        else:
            dropped.append((c, why))
    return kept, dropped


def choose_fallback(pool: Sequence[Any], *, unstartable: Callable[[Any], bool],
                    fresh_since_loss: Callable[[Any], bool],
                    one_life_ok: Callable[[Any], Verdict],
                    rested: Callable[[Any], bool] = lambda c: True) -> FallbackChoice:
    """The best allowed alternative when every normal choice is benched,
    stale or stopped (module docstring, rule 3).

    pool: planner candidates (rank_games with below_bar and struck_too),
    each with .map .mode .s .p .mph .tier and .first. Callables:
    unstartable(c): benched for something other than a loss, or failed to
    start (never played); fresh_since_loss(c): no loss in a row on the
    build's current version (a recent-loss bench does not apply to it);
    one_life_ok(c): the RetryJudge verdict for a one-life candidate;
    rested(c): its loss bench is over the retry wait (runner._playable_now),
    which only the last-of-all "xp-retry" step asks for.

    Order: easier medals not yet won (multi-life, best medals/h first), then
    achievement replays, then one-life games the judge allows; with none of
    these, idle work (and then the Sandbox lab's own idle hook, which
    run() calls after it: btd6bot/sandbox_queue.run_idle). CHIMPS never
    appears: it is played only through the watch."""
    from .strategy import MODE_RULES

    def one_life(c) -> bool:
        return bool(MODE_RULES.get(c.mode, {}).get("one_life"))

    live = [c for c in pool if c.mode != "chimps" and not unstartable(c)]
    by_rate = lambda group: sorted(group, key=lambda c: -getattr(c, "mph", 0.0))  # noqa: E731
    easy = by_rate(c for c in live if c.first and not one_life(c) and getattr(c, "tier", None) != "ACH"
                   and fresh_since_loss(c))
    if easy:
        c = easy[0]
        return FallbackChoice("easy", c, reason=f"easier medal not yet won: {c.map}/{c.mode} with {c.s.id} "
                              f"p={c.p:.2f}, {getattr(c, 'mph', 0.0):.2f} medals/h")
    ach = by_rate(c for c in live if getattr(c, "tier", None) == "ACH" and fresh_since_loss(c))
    if ach:
        c = ach[0]
        return FallbackChoice("achievement", c, reason=f"achievement run: {c.map}/{c.mode} with {c.s.id} "
                              f"for {', '.join(getattr(c, 'achievements', ()) or (c.s.achievement,))}")
    for c in by_rate(c for c in live if c.first and one_life(c)):
        v = one_life_ok(c)
        if v.allow:
            return FallbackChoice("one-life", c, reason=f"one-life game whose build changed: {v.reason}")
    # Last of all, before napping: the best open medal whatever the judge and
    # the loss streaks say. Owner rule (2026-11-03, again 2026-12-06): the bot
    # never idles while a medal is open. At 03:02 on 2026-12-08 every open
    # Impoppable build had lost on its current version, the judge refused
    # them all and the bot napped; a replayed loss still earns tower XP and
    # the round's knowledge, an idle half hour earns nothing.
    for c in by_rate(c for c in live if c.first and rested(c)):
        return FallbackChoice("xp-retry", c, reason=f"every build was lost on its current version: playing the best "
                              f"open medal, {c.map}/{c.mode} with {c.s.id}, for XP rather than napping")
    return FallbackChoice("idle-work", reason="nothing allowed to play: tower XP and Monkey Knowledge while waiting")


def choose_soonest_rested(cands: Sequence[Any], *, rest_left: Callable[[Any], float | None],
                          just_lost: Callable[[Any], bool] | None = None) -> FallbackChoice | None:
    """The very last step before a nap: the legal game whose rest ends
    soonest, played now - or None when there is no legal game at all.

    cands: every candidate the fallbacks saw (choose_fallback's pool and the
    round-stuck StaleCheck.stuck_cands). rest_left(c): seconds until `c`
    would be allowed by the earlier steps (its loss bench over the retry
    wait, a round-stuck build's STUCK_XP_REST_H over; 0 when already over),
    or None when it may not be played at all (a non-loss bench, failed to
    start). Only first-time medals and achievement plans qualify, so no
    beaten map/mode is replayed outside achievements; CHIMPS stays with
    CHIMPS_WATCH. Ties go to the best medals per hour.

    Why: on 2026-12-13 the bot napped 27 min at 13:54 and 52 min from 15:29
    because every open Impoppable / Half Cash build had lost within its
    retry wait or was round-stuck and played within 6 h. Owner: never idle
    while a legal game exists. The least recently lost goes first, so the
    open medals take turns instead of the same wall coming straight back.

    just_lost(c): True when `c` is the game the bot just lost, on the build
    it still has. Such a game is never played here while its rest runs:
    another medal goes, or the bot naps until the rest is over and the
    earlier steps take it. Erosion Impoppable (2026-12-14) lost round 63 at
    01:28, 01:49 and 02:10 on one unchanged build: it was the only open
    medal not benched by retry, so each time it was "the rest that ends
    soonest" (60 min left) and went straight back in."""
    waiting = []
    for c in cands:
        if c.mode == "chimps" or not (getattr(c, "first", False) or getattr(c, "tier", None) == "ACH"):
            continue
        left = rest_left(c)
        if left is not None and left > 0 and just_lost is not None and just_lost(c):
            continue
        if left is not None:
            waiting.append((left, -getattr(c, "mph", 0.0), len(waiting), c))
    if not waiting:
        return None
    left, _, _, c = min(waiting, key=lambda t: t[:3])
    return FallbackChoice("soonest-rested", c, reason=f"every legal game is resting: {c.map}/{c.mode} with "
                          f"{c.s.id}, whose rest ends soonest ({left / 60:.0f} min left), for XP rather than napping")


# ---------------------------------------------------------------------------
# Round-stuck builds, played for XP when the alternative is a nap
# ---------------------------------------------------------------------------
#
# retry.StaleCheck.split leaves a round-stuck build (the same death round on
# an unchanged build, or a long same-round record the replay does not call
# fixed) out of every list, choose_fallback's last step included. At 23:03
# on 2026-12-12 all twelve open non-CHIMPS medals with a build were round-
# stuck and the bot napped in 30-minute steps: an idle half hour earns
# nothing, a lost Impoppable or Half Cash game still earns its rounds' XP.
# Owner rules: never idle while a medal is open (2026-11-03, 2026-12-06);
# losses are fine while a fix is in progress (2026-11-12). So, only when
# nothing else is allowed, a round-stuck build is played for XP - each at
# most once per STUCK_XP_REST_H, so the same wall is not hit over and over
# while its fix is being written (the CHIMPS_WATCH cooldown is 6 h too).

STUCK_XP_REST_H = 6.0
STUCK_XP_LOSSES = 3        # its last this-many losses price its XP per minute


def loss_xp_per_minute(rows: Iterable[Mapping], mode: str, losses: int = STUCK_XP_LOSSES) -> float | None:
    """Base XP per minute of one build's last `losses` counted losses in
    `rows` (oldest first, all of one map/mode/strategy): the XP of rounds
    start..death round over the game's minutes. None without such a loss."""
    from .account import MODES, rounds_xp
    start = MODES[mode].start_round
    rates = []
    for r in reversed(list(rows)):
        if r.get("outcome") not in retry.LOSS_OUTCOMES or not retry.counts(r):
            continue
        try:
            rnd, minutes = int(r.get("round") or 0), float(r.get("minutes") or 0)
        except (TypeError, ValueError):
            continue
        if rnd >= start and minutes > 0:
            rates.append(rounds_xp(start, rnd) / minutes)
        if len(rates) == losses:
            break
    return sum(rates) / len(rates) if rates else None


def choose_stuck_xp(cands: Sequence[Any], rows: Iterable[Mapping], *, startable: Callable[[Any], bool],
                    now: float | None = None, rest_h: float = STUCK_XP_REST_H) -> FallbackChoice | None:
    """The round-stuck build to play for XP instead of napping, or None.

    cands: the stuck planner candidates (StaleCheck.stuck_cands). rows: the
    results rows (oldest first). startable(c): no non-loss bench, did not
    fail to start, loss bench past its retry wait (runner._playable_now).
    CHIMPS is left out (played only through CHIMPS_WATCH), and so is a
    build that played within `rest_h` hours. The best XP per minute of its
    own recent losses (loss_xp_per_minute) goes first."""
    now = time.time() if now is None else now
    rows = list(rows)
    best, best_rate = None, 0.0
    for c in cands:
        if c.mode == "chimps" or not getattr(c, "first", True) or not startable(c):
            continue
        mine = [r for r in rows if (r.get("map"), r.get("mode"), r.get("strategy")) == (c.map, c.mode, c.s.id)]
        last_t = max((float(r.get("t") or 0) for r in mine), default=0.0)
        if now - last_t < rest_h * 3600:
            continue
        rate = loss_xp_per_minute(mine, c.mode)
        if rate is not None and rate > best_rate:
            best, best_rate = c, rate
    if best is None:
        return None
    return FallbackChoice("stuck-xp", best, reason=f"every open medal is round-stuck or resting: {best.map}/"
                          f"{best.mode} with {best.s.id} for XP ({best_rate:,.0f} base XP/min on its losses, "
                          f"rested {rest_h:g} h) rather than napping")
