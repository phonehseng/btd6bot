# Consolidation plan: one place for "what to buy next", and smaller files

Branch `refactor/consolidate` (worktree `.claude/worktrees/consolidate-1207`),
started 2026-12-07 from main `b25bdc0`. The rule of the whole branch: **zero
change in behaviour**. Every stage is a pure move (or a pure addition of
documentation and tests); `tools/golden_lock.py` proves it.

## 1. How a purchase is decided today

### 1.1 Who decides, in order

The bot buys in exactly two places, called from the match loop
(`match.Match._play_loop`, once per pass, about every 0.1-1 s):

```
Match._play_loop
 |  every pass:  Executor.tick(cash, round, lives_dropped)          [A]
 |  then, only if tick bought nothing, the cash is above the floor
 |  (Match.spend_floor) and the last buy was more than `patience` ago:
 |     Match._reinforce  -> reinforce.buy_best (damage-model pick)    [B]
 |     Executor.surplus  (spare cash on the biggest tower)            [C]
 |  then Play / fast-forward unless Match._hold_round / _hold_for_clear hold it
```

**[A] `Executor.tick`** is the plan. In this order, each step returning as soon
as it spends (or decides to hold) the cash:

| # | Layer | Code | What it does |
|---|-------|------|--------------|
| 1 | panic | `tick` + `_panic_grow`, `_panic_buys` | lives dropped this tick: the build's panic towers, `PANIC_MIN_BUYS` at once, more (cash/`PANIC_CASH_PER_BUY`, at most `PANIC_MAX_BUYS`) every other tick |
| 2 | threat answers | `_threat_tick` -> `due_threats`, `answer_threat` | a bloon signature the board cannot pop, due within `MAX_LEAD` rounds: buy its answer (beats every plan step); `_defer_far_answer` lets a nearer weak round go first; `_hold_for` keeps the cash (`saving_for_threat`, `held_cash`, `firm_hold`) |
| 3 | blimp check | `_threat_tick` -> `_ramp_due`, `_answer_ramp` | blimp damage short of `ramp_bar` before a blimp round: buy damage; the model may overrule it (`_ramp_yields_to_lost_round`, `_model_holds`); a `plan_first` build's own step may be the answer (`plan_hold`, `plan_hold_due`) |
| 4 | holds taken off the cash the plan may spend | `tick` | `held_cash` (far threat) and `reinforce_hold` (what reinforce saves for, set by Match from `Executor.save_goal`) are subtracted before the plan sees the cash |
| 5 | deferred steps | `tick` over `self.deferred` | plan steps set aside after refused spots, in their tower's order |
| 6 | click-budget reordering | `_quicker_step` | under continuous sends (Apopalypse) a later step that costs less clicking may go first |
| 7 | the plan | `tick` over `self.plan[self.idx:]` -> `try_step` | steps in order as cash allows; a waiting step ends the tick (`waiting`, `wait_cost`), except that a `plan_first` step that waited `LONG_WAIT_ROUNDS` for cash (`note_cash_wait`) lets a later step buy (`_long_wait_buys_behind`) |
| 8 | the fill | `tick` over `self.fill` | generic growth once the plan is done, unless `_fill_yields` (model rates a look-ahead round under 1.0) gives the cash to reinforce |
| 9 | idle blimp damage | `_idle_blimp_damage` | one-life modes only, plan and fill used up: blimp damage for the first short blimp round |

**[B] reinforce** (`reinforce.buy_best`, driven by `Match._reinforce`): while
the look-ahead is weak (`reinforce.WEAK_MARGIN`) the damage model rates every
affordable purchase and buys the best per dollar, or saves for one
(`save_goal`). It is held back by `Match._cash_held` (cash the executor saves
for a threat), by `Executor.plan_first` (see below) and by the plan's waiting
step (`reinforce.waiting_plan_step`, `plan_keeps_claim`).

**[C] `Executor.surplus`** is the last resort: next tier of the biggest tower,
else another copy of the main tower. It keeps off `saving_for_threat`, off
`plan_first` builds, off the plan's claim (`plan_claim`), and in a crisis or a
one-life weak look-ahead buys only what lifts the round being played
(`_lifts_now`).

### 1.2 What does *not* decide a purchase at run time

The task description lists `retry.py`, `planner.py` and `tools/opening_rule.py`
among the "decision layers". Reading the code, none of them buys anything:

* `planner.py` (3,164 lines): which **game** to play next (map, mode, build,
  hero) and which tower/upgrade/MK to unlock. It never runs during a game.
* `retry.py`: whether a (map, mode, build) is **played at all** (a build that
  lost `STREAK_LIMIT` games unchanged is stale). Its code hash,
  `PLAY_CODE_MODULES`, lists the files whose edit makes a build fresh again -
  this matters for any split (section 4.3).
* `tools/opening_rule.py`: an **offline gate** (tests) a CHIMPS build's first ten
  rounds must pass. It changes no live purchase, only which builds may exist.
* `plan_first` is not a layer but a **flag on the build** (`plan_first: true`)
  that seven places read (strategy.py 4, reinforce.py 2, match.py 1) and each turns into a different exception.

The real overlap is therefore inside [A], [B], [C] and the state they hand each
other.

### 1.3 The state the layers share (the "hold ledger")

The layers talk through attributes on the executor and the match, set in one
place and read in another. Nothing names them together:

| Attribute | Set by | Read by |
|-----------|--------|---------|
| `saving_for_threat` | `_hold_for` (threat/blimp holds all of the cash) | `Match._cash_held`, `surplus`, `tick` (cleared when the plan step is stuck) |
| `firm_hold` | `_hold_for` | `Match._cash_held` |
| `held_cash` | `_hold_for` (part of the cash, far threat) | `tick`, `surplus`, `reinforce` |
| `plan_hold_due` | `_threat_tick` | `plan_step_due_round`, `Match._plan_step_due_first` |
| `reinforce_hold` | `Match._reinforce_hold` from `save_goal` | `tick` (cash less the hold), `_waiting_line` |
| `reinforce_live` | `Match` loop | `_fill_yields` (offline replays leave it unset) |
| `save_goal` | `reinforce.buy_best` | `Match._reinforce_hold`, `hudstate` |
| `lookahead_weak` | `Match` before `surplus` | `plan_claim` |
| `wait_cost`, `wait_total`, `waiting` | `try_step`, `tick` | `Match` (saving/patience, the idle line), `hudstate` |
| `Match._weak_round`, `_saving_until`, `_crisis_hold` | `Match` | `Match` spend gating, `_reinforce_hold` |

### 1.4 Rules, owners, inputs

| Rule | Owner | Inputs |
|------|-------|--------|
| plan owns the bank (`plan_first`) | `Executor.plan_first` | build flag `plan_first`, `idx`, `plan`, `_only_free_steps_left` |
| ... except when a step cannot be paid before a crisis round | `Executor.plan_first_yields` + `Match._plan_lets_reinforce` | `lookahead_worst`, `YIELD_MARGIN` (= `forecast.CRISIS_MARGIN` 0.5), `YIELD_ROUNDS` 4 / 10, `YIELD_FLOOR` 0.12, bloonwatch depth `PLAN_YIELD_DEPTH` 0.9 |
| ... except blimp ramp gives the plan's turn away | `Executor._plan_first_gives_up_ramp` | ramp ratio, money, `_plan_step_out_of_reach` |
| answer due beats the plan | `Executor._threat_tick` | `due_threats`, `MAX_LEAD` 10, `FAR_ROUNDS` 2 |
| blimp damage ratio bar | `Executor.ramp_bar`, `_ramp_due` | `blimp_load`, `blimp_ratio`, `_ramp_lead` |
| model overrules blimp check | `Executor._model_holds`, `model_bar` | `dps_model` margin, `_held_round_weak` |
| fill yields to reinforce | `Executor._fill_yields` | `FILL_YIELD_MARGIN` 1.0, `reinforce_live` |
| reinforce on a weak look-ahead | `reinforce.buy_best` | `WEAK_MARGIN` 1.5, `TARGET_MARGIN` 2.0, `LOOKAHEAD` 10, `LOOK_BUDGET_S` |
| crisis (spend now) | `forecast` + `Match._in_crisis` | `CRISIS_MARGIN` 0.5 |
| surplus | `Executor.surplus` | `IDLE_SPEND_MIN_CASH` 800, `plan_claim`, `_lifts_now` |
| panic | `Executor.tick` | `PANIC_*` |
| opening gate (offline) | `tools/opening_rule.py` | `OPENING_END` 10, `pin_spots.buy_rounds` |
| stale build gate | `retry` | `STREAK_LIMIT` 2, `PLAY_CODE_MODULES` |
| next game | `planner.next_game` | account state, strategies |

### 1.5 Duplicated or contradictory logic found

Listed under "found, not fixed" in section 6; nothing is changed by this branch.

## 2. Target layout

Two goals: (a) the order of the layers in section 1.1 is written down **once**,
in the module that implements it, with a test that fails when the order
changes unannounced; (b) no file is a dumping ground.

`btd6bot/strategy.py` (8,754 lines) is one 7,300-line class. It is split
into **mixins** - every method keeps its source, its `self.` access and its
name; `Executor` inherits them all, so `Executor.<anything>` and `S.Executor`
resolve exactly as before. Modules are flat in `btd6bot/` (not a sub-package)
because `runner._code_stamp` globs `btd6bot/*.py` only (a sub-package would
silently stop the bot reloading when its code changes) and `retry.
PLAY_CODE_MODULES` / `runner.WEAK_VERDICT_MODULES` list files by name (section
4.3).

| New module | Mixin | Holds |
|------------|-------|-------|
| `strategy_tables.py` | - | the module-level tables and helpers the executor reads (`ANSWERS`, `MODE_RULES`, `rules`, ...; 721 lines) |
| `executor_permissions.py` | `PermissionsMixin` | what the build may use: hero/kind/step allowed, caps, income rules, `_allowed`, `_main_kind`, `defended` |
| `executor_refusals.py` | `RefusalsMixin` | spots the game refused, layers, blocks |
| `executor_cover.py` | `CoverMixin` | track coverage, lanes, tower cover, ids |
| `executor_spots.py` | `SpotsMixin` | `pick_spots`, widening, reserved cells, AT spots, `_resolve_targets` |
| `executor_spot_rules.py` | `SpotRulesMixin` | reach, legal cells, buff spots, probes, scarce ground |
| `executor_clock.py` | `ClockMixin` | rounds, panes, platforms, gears |
| `executor_steps.py` | `StepsMixin` | `try_step`, tiers, abilities, paragon, placing, hold failures |
| `executor_upkeep.py` | `UpkeepMixin` | selling, avoiding spots, rebuilding, lost ground |
| `executor_answers.py` | `AnswersMixin` | threat calendar, coverage, options, `answer_threat` |
| `executor_economy.py` | `EconomyMixin` | income, forecast, margins (`weak_now`, `lookahead_worst`) |
| `executor_blimp.py` | `BlimpMixin` | the blimp check: load, ratio, bar, ramp, model holds |
| `executor_holds.py` | `HoldsMixin` | far threats, `_hold_for`, `hold_round`, plan-step staleness |
| `executor_decision.py` | `DecisionMixin` | **`tick` and the order of the layers**, panic, `_threat_tick`, fill yields, idle blimp damage |
| `executor_plan_queue.py` | `PlanQueueMixin` | plan bundles, quicker step, set-aside steps |
| `executor_plan_first.py` | `PlanFirstMixin` | `plan_first`, `plan_first_yields`, `plan_claim`, `_lifts_now` |
| `executor_surplus.py` | `SurplusMixin` | `surplus`, given-up steps, `upgrade_choices`, crosspath caps |
| `executor_aim.py` | `AimMixin` | targeting modes, aim points, discounts |
| `executor_obstacles.py` | `ObstaclesMixin` | removable obstacles |

`strategy.py` keeps the module docstring, validation (`validate`, `readiness`,
`STEP_KEYS`), loading (`load_all`, `usable`, `hero_for`), `STRAT_DIR`/`ACH_DIR`
(tests patch these on the module) and `class Executor(...)` with `__init__`.

Later stages (only if the earlier ones are clean) apply the same approach to
the other big files; each is its own commit and may be left out:
`dps_model.py`, `planner.py`, `match.py` (`Match` mixins), `runner.py`,
`mapgeom.py`, `reinforce.py`.

## 3. Behaviour lock

`tools/golden_lock.py`, golden files in `tests/golden/` (captured on main
`b25bdc0` before any move):

* **structure**: for every function, method, class and constant of
  `btd6bot/`, the hash of its source text and of its syntax tree, and for every
  function the thing each global name it reads resolves to. Keyed by
  the module the code *belongs to* (a split module is still one), so a pure
  move changes nothing and a forgotten import, a moved constant or a
  shadowed method shows at once.
* **replay**: `optimize_builds.replay_plan` for every build in `strategies/`
  and each of its modes: every round's margin and the round each plan step is
  bought before (the purchase order).
* **sim**: `simulate_threats.simulate` - the real `Executor.tick` against a fake
  game - for every general build and a fixed sample of map builds on their own
  map's geometry: the purchases in order with the layer (`why` source) that
  made each, a hash of every tick's result (what it returned, the idle line,
  `wait_cost`, `saving_for_threat`, `held_cash`, `firm_hold`, `idx`).
* **planner**: `test_planner.simulate` over four seeds of 400 games: every pick.
* **tests**: `tools/check.py` (all `tests/test_*.py`).

## 4. Staged order, lowest risk first

Each stage is one commit. After each: `golden_lock.py compare structure`
(seconds), the tests of the touched area, and at the checkpoints the full
`compare` and `check.py`. A stage whose output differs is reverted and the
reason recorded in section 5.

1. Plan, lock, tools (this document, `golden_lock.py`, `move_members.py`, goldens). No code moves.
2. A test that pins the order of the layers in `tick` (`tests/test_buy_decision_order_offline.py`): an addition only.
3. `strategy_tables.py`: the module-level definitions the executor reads move to a leaf module; `strategy.py` re-exports them.
4. The executor mixins, one commit per module, smallest and most self-contained first: `obstacles`, `aim`, `surplus`, `plan_first`, `plan_queue`, `holds`, `blimp`, `answers`, `economy`, `decision`, `upkeep`, `steps`, `clock`, `spot_rules`, `spots`, `cover`, `refusals`, `permissions`.
5. `retry.PLAY_CODE_MODULES` and `runner.WEAK_VERDICT_MODULES` follow the new files (with a test that no split-off file is missing).
6. Optional, same method: other large files.
7. Full `compare`, full `check.py`, `git merge main`, trial merges of every open branch.

### 4.3 Things a move can silently break (and how each is covered)

* **The bot's reload stamp** (`runner._code_stamp`) globs `btd6bot/*.py`:
  modules stay flat in `btd6bot/`.
* **The retry code hash** (`retry.PLAY_CODE_MODULES`) and the damage-model hash
  (`runner.WEAK_VERDICT_MODULES`) list files by name: new play-code files are
  added, and a test fails when a split-off file is not listed. A side effect that cannot
  be avoided: the first run on the new layout sees a new code hash, so every
  stale build counts as fresh once - the same thing any edit of `strategy.py`
  does.
* **Tests that patch a module global** (`S.STEP_KEYS`, `S.STRAT_DIR`,
  `S.ACH_DIR`): those stay in `strategy.py` with the code that reads them.
* **Logger names**: the executor logs to `logging.getLogger("strategy")`; the mixins import that very logger.
* **Monkey-patched methods** on an instance or on `S.Executor` keep working (attribute lookup through the MRO).

## 5. Stage log

Every stage below was run by `tools/split_strategy.py all --commit` (one commit per
stage); after each, `golden_lock.py compare structure` said "identical" (the one
accepted difference is `retry.PLAY_CODE_MODULES`, see stage 21).

| Stage | Commit subject | strategy.py after |
|-------|----------------|-------------------|
| 0 | plan; lock, tools and goldens | 8,754 |
| 1 | `strategy_tables.py` (60 names, 721 lines) | 8,119 |
| 2-19 | one `executor_<group>.py` per mixin, in the order of the table in section 2 (obstacles, aim, surplus, plan_first, plan_queue, holds, blimp, economy, answers, decision, upkeep, steps, clock, spot_rules, spots, cover, refusals, permissions) | 963 |
| 20 | the `Executor(...)` bases one per line | 963 |
| 21 | `retry.PLAY_CODE_MODULES` also lists the split-off files (found by name); `tests/test_play_code_modules_offline.py` | 963 |

Match, by `tools/split_match.py all --commit` (match.py 2,526 -> 526 lines):

| Stage | Commit subject | match.py after |
|-------|----------------|----------------|
| M0 | `split_match` tool; lock and play-code hash know `match_*.py` | 2,526 |
| M1 | module-level classes and helpers to `match_support.py` (434 lines) | |
| M2-M9 | one `match_<group>.py` mixin per group: setup 301, rounds 156, holds 280, follow 188, report 184, spend 171, watch 138, end 304 | 526 |

`match.py` keeps `__init__`, `_make_watch`, `_exclude`, `play`, `_freeplay`, `_mark`,
`_take_slowest`, `_after_stall` and `_play_loop` (the loop whose layer order is pinned by
`tests/test_buy_decision_order_offline.py`).

### What the lock caught while building the tool (not committed code)

* **Order-dependent module-level code.** The first version of the tables stage moved
  only the definitions the executor reads. The lock showed `THREATS`, `MODE_RULES`
  and `CAMO_BACKUPS` with other values: strategy.py builds its tables step by step
  - a `try:` block that patches `_STD`/`_ABR` from `data/rounds.json`, `ANSWERS["zomg"] += ...`,
  calls made only for their effect (`_answers_from_game_model()`), `PANIC_KINDS += ...` -
  and the pieces left behind ran after `THREATS = sorted(...)` had been computed.
  The stage now moves the whole block between the imports and `validate`, in order,
  as one unit (statements with no name are moved by line: `@129`).
* **A comment-blank-line bug in the first cutter** (blank lines inserted inside
  multi-line statements): shown as changed source hashes of four untouched definitions.
* **Wall-clock dependence of the simulations.** Two captures of the *unchanged* code gave
  different purchases for `chimps_ninja_sun` and `chimps_sub_druid_water` Impoppable and
  `highfinance_medium` Reverse: the executor holds, pauses and look-ahead budgets are
  read from `time.time()` / `time.monotonic()` and a busy machine crosses them at other
  moments. The lock now plays the simulations on a fake clock (one millisecond a reading).

### Not split, and why

* `dps_model.py` (5,062): the module is configured by module-level switches
  (`STATUS_RATING`, `ABILITY_RATING`, `SPRAY_RATING`, `HERO_RATING`, ...) that 30+ tests
  and the runtime set and restore as `D.NAME = value`. A function moved to another file
  would keep reading its own copy of the switch, so the move is not pure. First turn the
  switches into one settings object (a behaviour-neutral but non-mechanical change, with
  every test that sets one), then split. `runner.WEAK_VERDICT_MODULES` lists the model's
  files by name and must follow the split.

## 6. Results

### 6.1 Evidence

* Structure lock: identical after every stage commit (source and AST hashes per
  logical module, global-name resolution of every function, class attributes). The only
  accepted difference is `retry.PLAY_CODE_MODULES`.
* Main moved three times while this was built. Each time the split was redone with the
  tools on the new main (recipe in 6.3), so the goldens in `tests/golden` are those of
  main `26743b0` (unsplit, plus the tools and `retry.py`).
* Behaviour lock on the final code: `replay` (488 build/mode pairs), `sim` (106
  games on the fake clock) and `planner` (4 seeds x 400 games) all report identical.
* The `ANSWERS` change of `chimps/guides-expert` (a `("druid", 3, 5)` answer for bfb,
  ddt and bad) was carried by hand into `strategy_tables.py`; the lock compares against
  goldens captured on that main, so it proves the carry.
* `tools/check.py` on the final branch: 353 steps pass, 10 fail. All 10 fail the same
  way on main `26743b0` when run alone (`test_alternating_openings_offline`,
  `test_blimp_tier5_offline`, `test_chimps_intermediate_guides_offline`,
  `test_expert_chimps_2_offline`, `test_map_hints_offline`,
  `test_muddypuddles_chimps_guide_offline`, `test_optimizer_tier5_offline`,
  `test_scrapyardderby_chimps_offline`, `test_threats_offline`,
  `test_waterpark_chimps_round7_offline`): guide/data states on main, not the split.
  One test of the earlier run (`test_spend_constraint_offline`) patched `strategy.log`
  and was fixed to patch the module that holds `_note_spend`; `test_apopalypse_apache_offline`
  failed once under machine load and passes alone.
* Determinism: two independent captures of the sim lock, in different checkouts of
  main, are byte-identical.
* After `git merge main` (sandbox lab: new `sandbox*.py`, 32 lines in `runner.py`)
  the structure golden was recaptured; the only differences were those main changes.
* Re-run recipe: on a scratch main that also contains `geared-carried-share` and
  `chimps/blimp-figures`, `tools/split_strategy.py all` then `tools/split_match.py all`
  ends in "identical structure" against a golden captured there.

### 6.2 Line counts

| File | Before | After |
|------|-------:|------:|
| `strategy.py` | 8,754 | 963 (+ `strategy_tables.py` 721, 18 `executor_*.py` of 135-798) |
| `match.py` | 2,526 | 526 (+ `match_support.py` 434, 8 `match_*.py` of 138-304) |
| `dps_model.py`, `planner.py`, `runner.py`, `mapgeom.py`, `reinforce.py` | 5,062 / 3,164 / 2,749 / 2,471 / 1,913 | unchanged (see "Not split, and why") |

### 6.3 Landing, and re-running on a newer main

Land this branch when no other branch is mid-merge into `strategy.py` or `match.py`.
Branches that merge cleanly into main but conflict with this one (their edits are in
code that moved): in `strategy.py` `chimps/blimp-figures`, `fix/blimp-ramp-plan-first`,
`geared-carried-share`, `imp-late-1206f`, `imp-openings-1206f`, `imp-ws-mesa-1206e`,
`imp-ws-mesa-1206f`; in `match.py` `fix/pop-read-gate`; in both `ct-1202-0117`.
`fix/model-trust`, `fix/chimps-opening`, `fix/model-calibration` and
`merge/model-calibration` conflict in `match.py` (and, as on main already, in
`dps_model.py`/`strategy.py`). Safest order: land those that are wanted first,
then re-run the recipe on the new main instead of resolving conflicts by hand:

1. merge the branches into main; 2. in a worktree of that main copy in `tools/`,
`retry.py`, the two new tests and `tests/golden`-related lock code from this branch;
3. `python tools/golden_lock.py capture structure`; 4. `python tools/split_strategy.py
all` and `python tools/split_match.py all` (each says "identical structure" or stops).

### 6.4 Found, not fixed

Nothing below was changed (behaviour must stay identical).

* Offline replays (`replay_plan`) leave `reinforce_live` unset, so `_fill_yields` never
  yields there; replay margins can differ from live play on builds where fill and
  reinforce compete.
* Purchases depend on the wall clock: executor holds, pauses and the reinforce look
  budget (`LOOK_BUDGET_S` 6.0 s, `time.monotonic()`) differ on a busy machine, so the
  same state can buy differently. The lock freezes the clock for this reason.
* The hold ledger (section 1.3) is a set of loose attributes set in one class and read in
  another, with no declaration; `getattr(self, "reinforce_live", False)` is the one
  guarded read. A small dataclass would make each hold visible and testable.
* `plan_first` is read in 7 places (section 1) instead of through one accessor.
* `YIELD_MARGIN` mirrors `forecast.CRISIS_MARGIN` by value, documented but not derived.
* Module-level switches in `dps_model.py` and tests that patch module globals
  (`STEP_KEYS`, `STRAT_DIR`, `ACH_DIR`) block further splitting (see above).
* `runner._code_stamp` and `retry.PLAY_CODE_MODULES` list files by hand or glob; a
  new module is invisible to the stale-build gate until added.
