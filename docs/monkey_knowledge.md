# Monkey Knowledge

Code: `btd6bot/mk.py` (screens, discovery, spending) and `btd6bot/mk_catalog.py`
(every node: name, tree, Monkey Money cost, effect, buying order).
Tests: `tests/test_mk_offline.py`.

## What the bot does

The runner calls `Knowledge.run()` at the main menu once per session (the
first main-menu visit after a start) and whenever the Knowledge button shows
the game's red "!" badge.

1. **Points are read from the screen.** The Knowledge home shows the unspent
   count at the top right (`mk.POINTS`). That reading replaces
   `account.mk_points`. The account file used to count points itself (+1 per
   level-up, -1 per spend). Points the owner spent by hand made that count
   wrong (126 on SFYOSHHYV on 2026-12-06), so level-ups no longer change it.
2. **Discovery** runs on the first visit, after `mk.DISCOVERY_VERSION`
   changes, and again every 7 days, because the owner may spend points by
   hand. An unfinished pass waits 12 hours before it retries. For each tree
   (Primary, Military, Magic, Support, Heroes, Powers):
   - The bot finds the node icons (`find_nodes`). An icon is a blob that
     stands out from a blurred copy of the screen and is not a thin line or
     text. If fewer than 3 icons show up, it clicks a grid of spots instead
     (`GRID_ROWS` x `GRID_COLS`).
   - It clicks each icon and reads the panel (`parse_panel`): the name, then
     the state. The states are "ASSIGN +1" (available), "Enable" (learned),
     "Needs <parent>" and "Requires at least N more point(s)". It also reads
     any Monkey Money price.
   - It scrolls down (mouse wheel) until the tree stops moving, with at most
     4 views.
   - It never clicks near on-screen words such as Respec, Buy, Store or OK
     (`safe_spots`). If a click dims or changes the screen (`_popup`), the
     bot closes that screen with its own Cancel, No or Close button and
     leaves the tree.

   The result goes into `account.mk_nodes`, the truth table. Every catalogue
   node is in it, marked as one of: learned, available, needs, requires, or
   unseen. `account.mk_unlocked` becomes exactly the list of learned nodes the
   screens showed.
3. **Spending** goes through `mk_catalog.priority_order()`:
   1. farming nodes: Mo' Monkey Money, Monkey Education, Elite Military
      Training, Self Taught Heroes, Monkeys Together Strong;
   2. hard-mode help: general buffs first, then the towers the builds use,
      then starting cash and lives, then the hero tree;
   3. everything else, tree by tree.

   The rules for assigning a point:
   - The bot assigns a point only after the panel's name matches the node it
     meant to click.
   - The node must be free in the catalogue. Unknown costs and legacy names
     are never bought.
   - The panel must show no Monkey Money price. If an ASSIGN click brings up
     an unexpected confirmation, the bot cancels it and stops spending.
   - A "Needs X" node gets X first.
   - A "Requires N more points" node gets N other free nodes of its tree
     first. The bot buys these parents and fillers even when the points run
     out before the target, because they are progress toward the best node.

The bot never presses Esc. Every way out uses the back arrow (`mk.BACK`) or a
dialog's own Cancel button.

## Capture files (first live run)

The positions were calibrated on v57.3, and no frame of the current version's
Knowledge screens exists. Each discovery run writes these files to
`logs/mk_capture/<YYYYmmdd_HHMMSS>/` (the newest 6 runs are kept):

| file | what |
|---|---|
| `home.jpg`, `home_words.json` | the Knowledge home and its OCR (tile labels, point counter) |
| `points.json` | the screen count and the account file's old counter |
| `<tree>_v<k>.jpg`, `<tree>_v<k>_nodes.jpg` | each tree view, and the same view with the click spots numbered |
| `<tree>_v<k>_words.json` | OCR of the tree area (row labels, buttons) |
| `panels.jsonl` | one line per click: spot, icon or grid, OCR lines, parsed name/state/needs/requires/price |
| `panel_<tree>_<n>.jpg` | the panel crop of each node read |
| `popup_*.jpg`, `popup_*_words.json` | any screen a click opened by mistake |
| `truth.json` | the truth table written to the account |
| `spend.jsonl`, `spent.json` | each spending step and its result |

After the first run, check the following:
- The home tile positions. Powers is a guess at (0.597, 0.73) when OCR does
  not find its label.
- The panel region and the "ASSIGN" position.
- Whether the trees scroll.
- How a Monkey Money price appears on a panel. If it does not appear as a
  number, `parse_panel.mm_seen` needs another cue.
- Whether `find_nodes` found every icon (compare `*_nodes.jpg` with the
  view).

## Nodes that change tower stats (for `dps_model.py`)

`dps_model.py` says: "Monkey Knowledge and alchemist brews are not counted".
The nodes below change attack numbers the model reads from
`data/game_model/attacks.json`. MK is off in CHIMPS
(`rules["no_mk"]`), so any change must apply only outside CHIMPS, as
`match.xp_knowledge` already does for XP.

**Which are learned:** before this change the account file knew only the
bot's own 7 nodes. Two of those change stats: **One More Spike** and
**Speedy Brewing**. The owner learned more nodes by hand. After the first
discovery, this prints the full learned list:

    python -c "from btd6bot.account import AccountState as A; from btd6bot import mk_catalog as C; a=A.load('data/accounts/SFYOSHHYV.json'); print([n.name for n in C.stat_nodes(a.mk_unlocked)])"

### Every tower (largest effect on the model)

| node | effect | model change |
|---|---|---|
| Veteran Monkey Training | all towers reload 3% faster | attack rate x1/0.97 for every station |
| Global Ability Cooldowns | all ability cooldowns -3% | ABILITY_TIMING cooldowns x0.97 |
| United In Our Differences | +1% attack speed while only 1 of each monkey | rate x1.01 when no tower kind repeats |
| Big Bloon Sabotage | MOAB-class bloons spawn partly damaged (wiki: -10% health, bosses excluded) | MOAB/BFB/ZOMG/DDT/BAD health x0.9 |
| Hot Magic | all magic towers pop frozen bloons | frozen immunity off for magic-class damage |
| Paragon of Power | paragons attack faster with no T5 of the same tower | paragon stations only |

### Heroes

| node | effect | model change |
|---|---|---|
| Quick Hands | heroes attack 4% faster | HERO_RATING rate x1.04 |
| Heroic Reach | slightly more hero range | hero range (exact value: game model) |
| More 'Splody | hero explosives +2 pierce | explosive hero attacks pierce +2 |
| Big Bloon Blueprints | heroes +1 damage to MOAB-class (base attack) | hero MOAB bonus +1 |
| Weak Point | heroes +1 damage to ceramic and fortified | hero ceramic/fortified bonus +1 |
| Empowered Heroes | heroes start at level 3 | hero level curve starts at 3 |
| Ability Discipline / Ability Mastery | lvl-10 ability cooldown -10% / lvl-3 ability -30% at lvl 20 | hero ability timing |

### Primary

| node | effect | model change |
|---|---|---|
| Extra Dart Pops | Dart Monkey +1 pierce, all shots | dart pierce +1 |
| Fast Tack Attacks | Tack Shooter +8% attack speed | tack rate x1.08 |
| Increased Lifespan | longer projectile lifespan for dart, bomb, tack, glue | effective reach of those projectiles |
| Crossbow Reach | Crossbow (dart 3xx) range up | dart 3xx range |
| Fast Glue | Glue Gunner +10% attack speed | glue rate x1.10 |
| Fraggy Frags | frag bombs +2 frags | bomb xx2+ frag count +2 |
| Hard Tacks | tacks pop frozen bloons | tack frozen immunity off |
| Poppy Blades | Blade Shooter +2 pierce | tack x3x+ pierce +2 |
| 4 and 4 | triple shot fires 4 darts every 4th shot | dart x3x projectiles x1.083 |
| Force vs Force | Juggernaut +2 damage to MOAB-class | dart 4xx+ MOAB bonus +2 |
| More Splatty Glue | Glue Splatter hits 2 more bloons | glue x2x+ splatter pierce +2 |
| Recurring 'Rangs | returning boomerangs thrown again | boomerang hits up to x2 |
| Big Inferno | Inferno Ring +3 burst radius | tack 4xx radius +3 |
| Icy Chill | freeze radius slightly up | ice radius |
| Extra Bounce | Ricochet +30 pierce | boomerang 3xx pierce +30 |
| Mega Mauler | MOAB Mauler more damage per hit | bomb x3x MOAB damage |
| Big Cryo Blast | Cryo Cannon bigger blast | ice xx4+ radius |
| Bionic Augmentation | Bionic Boomerang sees camo during Turbo Charge | camo during the ability |
| Come On Everybody! | primary towers +5% attack speed if all below tier 3 | conditional rate x1.05 |

### Military

| node | effect | model change |
|---|---|---|
| Naval Upgrades | Buccaneer and Sub +1 pierce | buccaneer/sub pierce +1 |
| Airforce Upgrades | Ace and Heli tier 3+ +1 pierce | ace/heli (t3+) pierce +1 |
| Explosive Entry | lone tier-0 Mortar double rate, -75% pierce | ignore (opening only) |
| Big Bunch | Grape Shot 6 grapes | buccaneer x1x+ projectiles 6 |
| Accelerated Aerodarts | Ace darts fly faster | ace projectile speed |
| Breaking Ballistic | Ballistic Missile more ceramic damage | sub x3x+ ceramic bonus |
| Rapid Razors | Razor Rotors pop faster | heli 3xx rate |
| Extra Burny Stuff | Burny Stuff pops every second | mortar xx2+ burn tick 1 s |
| Quad Burst | Airburst splits into 4 | sub xx2+ split 4 |
| Gun Coolant | Aces +10% attack speed | ace rate x1.10 |
| Paint Stripper | shattering shells remove DDT fortification | mortar xx4+ vs fortified DDT |
| Cross the Streams | crossing plasma/doom beams leave plasma pools | dartling extra area damage |
| Flanking Maneuvers | sniper/sub/buccaneer +10% speed on Last targeting | rate x1.10 when targeting Last |
| Master Defender | Elite Defender no cooldown | sniper xx5 always at full rate |
| Sub Admiral | Sub Commander buffs all subs on screen | sub x5x buff range infinite |
| Broad Blade Dartlings / Dartling Coolant / More Buckshot / Focused Plasma | legacy names (older versions) | none unless a capture shows them |

### Magic

| node | effect | model change |
|---|---|---|
| SUPER Range | Super Range upgrade range up | super x1x+ range |
| Lingering Magic | longer lifespan for wizard, super, skywarden, druid | effective reach |
| Speedy Brewing | alchemist potions reload 5% faster | brew buff uptime (brews are not modelled) |
| Strike Down the False | Sun Avatar pops purple | super 3xx+ purple immunity off |
| Flame Jet | Dragon's Breath projectiles much faster | wizard x3x projectile speed |
| Coral Sharpening | Abyss Dweller +10/20/40% pierce to nearby monkeys | mermonkey buff |
| Arcane Impale | Arcane Spike more MOAB/ceramic damage | wizard 5xx bonuses |
| Make A Splash | Echosense +3% projectile size per stack | mermonkey |
| Deadly Tranquility | 1 ninja at 4xx/5xx +1 shuriken | ninja projectiles +1 (one tower) |
| There Can Be Only One | single Avatar of Wrath / druid buff (in-game text only) | check the game model |
| Tiny Tornadoes | druid tornadoes spawn 3 small ones | druid 3xx+ extra hits |
| The Ocean's Chosen | +10% mermonkey range in water | mermonkey range |

### Support

| node | effect | model change |
|---|---|---|
| One More Spike | spike stacks +1 spike | spike factory pierce +1 per pile |
| Vigilant Sentries | sentries last longer | engineer sentry lifespan |
| Thicker Foams | Cleansing Foam +3 bloons | engineer xx3 pierce +3 |
| Very Shreddy | MOAB SHREDR +1 MOAB damage | spike 4xx MOAB bonus +1 |
| To ARMS! | Call to Arms +3 s | village x4x ability uptime |
| Big Traps | Bloon Trap +30 RBE | engineer xx4+ capacity |
| Philosoraptors | same-tier dinos +10% speed each, up to 30% | beast handler |

Nodes that only change prices (Flat Pack Buildings, Magic Tricks, Cheaper
Doubles, Hero Favors and others, kind "cost" in the catalogue) matter to the
planner's cost tables (`gamemodel.price(discount=...)`), not to the damage
model. Starting cash (More Cash, Bonus Monkey!, Bonus Glue Gunner) and lives
(Mana Shield, Healthy Bananas, Pre-game Prep) matter to the opening and the
lives margin.

## Sources

- Names and effects: the game's English text table (localization bundle of
  the 2026-12-06 update).
- Trees, costs and prerequisites: bloonswiki.com "Monkey Knowledge (BTD6)"
  (read 2026-12-06) and `docs/research_ui.md` section 2. Costs that the
  sources disagree on are `None` in the catalogue, and the bot never buys
  those nodes.
- The game's own `KnowledgeModel` (category, investmentRequired,
  monkeyMoneyCost, prerequisiteIds) is in `sim_model`. Reading it would make
  the catalogue exact. `tools/decode_sim_model.py` fails on the 2026-12-06
  build ("Load: expected one final Int32"), so that step is left for when
  the decoder is fixed.
