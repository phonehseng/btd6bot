# Lost: Ascent chimps, round 8

status: new

- played 2026-12-07 01:14, 2.1 min, outcome defeat
- strategy: ascent_chimps; lives lost: 1
- game.log: the bot's log for the game (placements, upgrades, threats, leaks, the model's ratings)
- journal.jsonl: the game as data, one JSON event per line - placements, upgrades and sales with why, round snapshots with the model's margin, leaks with the round's bloon groups and the properties nothing popped, game_end with the cause of death (summaries: python tools/journal_report.py)
- journal's cause of death: idle_cash - round 8 started with $350 (cheapest recent purchase $215)
- last_minutes.mp4 (with game sound)
- frames/: 33 stills every 3 s over the last 90 s (end_*.jpg), 4 every 30 s over the game (game_*.jpg)

For the caretaker: find the root cause (game.log first, then the stills),
fix it in code or strategies with an offline test, write diagnosis.md here
(cause, evidence, fix and commit) and change the status above to handled.
