# Pick policy: which game is worth its minutes

Code: `btd6bot/pick_policy.py`; wiring in `btd6bot/runner.py`
(`watched_chimps_pick`, `_watch_or_better`, `_idle_fallback`, `next_plan`),
`btd6bot/planner.py` (`_Cand.mph`, the last-resort order) and
`btd6bot/retry.py` (`rate_round(..., bought=)`, `replay_buys`,
`DeathRoundCheck.rating_at`). Tests: `tests/test_pick_policy_offline.py`,
`tests/test_pick_policy_runner_offline.py`. Simulation:
`tools/simulate_pick_policy.py`.

## The problem (2026-12-06 04:00 to 2026-12-07 01:30)

* 37 CHIMPS games, 2 won. The same map died at the same round again and
  again: Bazaar round 14 x4 (one build, `1957d731`), Lost Crevasse round 98
  x4, Water Park round 7 x3, Quiet Street round 40 x3, Haunted round 89-94
  x5.
* Two paths replayed them. The CHIMPS watch (`CHIMPS_WATCH`) played a line
  again whenever its text or build hash moved, whatever the edit was; builds
  are edited all day. And once a one-life build had lost twice on one version
  the "stale" fallback (`_best_xp_stale`) still played it "for its XP" - the
  Bazaar games above all share one build hash.
* At 01:23 the planner said "nothing to play: every winnable first-time
  medal is benched after a recent loss" and napped 30 minutes.

## 1. When may a one-life game be played again (`RetryJudge`)

Applies to every one-life game that lost (CHIMPS, Impoppable): the watch,
the planner's own picks and the stale fallback. `judge(map, mode, strategy)`
answers with a `Verdict` (allow, a code, one log line). In order:

1. No game on record, or the last one was won: **first-try**.
2. The damage model rates the death round under `DEATH_ROUND_BAR` (1.0) on
   the build now: **rating-low** (the older `DeathRoundCheck` rule).
3. The build is the one that lost (same build hash):
   * the planner's own one free second try (`allow_unchanged_once`, from
     `retry.STREAK_LIMIT`): **second-try**;
   * else only if the watch line was edited ("# rev N", a code-only fix) and
     the map has rested `REV_COOLDOWN_H` (3 h): **line-edit**; otherwise
     **unchanged** / **cooldown**.
4. The build changed. The version that lost is read from its snapshot
   (`logs/build_snapshots/<build hash>.json`, written when a game is picked,
   seeded for builds whose last game was on exactly their current build).
   Both versions are rated at the death round with the current model
   (`replay_plan`, one model for both):
   * the rating must be **strictly better** than on the lost version:
     else **rating-not-better**;
   * the diff of the two versions (`diff_builds`: plan steps added or
     removed - an edited or moved step is both - and changed settings such as
     hero, starter, fill, answers; `planner`, `notes`, `source` and the
     bot-ready flags are ignored) must touch something **bought at or before
     the death round** - the round of each changed step comes from the same
     replay (`replay_plan(bought=)`); a changed setting always counts - or the
     rating must have risen by `MATERIAL_RISE` (0.25) anyway: else **no-touch**;
   * the map must have rested `WATCH_COOLDOWN_H` (6 h) since its last game of
     any build, unless the death round's rating rose by `MATERIAL_RISE`:
     else **cooldown**;
   * a lost version that was not kept (games before this change) cannot be
     diffed: the bar and the cooldown decide (**unknown-baseline**).
   * allowed: **fix**.

The watch records a version as tried unless the verdict is **cooldown**: a
fix that has to wait comes back when the rest is over. `watched_chimps_pick`
also takes `peek=True`: the version is recorded (`commit_watch`) only when
the game is really played, because a watched game now competes with the
planner's (below).

Play code changes still do not retry a watch line (owner, 2026-12-06): only
the build or the line does, and then only through the rules above.

Constants (all in `pick_policy.py`, with the reasons next to them):
`WATCH_COOLDOWN_H = 6`, `REV_COOLDOWN_H = 3`, `MATERIAL_RISE = 0.25`.

## 2. Expected medals per hour (`medals_per_hour`)

    mph = 60 * p * value / (p * T_win + (1 - p) * T_loss)

* `p` is the planner's win chance for the build on its current version
  (the record counts only games on that version).
* `value` is the medal: 1, plus `UNLOCK_CREDIT` (0.25) for each unearned,
  still locked mode the win unlocks (an Impoppable win opens the map's
  CHIMPS), plus `BLACK_BORDER_BONUS` (0.5) when it is the map's last medal.
  An achievement replay has no medal; its achievement points are turned into
  medals with the planner's own black-border weight (`w_bb / 14`).
* `T_loss` is what a loss costs: the planner's `fail_minutes`; for a watched
  CHIMPS line the mean of the build's last three losses (a round-7 death
  costs one minute, not 70 % of a 25 minute game).

`rank_games` sets `mph` on every candidate (the number is in the pick's
notes and in `top by medals/h:` in the log). It orders the last-resort
games (multi-life before one-life as before, then mph, then the old
surest-first) and arbitrates the watch: a changed CHIMPS_WATCH game the
judge allows is played unless a playable game has more medals per hour
(`_watch_or_better`). Impoppable fixes on open maps therefore outrank a
CHIMPS retry of equal win chance and length; a CHIMPS attempt right after a
real fix still goes first when nothing offers more. The tier order of
`rank_games` (the owner's order, black borders by map category) is not
changed.

## 3. The idle fallback (`choose_fallback`, `Bot._idle_fallback`)

When the normal order, the stale fallback and the watch have nothing, the
bot no longer naps. In order:

1. **Easier medals not yet won** (multi-life modes, best mph first) whose
   build has no loss in a row on its current version (so a recent-loss bench
   does not apply to a build that changed) and is not benched for an error.
2. **Achievement runs** (tier ACH: the wanted, in-progress plans the planner
   already allows to replay a beaten map) on a changed version.
3. **One-life games whose build changed** (the judge allows them).
4. **The sandbox queue**, `data/sandbox/queue.json`, if the file exists (read
   only; a list or `{"queue": [...]}` of objects with `map`, `mode` and an
   optional `strategy`, `status` queued or pending). An entry is played as a
   normal game through `_pick_from_line` (never a beaten map/mode); one that
   cannot be is logged and skipped.
5. **Idle work** and a nap: Monkey Knowledge is brought forward to the next
   loop and tower XP is spent on the best candidate's build, the same unlock a
   game does before it starts.

Never in this list: CHIMPS (only the watch plays it), a replay of a beaten
map/mode other than an achievement plan, a continue paid with Monkey Money.

## Simulation: the last 200 games

`python tools/simulate_pick_policy.py --last 200` (results: see the end of
this file; method: the tool's docstring). Each one-life game is judged
against the games that really came before it, the build being the strategy
file as it stood on main when the game started (git, first-parent history),
and "watch" or "planner" by the `NEXT: [OWNER] ... CHIMPS_WATCH` lines of the
bot log.

SIMULATION_RESULTS
