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

1. No game on record for this build: a **first attempt** (CHIMPS only,
   `FIRST_ATTEMPT_MODES`). It is allowed when
   * its opening is **live-proven** (`tools/opening_rule.opening_source` says
     "proven"), whatever the model says; or
   * the build's own replay rates each of the first `OPENING_ROUNDS` (10)
     rounds (CHIMPS 6-15) at `DEATH_ROUND_BAR` (1.0) or more - checked round
     by round, stopping at the first weak one, ratings cached per build
     version; or
   * its opening is the **guide's** and every one of those rounds rates
     `GUIDE_FLOOR` (0.3) or more. The opening rule trusts a guide opening
     over the bar (the model rated live-held rounds as low as 0.34), so the
     bar is not applied to it, but a round under 0.3 is not noise: X Factor's
     guide opening rated 0.18 at round 6 and died there (2026-12-06);
     Sanctuary (0.06) and Ravine (0.15) rate lower still.
     **Since 2026-12-13 `GUIDE_FLOOR` equals `DEATH_ROUND_BAR` (1.0)**, so a
     guide opening gets no special trust any more. That morning 13 untested
     guide first attempts were played, and 11 died in rounds 6-15. They were
     rated 0.35-1.03, no worse than the two that held (0.55, 0.71). The
     builds adapt the guides, dropping towers the model has no cell for, so
     the opening the bot plays is not the guide's.
   Otherwise **opening-low**. A round the replay cannot rate (a general build
   without spots) does not count against a build; a model-only opening source
   is not trusted. Impoppable first attempts are not checked: on the
   last 200 games the same check refused 14 of them, 2 of which won and 9
   reached round 90 or more. The watch still plays a line once per build
   version: an **opening-low** verdict records the version as tried like any
   refusal, so it comes back when the build changes.
   If the last game was won: **first-try**, no check.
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
games (multi-life before one-life as before, then win chance - the
owner's surest-first rule - with mph only as the tie-break) and arbitrates the watch: a changed CHIMPS_WATCH game the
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
4. **Idle work, then the Sandbox lab.** With nothing allowed, `next_plan`
   returns None and `run()` does the idle work (Monkey Knowledge brought
   forward, tower XP spent on the best candidate's build, the unlock a game
   does before it starts) and then hands the window to the Sandbox lab
   (`_sandbox_lab_while_idle`, `btd6bot/sandbox_queue.run_idle`; its queue is
   `data/sandbox/experiments.yaml`, switched on by the `SANDBOX_LAB` file).
   The lab polls `next_plan()` every couple of minutes, so `next_plan` itself
   clicks nothing: the idle work is in `run()`, not in the fallback. A
   fallback game is "a medal game playable" for the lab, which then steps
   aside.

Never in this list: CHIMPS (only the watch plays it), a replay of a beaten
map/mode other than an achievement plan, a continue paid with Monkey Money.

## Simulation: the last 200 games

`python tools/simulate_pick_policy.py --last 200` (results: see the end of
this file; method: the tool's docstring). Each one-life game is judged
against the games that really came before it, the build being the strategy
file as it stood on main when the game started (git, first-parent history),
and "watch" or "planner" by the `NEXT: [OWNER] ... CHIMPS_WATCH` lines of the
bot log.

Result (2026-12-07, `--last 200`). Caveats: each game is judged against the real history before it, not a counterfactual one; "delayed" games are not lost wins, the line comes back after the rest; the two delayed wins (Polyphemus, Spring Spring) are the cost of the cooldown.

```
Window: 200 games, 60.1 h played (12-03 21:26 to 12-07 01:16; a game counts at most 120 min).
One-life games (CHIMPS, Impoppable): 129 (3158 min); wins among them: 6.
Refused for good (until the build changes): 71 games, 2149 min = 35.8 h (60% of the window); 14 of them CHIMPS_WATCH picks; wins among them: 0.
Delayed by the rest of the map (the watch line comes back later): 16 games, 282 min; wins among them: 2
   Polyphemus chimps won (Polyphemus chimps polyphemus_chimps lost round 93; line edited but the map played 0.5 h ago (rests 3 h))
   Spring Spring chimps won (Spring Spring chimps springspring_chimps lost round 37; line edited but the map played 1.8 h ago (rests 3 h))

By verdict:
  unchanged           50 games   1856 min  0 won
  first-try           17 games    400 min  3 won
  cooldown            16 games    282 min  2 won
  rating-low          12 games     52 min  0 won
  fix                  8 games    122 min  0 won
  line-edit            7 games     63 min  0 won
  no-touch             6 games    190 min  0 won
  no-file              5 games     17 min  0 won
  second-try           3 games    123 min  1 won
  rating-not-better    3 games     50 min  0 won
  unknown-baseline     2 games      1 min  0 won

Refused or delayed attempts by map (the repeated deaths):
  Balance impoppable: 15 (rounds 78,76,95,76,95,94,94,95,76,92,95,78,76,92,94; [('unchanged', 15)])
  Chutes impoppable: 7 (rounds 98,40,63,98,63,95,97; [('unchanged', 7)])
  Bloody Puddles impoppable: 7 (rounds 37,37,37,37,15,40,63; [('unchanged', 6), ('rating-not-better', 1)])
  Last Resort impoppable: 6 (rounds 8,23,23,23,15,23; [('unchanged', 6)])
  Cargo impoppable: 6 (rounds 98,78,93,92,93,98; [('unchanged', 6)])
  Bazaar chimps: 6 (rounds 9,9,14,14,14,14; [('rating-low', 6)])
  Dark Path impoppable: 6 (rounds 40,99,95,98,94,95; [('unchanged', 5), ('no-touch', 1)])
  Castle Revenge impoppable: 6 (rounds 96,40,75,93,95,98; [('unchanged', 5), ('no-touch', 1)])
  Haunted chimps: 6 (rounds 92,92,89,92,91,94; [('cooldown', 5), ('rating-not-better', 1)])
  Lost Crevasse chimps: 5 (rounds 40,40,98,98,98; [('cooldown', 3), ('rating-low', 2)])
  Rake chimps: 3 (rounds 15,15,22; [('rating-low', 2), ('cooldown', 1)])
  Quiet Street chimps: 3 (rounds 49,40,40; [('cooldown', 2), ('rating-low', 1)])
  Spring Spring chimps: 2 (rounds 27,100; [('rating-not-better', 1), ('cooldown', 1)])
  Water Park chimps: 2 (rounds 7,7; [('cooldown', 2)])
  X Factor impoppable: 1 (rounds 98; [('no-touch', 1)])
  Party Parade impoppable: 1 (rounds 78; [('no-touch', 1)])
  Sunken Columns impoppable: 1 (rounds 98; [('no-touch', 1)])
  Peninsula impoppable: 1 (rounds 40; [('no-touch', 1)])
  Underground chimps: 1 (rounds 8; [('rating-low', 1)])
  Polyphemus chimps: 1 (rounds 100; [('cooldown', 1)])
  Encrypted chimps: 1 (rounds 7; [('cooldown', 1)])

Allowed one-life games that still lost: 38 (572 min)

The 12 longest refused games:
  12-05 01:58 Chutes impoppable r97 120 min [unchanged] Chutes impoppable chimps_ninja_sun lost round 95; the build is the one that lost, nothing edited
  12-04 15:45 Balance impoppable r94 78 min [unchanged] Balance impoppable chimps_ninja_sun lost round 95; the build is the one that lost, nothing edited
  12-04 12:36 Balance impoppable r95 77 min [unchanged] Balance impoppable chimps_ninja_sun lost round 76; the build is the one that lost, nothing edited
  12-05 04:44 Balance impoppable r94 76 min [unchanged] Balance impoppable chimps_ninja_sun lost round 94; the build is the one that lost, nothing edited
  12-04 07:17 Balance impoppable r95 75 min [unchanged] Balance impoppable chimps_ninja_sun lost round 76; the build is the one that lost, nothing edited
  12-06 00:05 Balance impoppable r94 75 min [unchanged] Balance impoppable chimps_ninja_sun lost round 92; the build is the one that lost, nothing edited
  12-05 06:59 Balance impoppable r95 71 min [unchanged] Balance impoppable chimps_ninja_sun lost round 94; the build is the one that lost, nothing edited
  12-05 21:05 Balance impoppable r92 68 min [unchanged] Balance impoppable chimps_ninja_sun lost round 76; the build is the one that lost, nothing edited
  12-05 13:53 Balance impoppable r95 68 min [unchanged] Balance impoppable chimps_ninja_sun lost round 92; the build is the one that lost, nothing edited
  12-05 11:13 Balance impoppable r92 64 min [unchanged] Balance impoppable chimps_ninja_sun lost round 76; the build is the one that lost, nothing edited
  12-06 02:57 Castle Revenge impoppable r98 60 min [unchanged] Castle Revenge impoppable chimps_ninja_sun lost round 95; the build is the one that lost, nothing edited
  12-05 10:07 Castle Revenge impoppable r96 56 min [no-touch] Castle Revenge impoppable chimps_ninja_sun lost round 40; the edit (no change) touches no step bought by round 40

Idle naps in the window: 2 (60 min).

What the freed minutes would buy (the planner's ranking now, each medal once):
  Dark Dungeons/apopalypse/darkdungeons_apopalypse p=0.63 5.61 medals/h (LAST)
  Flooded Valley/impoppable/floodedvalley_impoppable p=0.66 2.45 medals/h (LAST)
  Muddy Puddles/impoppable/muddypuddles_impoppable p=0.66 2.45 medals/h (LAST)
  Bloody Puddles/impoppable/bloodypuddles_impoppable p=0.66 2.44 medals/h (LAST)
  Bloody Puddles/impoppable/chimps_sub_druid_water p=0.58 2.21 medals/h (LAST)
  Geared/impoppable/geared_impoppable p=0.47 1.85 medals/h (LAST)
  Ravine/half_cash/ravine_half_cash p=0.34 1.53 medals/h (LAST)
  Muddy Puddles/impoppable/chimps_ninja_sun p=0.17 0.74 medals/h (LAST)
  freed 35.8 h = the best 30 distinct games once each (479 min): 5.2 expected medals (win chances are the planner's, so as good as they are)
  idle fallback with every one-life game stopped: easy - easier medal not yet won: Dark Dungeons/apopalypse with darkdungeons_apopalypse p=0.63, 5.61 medals/h

Since 2026-12-06 04:00, one-life: 64 games (5 won, 962 min); refused for good 13 (128 min, 0 won), delayed 16 (282 min, 2 won), played 35 (552 min, 3 won).
Since 2026-12-06 04:00, CHIMPS: 45 games (2 won, 494 min); refused for good 10 (59 min, 0 won), delayed 16 (282 min, 2 won), played 19 (153 min, 0 won).
```


### First attempts (opening check), same 200 games

Rerun with the opening check: the numbers above do not move (71 refused for
good, 16 delayed, 17 first tries allowed, 0 refused as opening-low). With the
check also on Impoppable, 14 more first attempts would have been refused (349
min, 2 won - Cargo and Balance, 9 reached round 90 or more), which is why it
is CHIMPS only. The one blind CHIMPS first attempt in the window, X Factor
(2026-12-06 19:03, round 6, 0.3 min), cannot be judged by the tool (its
build is not found in the first-parent history, verdict "no-file"); judged by
hand on the build it played (`b495cf4`): guide opening, rounds 6-15 rated
0.18 0.47 0.39 0.47 0.48 0.59 0.54 0.46 0.38 0.24, so round 6 is under
`GUIDE_FLOOR` and the attempt is refused (**opening-low**). The same check
over every `*_chimps` build now on main (worst rating of rounds 6-15):
live-proven openings are always allowed; Bazaar, Chutes, Infernal,
Cornfield, Covered Garden, Dark Castle, Bloonarius Prime and Off The Coast
(guide, 0.32-0.63) are allowed; X Factor 0.24, Ravine 0.15 and Sanctuary 0.06
(guide) are refused; of the builds with no trusted opening, only those whose
ten rounds all reach 1.0 (Balance, Candy Falls, Downstream, Encrypted, Frozen
Over, Haunted, Lost Crevasse, Lotus Island, Luminous Cove, Parkpath,
Underground, Water Park) are allowed - the rest wait for a build change.
