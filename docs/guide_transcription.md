# Advanced-map CHIMPS guide transcriptions (2026-12-07)

The bot's searched CHIMPS openings rate about 0.7 in the damage model and lose
in rounds 6-14. The Beginner maps and Cracked were won by following a published
human guide step by step with `plan_first`. This file records the same work for
the 24 Advanced maps: which guide each build follows, what was changed and why,
how the replay rates it against the build the bot would otherwise use, and the
order in which to try them. (The Expert maps are in
`docs/guide_transcription_expert.md`.)

Every build is `strategies/maps/<map>_chimps_guide.yaml` with a dated header
(sources, patch, "Changes since:", ratings) and a machine-readable `guide:`
block. `tests/test_advanced_guides_offline.py` checks every file that has the
block: plan_first, header words, legal and never-refused pins, reach of pinned
damage towers, no locked or income tier, answers for every threat, the opening
rule, the replay's weak-round count, the offline threat simulation and
affordability by round 100. Run it with
`python tests/test_advanced_guides_offline.py [build ids]`.

## Game version and patch handling

The game is v57.x plus the 2026-12-04 update (`docs/update_2026-12-04.md`: glue
effects 11 s -> 9 s, Glue Strike $6,000, Skywarden and Supply Drop / Elite
Sniper shrapnel pierce 5 -> 3, Rosalia range 60 -> 50 and a cooldown rework,
Buccaneer grape shot lifespan, Mermonkey pierce aura gone, Spike Storm / Carpet
prices, Brickell mine nerf). Each guide's patch is in its build's header and
`guide.patch`; the tower changes since that patch that touch the build are in
`guide.changes_since`. Where a guide's tier was nerfed or became an income
tier, the build is adapted (the sniper 0-4-2 Supply Drop and druid 1-4-0 steps
are bought through, since CHIMPS skips income tiers) and the change is written
under "Adapted". Patch notes 54-57 could not be read in full on some maps
(wikis refuse automated fetches); those gaps are named in each header.

## Ratings, and how to read them

"Weak" = rounds of 6-100 the replay (`optimize_builds.replay_plan`, live sight,
status effects on) rates under 1.0. The damage model counts no hero and no
ability and under-rates map-wide towers (snipers, heli, ace, Elite Sniper,
Elite Defender, Prince of Darkness), so it pessimistically rates every
sniper-army guide (Cargo, Mesa, X Factor, Castle Revenge). It is an indicator;
the guide's own live record is the real evidence. "Before" is the build the
planner would use today for CHIMPS on that map (the existing
`<map>_chimps.yaml`; for maps without one, the Impoppable build replayed on
CHIMPS cash).

## Per map

| Map | Imp. won | Guide (author, patch, date) | Hero | Opening rule | Weak rounds 6-100, before -> guide | base_success | Pins to check live |
|---|---|---|---|---|---|---|---|
| Cornfield | yes | Tadomika "No Harvest", v56.x, 2026-09-26 (transcript order only) | Quincy | guide | 31 -> 24 (rounds 6-10 corrected 0.42-0.70 against 0.22-0.49) | 0.5 | hero |
| Off The Coast | yes | CurlyFrys, v53.x, ~2026-03 | Quincy | guide | 14 -> 13 (tie) | 0.1 (parked behind `offthecoast_chimps`) | hero |
| Ascent | yes | ApexZ, v56.0, 2026-08-05 (round list, no placements) | Rosalia | guide | 48 -> 23 | 0.5 | hero, sb1, ac1, v1 |
| Another Brick | yes | BlueCliff, ~v46.x, 2024-11-24 | Quincy | guide (lone hero R6) | 29 -> 49 | 0.5 | hero, d1, w1 |
| Cargo | yes | OneEyedDeacon, v49.3, 2025-08-19 | Sauda | guide | 5 (Impoppable build on CHIMPS cash) -> 46 | 0.5 | hero, boomerang, village, sniper cells |
| X Factor | yes | OneEyedDeacon, v54.1, 2026-04-14 (his v49.3 opening order) | Sauda | guide | 73 -> 74 | 0.5 | s1 |
| Underground | yes | eLeaf, v52.x-53.0, 2026-01-26 | Quincy | none (corrected 0.33) | 16 -> 55 | 0.1 (parked) | hero |
| Peninsula | no | 0Python BTD6, ~v52, 2025-12-19 | Brickell | guide | 38 -> 30 | 0.5 | d1, hero, bc1, sb3, bc2, sn1 |
| Dark Path | no | BTD6 BluePrint, v56.x, 2026-09-02 | Etienne | guide | 11 -> 45 | 0.5 | all spots (none named by the guide) |
| Mushroom Grotto | no | OneEyedDeacon, v54.0, 2026-04-11 | Sauda | guide | 37 -> 53 | 0.5 | mermonkeys, hero, village, alchemist, s3, glues |
| Sunset Gulch | no | OneEyedDeacon, v53.1, 2026-02-17 | Sauda | guide | 50 -> 56 | 0.5 | hero, s1, s2, v1, a1 |
| Pat's Pond | no | retrogaming fun, v50, 2025-09-14 | Churchill | guide | 37 -> 56 | 0.5 | every spot |
| Sunken Columns | no | OneEyedDeacon, v54.2, 2026-04-28 | Sauda | guide | 6 -> 58 | 0.5 | darts, hero/druid/glue, sniper block |
| Geared | no | G-Horizon, v53, 2025-11-19 | Psi | guide | n/a -> 57 | 0.5 | small-gear cluster, rim cells |
| Enchanted Glade | no | FroStee Mate, v47.0, 2025-02-04 | Sauda | guide | 38 -> 63 | 0.5 | all ten |
| Erosion | no | OneEyedDeacon, v50.0, 2025-09-03 | Psi | guide | 63 -> 63 | 0.5 | packed glacier cells |
| Last Resort | no | OneEyedDeacon, v49.3 | Quincy | guide (lone hero R6) | 47 -> 66 | 0.5 | all |
| Castle Revenge | no | OneEyedDeacon, v50.0, 2025-09-01 | Psi | guide | 25 -> 73 | 0.5 | darts, hero, snipers, village |
| Party Parade | no | OneEyedDeacon, v53.0, 2026-02-14 | Sauda | guide | 85 -> 79 | 0.5 | des2, hero, tack, villages |
| Mesa | no | OneEyedDeacon, v54.1, 2026-04-16 | Etienne | guide | 58 -> 82 | 0.5 | d1-d3, hero, plateau snipers |
| Ship Capture | no | Player Atlas, v57.0, page 2026-10-13 | Obyn | guide | 62 -> 82 | 0.5 | grate, spike targeting |
| Midnight Mansion | no | wellordering, v50-53, 2025-04-24 | Etienne | guide | n/a -> 90 | 0.5 | drawers ($250 each), t1/d1/dr1 cells, gl1 |
| High Finance | yes | none usable | - | - | - | - | - |
| Spillway | no | none usable | - | - | - | - | - |

Notes per map beyond the table (full headers are in each yaml):

- **Cornfield**: the guide's glue 0-2-3 is dropped because the free plot holds
  six towers including the hero. Rounds 92-100 are weak without it. Existing
  `cornfield_chimps` (BeatbloonsBob, ~v52-53) is not deleted.
- **Off The Coast**: CurlyFrys' v53 round list is about as well supported as
  the existing build's guide; kept as a parked second option. The druid 1-4-0
  (income) is dropped.
- **Ascent**: the guide's Rosalia ability presses are dropped; the ace 2-0-5
  lands about round 92 (guide R88) because her discount was reworked in 58.0.
  Existing build lost rounds 14 and 8 live.
- **Another Brick**: the model rates it worse because round 6 is Quincy alone
  ($583 of $650) and the model counts no hero. Lone heroes lost round 6 twice
  on Lost Crevasse and the existing druid + dart opening lost twice, so this is
  a learning game, not a safe one.
- **Cargo**: the guide's glue, engineer, two tacks and second alchemist are
  dropped (no legal cell reaches the route). Model rates it low because it
  hides the MOAB-only lane and counts no snipers properly.
- **X Factor**: the existing `xfactor_chimps` is the same guide; this file
  uses the same author's v49.3 opening order (dart + sniper on R6) and
  re-pinned spots: four of the old pins failed the executor's reach floor, so
  live they were never where the file said. `opening_rule.GUIDE` accepts both
  orders.
- **Underground**: eLeaf's Quincy + two darts + druid opening is not in
  `opening_rule.GUIDE` (the map is in GUIDE_LOST after the desperado opening
  lost round 10); parked, the existing build stays first.
- **Peninsula**: the bottom-bend plot holds one tower in the bot's model, so
  the guide's second dart, alchemist 3-2-0 and village 2-3-0 are dropped and
  a Cripple MOAB sniper (not in the guide) answers ZOMG/DDT/BAD. Mermonkey
  stays at its unlocked tier 4. 2026-12-04 nerfs hit Buccaneer and Brickell.
- **Dark Path**: the guide keeps the walls. Best margin of the three maps in
  its batch, but its spots are unnamed in the guide: all chosen offline.
- **Mushroom Grotto**: the five mushrooms are `clear` steps at R36; risk is
  the big centre mushroom, which opened no removal box in two Impoppable games.
- **Sunset Gulch**: a lone Sauda must hold rounds 6-8; Supply Drop tier skipped.
- **Pat's Pond**: the guide gave areas only; spots chosen by replay search.
  Its sibling opening (Underground's two desperados) lost live.
- **Sunken Columns**: its Impoppable build reached R98 live and rates far
  higher; the guide build is the CHIMPS alternative.
- **Geared**: the guide's dart and druid have no legal cell on the rotating
  gears and are dropped; an extra sniper answers the late blimps.
- **Enchanted Glade**: a Dart 0-0-4 was added after Icicle Impale for a DDT
  answer; pins hold both lanes by the pinner's lane rule.
- **Erosion**: all six phases covered; village, a2 and glue dropped.
- **Last Resort**: Quincy's "middle of the pole" spot is unplaceable in the
  model, so he stands at the lane's left end; the 50.0 Perma-Spike rework
  means the exit tower no longer behaves as the guide filmed. Its Smart
  targeting cannot be set.
- **Castle Revenge**: tacks t2 and t3 dropped (plan unaffordable by R100);
  every sniper has its own lane.
- **Party Parade**: all ability/target-swap steps dropped; two boomerangs
  replaced by sniper steps to give a counted blimp answer (140 steps).
- **Mesa**: Etienne with three darts and snipers; sniper 0-4-2 skipped, so
  the 2-0-5 comes about five rounds earlier than the guide.
- **Ship Capture**: Spike Factory set-target dropped (cannot aim); three
  readings of the page's wording are inferred, listed in the yaml header.
- **Midnight Mansion**: guide has video-only placements. Pins use the 63
  legal cells; the two $250 drawers must be bought before the second tack and
  the village and no earlier game bought one, so that is the main unknown. Two
  answer-only buys (a sniper for the DDT, tack 5-0-2 for the BAD) are not in
  the guide.

## No usable guide

- **High Finance** (Impoppable already won). The only written guide is a
  2023 video (v34.3, "updated for v44.1", YSHTM5sTkqU: Cyber Quincy, Pirate
  Lord boat, Inferno Ring tack, glue 0-5-2) that needs Hooks and Glue
  Strike/Storm timed to blimps from round 60, six or more patches old. 2025-26
  videos (Tadomika 2026-06-10, wellordering 2026-07-01, Mr. Moe 2026-08-02,
  Re-Bloonator 2025-11-10, sYnce Sauda + Ray of Doom v55.2 2026-07-15,
  CurlyFrys 2026-01-15, OED 2025-02-09) have no written steps. bloon.games'
  page is empty. Needs someone to watch one video and write the rounds down.
- **Spillway**. OneEyedDeacon's Psi v49.3 (KW-50Pa14jU) needs the barrel Ninja
  and abilities timed at R98/R100 plus an aimed Mortar 2-3-0; retrogaming
  fun's Etienne v49 (WVzGzQM5RPA) needs the barrel Ninja, Mermonkey 5-2-0
  (locked) and Mortar 0-0-4 (locked). Mortar bottom path is locked on the
  account. The map's centre barrel (0.43, 0.494) has no legal cell for ninja,
  dart or sniper in the bot's placement data, so a Spillway guide is blocked
  until that data is fixed.

## Order to try them

Rule: Impoppable already won first (the map's defence is proven, so a CHIMPS
loss is least likely to be a geometry problem), then fewest weak rounds, then
how well the guide is written and how current it is. Maps with an existing
build that already follows the same guide go after it.

1. Cornfield (24 weak, beats the existing build in rounds 6-60; try before `cornfield_chimps`)
2. Ascent (23 weak vs 48; existing build lost twice)
3. Cargo (guide opening, Impoppable won; low model rating is mostly model blindness)
4. X Factor (OED's v49.3 opening order; old pins were broken)
5. Another Brick (learning game: lone Quincy R6)
6. Off The Coast (after `offthecoast_chimps`, parked) and Underground (parked, after `underground_chimps`)
7. Peninsula (30 weak, better than its baseline)
8. Dark Path, Mushroom Grotto, Sunset Gulch, Pat's Pond, Sunken Columns
   (45-58 weak; OED guides for the last three are the best-written sources)
9. Geared, Enchanted Glade, Erosion, Last Resort, Castle Revenge
10. Party Parade, Mesa, Ship Capture, Midnight Mansion (79-90 weak; Mesa's guide is
    well written but sniper-army, so the model rates it blind)

All builds are UNTESTED: `base_success` 0.5 (parked alternatives 0.1), so they
play only through `NEXT` or `CHIMPS_WATCH`, never from the planner's own
ranking over a build that has won.
