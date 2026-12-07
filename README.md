# btd6bot

A screen-reading bot that plays **Bloons TD 6** (Steam, Windows) on its own: single-player standard maps only (no bosses, co-op, races or odysseys). The goal is the most **Hard-mode map wins per hour** while it runs unattended overnight. Along the way it levels a fresh account, unlocks towers and upgrades, and then works toward the remaining modes, including CHIMPS.

It only looks at the screen and sends mouse and keyboard input. It never reads or modifies game files or memory.

## Running

```
python bot.py run --hours 8     # play until time is up
python bot.py plan              # what would it play next, and why
python bot.py status            # account summary (level, towers, medals)
```

For unattended runs, the supervisor (`run_forever.ps1`) is installed as the Windows scheduled task **BTD6Bot**. It starts at logon, survives terminal restarts, restarts the bot if it exits and kills it if it hangs (watchdog). It never starts, raises or closes BTD6: keep the game open and in front; while it is closed or behind another window the bot pauses and waits for it. **Ctrl+Alt+F8**, or creating a file named `STOP` in the project folder, stops it for good.

```
powershell -ExecutionPolicy Bypass -File tools\install_task.ps1   # install and start
schtasks /run /tn BTD6Bot                                         # start
schtasks /end /tn BTD6Bot                                         # stop the supervisor
```

- Python 3.12 is installed at `%LOCALAPPDATA%\Programs\Python\Python312\python.exe`.
- The game must run fullscreen at 1920×1200. This is the calibrated layout; other 16:10 resolutions scale.
- **Ctrl+Alt+F8** (or a `STOP` file) stops the bot immediately; a `PAUSE` file parks it at the main menu between games.

## The HUD

`run_forever.ps1` starts the HUD (`tools/overlay.py`): a few small,
see-through "glass" widgets at the screen's edges, clear of the game's own
UI (pictures: `docs/hud/game.png`, `docs/hud/menu.png`). A status pill at the
top centre says where the bot is and what it is doing, with the newest log
lines faintly under it. In a game two cards along the bottom show the damage
model's margin for the coming rounds and the latest decision with its why,
what reinforce saves for and what the build wants next; faint ghost towers
mark where the build still wants towers. Under them a faint field layer
shows what the bot sees of the map: the ground it may place on (mint land,
blue water, red hatch where the game refused a tower before) and the bloon
paths with chevrons for their direction, this round's path brightest
(pictures: `docs/hud/field_bazaar.png`, `docs/hud/field_lastresort.png`,
`docs/hud/field_glacialtrail.png`). Between games two cards at the
right edge show the planner's pick with its runner-ups and the black-border
progress. It never takes focus, every click passes through to the game, and
screenshots and recordings leave it out. The STOP / GO / OFF buttons sit
right of the pill.

- A file named `HUD_BIG` (or `BTD6BOT_HUD=big`) brings back the full-screen
  HUD, `HUD_STRIP` (or `BTD6BOT_HUD=strip`) the old thin status strip; they
  take effect when the HUD starts. `HUD_NO_THOUGHTS` hides the log lines
  under the pill, `HUD_NO_FIELD` (or `BTD6BOT_HUD_FIELD=off`) the field
  layer (both checked twice a second, no restart).
- `python tools/hud_preview.py out.png --demo --view game` draws the HUD into
  an image offline (`--background` a game frame, `--hud big` the old one;
  `--map "Last Resort" --mode medium --round 15 --maps <folder of learned
  models>` puts the field layer of that map over the frame).

## Offline play

The bot plays only while the game itself is offline (a dummy account on a game
that cannot reach the internet). Before every game it checks the connections
owned by `BloonsTD6.exe`; if the game has any internet connection it parks at
the main menu, shows the reason in the status overlay and waits. It never
changes network or firewall settings itself.

Block only the game, so the rest of the PC (Steam, browser, etc.) keeps its
internet. In an **administrator** PowerShell:

```powershell
New-NetFirewallRule -DisplayName "BTD6 offline (bot)" -Direction Outbound -Action Block -Program "C:\Program Files (x86)\Steam\steamapps\common\BloonsTD6\BloonsTD6.exe"
```

Then restart the game (connections opened before the rule keep working until
the game closes). To undo: `Remove-NetFirewallRule -DisplayName "BTD6 offline (bot)"`.
For testing with an online game, create an empty file named `ALLOW_ONLINE` in
the project folder.

## Highlight videos

While the bot runs, `btd6bot/recorder.py` (started by the supervisor) records
the screen in 1-minute chunks and keeps the last 4 hours in
`~/.btd6bot_cache/recordings`. After each game, `btd6bot/highlights.py` cuts
the interesting moments out of them: the opening, tier 4/5 upgrades, leaks,
rounds 40/60/80/100 and the ending. Each clip gets a subtitle saying what
happened and the bot build it was running. Each day becomes one video,
`~/Videos/BTD6 Bot/BTD6 bot highlights YYYY-MM-DD.mp4`, with "What changed"
cards wherever the code changed between games, so it shows the bot improving.

**Full runs.** `btd6bot/timelapse.py` turns whole games into sped-up videos
(x4 to x24, aiming at about 6 minutes) with captions for towers placed, tier 3+
upgrades, leaks and milestone rounds:
`~/Videos/BTD6 Bot/Full runs/<date> <time> <map> <mode> (<outcome>) xN.mp4`.
Every CHIMPS game gets one, plus the first game of each other Hard-family mode
per day. To ask for a particular game, add its start time (`YYYY-MM-DD HH:MM`,
as in the bot log's `NEXT:` line) to `logs/fullrun_requests.txt`.

**Dev log.** `python tools/devlog.py [YYYY-MM-DD]` writes a voiceover script,
`docs/devlog/YYYY-MM-DD.md`, from the day's commits: what went wrong (the last
problem in the bot log before each fix), what changed (the commit message),
and the next game on the new code. It also builds
`~/Videos/BTD6 Bot/BTD6 bot devlog YYYY-MM-DD.mp4` with a title card and
before/after clips per commit. So write commit messages that say what was
wrong and why: they become the narration.

**Diagnostic pictures.** The dev log also shows the pictures in
`docs/devlog/media/`, listed with a time, topic and caption in
`docs/devlog/media.json`. Pictures about how the bot sees the map open the
video as a *progression arc* (motion heat maps, the Sandbox learner, geometry
from the game files, the height correction, placement, the latest loss), early
bad attempts included; every other picture is shown after the title card of
the next commit. The script gets the same pictures, captions as narration.
To add one from code, call
`btd6bot.devmedia.save(image_or_path, caption, topic)`: it shrinks the
picture to the video frame, stores it as a small JPEG (a short `.mp4` is
copied as it is) and records it, and it never raises. Topics named in
`ARC_STAGES` in `tools/devlog.py` join the arc; any other topic is shown with
its commit.

- Needs ffmpeg (not in the repo): unzip a BtbN Windows build into
  `~/.btd6bot_cache/tools/ffmpeg/`, or point `BTD6BOT_FFMPEG` at an `ffmpeg.exe`.
- A file named `NO_RECORD` in the project folder pauses recording.
- Rebuild by hand: `python -m btd6bot.highlights`, `python -m btd6bot.timelapse`.

## How it plays

| Piece | What it does |
|---|---|
| `screen.py` | Captures the game window with `PrintWindow`, so other windows on top don't matter. Focuses the game without sending any keystrokes. |
| `inputs.py` | Sends input only while BTD6 is the foreground window, and clicks only where the game owns the pixel. **Never sends Esc.** |
| `hud.py` | Reads cash, lives and round with recognition-only OCR (about 50 ms). |
| `gamefiles.py` | Reads every map's exact track, placement areas (land, water, unplaceable) and line-of-sight blockers straight from the game's own asset bundles, **read-only from copies** in `~/.btd6bot_cache` (the game files are never changed). Runs at start-up and picks up new or updated maps automatically; output goes to `data/map_geometry/`. Manual run: `python -m btd6bot.gamefiles`. |
| `mapgeom.py` | Turns that geometry into the bot's grids (track, progress from entrance to exit, where towers fit). With it, no learning or placement scan is needed. |
| `tracklearn.py` | Fallback for a map without geometry: learns the track in Sandbox (no towers, free) by watching bloons of known colours. |
| `scanner.py` | Fallback placement scan. Visits a map for the first time: holds a tower over a grid and checks whether the range circle turns red. The result is a placement map, and the thin blocked corridors reveal the track **before round 1**. |
| `maplearn.py` | Watches bloons move during defended rounds to learn the exact track and how far along it each point is. Scores tower spots by how much track they cover. Results are cached in `data/maps/`. |
| `game.py` | Places towers and verifies each placement (tower held, spot legal, cash dropped). Upgrades by clicking the tower and its path button. Upgrades still locked behind tower XP are unlocked from the in-game upgrade tree. Also handles targeting, selling and hero abilities. |
| `strategy.py` | Plays YAML build plans (`strategies/`). Plans use roles such as *dps*, *support*, *exit* or *far* instead of coordinates, so one plan works on every map. If lives drop, it panic-buys defense. The executor class is spread over `executor_*.py` mixins (`executor_decision.py` holds `tick`, the order in which the purchase layers run) and the tables it reads are in `strategy_tables.py`; `strategy.py` keeps validation, loading and the `Executor` class that joins the mixins (`docs/consolidation_plan.md`). |
| `match.py` | One game. It sets up a defense first (no round starts undefended), then keeps 2× speed with auto-start, traces the track, and handles level-ups and popups. A game paused by a popup is detected because the screen stops changing. The class is spread over `match_*.py` mixins (setup, rounds, holds, follow, report, spend, watch, end) and `match_support.py`; `match.py` keeps `__init__` and the play loop. |
| `menus.py` | Recognizes screens by OCR keywords. Never clicks purchase buttons or a Monkey Money continue. |
| `planner.py` / `account.py` | Picks the next medal (map and mode) and strategy: Hard first, then the Hard sub-modes up to CHIMPS, then Medium and Easy. Within that order it ranks by expected value per minute: XP, Monkey Money, new medals, unlocks, and win probability learned from past results. It only plays medals the account does not have yet, and only when the win chance clears the bar. When nothing like that is left, it waits instead of replaying. Tower XP counts extra for towers that still lack their paragon, most for the one closest to unlocking it, but only in games the planner is sure of (`python bot.py plan` lists them). |
| `runner.py` | The loop: main menu → plan → search map → difficulty → mode → play → record. |

## Rules it follows

- Never lose: overbuild rather than risk it, and never start a round with no towers.
- Never replay a map/mode that is already beaten: a replay pays about a fifth of the first-time Monkey Money and gives no medal or unlock. When every unlocked map/mode is beaten or not winnable yet, the bot waits. The one exception: an achievement build (`strategies/achievements`) may replay its own map/mode while the achievement scan shows that achievement in progress, after every first-time medal that clears its bar and before the last-resort games (planner tier "ACH", `docs/achievements.md`).
- Never spend Monkey Money on continues. Never click real-money or store buttons.
- Single-player only.

## Development

`tools/` holds small helpers that act on the live game:

- `act.py` clicks and keys.
- `ocr.py` dumps the text on screen.
- `shot.py` captures the screen.
- `test_match.py` takes over the game in progress.

`docs/screens/` holds reference captures of every screen the bot knows.
