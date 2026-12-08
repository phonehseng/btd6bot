# The sandbox lab

BTD6's Sandbox gives unlimited cash, no medals and no risk (single-player,
nothing is recorded). The lab uses it as a test bench for what the damage
model (`btd6bot/dps_model.py`), the line-of-sight geometry (`mapgeom.py`,
`placement.py`) and the opening planner only guess. It is a bot-driven mode:
experiments are queued in a file, the bot runs them in the idle windows when
the planner has no medal game to play, and every result is stored with the
game version it was measured on.

Code: `btd6bot/sandbox_queue.py` (queue, state, results, idle hook, no game),
`btd6bot/sandbox.py` (the live side: guarded clicks, pixel helpers, the
session), `btd6bot/sandbox_procedures.py` (one procedure per experiment
kind), `btd6bot/sandbox_analysis.py` (results to calibration proposals),
`tools/sandbox_lab.py` (command line). Tests: `tests/test_sandbox_*_offline.py`.

## The four questions

1. Does Balance's hedge/tree ring really block a sniper's sight? The model
   gives the starter sniper 17% of the track; live pops say far more.
   (`sight` experiments.)
2. Pop rate per tower and upgrade against the model: skywardens (model about
   2x live), druids, snipers, heli pursuit and locked heli, carried towers on
   Geared, ninjas, alchemists. (`throughput` experiments.)
3. Valid-placement maps: which cells the game accepts or refuses, instead of
   learning them from failed live games (Ship Capture heli h2 at
   [0.254, 0.726] is refused). (`placement`.)
4. Round timing and the behaviour of an opening in rounds 6-39 without a
   one-life CHIMPS game. (`crossing`, `opening`.)

## How the Sandbox is entered (the menu flow)

All of it is existing, live-proven code; the lab only wraps it in a click
guard.

1. `Bot.to_main_menu()` (buttons only).
2. `Bot.open_map(map)`: the map carousel, the map's card.
3. Click the difficulty word (`easy`, `medium`, `hard`) at the middle of the
   mode-select screen (`menus.click_word(diff, dy=-0.09, region=(0, 0.3, 1, 0.7))`),
   wait for `mode_select`.
4. Click `sandbox` (`dy=-0.08`). A Sandbox that is still locked shows a
   padlock and ignores the click.
5. The mode screen fades out, a "SANDBOX MODE ... OK" popup appears: click
   `ok`. If any page shows an offer to buy (`menus.page_forbidden`) the entry
   is abandoned: nothing is ever bought.
6. The game screen is up when `Game.in_game()` is true; `tracklearn._wait_still`
   waits for the field to settle.

(`tracklearn._enter_sandbox`, used by `SandboxLab._enter`.) Leaving:
`tracklearn._leave` (pause menu, Home), then `Bot.to_main_menu()` if the main
menu is not up.

Which Sandbox is open depends on medals: `tracklearn.SANDBOX_UNLOCKED_BY` =
Easy after the Easy medal, Hard after Hard, Medium after Reverse
(`tracklearn.sandbox_difficulty(account, map)`). An experiment on a map with
no unlocked Sandbox is `blocked` and retried after a day. The difficulty
only changes the Sandbox's prices and bloon speed table; cash is about
$20,000,000 anyway.

## The Sandbox screen

The right-hand panel replaces the tower shop (1920x1200 reference, positions
as fractions of the window; `sandbox.SandboxLayout`, measured on
`logs/sandbox.jpg` and `logs/sandbox2.jpg` of 2026-10-21, and to be confirmed
by the first `probe_ui` run, whose stills go to `logs/sandbox_capture/`):

| Control | Position (x, y) |
| --- | --- |
| SET ROUND field / green send | (0.9026, 0.0992) / (0.9625, 0.0858) |
| SPACING field, COUNT field | (0.9609, 0.1517), (0.9609, 0.2025) |
| camo / regrow / fortified toggles | y 0.2625, x 0.8813 / 0.9255 / 0.9703 |
| bloon grid | columns x 0.8828, 0.9260, 0.9698; rows y 0.3375, 0.4067, 0.4750, 0.5442, 0.6125, 0.6833, 0.7525 |
| left buttons (x 0.8292) | reset damage y 0.5625, reset cooldowns 0.6417, destroy bloons 0.7225, destroy monkeys 0.8042, powers 0.9025 (never clicked) |
| speed | the bottom-right play button toggles 1x / 2x |

Grid order, row by row: test, moab_test, red / blue, green, yellow / pink,
white, black / purple, lead, zebra / rainbow, ceramic, moab / bfb, zomg, ddt /
bad. The send button of SET ROUND runs the game's `CheatSpawnRound`: it sets
the round, deletes all bloons and starts that round with its own groups and
timing. A grid click sends COUNT bloons SPACING apart and does not clear the
field. The lives text reads "999,99?" with the last digit hidden by the cash
icon, so leaks cannot be read from lives; the lab measures leaks through
cash and pop counters instead (below).

## Safety

* **Click whitelist** (`sandbox.ClickGuard`, `GuardedInput`): while on the
  Sandbox screen only the map, the panel's own controls, the open tower's
  upgrade panels, the speed button and the cancel button may be clicked. The
  button column's Powers button and the unlisted rest of the column are
  refused (they lie over the map, so they are denied explicitly:
  `side_strip`; tower spots are chosen outside it). During menu navigation
  (entering, leaving, recovering) any click is allowed except on a word the
  bot's menu code treats as forbidden (Store, prices, passwords), with a
  budget of 80 clicks per phase. Outside both phases nothing is clicked.
* **Keys**: digits, backspace, tower and hero hotkeys, the upgrade hotkeys.
  Esc is refused everywhere (the owner's standing rule). Dragging is
  refused; scrolling only in the menu phase.
* **Never**: Store / real money, Monkey Money, passwords, XP spending (upgrade
  tiers locked in Sandbox are left locked and flagged), the Powers button.
* **Abort**: any unrecognised screen raises `LabAbort`; the session's
  `finally` walks back to the main menu with on-screen buttons only. A
  `SANDBOX_LAB` file removed, a medal game becoming playable (checked every
  120 s during a run), or a run taking longer than est_minutes x 2.5 stop the
  lab the same way, and the entry goes back into the queue with its attempt
  refunded. The bot's own stop requests (`FocusLost`, `Aborted`) propagate.
* A stills log is kept in `logs/sandbox_capture/` (newest 400): one still
  per major step plus `notes.jsonl`; every abort leaves an `abort` still.

## How things are measured

* **Bloon presence** (`BloonPresence`): a baseline frame of the empty field,
  then new vivid pixels in the sent bloon's hue ranges (`data/bloons.json`),
  with the HUD, panel and speed button masked. A bloon is on the field when at
  least 30 such pixels (at 480 px wide) are new. Gives first-seen and
  last-seen times, so crossing times and stream lengths.
* **Pop count of a tower**: open the tower's panel and read its pop line
  (`popcount.read_pop_count`). Counts layers popped by that tower, adds up
  over runs, so a run's pops are the difference before and after. Whether
  the line is readable is learned by `probe_ui`.
* **Cash**: the HUD cash text. A round pays `cash_pop` for its pops and
  `cash_bonus` at its end (`data/rounds.json`); the share of the round popped
  is `(gain - bonus) / cash_pop` when Set Round pays the bonus
  (`UiState.round_bonus_paid`, learned by `probe_ui`).
* **Dense stream**: bloons spawned closer together than the tower's reload.
  A single-target tower with line of sight fires over the union of the
  bloons' spells in view, so `pops x reload = stream length + one bloon's
  spell`: `window_from_pops` turns pops into route length seen, with no
  timing detail needed.
* **Equivalent strength** (`ModelBench.equivalent_strength`): the model plays
  the same stream against the same towers; the strength factor at which its
  pops equal the live pops is found by bisection. 1.0 = the model is right;
  below 1 = the model is optimistic (skywardens: about 0.5); above 1 = the
  model is pessimistic (the starter sniper's sight). A stream that was all
  popped or all leaked only says "at least" or "at most"; the designed
  stream (`design_stream`) is picked so the model leaks 30-70%, and a
  saturated run is repeated 3x bigger or smaller (`max_runs`).
* **Opening cash limits**: Sandbox cash cannot be set, so an opening is
  emulated: `optimize_builds.replay_plan` gives the round every plan step is
  bought before under the economy model; the board in round r is exactly the
  steps with `bought[i] <= r`. They are placed from the $20M pile as the run
  goes, so the board grows as in a real game.

## The experiment catalogue, ranked by value

Order of the queue `data/sandbox/experiments.yaml` (lower priority runs
first; minutes are estimates for the idle hook's time budget).

0. **probe_ui_meadow** (12 min, once per game version). Learns the Sandbox
   screen and writes `data/sandbox/ui_state.json`: grid colours match
   (`grid_ok`), cash readable, the SPACING unit in seconds (two streams of 6
   reds at spacing 5 and 15: the duration difference over 5 gaps x 10 units),
   whether Set Round pays the end-of-round bonus (round 1, no towers), the
   pop line readable (a dart monkey at a model-legal spot), which tiers
   Sandbox leaves locked (dart 2, 4, 5 upgrades are tried, never paid with
   XP), pops rising with a stream, whether Reset Damage zeroes the pop line,
   hero placed and level read. Every other experiment waits for it
   (`needs`), and it runs again after a game update (the stamp changes).
1. **crossing_meadow** (14 min): seconds a lone red, blue, green, yellow,
   pink, ceramic and moab take to cross Monkey Meadow at 1x, and the
   last-exit time of rounds 6, 15 and 28, against the model's route length
   over speed (`crossing_seconds`, `round_last_exit`). Validates the model's
   bloon speeds and the presence watcher that every other run relies on.
   Measures: first-seen to last-seen per bloon; the round's last-seen time.
   Question 4.
2. **sight_balance_sniper** (12 min): a sniper at the CHIMPS build's global
   spot [0.045, 0.589], at the legal spot the model sees least from
   (`auto_blocked`), and at the one it sees most from (`control: auto`), each
   against a dense stream of 40 reds at spacing 6 (0.6 s at the measured
   unit), twice. Measures pops and the pop-count-over-time series, compared
   with the model (`equivalent_strength`, `live_over_control`, the live
   spell and stretch of route seen, `model_visible_share` with and without
   blockers). If the blocked spot pops like the control spot, the hedge/tree
   ring does not block sight and `mapgeom`'s blockers are over-cautious.
   Question 1.
3. **tp_sniper_meadow** (8 min): the baseline for the lab itself. A plain
   sniper in the open against the stream the model says it cannot quite pop.
   Live over model should be 1.0; if not, the stream, the reload or the pop
   counter is off and every other throughput number is suspect.
4. **tp_skywarden_balance** (10 min): one skywarden at the Balance opening's
   plan spot [0.505, 0.521]. The model rates skywardens about 2x the live
   pops; the equivalent strength is the calibration factor. Question 2.
5. **tp_druid_balance** (10 min): a druid 1-0-0 at [0.772, 0.453], the model's
   Hard Thorns and vine digests that CHIMPS openings rely on. Question 2.
6. **opening_anotherbrick_chimps** (20 min): the druid + dart opening that
   lost round 6 in 1-2 minutes (loss case 20261206_190033) although the model
   rated it 1.4-1.96. The board the economy affords at rounds 6, 7, 8, 9,
   10, 12, 15 against the game's own rounds with Set Round. Per round: leak
   share (cash first, pop counters second), seconds to clear, towers on the
   board, whether the board was complete, the model's margin. Compare
   `first_failed_round` with the model's. Question 4.
7. **placement_shipcapture_heli** (15 min): hover-probe a heli over a 0.03
   grid of Ship Capture (the same red-circle probe the bot's placer uses),
   then really click the listed spots and the cells where probe and model
   disagree (up to 40 clicks, each tower sold at once). Output: per cell
   `probe` and `click`; analysis lists `model_ok_game_refuses` and
   `model_blocked_game_accepts`, which become `MapModel.refuse/accept`
   proposals. Question 3.
8. **tp_heli_pursuit_meadow** (10 min): a heli 2-0-0 on Pursuit. The model
   leaves `PURSUIT_RATING` and `LOCKED_HELI_RATING` off "until measured"
   (`docs/backlog.md` 115b). Question 2.
9. **tp_ninja_alch_meadow** (10 min): ninja 2-0-0 with an alchemist 1-0-0
   beside it (the brew), stream sized by the model. Question 2.
10. **opening_ascent_chimps** (20 min): the druid + dart + ninja opening that
    lost round 8 on 2026-12-07.
11. **tp_ninja_geared_carried** (12 min): a ninja on a gear of Geared
    (`on_gear: true`): the model counts only the share of the time a carried
    tower covers the track.

Ideas for later entries (add with `queue add`): camo/regrow/fortified
streams for each detection tower (`camo: true` etc. in throughput), hero
levels at which a hero's pop rate steps (the hero's `hero_level` is read and
recorded), a tower's pops on a ceramic stream, MOAB-class streams
(`bloon: moab`) for the damage-per-second part of the model, ability timing
(sun avatar, Bloon Trap), round 40-100 behaviour of a late build (`opening`
with later `rounds`), placement of every kind on the maps whose geometry the
model is least sure of.

## The queue file and the idle hook

`data/sandbox/experiments.yaml`, one entry each:

```yaml
- id: sight_balance_sniper        # unique, file-name safe
  kind: sight                     # probe_ui | crossing | sight | throughput | opening | placement
  priority: 1                     # lower runs first
  needs: [probe_ui_meadow]        # ids that must be done
  est_minutes: 12                 # the idle hook starts it only if it fits the idle window
  max_attempts: 3
  why: >                          # the question; shown in the report
  params: {map: Balance, ...}     # per kind: sandbox_queue.KINDS (required and defaults)
```

Special parameter values: `at: auto` and `control: auto` pick a legal spot
near the track from the model's placement grid; `auto_blocked` the legal
spot the model sees least of the track from; `on_gear: true` for Geared;
`count: null` lets the model design the stream.
`python tools/sandbox_lab.py plan` shows what each entry resolves to without
touching the game.

State per entry is in `data/sandbox/state.json` (not committed): status
(queued, running, done, failed, blocked), attempts, last note, result file.
A `running` entry older than 3 h counts as queued (the bot died); a failed
entry waits 6 h; a blocked one a day; a finished `probe_ui` whose game version
is no longer current runs again.

**The idle hook** (`Bot.run`, in the branch where `next_plan()` is None, just
before `_idle`): `Bot._sandbox_lab_while_idle(nap)` calls
`sandbox_queue.run_idle(LabAdapter(bot), nap)`. Its rules, each a test:

* nothing happens unless the file `SANDBOX_LAB` exists in the project folder
  (the owner's switch; `tools/sandbox_lab.py enable` / `disable`);
* before every experiment and every 120 s inside one, the planner is asked
  whether a medal game is playable (`LabAdapter.medal_playable`); if so the
  lab does not start or stops at once;
* an experiment starts only if its est_minutes fit what is left of the idle
  window and it is `runnable` (its map's Sandbox unlocked, `probe_ui` done on
  this game version);
* a run is cut off at est_minutes x 2.5;
* afterwards the game is at the main menu and `Bot.run` plans again.

Results: `data/sandbox/results/<id>__<time>.json` with the game version stamp
(`version` from `globalgamemanagers`, the Steam build id, the game_data
bundle). Analysis only compares results with the same stamp.

## Analysis and proposals

`python tools/sandbox_lab.py analyse` (or `sandbox_analysis.analyse_all`)
asks the model the same questions and writes, per result, a report
`data/sandbox/reports/<id>.md`, and a proposal under
`data/sandbox/proposals/` when the live number is outside the noise band
(equivalent strength below 0.8 or above 1.25; crossing time off by more than
8%; an opening round the model rated safe that leaked; a cell the model and
the game disagree about). Proposals name the knob a person would turn
(`tower_efficiency` factor for dps_model, `sight` blockers for mapgeom,
`opening` rounds, `MapModel.refuse/accept` cells, `bloon_speed`). **Nothing
is applied automatically**; a developer session reads the proposal, checks
the report and changes the model with its own test.

## Commands

```
python tools/sandbox_lab.py list | catalogue | plan [id]
python tools/sandbox_lab.py enable | disable
python tools/sandbox_lab.py run <id> [--ignore-medals] [--force]
python tools/sandbox_lab.py analyse | report <id>
python tools/sandbox_lab.py queue add <kind> <id> [--priority N] [--needs a,b] [--minutes N] [--why TEXT] key=value ...
python tools/sandbox_lab.py reset <id>
python tools/sandbox_lab.py selftest
```

## Live checklist (first run)

Before: stop the bot process (`tools/bot_off.ps1`) or let it idle with
nothing to play; the game window open at the **main menu** (not in a game,
no popup), at 1920x1200 (16:10). The account needs the Easy medal of Monkey
Meadow (Sandbox unlock). Do not use the keyboard or mouse while it runs.

1. `python tools/sandbox_lab.py plan` (no game): every entry resolves.
2. `python tools/sandbox_lab.py enable`, then
   `python tools/sandbox_lab.py run probe_ui_meadow --ignore-medals`.
3. What the bot clicks: main menu buttons to the Monkey Meadow card, the
   difficulty word, `Sandbox`, `OK` on the intro; then on the Sandbox screen
   only: the SET ROUND field and send button, SPACING and COUNT fields, the
   red bloon button, the left buttons Destroy Bloons / Destroy Monkeys / Reset
   Damage, the speed button, a dart monkey and the hero on the map and their
   upgrade buttons; finally the pause menu, Home. It types digits only.
4. What to watch: the first stills in `logs/sandbox_capture/` (`probe_panel`
   shows the panel with the bloon grid; `probe_dart_placed`,
   `probe_after_reset`, `probe_hero`): are the clicks landing on the buttons
   the file names say? Does a stream of reds appear after a COUNT/SPACING
   send? Does the Powers button ever get clicked (it must not)? Is the pop
   line of the dart readable? The result file `data/sandbox/results/probe_ui_*.json`
   and `ui_state.json` list what was learned and `flags`.
5. How to abort: delete the `SANDBOX_LAB` file (stops between two steps and
   walks back to the main menu), or stop the process; the lab refuses Esc.
   If the game is left in a Sandbox, the pause button then Home gets back.
6. Then queue the rest by leaving `SANDBOX_LAB` in place while the bot idles,
   or run them one by one: `run crossing_meadow`, `run sight_balance_sniper`,
   and so on. After results: `analyse` and read `data/sandbox/reports/`.

If a layout constant is off (a click missed), fix `SandboxLayout` in
`btd6bot/sandbox.py` from the stills and run `probe_ui` again.

## Known unknowns (what probe_ui and the first runs settle)

* Whether the SPACING field's unit is 0.1 s (assumed until measured).
* Whether Set Round pays its end-of-round cash in Sandbox (affects the
  opening leak reading; the pop counters are the second source).
* Whether the tower panel's pop line is readable at all in Sandbox, and which
  tiers (4, 5) are locked there. Locked tiers are flagged and the result
  marks `board_complete: false`.
* The bloon-grid positions and the left-button order are measured from two
  stills; `grid_ok` and the stills confirm them.
* Hero level cannot be set in Sandbox as far as the lab knows; a hero runs at
  the level the game gives and the level is recorded with each run.

## Tower shop view

Placing a tower swaps the right panel for the tower shop (green UPGRADES button on top). The lab accepts both views (`panel_visible` / `tower_panel_visible`); every bloon-panel action calls `SandboxLab.bloon_view()`, which clicks the view button at the panel foot to switch back.
