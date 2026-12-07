# Expert maps: human guides transcribed into builds (2026-12-07)

Branch `chimps/guides-expert`. The owner's aim: CHIMPS black borders on every
Expert map, from proven human strategies instead of searched openings. This
page says, per map, what was found, what was transcribed, how the offline
checks rate it, the risk, and the order to try the builds. The sources of the
2026-11-12 survey are in `docs/chimps_map_guides.md` ("Expert maps"); this
page re-checked them on 2026-12-07 and adds what changed since.

## Scope

The repo's tier table (`btd6bot/account.py`, `_EXPERT`) holds 13 Expert maps:
Muddy Puddles, #Ouch, Dark Castle, Quad, Workshop, Bloody Puddles, Infernal,
Flooded Valley, Ravine, Sanctuary, Dark Dungeons, Glacial Trail, Tricky Tracks.
The other maps named in the brief belong to other tiers in the repo's own
table, so they are not here: Scrapyard Derby and Moon Landing (Intermediate;
Moon Landing already has `moonlanding_chimps_guide.yaml`, Scrapyard Derby has
its own branch `chimps/scrapyard-derby`), Midnight Mansion and Sunken Columns
(Advanced, branch `chimps/guides-advanced`).

Medals (data/accounts/SFYOSHHYV.json, 2026-12-07): Impoppable is won on
#Ouch, Dark Castle, Infernal, Ravine and Sanctuary, so their CHIMPS is open
now. Muddy Puddles, Quad, Workshop, Bloody Puddles, Flooded Valley, Dark
Dungeons, Glacial Trail and Tricky Tracks need Impoppable first; Expert CHIMPS
stays locked until each map's Impoppable medal is won.

## Game version and patch drift

The live game is v58.1 (v58.0 of 2026-12-04, v58.1 only fixes Bloonscrapper,
the Mod System and Rosalia's discount). The model changes are in
`docs/update_2026-12-04.md`. The guides are older: v50-v54 (OneEyedDeacon),
"Recent Patch" about v55.2-v56.3 (ApexZ, dated by upload), v57.x (Yoboi3li).
Changes since that touch the guides' towers, as read from the update doc and
the wiki's version pages:

| Change (v58.0 unless noted) | Guides it touches |
|---|---|
| Glue effects last 9 s, not 11 s; Glue Strike $4,500 -> $6,000; Bloon Solver puddle nerf | Workshop, Dark Dungeons, Sanctuary (Solver), Tricky Tracks, Quad, #Ouch (Glue Storm), Bloody Puddles |
| Spike Storm $7,000 -> $8,000, Carpet of Spikes $41,000 -> $45,000 | Glacial Trail, Flooded Valley, Quad/#Ouch (carpet variants) |
| Mermonkey 3-x-x and up lost the pierce support for nearby towers; water placement range bonus 35% -> 30% | Flooded Valley, Tricky Tracks, Dark Dungeons (late mermonkeys), #Ouch |
| Sniper x-4-x / x-5-x shrapnel pierce 5 -> 3 (57.1: bullets of x-4-x and up changed damage type, Supply Drop reworked) | Quad (0-5-2, 5-2-0), Bloody Puddles (low tiers only), Dark Castle/Infernal (low tiers) |
| Sub 4-x-x reactor pierce 100/50 -> 85/35 | #Ouch (4-0-2 sub) |
| Skywarden reworked (pierce 4 -> 3, Farwind Seer cut) | Dark Castle opening (0-0-0 skywarden), Muddy Puddles snippets; every Farwind Seer guide is dead |
| Buccaneer Double Shot -$100, Destroyer +$100 (nets zero on a 5-0-2 boat), grape shot lifespan shorter | Muddy Puddles, #Ouch, Flooded Valley |
| Brickell: Mega Mine cooldown 75/60/50 s, sea mines 6/10/18 | #Ouch |
| Ice 5-x-x shard distance 40 -> 30 (range crosspath scales it back) | Glacial Trail, Flooded Valley, Tricky Tracks, Dark Dungeons |
| Wizard: Necromancer Unpopped Army +$200, Shimmer -$200 | Quad, Infernal (Wizard 0-0-4 variants) |
| Dart x-4-x/x-5-x dart rate halved; Desperado x-x-4/5 knockback and x-5-x crit cut; Dartling M.A.D $55k | none of the transcribed lists |
| Glacial Trail: Skywarden x-x-3+ and Mermonkey x-3+-x are immune to the environmental freeze | Glacial Trail (a freeze-proof option the guides do not use) |
| v56.0: an Ezili level bought directly no longer skips her first cooldown | Ravine ("buy level 20 and hex" at R100) |

No source reports a layout, hitbox or removable-price change for these maps
since the guides (Tricky Tracks' tracks were shortened in 52.1 and the lights'
hitbox reduced in 53.0, both before every guide used here).

## How the builds were made

For each map a hand draft of the guide's purchases in the guide's order, with
`area` boxes for its placement words, went through `tools/pin_spots.py`
(spots legal and never refused on the live learned map), then the header was
rewritten by hand (source, hero, core towers, what was adapted, patch drift,
ratings, status). Plans are `plan_first`, `base_success` 0.5, UNTESTED. The
first purchases are in `tools/opening_rule.GUIDE`, so the opening rule trusts
the guide's own opening. Hero and tower abilities are not plan steps: the
bot's `AbilityPlanner` presses them by its own rules, so the guides'
"press X on this blimp" timings are not reproduced (flagged per map).

For the Impoppable-locked maps there is also `<map>_impoppable_guide.yaml`. No
current written Impoppable guide exists for any of them: the creators' Impoppable
videos have empty descriptions or timestamps only (BTD6 Master, OneEyedDeacon,
sYnce's "all Expert maps with Benjamin", v55.2, chapters only), and
bloon.games' Impoppable pages hold only an embed. CHIMPS is Impoppable's
rules plus no income, selling, Monkey Knowledge or powers, with the same
$650 start at round 6, so the CHIMPS guide is an easier superset: the copy has
the same plan and pins, `modes: [impoppable]`, and is marked INFERRED. (The
account's Double Cash buys the plan sooner, never later.)

## Ratings

`optimize_builds.replay_plan` (live sight, status effects on; lane margins on
alternating maps), rounds of 6-100 under 1.0, and the worst. These are floors,
not verdicts: the damage model credits no hero, no ability, no druid vine,
cannot see map-wide towers well, and does not model Workshop's belt, Dark
Dungeons' separate rooms, Ravine's lanes, Sanctuary's moving platforms or
Glacial Trail's freezes. The searched builds were optimised against this very
model, so they rate better by construction. A guide build is not rated
"worse" for that. `tools/opening_rule.py` accepts every guide opening as the
guide's own.

| Map | Build | Under 1.0 (6-100) | Worst | Existing build, same model |
|---|---|---|---|---|
| Infernal | `infernal_chimps` | 23 | R7 0.32 | no CHIMPS build |
| #Ouch | `ouch_chimps_guide` | 37 | R6-7 0.06 | `ouch_chimps` (other session, branch `chimps/expert-1`): 18 by its header |
| Dark Castle | `darkcastle_chimps_guide` (main has the same guide as `darkcastle_chimps`) | 88 | 0.06 | none rated |
| Sanctuary | `sanctuary_chimps` | 95 | 0.06 (R6-8) | no CHIMPS build |
| Ravine | `ravine_chimps` | 91 | 0.06 | no CHIMPS build |
| Flooded Valley | `floodedvalley_chimps_guide` / `_impoppable_guide` | 47 / 48 | R99 0.13 | `floodedvalley_impoppable`: 2 (R8 0.92, R100 0.54) |
| Muddy Puddles | `muddypuddles_chimps_guide` / `_impoppable_guide` | 58 / 64 | 0.06 (R6, R24), R100 0.10 | `muddypuddles_impoppable`: 54 |
| Workshop | `workshop_chimps_guide` / `_impoppable_guide` | 68 / 35 | R40 0.06 | `workshop_impoppable`: 9 |
| Quad | `quad_chimps_guide` / `_impoppable_guide` | 73 / 79 | R28 0.18 | `quad_impoppable`: 23 |
| Tricky Tracks | `trickytracks_chimps_guide` / `_impoppable_guide` | 92 / 93 | 0.06 | no Impoppable build |
| Dark Dungeons | `darkdungeons_chimps_guide` / `_impoppable_guide` | 95 / 84 | 0.06 | `darkdungeons_impoppable`: 19 |
| Glacial Trail | `glacialtrail_chimps_guide` / `_impoppable_guide` | 95 / 94 | 0.06 | `glacialtrail_impoppable`: 17 |
| Bloody Puddles | `bloodypuddles_chimps_guide` / `_impoppable_guide` | 92 / not finished | 0.06 | `bloodypuddles_impoppable` not finished (6 lost games, R37-63) |

The Bloody Puddles Impoppable copy's replay and the same-model rating of
`ouch_chimps` never finished (40-70 minutes each on the busy machine).

## Per map

### Dark Castle (Expert; Impoppable won, CHIMPS open)
- Sources: Yoboi3li, "Safe Black Border Guide (No Abilities, No Micro)",
  https://www.youtube.com/watch?v=YUR_SIL0trE, 2026-08-22, about v57, full
  round list in the description. Cross-check: ApexZ,
  https://www.youtube.com/watch?v=3UlaQFG9c-c (2026-07-01, Perma-Spike
  variant). Comments in the last week: "still works" after 58.0; fragile at
  R7-R12 (a sniper before the boomerang, or the sub's range).
- Transcribed: sub + skywarden R6, boomerang R7, Obyn R10, sniper, seven
  druids to six Poplusts + Avatar of Wrath, 4-0-2 druid, Permanent Brew
  alchemist, village. Obyn and the druid cluster by the merge/exit (guide:
  words only). Another session wrote the same guide on main
  (`darkcastle_chimps.yaml`, with Perma-Spike insurance); mine is
  `darkcastle_chimps_guide.yaml` (the guide only), so the two can be compared.
- Drift: skywarden 0-0-0 base pierce 4 -> 3; no other tier touched.
- Pins needing live check: none flagged. Risk: the druid cluster's reach,
  which neither check models; R7-R12.
- Also: Yoboi3li's Impoppable list (https://www.youtube.com/watch?v=_nvTG8wSnI0,
  2026-01-08) exists but Impoppable is won.

### Infernal (Impoppable won, CHIMPS open)
- Source: ApexZ "Full Auto Start", https://www.youtube.com/watch?v=bJHJBN9QHmI,
  2026-08-07 ("Recent Patch", about v56.1-56.3), round list in the
  description. Fallback: BTD6 Master (bloon.games), few round numbers,
  ability-heavy (Quincy R40/R95-100, First Strike).
- Transcribed: Quincy R6 on the bottom-centre rock, dart R7, sub R10 with
  2-0-2 by R19, alchemist + heli R27 to 5-0-2 by R79, village 2-2-0,
  alchemists 4-2-0, Wizard 5-0-2 at R94.
- Gaps: the description gives no spot for the sub, first alchemist, heli pad
  or village; the heli/village/alchemist cluster on the right edge and the
  wizard are the build's own pins (`needs-live-check: w1 a2 a3`). One comment
  says it loses at R99 (DDTs); a bottom-path wizard + First Strike fixed it.
- Drift: none of its tiers changed (Heli 3-0-x shove nerf is x-x-3; this heli
  is x-x-2). Best rated of the Expert guide builds (23 weak rounds).

### Sanctuary (Impoppable won, CHIMPS open)
- Source: OneEyedDeacon, "Sanctuary Chimps is EASY with Permaspike",
  https://www.youtube.com/watch?v=auCq92xN0nk, 2026-02-16, v53.0, full list;
  confirmed working by comments into v55.2 and one report from the 58 era.
  Alternative: ApexZ Silas (https://www.youtube.com/watch?v=YcYjHojsqnM,
  2026-08-06), more ability presses.
- Transcribed: two desperados R6, snipers R8/R10, Obyn R14, Wizard to 5-0-2,
  village, Perma-Spike 1-0-5, alchemists, glue 5-2-0. The guide's Obyn
  Brambles presses (R22, R25, R27, R40) are left to the AbilityPlanner.
- Platforms move every round; the steady ground holds about five towers, so
  the towers that stand on platforms are not pinned (`needs-live-check: e1 e2
  w1 v2 a2`). Highest risk of the open maps.
- Drift: glue 9 s and the Bloon Solver nerf at R94+ (spare cash and the
  Perma-Spike absorb most).

### Ravine (Impoppable won, CHIMPS open)
- Source: OneEyedDeacon (Ezili), https://www.youtube.com/watch?v=JtP8VQc5Leo,
  2026-04-17, v54.1; a commenter says it still works on 58.0/58.1. ApexZ's
  Geraldo list (drVwDHoVG6M) needs shop-item placement every few rounds: not
  usable.
- Transcribed: three darts R6 and the dart/druid/spike/bomb/wizard/village
  order to a 2-0-5 wizard, 0-2-5 boomerang, ninja 0-4-0. About 17 Ezili hex
  presses and the R7 sword are not reproduced (AbilityPlanner only); "buy
  level 20 and hex" at R100 no longer skips the cooldown (v56.0).
- The guide's words are pixel-tight (range borders through trees, bridge
  posts); `needs-live-check: x1-x6`. Two fixes from the geometry test: the
  village 3-2-0 step became 3-0-2 (3-2-2 is not a legal crosspath) and the
  boomerang was re-pinned after the live map refused its cell.
- Risk: medium-high (hex timing; early darts).

### #Ouch (Impoppable won, CHIMPS open)
- Source: OneEyedDeacon, "How to SPEEDRUN #Ouch Chimps" (Brickell water),
  https://www.youtube.com/watch?v=ZAEURMORvUc, v51.2, 2025-11; the list is
  the one read on 2026-11-12 (YouTube rate-limited the re-read). It uses
  about 60 timed presses (Naval Tactics, Mega Mine, hooks, Glue Storm,
  Sabotage, First Strike) the bot cannot time.
- Transcribed in `ouch_chimps_guide.yaml` (plan finishes R98, 47/47 steps in
  the threat simulation). Mermonkey 5-0-2 locked: 4-0-1. sb3 0-4-0 and a
  5-1-0 sniper are `fill` (coverage table / cash). Pins needing live check:
  village v1 and alchemist a1.
- The other session's `ouch_chimps` (unmerged, branch `chimps/expert-1`) keeps
  the guide's skeleton but swaps in three skywardens early (nerfed in 58.0)
  and Pre-emptive Strike; its header rates 18 weak rounds against this
  build's 37. Try theirs first if the model is trusted; mine is the
  guide-faithful alternative.
- Other candidates found, not built: ApexZ Churchill + Mermonkeys + Carpet
  (https://www.youtube.com/watch?v=13LjcOlxHA4, 2026-05-23; Lord of the Abyss
  locked, carpet +$5,000); BTD Flagship notes (UuH9mz4MJpU, v53.2);
  unescaped Etienne (esGFeab-kzI, about 40 timed abilities); Geraldo
  Shinobi (needs track-placed shop items). Dead: every Skywarden/Farwind guide
  (Dabloon, Two Ten, sYnce).

### Workshop (Impoppable not won)
- Source: OneEyedDeacon, "Easiest Workshop Chimps w/ NO ABILITIES",
  https://www.youtube.com/watch?v=e2jZofvcaNQ, 2026-02-21, v53.2, full list;
  newest comment (about a day old) says it still works. ApexZ copy:
  https://www.youtube.com/watch?v=J5pN-jskVLo (2026-08-09, same comp, adds gizmo
  presses). Newest guide found: Two Ten, Rosalia + Bloonscrapper 0-0-5
  (https://www.youtube.com/watch?v=JwqZukxXbhk, 2026-12-05, v58.1): no steps
  anywhere, unusable (R.I.O.T. is $48,000).
- Transcribed: four darts R6-R8, druid R10, spike factory R14, Sauda R17,
  druid 1-3-0, Perma-Spike 2-0-5 + second spike 4-2-0, villages, alchemists,
  tack 2-0-5, glue, Ice 5-2-0. No gizmos (commenters die at R100 without
  Track Extension + Reverse Motor; a spare-cash tack/boomerang is their
  other fix).
- Drift: glue 9 s only. Risk: the four darts' pixel-exact spots (commenter: a
  little left of the video is more consistent); R9-10 need an extra druid on
  v51 per a commenter; R100 leaks. Sauda is the pin needing a live check.
- Impoppable: CHIMPS superset copy (video-only Impoppable material).

### Dark Dungeons (Impoppable not won)
- Source: ApexZ "Full Auto Start" (Silas),
  https://www.youtube.com/watch?v=wqGrbHhDv3U, 2026-06-29, about v55, full
  list read for the first time here (the 2026-11-12 doc lacked it). Fallbacks:
  Pupil Fan Etienne (https://www.youtube.com/watch?v=1NkaPl-nwDc, commenter-
  transcribed, traps + aimed spikes), OneEyedDeacon Sauda + Arctic Knight
  (P-pNLDMPspc, v51.2, torch traps).
- Transcribed: five darts, sub, Silas R20, glue, three spike factories,
  darts to 4-0-2, alchemists, villages, ice, tacks, mermonkeys at R72+. The
  hero is bought R22 (guide R20), Ice1 4-1-0 at R50, and a third tack was
  dropped to finish by R100. The bot's coverage check needed a BAD answer
  (Perma-Spike 1-0-5 was added; not the guide's).
- Risk: three darts in three rooms on $650 (model: R6/R7 0.06; the existing
  Impoppable build also shows 0.06 at R6); R22 per a comment; mermonkey water
  range -5 points.

### Glacial Trail (Impoppable not won)
- Sources: G-Horizon Update 53 (https://www.youtube.com/watch?v=Hv8M3AOfwS0,
  2026-02-26) and ApexZ (https://www.youtube.com/watch?v=L7JnwJOokNc,
  2026-06-08), identical lists; a pinned comment says it worked in September
  2026. Alternatives: CrimsonPlanet v53.2 (50wzTiToh9Y, no rounds), BTD6
  Master Sauda (needs locked Mortar bottom path).
- Transcribed: dart + ninja R6, ninja 1-0-0 R9, Silas R13, three ice monkeys
  to 5-2-0 / 0-2-4 / 0-2-4, spike factory with Perma-Spike 2-0-5, second spike
  2-5-0 (Carpet, +$5,400 since 58.0). No abilities, no aiming.
- Only Floor2/Floor4 ground reaches the track in the map data, so the ninja,
  ice 2 and 3 and both spikes have no pin (`needs-live-check: n1 i2 i3 p1
  p2`); the executor picks. The freeze: only the first spike's 1-0-3 lands on
  its own frozen round (R29) because the build buys the spike two rounds
  earlier than the guide; the executor holds it a round. v58.0 made Mermonkey
  x-3+-x and Skywarden x-x-3+ freeze-immune: a possible hardening, not done.
- Risk: whether the bot can place anything beyond the two floors.

### Tricky Tracks (Impoppable not won; no Impoppable build exists)
- Source: ApexZ, Etienne + six Mermonkeys,
  https://www.youtube.com/watch?v=fWry_CuR6GI, 2026-08-08, about v56.2, full
  list; commenters report deaths at R92-R94 (glue 0-1-4 too early) and a
  missing Mermonkey 0-0-2 at R45 (not bought: unverified). Cross-check:
  OneEyedDeacon Etienne + Archmage (ZaqClazQHSM, 2026-03-14, v53.2), about 25
  presses.
- Transcribed in full order; Drone Swarm/UCAV/Sabotage left to the
  AbilityPlanner. Every pin needs a live check (the description has no
  placement words), pins spread over area boxes to cover the six routes.
  Sniper 4-1-0/5-1-0 `ddt`/`bad` answers were added for the coverage table.
- Drift: Glue Strike +$1,500 (R94 may need a one- or two-round delay), Ice
  5-x-x shard distance, Mermonkey support removal (used as attackers only).

### Quad (Impoppable not won)
- Source: OneEyedDeacon, "Quad Chimps ft. Axis of Havoc" (Psi + snipers),
  https://www.youtube.com/watch?v=Q2IEAOx5pVo, v54.2, 2026-04; list from the
  2026-11-12 read (rate-limited today). No written no-ability alternative
  exists (Doreo, BTD Flagship: videos; ApexZ's Mermonkey list needs Lord of
  the Abyss).
- Transcribed: two desperados R6, snipers 2-0-5 / 0-5-2 / 5-2-0, Psi R14,
  sub, druid, villages, alchemists, wizard 1-0-5, glue. The top Tack 1-0-4
  and Ice 2-4-0 (R99-R100) were cut: CHIMPS cash reaches them at R101. About
  20 Psi presses are left to the AbilityPlanner.
- Drift to watch live: Elite Sniper (0-5-2) shrapnel pierce 5 -> 3 and the 57.1
  sniper damage type change (a commenter says middle-path snipers stopped
  popping lead); the guide predates 57.1.
- `needs-live-check: x2 s2 s3 gl1 i1` (no placement words; x2 moved to a
  legal cell). Best fit of the Impoppable-locked maps.

### Muddy Puddles (Impoppable not won)
- Source: G-Horizon, "Easy Guide (1 Ability, No Micro)",
  https://www.youtube.com/watch?v=gJLFvkHiOBk, 2026-02-28, about v55, round
  list from the description (not re-fetched: YouTube 429). The wiki flagged
  Muddy Puddles on 2026-12-02 "outdated after the 58.0 base skywarden nerf";
  the guide uses no skywarden. ApexZ Quincy (oX9ceTu_E30) needs the locked
  bottom-path mortar and Quincy ability timing.
- Transcribed: boat R6 on Strong in the middle pond, sniper R7, sub R9,
  boomerang R10, desperado R12, Psi R27, Advanced-Intel subs to Sub
  Commander, Sub 2-5-0 Pre-emptive Strike (the guide's one ability, R100),
  boat 5-0-2. A Desperado 5-1-0 `bad` answer was added for the coverage
  table. The author's 1080p pixels were converted to screen fractions.
- Risk: the guide itself warns rounds under 15 may leak by RNG (boomerang
  buy mid-round R10, sub upgrade mid-round R18; the bot buys between rounds).

### Flooded Valley (Impoppable not won)
- Sources: ApexZ, https://www.youtube.com/watch?v=IzjGW0sUoic (2026-06-01) and
  G-Horizon, https://www.youtube.com/watch?v=68Jbc9m1zts (2026-02-25), the
  same route. The bloon.games list (BTD6 Master) needs Mermonkey 5-0-2: locked.
  wellordering's Brickell sub list (aH0881CCYik) is ability dependent (Mega
  Mine aim) and a commenter says it broke.
- Transcribed: two Mermonkeys R6, Silas R11, boat to 3-2-0, ice monkeys,
  village 4-0-2, spike 2-5-0 (Carpet +$5,400), Ice 5-2-0 / 0-2-5. The guide's
  Mermonkey 5-0-1 at R64 is locked: replaced by boat 4-2-0 and Mermonkey
  4-0-2 (UNVERIFIED). A Sniper 4-1-0 `ddt` answer was added.
- Silas's ice platform is illegal in the map model, so the ice/village/spike
  pins are the nearest legal cells (`needs-live-check: i1 i2 v1 p1`). The
  existing `floodedvalley_impoppable` rates far better by the model (2 weak
  rounds) but lost R99 on 2026-12-06.

### Bloody Puddles (Impoppable not won)
- Sources: ApexZ (https://www.youtube.com/watch?v=PoilgyLevgQ, 2026-07-07) and
  OneEyedDeacon (https://www.youtube.com/watch?v=kRpOZgXz1Eo, v53.2, 2026-03-04),
  identical lists, read in full; Striker Jones, two desperados, four
  snipers, a sub, MOAB Assassin bomb spam. Weaker alternatives: unescaped
  Ezili (JHRqzDkIRsQ, v49.1, 25 Hex/Sabotage presses), tangy's Impoppable notes
  (mmcc4qhukCA, v52.2, "not a good run", sells and heavy micro). Newest
  (2026-12-06, Alch, Rosalia + Bloonscrapper R.I.O.T.): video only.
- Transcribed in guide order (19 bombs); Village 5-2-0 (R79) is locked: stays
  4-2-0, so the bombs lose that discount. About 100 Concussive Shell /
  MOAB Assassin presses and the guide's mid-round targeting swaps (R7, R21-23)
  are not reproduced; swaps are collapsed to the end state. R93 jeep removal
  is three `do: clear` steps (names and prices need a live check). Dart
  0-0-4 and desperado 5-0-0 are `fill` for the coverage tables.
- Pins needing live check: hero, n1, the obstacle names, every pin the guide
  gives only in words. The weakest bot fit of the thirteen; a "fail by RNG at
  R9" comment ("leak at the left every time").

## Order to try them

Expert CHIMPS needs only the five maps with Impoppable already won; the
rest need an Impoppable win first, so their order is about the Impoppable
copy (or the existing Impoppable build).

1. CHIMPS now (Impoppable won), best first by replay margin, risk and guide
   quality:
   1. Infernal `infernal_chimps` (23 weak rounds, written list, no ability
      needed, risks R99 and the unspecified spots).
   2. Dark Castle: main's `darkcastle_chimps` (same guide, plus Perma-Spike)
      before `darkcastle_chimps_guide` (zero abilities, safest guide).
   3. #Ouch: `ouch_chimps` (other session, 18 by its own header) then
      `ouch_chimps_guide` (37; guide-faithful).
   4. Ravine `ravine_chimps` (hex timing, tight pins).
   5. Sanctuary `sanctuary_chimps` (platform ground unpinned; last).
2. Impoppable first, then CHIMPS (copies are INFERRED supersets):
   Quad (guide fit best) and Muddy Puddles (one ability, rates near the
   existing build) first; then Workshop (best-written no-ability guide, model
   blind to the belt); Glacial Trail and Dark Dungeons (no-ability guides,
   pins/rooms uncertain); Tricky Tracks (all pins live-checked); Flooded
   Valley (existing Impoppable build rates far better: try it first, the guide
   copy second); Bloody Puddles last (existing Impoppable build lost six
   times, guide too ability-heavy).

## Searched, found nothing usable

- bloon.games: no CHIMPS pages for #Ouch, Quad, Muddy Puddles, Bloody
  Puddles, Dark Dungeons, Tricky Tracks, Workshop, Ravine (404) or Dark
  Castle/Sanctuary text; its Impoppable pages are YouTube embeds without text.
- btd6index.win: a single-page app of challenge records, no tower lists.
- bloonswiki/fandom strategy pages: tips only; Tricky Tracks has a placeholder.
- Reddit and Steam: blocked for scripts; search snippets only.
- sYnce's descriptions have no step lists (timestamps only); Doreo, BTD
  Flagship, N00BMaster477, Pupil Fan (mostly), Chom Chom, FroStee Mate and
  Gwell have descriptions without rounds.
- YouTube rate-limited (HTTP 429) every research agent partway; watch-page
  captions were never retrievable. Lists marked "not re-read" were taken
  from the 2026-11-12 survey.
- Newest guides (2026-12-04 to -06, Rosalia + Bloonscrapper R.I.O.T.: Two Ten
  Workshop, Alch Bloody Puddles, sYnce Dark Dungeons): video only.

## Tests

Per map: `tests/test_<mapid>_chimps_guide_offline.py` (opening is the guide's,
plan order, round anchors on CHIMPS cash, target steps, legal and
never-refused pins, no locked tier, threat simulation, affordable by round
100; Impoppable copies included). Shared helpers: `tests/guide_checks.py`,
`tests/expert_guide_support.py`. One shared-code change: `btd6bot/strategy.py`
ANSWERS accepts a 0-x-5 druid (Avatar of Wrath) for bfb/bad/ddt, which Dark
Castle's guide needs for the coverage check.
