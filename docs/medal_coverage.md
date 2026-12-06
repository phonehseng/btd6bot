# Medal coverage

Written by `tools/medal_coverage.py` on 2026-12-06 01:15 for account SFYOSHHYV (level 155). Regenerate it rather than editing it by hand.

**150 open single-player medals.** 106 have no credible build (the map does not open, no build fits, or only general builds that never won the medal). 6 (map, mode, build) combinations are stale: lost 2+ in a row on their current build and play code, so the bot will not play them again until one changes (btd6bot/retry.py).

| Blocker | Medals | Meaning |
|---|---:|---|
| map-wont-open | 14 | the bot cannot open the map (search finds no card) |
| no-build | 37 | no build fits this medal |
| general-only | 55 | no map build, and no fitting build has won any mode of this map |
| map-build-loses | 22 | the map's own build has lost here and never won |
| map-build-untried | 5 | the map's own build has not been played here yet |
| general-won-map | 14 | no map build; a fitting general build won another mode of this map, but none clears this mode's bar |
| locked | 3 | a build clears the bar, but the mode waits for another medal of the map |
| playable | 0 | the best build clears the mode's bar |

How to read a build: `id*` is the map's own build; `p` the planner's win chance against the mode's bar; `W-L` the record on this map/mode (logs/results.jsonl); `dies rN` the usual round of death of the last 10 losses; `model weakest rN (m)` the round the damage model rated lowest in the build's last game here, with its margin (under 1 = the model expected a leak); `STALE n` lost n in a row unchanged.

## Open medals by mode and blocker

| Mode | map-wont-open | no-build | general-only | map-build-loses | map-build-untried | general-won-map | locked | playable | total |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| easy | 1 |  |  |  |  |  |  |  | 1 |
| primary_only | 1 | 3 |  |  |  |  |  |  | 4 |
| deflation | 1 | 1 |  |  | 1 | 1 | 1 |  | 5 |
| medium | 1 |  |  |  |  |  |  |  | 1 |
| military_only | 1 |  |  |  |  |  |  |  | 1 |
| apopalypse | 1 | 4 |  | 1 |  |  |  |  | 6 |
| reverse | 1 |  |  |  |  |  |  |  | 1 |
| hard | 1 |  |  |  |  |  |  |  | 1 |
| magic_only | 1 | 13 |  |  |  |  |  |  | 14 |
| double_hp | 1 | 2 | 6 |  | 1 | 3 | 2 |  | 15 |
| half_cash | 1 | 3 | 12 |  |  | 1 |  |  | 17 |
| abr | 1 | 1 |  |  |  |  |  |  | 2 |
| impoppable | 1 | 5 | 12 | 12 |  |  |  |  | 30 |
| chimps | 1 | 5 | 25 | 9 | 3 | 9 |  |  | 52 |

## Needs a map build (no build fits, or only general builds that never won this map)

| Mode | Maps |
|---|---|
| abr | Tricky Tracks |
| apopalypse | Erosion, Geared, Sanctuary, Tricky Tracks |
| chimps | #Ouch, Bloody Puddles (locked), Cargo (locked), Castle Revenge (locked), Chutes (locked), Cornfield, Dark Dungeons (locked), Dark Path (locked), Enchanted Glade (locked), Erosion (locked), Flooded Valley (locked), Geared (locked), Glacial Trail (locked), Last Resort (locked), Mesa (locked), Midnight Mansion (locked), Muddy Puddles (locked), Mushroom Grotto (locked), Party Parade (locked), Pat's Pond (locked), Peninsula (locked), Quad (locked), Ravine, Sanctuary, Ship Capture (locked), Spillway (locked), Sunken Columns (locked), Sunset Gulch (locked), Tricky Tracks (locked), Workshop (locked) |
| deflation | Glacial Trail (locked) |
| double_hp | Dark Dungeons (locked), Flooded Valley (locked), Geared (locked), Glacial Trail (locked), Midnight Mansion (locked), Muddy Puddles (locked), Peninsula (locked), Tricky Tracks |
| half_cash | #Ouch, Bloody Puddles (locked), Dark Dungeons (locked), Erosion (locked), Flooded Valley (locked), Geared (locked), Glacial Trail (locked), Midnight Mansion (locked), Muddy Puddles (locked), Peninsula (locked), Ravine, Sunset Gulch (locked), Tricky Tracks (locked), Water Park (locked), Workshop (locked) |
| impoppable | Balance, Bloody Puddles, Cargo, Castle Revenge, Chutes, Dark Dungeons, Dark Path, Erosion, Flooded Valley, Geared, Glacial Trail, Last Resort, Mushroom Grotto, Party Parade, Ship Capture, Tricky Tracks (locked), Workshop |
| magic_only | Bloody Puddles, Dark Dungeons, Erosion, Flooded Valley, Geared, Glacial Trail, Last Resort, Midnight Mansion, Muddy Puddles, Peninsula, Sunset Gulch, Water Park, Workshop |
| primary_only | Flooded Valley, Geared, Glacial Trail |

## The map's own build loses (fix the build)

| Mode | Maps |
|---|---|
| apopalypse | Dark Dungeons |
| chimps | Bazaar, Haunted, Lost Crevasse, Luminous Cove, Polyphemus, Quiet Street, Rake, Spring Spring, Water Park |
| impoppable | Bloonarius Prime, Covered Garden, Enchanted Glade, Mesa, Midnight Mansion, Muddy Puddles, Pat's Pond, Peninsula, Quad, Spillway, Sunken Columns, Sunset Gulch |

## Maps the bot cannot open

Scrapyardderby: every open medal of these maps waits for the map to open. The search box is typed the name the map-select sweep read off the card, and the game's search finds nothing under it (bot.log: "open_map: no search result matching", the results panel reading "No Information to Display").

## Every open medal

| Blocker | Map | Cat | Mode | Bar | Record (all builds) | Builds (best first, top 3) | Notes |
|---|---|---|---|---:|---|---|---|
| map-wont-open | Scrapyardderby | int | abr | 0.80 | unplayed | solo_heli p=0.86 unplayed<br>double_hp_sniper_sun p=0.79 unplayed<br>solo_ace p=0.70 unplayed | locked: needs hard; last bench: failed to start; 3 more builds fit |
| map-wont-open | Scrapyardderby | int | apopalypse | 0.75 | unplayed | apopalypse_apache_spikes p=0.92 unplayed<br>solo_heli p=0.87 unplayed<br>apopalypse_ninja_sniper p=0.63 unplayed | locked: needs military_only; last bench: failed to start; 7 more builds fit |
| map-wont-open | Scrapyardderby | int | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.07 unplayed | locked: needs impoppable; one life; last bench: failed to start; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| map-wont-open | Scrapyardderby | int | deflation | 0.75 | unplayed | deflation_farm p=0.76 unplayed<br>solo_alchemist p=0.76 unplayed<br>solo_beast_handler p=0.76 unplayed | locked: needs primary_only; last bench: failed to start; 19 more builds fit |
| map-wont-open | Scrapyardderby | int | double_hp | 0.80 | unplayed | double_hp_sniper_sun p=0.98 unplayed<br>hard_ninja_alch_sun p=0.98 unplayed<br>solo_ace p=0.73 unplayed | locked: needs magic_only; last bench: failed to start; 1 more builds fit |
| map-wont-open | Scrapyardderby | int | easy | 0.75 | unplayed | military_heli_sniper p=0.98 unplayed<br>primary_glaive_dart p=0.98 unplayed<br>starter_tack_dart p=0.98 unplayed | benched (failed to start) until 12-06 02:05; 24 more builds fit |
| map-wont-open | Scrapyardderby | int | half_cash | 0.80 | unplayed | hard_ninja_alch_sun p=0.58 unplayed<br>obyn_druid_poplust p=0.11 unplayed | locked: needs double_hp; last bench: failed to start |
| map-wont-open | Scrapyardderby | int | hard | 0.80 | unplayed | double_hp_sniper_sun p=0.98 unplayed<br>hard_ninja_alch_sun p=0.98 unplayed<br>hard_sniper_elite p=0.98 unplayed | benched (failed to start) until 12-06 02:06; 15 more builds fit |
| map-wont-open | Scrapyardderby | int | impoppable | 0.80 | unplayed | chimps_ninja_sun p=0.67 unplayed | locked: needs abr; one life; last bench: failed to start |
| map-wont-open | Scrapyardderby | int | magic_only | 0.80 | unplayed | magic_obyn_ninja_wizard p=0.93 unplayed | locked: needs hard; last bench: failed to start |
| map-wont-open | Scrapyardderby | int | medium | 0.75 | unplayed | hard_ninja_alch_sniper p=0.98 unplayed<br>hard_ninja_alch_sun p=0.98 unplayed<br>primary_core p=0.89 unplayed | benched (failed to start) until 12-06 02:06; 32 more builds fit |
| map-wont-open | Scrapyardderby | int | military_only | 0.75 | unplayed | military_heli_sniper p=0.98 unplayed<br>solo_sniper p=0.95 unplayed<br>solo_ace p=0.69 unplayed | locked: needs medium; last bench: failed to start; 3 more builds fit |
| map-wont-open | Scrapyardderby | int | primary_only | 0.75 | unplayed | primary_core p=0.98 unplayed<br>primary_glaive_dart p=0.98 unplayed<br>starter_tack_dart p=0.98 unplayed | locked: needs easy; last bench: failed to start; 7 more builds fit |
| map-wont-open | Scrapyardderby | int | reverse | 0.75 | unplayed | military_heli_sniper p=0.98 unplayed<br>solo_ace p=0.80 unplayed<br>solo_dart p=0.79 unplayed | locked: needs medium; last bench: failed to start; 22 more builds fit |
| no-build | Bloody Puddles | exp | magic_only | 0.80 | 0-2 | - |  |
| no-build | Dark Dungeons | exp | magic_only | 0.80 | 0-2 | - |  |
| no-build | Flooded Valley | exp | chimps | 0.80 | unplayed | - | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| no-build | Flooded Valley | exp | impoppable | 0.80 | 0-3 | - | one life |
| no-build | Flooded Valley | exp | magic_only | 0.80 | 0-1 | - |  |
| no-build | Flooded Valley | exp | primary_only | 0.75 | 0-3 | - | opt_floodedvalley_primary_only not offered: model margin too thin (worst 0.06, unsafe rounds [10, 11, 12, 13, 14, 15, 16, 17, 18, 1... |
| no-build | Glacial Trail | exp | chimps | 0.80 | unplayed | - | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| no-build | Glacial Trail | exp | deflation | 0.75 | unplayed | - | locked: needs primary_only; opt_glacialtrail_deflation not offered: model margin too thin (worst 0.06, unsafe rounds [31, 32, 33, 34, 35, 36, 37, 38, 39, 4... |
| no-build | Glacial Trail | exp | double_hp | 0.80 | unplayed | - | locked: needs magic_only |
| no-build | Glacial Trail | exp | half_cash | 0.80 | unplayed | - | locked: needs double_hp |
| no-build | Glacial Trail | exp | impoppable | 0.80 | 0-1 | - | one life |
| no-build | Glacial Trail | exp | magic_only | 0.80 | 0-2 | - |  |
| no-build | Glacial Trail | exp | primary_only | 0.75 | 0-2 | - | opt_glacialtrail_primary_only not offered: model margin too thin (worst 0.06, unsafe rounds [18, 19, 20, 28, 29, 30, 38, 39, 40]) |
| no-build | Muddy Puddles | exp | magic_only | 0.80 | 0-2 | - |  |
| no-build | Sanctuary | exp | apopalypse | 0.75 | 0-3 | - |  |
| no-build | Tricky Tracks | exp | abr | 0.80 | 0-2 | - |  |
| no-build | Tricky Tracks | exp | apopalypse | 0.75 | 0-2 | - |  |
| no-build | Tricky Tracks | exp | chimps | 0.80 | unplayed | - | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| no-build | Tricky Tracks | exp | double_hp | 0.80 | 0-2 | - |  |
| no-build | Tricky Tracks | exp | half_cash | 0.80 | unplayed | - | locked: needs double_hp |
| no-build | Tricky Tracks | exp | impoppable | 0.80 | unplayed | - | locked: needs abr; one life |
| no-build | Workshop | exp | chimps | 0.80 | unplayed | - | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| no-build | Workshop | exp | impoppable | 0.80 | 0-4 | - | one life |
| no-build | Workshop | exp | magic_only | 0.80 | 0-2 | - |  |
| no-build | Erosion | adv | apopalypse | 0.75 | 0-3 | - |  |
| no-build | Erosion | adv | magic_only | 0.80 | 0-2 | - |  |
| no-build | Geared | adv | apopalypse | 0.75 | 0-1 | - |  |
| no-build | Geared | adv | chimps | 0.80 | unplayed | - | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| no-build | Geared | adv | half_cash | 0.80 | unplayed | - | locked: needs double_hp |
| no-build | Geared | adv | impoppable | 0.80 | unplayed | - | one life |
| no-build | Geared | adv | magic_only | 0.80 | unplayed | - |  |
| no-build | Geared | adv | primary_only | 0.75 | unplayed | - |  |
| no-build | Last Resort | adv | magic_only | 0.80 | 0-2 | - |  |
| no-build | Midnight Mansion | adv | magic_only | 0.80 | 0-1 | - |  |
| no-build | Peninsula | adv | magic_only | 0.80 | 0-2 | - |  |
| no-build | Sunset Gulch | adv | magic_only | 0.80 | 0-3 | - |  |
| no-build | Water Park | int | magic_only | 0.80 | 0-3 | - |  |
| general-only | #Ouch | exp | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.03 unplayed | one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | #Ouch | exp | half_cash | 0.80 | 0-40 | obyn_druid_poplust p=0.00 0-37 (best r63, dies r40, model weakest r24 (0.06), STALE 9x) | benched (defeat) until 12-06 12:18 |
| general-only | Bloody Puddles | exp | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.04 unplayed<br>chimps_sub_druid_water p=0.02 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Bloody Puddles | exp | half_cash | 0.80 | unplayed | hard_ninja_alch_sun p=0.33 unplayed<br>obyn_druid_poplust p=0.09 unplayed | locked: needs double_hp |
| general-only | Bloody Puddles | exp | impoppable | 0.80 | 0-19 | chimps_sub_druid_water p=0.03 0-15 (best r40, dies r37, model weakest r24 (0.06))<br>chimps_ninja_sun p=0.03 0-4 (best r15, dies r15, model weakest r15 (0.50)) | one life |
| general-only | Dark Dungeons | exp | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.04 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Dark Dungeons | exp | double_hp | 0.80 | unplayed | hard_ninja_alch_sun p=0.67 unplayed<br>solo_ace p=0.57 unplayed<br>hard_sniper_elite p=0.38 unplayed | locked: needs magic_only; 1 more builds fit |
| general-only | Dark Dungeons | exp | half_cash | 0.80 | unplayed | hard_ninja_alch_sun p=0.33 unplayed<br>obyn_druid_poplust p=0.09 unplayed | locked: needs double_hp |
| general-only | Dark Dungeons | exp | impoppable | 0.80 | 0-3 | chimps_ninja_sun p=0.01 0-3 (best r31, dies r6, model weakest r30 (0.06)) | one life |
| general-only | Flooded Valley | exp | double_hp | 0.80 | unplayed | hard_ninja_alch_sun p=0.21 unplayed<br>water_sub_alch p=0.18 unplayed<br>solo_ace p=0.17 unplayed | locked: needs magic_only; 2 more builds fit |
| general-only | Flooded Valley | exp | half_cash | 0.80 | unplayed | hard_ninja_alch_sun p=0.10 unplayed | locked: needs double_hp |
| general-only | Muddy Puddles | exp | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.04 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Muddy Puddles | exp | double_hp | 0.80 | unplayed | hard_ninja_alch_sun p=0.69 unplayed<br>water_sub_alch p=0.59 unplayed<br>solo_ace p=0.58 unplayed | locked: needs magic_only; 2 more builds fit |
| general-only | Muddy Puddles | exp | half_cash | 0.80 | unplayed | hard_ninja_alch_sun p=0.33 unplayed<br>obyn_druid_poplust p=0.09 unplayed | locked: needs double_hp |
| general-only | Quad | exp | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.04 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Ravine | exp | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.05 unplayed | one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Ravine | exp | half_cash | 0.80 | 0-40 | obyn_druid_poplust p=0.00 0-38 (best r30, dies r26, model weakest r24 (0.06), STALE 9x) | benched (defeat) until 12-06 12:13 |
| general-only | Sanctuary | exp | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.01 unplayed | one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Workshop | exp | half_cash | 0.80 | unplayed | hard_ninja_alch_sun p=0.23 unplayed<br>obyn_druid_poplust p=0.06 unplayed | locked: needs double_hp |
| general-only | Cargo | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.02 unplayed<br>chimps_sub_druid_water p=0.01 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Cargo | adv | impoppable | 0.80 | 0-25 | chimps_ninja_sun p=0.00 0-13 (best r98, dies r92, model weakest r95 (0.33))<br>chimps_sub_druid_water p=0.00 0-12 (best r99, dies r98, model weakest r63 (0.42)) | one life |
| general-only | Castle Revenge | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.02 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Castle Revenge | adv | impoppable | 0.80 | 0-10 | chimps_ninja_sun p=0.00 0-9 (best r98, dies r40, model weakest r36 (0.63), STALE 6x) | one life; benched (defeat) until 12-06 10:48 |
| general-only | Cornfield | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.03 unplayed | one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Dark Path | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.02 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Dark Path | adv | impoppable | 0.80 | 0-10 | chimps_ninja_sun p=0.00 0-10 (best r99, dies r76, model weakest r95 (0.16), STALE 7x) | one life; benched (defeat) until 12-06 12:53 |
| general-only | Enchanted Glade | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.02 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Erosion | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.02 unplayed<br>chimps_sub_druid_water p=0.01 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Erosion | adv | half_cash | 0.80 | unplayed | hard_ninja_alch_sun p=0.46 unplayed<br>obyn_druid_poplust p=0.09 unplayed | locked: needs double_hp |
| general-only | Erosion | adv | impoppable | 0.80 | 0-6 | chimps_ninja_sun p=0.01 0-5 (best r72, dies r40, model weakest r17 (0.06)) | one life |
| general-only | Geared | adv | double_hp | 0.80 | unplayed | solo_ace p=0.62 unplayed | locked: needs magic_only |
| general-only | Last Resort | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.02 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Last Resort | adv | impoppable | 0.80 | 0-26 | chimps_ninja_sun p=0.00 0-26 (best r28, dies r23, model weakest r15 (0.18)) | one life |
| general-only | Mesa | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.06 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Midnight Mansion | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.06 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Midnight Mansion | adv | double_hp | 0.80 | unplayed | double_hp_sniper_sun p=0.37 unplayed<br>hard_ninja_alch_sun p=0.37 unplayed<br>hard_sniper_elite p=0.26 unplayed | locked: needs magic_only; 1 more builds fit |
| general-only | Midnight Mansion | adv | half_cash | 0.80 | unplayed | hard_ninja_alch_sun p=0.31 unplayed<br>obyn_druid_poplust p=0.24 unplayed | locked: needs double_hp |
| general-only | Mushroom Grotto | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.05 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Mushroom Grotto | adv | impoppable | 0.80 | 0-3 | chimps_ninja_sun p=0.01 0-3 (best r93, dies r40, model weakest r9 (0.64)) | one life |
| general-only | Party Parade | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.06 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Party Parade | adv | impoppable | 0.80 | 0-3 | chimps_ninja_sun p=0.01 0-3 (best r75, dies r63, model weakest r9 (0.35)) | one life |
| general-only | Pat's Pond | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.06 unplayed<br>chimps_sub_druid_water p=0.03 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Peninsula | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.01 unplayed<br>chimps_sub_druid_water p=0.01 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Peninsula | adv | double_hp | 0.80 | unplayed | hard_ninja_alch_sun p=0.48 unplayed<br>double_hp_sniper_sun p=0.41 unplayed<br>solo_ace p=0.34 unplayed | locked: needs magic_only; 2 more builds fit |
| general-only | Peninsula | adv | half_cash | 0.80 | unplayed | hard_ninja_alch_sun p=0.23 unplayed<br>obyn_druid_poplust p=0.04 unplayed | locked: needs double_hp |
| general-only | Ship Capture | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.03 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Ship Capture | adv | impoppable | 0.80 | 0-3 | chimps_ninja_sun p=0.01 0-3 (best r40, dies r40, model weakest r34 (0.42)) | one life |
| general-only | Spillway | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.04 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Sunken Columns | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.04 unplayed<br>chimps_sub_druid_water p=0.02 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Sunset Gulch | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.02 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Sunset Gulch | adv | half_cash | 0.80 | unplayed | hard_ninja_alch_sun p=0.19 unplayed<br>obyn_druid_poplust p=0.08 unplayed | locked: needs double_hp |
| general-only | Balance | int | impoppable | 0.80 | 0-36 | chimps_ninja_sun p=0.00 0-36 (best r98, dies r94, model weakest r93 (0.22), STALE 9x) | one life; benched (defeat) until 12-06 12:05 |
| general-only | Chutes | int | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.06 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-only | Chutes | int | impoppable | 0.80 | 0-27 | chimps_ninja_sun p=0.00 0-27 (best r98, dies r98, model weakest r95 (0.19)) | one life |
| general-only | Water Park | int | half_cash | 0.80 | unplayed | hard_ninja_alch_sun p=0.58 unplayed<br>obyn_druid_poplust p=0.11 unplayed | locked: needs double_hp |
| map-build-loses | Dark Dungeons | exp | apopalypse | 0.75 | 0-45 | darkdungeons_apopalypse* p=0.01 0-38 (best r49, dies r47, model weakest r21 (1.66), STALE 9x) | benched (defeat) until 12-06 12:11 |
| map-build-loses | Muddy Puddles | exp | impoppable | 0.80 | 0-11 | muddypuddles_impoppable* p=0.10 0-3 (best r40, dies r40, model weakest r34 (0.30))<br>chimps_ninja_sun p=0.02 0-5 (best r76, dies r7, model weakest r13 (0.59)) | one life |
| map-build-loses | Quad | exp | impoppable | 0.80 | 0-6 | quad_impoppable* p=0.01 0-3 (best r63, dies r63, model weakest r28 (0.56))<br>chimps_ninja_sun p=0.01 0-3 (best r93, dies r93, model weakest r9 (0.35)) | one life |
| map-build-loses | Enchanted Glade | adv | impoppable | 0.80 | 0-8 | enchantedglade_impoppable* p=0.02 0-3 (best r98, dies r81, model weakest r45 (0.53))<br>chimps_ninja_sun p=0.01 0-5 (best r98, dies r63, model weakest r63 (0.31)) | one life |
| map-build-loses | Mesa | adv | impoppable | 0.80 | 0-6 | mesa_impoppable* p=0.01 0-3 (best r38, dies r28, model weakest r28 (0.06))<br>chimps_ninja_sun p=0.01 0-3 (best r78, dies r63, model weakest r28 (0.06)) | one life |
| map-build-loses | Midnight Mansion | adv | impoppable | 0.80 | 0-6 | midnightmansion_impoppable* p=0.01 0-3 (best r77, dies r63, model weakest r54 (0.06))<br>chimps_ninja_sun p=0.01 0-3 (best r72, dies r59, model weakest r47 (0.06)) | one life |
| map-build-loses | Pat's Pond | adv | impoppable | 0.80 | 0-9 | patspond_impoppable* p=0.03 0-4 (best r94, dies r91, model weakest r78 (0.51))<br>chimps_sub_druid_water p=0.02 0-3 (best r98, dies r90, model weakest r95 (0.37)) | one life |
| map-build-loses | Peninsula | adv | impoppable | 0.80 | 0-6 | peninsula_impoppable* p=0.01 0-3 (best r28, dies r28, model weakest r28 (0.06))<br>chimps_ninja_sun p=0.01 0-1 (best r95, dies r95, model weakest r95 (0.25))<br>chimps_sub_druid_water p=0.01 0-2 (best r95, dies r62, model weakest r95 (0.16)) | one life |
| map-build-loses | Spillway | adv | impoppable | 0.80 | 0-6 | spillway_impoppable* p=0.01 0-2 (best r98, dies r52, model weakest r7 (0.80))<br>chimps_ninja_sun p=0.01 0-4 (best r98, dies r60, model weakest r95 (0.20)) | one life |
| map-build-loses | Sunken Columns | adv | impoppable | 0.80 | 0-6 | sunkencolumns_impoppable* p=0.01 0-3 (best r6, dies r6)<br>chimps_ninja_sun p=0.01 0-2 (best r40, dies r40, model weakest r15 (0.29))<br>chimps_sub_druid_water p=0.01 0-1 (best r98, dies r98, model weakest r98 (0.41)) | one life |
| map-build-loses | Sunset Gulch | adv | impoppable | 0.80 | 0-8 | sunsetgulch_impoppable* p=0.01 0-4 (best r88, dies r61, model weakest r34 (0.46))<br>chimps_ninja_sun p=0.02 0-4 (best r94, dies r94, model weakest r83 (0.70)) | one life |
| map-build-loses | Bazaar | int | chimps | 0.80 | 0-7 | bazaar_chimps* p=0.02 0-7 (best r17, dies r9, model weakest r9 (0.22))<br>chimps_ninja_sun p=0.02 unplayed | one life; CHIMPS_WATCH: bazaar_chimps; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| map-build-loses | Bloonarius Prime | int | impoppable | 0.80 | 0-6 | bloonariusprime_impoppable* p=0.01 0-3 (best r94, dies r91, model weakest r63 (0.36))<br>chimps_ninja_sun p=0.01 0-3 (best r98, dies r98, model weakest r30 (0.28)) | one life |
| map-build-loses | Covered Garden | int | impoppable | 0.80 | 0-6 | coveredgarden_impoppable* p=0.01 0-3 (best r63, dies r63, model weakest r34 (0.55))<br>chimps_ninja_sun p=0.01 0-3 (best r93, dies r76, model weakest r34 (0.37)) | one life |
| map-build-loses | Haunted | int | chimps | 0.80 | 0-7 | haunted_chimps* p=0.09 0-7 (best r96, dies r93, model weakest r59 (0.66))<br>chimps_ninja_sun p=0.02 unplayed | one life; CHIMPS_WATCH: haunted_chimps; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| map-build-loses | Lost Crevasse | int | chimps | 0.80 | 0-13 | lostcrevasse_chimps_guide* p=0.09 0-5 (best r40, dies r6, model weakest r40 (0.55))<br>lostcrevasse_chimps* p=0.01 0-8 (best r95, dies r95, model weakest r83 (1.35))<br>chimps_ninja_sun p=0.02 unplayed | one life; CHIMPS_WATCH: lostcrevasse_chimps_guide; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| map-build-loses | Luminous Cove | int | chimps | 0.80 | 0-2 | luminouscove_chimps* p=0.09 0-2 (best r8, dies r8, model weakest r8 (2.48))<br>chimps_sub_druid_water p=0.02 unplayed<br>chimps_ninja_sun p=0.01 unplayed | one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| map-build-loses | Polyphemus | int | chimps | 0.80 | 0-3 | polyphemus_chimps* p=0.19 0-3 (best r93, dies r82, model weakest r92 (0.43))<br>chimps_ninja_sun p=0.02 unplayed | one life; CHIMPS_WATCH: polyphemus_chimps; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| map-build-loses | Quiet Street | int | chimps | 0.80 | 0-4 | quietstreet_chimps* p=0.09 0-4 (best r54, dies r50, model weakest r34 (0.77))<br>chimps_ninja_sun p=0.02 unplayed | one life; CHIMPS_WATCH: quietstreet_chimps; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| map-build-loses | Rake | int | chimps | 0.80 | 0-7 | rake_chimps_guide* p=0.09 0-4 (best r20, dies r15, model weakest r9 (0.81))<br>rake_chimps* p=0.01 0-3 (best r40, dies r7, model weakest r37 (0.34))<br>chimps_ninja_sun p=0.02 unplayed | one life; CHIMPS_WATCH: rake_chimps_guide; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| map-build-loses | Spring Spring | int | chimps | 0.80 | 0-16 | springspring_chimps_guide* p=0.09 0-4 (best r37, dies r31, model weakest r9 (0.92))<br>springspring_chimps* p=0.03 0-12 (best r99, dies r95, model weakest r95 (0.55))<br>chimps_ninja_sun p=0.02 unplayed | one life; CHIMPS_WATCH: springspring_chimps_guide; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| map-build-loses | Water Park | int | chimps | 0.80 | 0-6 | waterpark_chimps* p=0.09 0-6 (best r7, dies r7, model weakest r7 (1.48))<br>chimps_sub_druid_water p=0.03 unplayed<br>chimps_ninja_sun p=0.02 unplayed | one life; CHIMPS_WATCH: waterpark_chimps; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| map-build-untried | Flooded Valley | exp | deflation | 0.75 | unplayed | floodedvalley_deflation* p=0.69 unplayed<br>solo_buccaneer p=0.25 unplayed<br>solo_dartling p=0.15 unplayed | locked: needs primary_only; opt_floodedvalley_deflation not offered: the planner leaves it out on this account (a threat it does not answer with the unlocke...; 8 more builds fit |
| map-build-untried | Workshop | exp | double_hp | 0.80 | unplayed | workshop_double_hp* p=0.43 unplayed<br>hard_ninja_alch_sun p=0.47 unplayed<br>solo_ace p=0.40 unplayed | locked: needs magic_only; 1 more builds fit |
| map-build-untried | Balance | int | chimps | 0.80 | unplayed | balance_chimps* p=0.11 unplayed<br>chimps_ninja_sun p=0.02 unplayed | locked: needs impoppable; one life; CHIMPS_WATCH: balance_chimps; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| map-build-untried | Bloonarius Prime | int | chimps | 0.80 | unplayed | bloonariusprime_chimps* p=0.11 unplayed<br>chimps_ninja_sun p=0.05 unplayed | locked: needs impoppable; one life; CHIMPS_WATCH: bloonariusprime_chimps; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| map-build-untried | Covered Garden | int | chimps | 0.80 | unplayed | coveredgarden_chimps* p=0.11 unplayed<br>chimps_ninja_sun p=0.01 unplayed | locked: needs impoppable; one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-won-map | Bloody Puddles | exp | double_hp | 0.80 | unplayed | hard_ninja_alch_sun p=0.67 unplayed<br>solo_ace p=0.57 unplayed<br>water_sub_alch p=0.44 unplayed | locked: needs magic_only; 1 more builds fit |
| general-won-map | Dark Castle | exp | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.05 unplayed<br>chimps_sub_druid_water p=0.02 unplayed | one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-won-map | Infernal | exp | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.03 unplayed | one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-won-map | Another Brick | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.06 unplayed | one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-won-map | Ascent | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.06 unplayed | one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-won-map | High Finance | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.03 unplayed | one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-won-map | Last Resort | adv | deflation | 0.75 | 0-1 | solo_mortar p=0.55 unplayed<br>solo_heli p=0.49 unplayed<br>solo_dartling p=0.44 0-1 (best r55, dies r55, model weakest r54 (4.51)) | benched (solo_mortar rated 0.58, left 3x) until 12-09 03:27; 19 more builds fit |
| general-won-map | Last Resort | adv | double_hp | 0.80 | unplayed | double_hp_sniper_sun p=0.07 unplayed<br>hard_ninja_alch_sun p=0.07 unplayed<br>solo_ace p=0.06 unplayed | locked: needs magic_only; 1 more builds fit |
| general-won-map | Last Resort | adv | half_cash | 0.80 | unplayed | hard_ninja_alch_sun p=0.07 unplayed<br>obyn_druid_poplust p=0.05 unplayed | locked: needs double_hp |
| general-won-map | Off The Coast | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.06 unplayed<br>chimps_sub_druid_water p=0.03 unplayed | one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-won-map | Sunset Gulch | adv | double_hp | 0.80 | unplayed | hard_ninja_alch_sun p=0.40 unplayed<br>double_hp_sniper_sun p=0.29 unplayed<br>solo_ace p=0.24 unplayed | locked: needs magic_only; 1 more builds fit |
| general-won-map | Underground | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.05 unplayed | one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-won-map | X Factor | adv | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.06 unplayed | one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| general-won-map | Encrypted | int | chimps | 0.80 | unplayed | chimps_ninja_sun p=0.07 unplayed | one life; CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH |
| locked | Erosion | adv | double_hp | 0.80 | unplayed | hard_ninja_alch_sun p=0.97 unplayed<br>double_hp_sniper_sun p=0.85 unplayed<br>solo_ace p=0.69 unplayed | locked: needs magic_only; 2 more builds fit |
| locked | Geared | adv | deflation | 0.75 | unplayed | geared_deflation* p=0.78 unplayed<br>solo_dartling p=0.69 unplayed<br>solo_mortar p=0.64 unplayed | locked: needs primary_only; 6 more builds fit |
| locked | Water Park | int | double_hp | 0.80 | unplayed | hard_ninja_alch_sun p=0.98 unplayed<br>solo_ace p=0.73 unplayed<br>hard_sniper_elite p=0.55 unplayed | locked: needs magic_only; 1 more builds fit |
