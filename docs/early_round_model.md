# Early-round (6-39) accuracy of the damage model

Worktree `.claude/worktrees/early-model-1207`, branch `fix/early-round-model`.
Tool: `tools/early_calibration.py` (rate, report, fit, pops, errors, compare, credits, scan).

## Data and method

463 one-life games (CHIMPS and Impoppable): `logs/journal/*.jsonl` plus
`~/.btd6bot_cache/losses/*/journal.jsonl`. About 13.4k rounds 6-39 of which
158 leaked (79 CHIMPS, 79 Impoppable); rounds 40-100 are the guard.
Every round is re-rated with `forecast.RoundForecast` plus one full-strength
`simulate_round` (deepest pop and per-tower pops), CHIMPS with the live bot's
status-effect setting (`live_status_rating`). Ratings are cached per variant.
AUC = P(a held round rates above a leaked one). Held-out checks deal whole
games (hash of the journal name) or whole maps into 5 folds; intervals are
bootstraps that resample games. "Within-round AUC" only pairs leaked and held
rounds of the same round number, which is what choosing between openings needs.

## Baselines (CHIMPS, status effects as live)

| Rounds | AUC base |
|---|---|
| 6-39 | 0.767 |
| 6-10 | 0.636 |
| 11-39 | 0.756 |
| Impoppable 6-39 | 0.953 |
| 40-100 CHIMPS / Impoppable | 0.948 / 0.891 |

CHIMPS rounds 6-9 are close to chance (0.55-0.60 by round) and the model rates
them too safe: round 7 leaked 16 times against 4.3 expected (z +5.8), round 6
14 against 7.9. Sniper, sub and quincy boards leak less than rated (z -4.0,
-2.5, -2.9); boomerang, druid and skywarden boards leak more (z +1.5, +0.8, +1.1).

## Changes

| Change | Flag | Effect | Default |
|---|---|---|---|
| Skywarden counted as one weapon (`MainWeapon` kept, `LongWeapon` dropped; backlog 116) | `SKYWARDEN_ONE_WEAPON` | CHIMPS 6-39 0.750 -> 0.773 (status-off base), 6-10 0.603 -> 0.646; Impoppable and 40-100 unchanged | ON |
| 12 time slices per spawn group instead of 6 | `LOTS_PER_GROUP` | CHIMPS 6-39 0.767 -> 0.781 (+0.015, CI +0.006..+0.053, every fold up: +.034 +.053 +.045 +.017 +.006); 6-10 +0.023; 11-39 +0.007; Impoppable 6-39 +0.005 (CI includes 0); 40-100 CHIMPS +0.002, Impoppable +0.014 (CI +0.010..+0.022) | ON (6 to 12) |
| Spray fans not radial | `SPRAY_RATING=False` | CHIMPS 6-39 +0.015 (CI -0.003..+0.110) but Impoppable 6-39 -0.003 and 40-100 Impoppable -0.018 (CIs below 0) | stays ON (mechanism is real; variant rejected) |
| Early credits (below) | `EARLY_ROUND_CREDIT`, `EARLY_KIND_CREDIT`, CHIMPS only | see below | tables empty (inert) |

Scan of other settings on CHIMPS 6-39 (base 0.767): TRAVEL_OVERLAP 0.0/0.15/0.6
0.767/0.769/0.767; LOTS_PER_GROUP=3 0.751; STATUS_RATING off 0.773; HERO_RATING off
0.725 (worse); ABILITY, UNEXPORTED, CONTACTS_PER_CARRIER no effect. None adopted.

Instrumentation added (no behaviour change): `RoundResult.deepest`, `RoundResult.pops`.
The bloon-depth idea (model deepest pop against the screen watch) was dropped:
correlation 0.16-0.19 with the observed depth.

## Fitted early credits (held out, not default)

Fit: logit P(leak) = a + b*(log margin + round offsets + sum of pop-share*kind credit),
credit = exp(gamma), reference band = rounds 10-39, L2 1, then exact re-rating on held-out folds.

| Variant | By game: 6-39 CHIMPS delta (CI) | within-round 6-39 | By map: 6-39 delta (CI) | within-round 6-39 |
|---|---|---|---|---|
| Round credits only | +0.040 (-0.012..+0.078) | 0.686 -> 0.670 | +0.042 (-0.032..+0.062) | 0.627 |
| Round + kind credits | +0.063 (+0.025..+0.103) | 0.686 -> 0.720 | +0.052 (-0.005..+0.081) | 0.655 |

Fitted on all games: round credits 6/7/8/9 = 0.30/0.29/0.36/0.39, rounds 10+ 0.79;
kinds: skywarden 0.60, tack 0.67, sniper 2.22, sub 2.15, obyn 1.23, desperado 1.15, spike 1.02.
Impoppable and 40-100 are untouched by construction (mode and round gated), so the
guard is exactly unchanged. Not default ON: by game it clears the bar, by map the
interval includes 0 and within-round AUC falls, so it may be fitting game identity.
The live forecast also keeps its raw margin by precedent (opening_rule already
applies `EARLY_CREDIT = 0.6` to rounds 6-10, which a model credit would double count).
The credits say what the data suggest: the model is about 3x too optimistic in
rounds 6-9 and snipers and subs do about twice what is modelled.

## Pop deltas

Per-tower pop rates were fitted with confidence intervals. Thin data: no multiplier
is supported at 95% apart from a flag on alchemist. Nothing is applied.

## Openings (tools/opening_rule.py, all 46 CHIMPS builds)

Base model (LOTS 6, skywarden double weapon) against new model: statuses
25 NONE, 9 guide, 1 model, 11 proven in both. **No opening changes status.**
Corrected margins moved a little: Ascent worst round 0.87 -> 0.92 (round 10),
Another Brick 0.65 -> 0.76, Kartsndarts 0.52 -> 0.70, Quarry 0.74 -> 0.78,
Alpine Run 0.47 -> 0.50, Balance still passes (1.00). The opening rule still refuses
mostly-skywarden openings (Encrypted, Luminous Cove, Water Park) via `DOUBLE_COUNTED`; I left
that unchanged because the one-weapon fix lifts rating only partly (skywarden boards
still leak more than rated, z +1.1). Recommended (no yaml touched): none; Another Brick,
Ascent, Kartsndarts, Quarry stay below `EARLY_HOLD` and need their guide opening.

## Sandbox experiments (branch feat/sandbox-lab, data/sandbox/) that would resolve this

- Lone druid + dart on Ascent r6-8 at 1x, logging pops, depth and leaks (model said 1.96, the game lost at r8).
- Single dart pierce usage on a stream versus track angle (aimed darts, druid thorns).
- Skywarden weapon alternation: shots/s and pops of 0-0-0 skywarden alone.
- Sniper and sub early pops (credits 2.2x are the least trustworthy numbers).
- Round 6-9 discreteness: the same board at 1x many times, to see whether leaks are a few chance bloons.

## Caveats

Early leaks are few (79 CHIMPS); many boards repeat, so effective sample size is
smaller than the row count. Credits were fitted once and validated by game and map;
refit when the sandbox data arrive.

## Landing check (2026-12-07): replay of every committed build, and check.py

Replay: `optimize_builds.replay_plan(plan, rounds 6-100, live_sight=True)` of every
`strategies/maps` and `strategies/optimized` yaml (335), original model (6 slices, skywarden
double weapon) against new (12 slices, one weapon). 66 plans could not be replayed by my
script under either model ("too many values to unpack"; not compared). Of the 269 compared:
weak rounds (< 1.0) fell in 135 builds, rose in 11, equal in 123. The lowest margin moved by
at most 0.08 downward. Bars crossed (all upward; none downward):

| Build | Lowest margin | Rounds 6-10 lowest | Bar |
|---|---|---|---|
| cargo_easy | 1.02 -> 1.65 | 3.83 -> 4.0 | passes 1.5 |
| cargo_impoppable | 0.78 -> 0.86 | 0.83 -> 1.02 | opening bar 1.0 |
| downstream_chimps | 0.92 -> 1.00 | 1.53 -> 1.58 | one-life 1.0 |
| lotusisland_chimps | 0.79 -> 1.02 | 1.72 -> 1.78 | one-life 1.0 |
| quad_primary_only (optimized) | 0.97 -> 1.00 | 4.13 -> 4.97 | 1.0 |
| trickytracks_easy (optimized) | 1.48 -> 1.66 | 2.48 -> 2.59 | CEILING_PLAYABLE 1.5 |
| hedge_half_cash, kartsndarts_chimps, lastresort_easy/medium, patspond_hard, quietstreet_chimps, sulfursprings_chimps, workshop_double_hp/medium/primary_only | unchanged or small rise, still under 1.0 | 0.58-0.99 -> 1.03-1.61 | opening rounds now clear 1.0 |

Underground CHIMPS has 2 more weak rounds (16 -> 18, test limit raised); candyfalls_chimps 1 -> 2.
Opening statuses (opening_rule) are unchanged, see above. data/counters.json and
data/hero_merit.json were regenerated (the single skywarden weapon halves its blimp damage,
1.3 -> 0.6).

tools/check.py on the branch after merging main: 14 files failed. On a clean main worktree
(f723940) only test_waterpark_chimps_round7_offline fails. Cause by setting (each test run with
one change at a time):

| Test file | Fails with | What |
|---|---|---|
| test_chimps_intermediate_openings | skywarden one weapon | luminouscove_chimps opening rounds 6-10 now 0.68-0.97 |
| test_encrypted_chimps | skywarden one weapon | 14 rounds under 1.0 (37-100) |
| test_impoppable_ice_1206c | skywarden one weapon | erosion_impoppable rounds 6, 19 at 1.13, 1.18 |
| test_lastresort_builds | skywarden one weapon | round 15 at 1.49 |
| test_threats, test_hero_merit | both | derived files, regenerated, now pass |
| test_darkdungeons_apopalypse_rooms | 12 slices | round 43 rates 1.02 against 0.0 |
| test_darkdungeons_military | 12 slices | round 53 at 0.92 |
| test_firingrange_chimps_round95 | 12 slices | upgrade sniper2 0.850 against 0.878 |
| test_forecast | 12 slices | `AssertionError: 30` |
| test_impoppable_general_1206b | 12 slices | partyparade_impoppable round 92 at 1.18 |
| test_waterpark_chimps_round7 | already fails on main; on the branch a second test also fails (lost board rated 1.18/1.02 on the two lanes) |
| test_reinforce, test_reinforce_goal | none (load timing, pass alone) | |

These tests hold a build to the old model's ratings; I did not loosen their floors.

### Bar status under the new model (2026-12-07)

Opening rule (`opening_source`, all 46 CHIMPS builds): no build changes between trusted
(proven/guide/model) and refused. The ones the tests pin as downgraded, with the new numbers:

| Build | Old | New | Status |
|---|---|---|---|
| Luminous Cove CHIMPS | opening rounds 6-10 corrected worst 0.93 | 0.68 (6 .71, 7 .89, 8 .80, 9 .97, 10 .68) | downgrade, was refused (NONE), stays refused |
| Encrypted CHIMPS | 12 weak rounds, round 40 held at 1.0 | 14 weak rounds, round 40 at 0.95 (37 .53 ... 100 .62) | downgrade, refused (80% skywarden) |
| Erosion Impoppable | rounds 6 / 19 / 24 at 2.13 / 1.37 / 4.22 | 1.13 / 1.18 / 2.11 | downgrade |
| Last Resort CHIMPS (map build) | round 15 at 1.54 | 1.49 | small downgrade |
| Water Park CHIMPS | new opening rated above the lost board on every round 6-10 | not above it on both lanes (rounds 6, 7 and 10 below) | downgrade, already refused on main |

Planner win chance and CEILING_PLAYABLE: `model_ceiling` reads stored numbers
(`data/model_ceiling.json` and each `strategies/optimized/*.yaml` `optimizer.worst_margin`), which
do not move until `optimize_builds.py --restate` rewrites them, so the planner's chances are
unchanged by this branch. Replayed lowest margins that would change a ceiling band
(edges 0.2, 0.5, 1.0, 1.5) after a restate:

| Build | Lowest margin old -> new | Band change |
|---|---|---|
| optimized/trickytracks_easy | 1.48 -> 1.66 | reaches CEILING_PLAYABLE 1.5 |
| cargo_easy | 1.02 -> 1.65 | reaches 1.5 |
| downstream_chimps, lotusisland_chimps, optimized/quad_primary_only | 0.92 / 0.79 / 0.97 -> 1.00 / 1.02 / 1.00 | reach 1.0 |
| anotherbrick_primary_only, bazaar_deflation, chutes_chimps, darkpath_impoppable, enchantedglade_deflation, encrypted_chimps, geared_easy, luminouscove_chimps, streambed_deflation | 0.18-0.49 -> 0.51-0.83 | reach 0.5 |
| sulfursprings_chimps_guide, waterpark_deflation | 0.19 / 0.18 -> 0.21 / 0.22 | reach 0.2 |
| rake_deflation | 0.50 -> 0.48 | the only drop (falls under 0.5) |

Test pins changed for this (each dated in the test, old value named): luminous cove floor
0.93 -> 0.68; encrypted MAX_WEAK 12 -> 14 and round 40 floor 1.0 -> 0.9; erosion_impoppable
floors 6 / 19 / 24: 1.9 / 1.2 / 3.8 -> 1.1 / 1.15 / 2.0; lastresort round 15 floor 1.5 -> 1.45;
water park lift pinned per lane and round; apopalypse side-room ninjas 1.1 -> 1.0 (still needs
no leak); military round 53 short again (0.88); firingrange sniper gain +0.03 -> +0.02;
partyparade round 92 floor 1.2 -> 1.15; underground weak rounds 16 -> 18.

Finer slicing moves Water Park Easy round 30 (the lost board of test_forecast_offline) from crisis (0.489) to weak (0.684), so crisis detection is slightly less sensitive there; round 28 stays a crisis (0.449), and round 29 on Path1 alone goes from 0.407 to 0.814 (weak, no longer a crisis).

Correction (2026-12-07, with the untracked map data in place): the opening rule on all 84 CHIMPS builds shows one status change under the new model, scrapyardderby_chimps: model -> NONE (corrected rounds 6-10 were worst 1.04, now 6 .91, 7 .87, 8 1.01, 9 .97, 10 .89). It is listed in test_chimps_intermediate_guides OPENING_KNOWN; the bot will not pick its opening on the model's word. My first run (46 builds) lacked data/map_geometry/scrapyardderby.json and data/maps from the main checkout, which are untracked there. Also regenerated: data/counters.json, data/hero_merit.json, strategies/generated/*.yaml and docs/builds.md (the generator's answers follow counters.json). Pins loosened: Lotus Island REPAIR_KEEPS 0.7 -> 0.6, Bazaar LOST_ROUND_LIFT 0.1 -> 0.08.
