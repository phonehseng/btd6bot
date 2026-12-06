"""Every Monkey Knowledge (MK) node: name, tree, Monkey Money cost, effect.

Where the data comes from
-------------------------
* Names and effects: the game's own English text table (the localization
  bundle of the 2026-12-06 game update, sections Primary / Military / Magic /
  Support / Heroes / Powers / MonkeyKnowledge / TheRest; read with
  tools/decode_sim_model.read_english). These are the names the node panel
  shows, so the OCR'd panel title is matched against them.
* Tree and Monkey Money cost: the Bloons wiki (bloonswiki.com, "Monkey
  Knowledge (BTD6)" and the per-tree pages, read 2026-12-06) and
  docs/research_ui.md section 2. The wiki page lists the cost as "Free" or a
  Monkey Money price for the first purchase; where the sources disagree, or a
  node is newer than the wiki list, the cost is None (unknown).

How the bot uses it
-------------------
* mk.parse_panel matches the panel title against NODES.
* The bot only ever assigns a point to a node whose cost here is 0. A node
  with a Monkey Money price, or an unknown one (None), is never bought: the
  owner's rule is that Monkey Knowledge must not spend Monkey Money. The
  panel is checked for a price as well (mk.parse_panel's mm_seen), so a wrong
  0 here cannot spend Monkey Money on its own.
* priority_order() is the buying order: farming gains first, then help for
  the hard modes, then everything else.
* `kind` sorts the effects (docs/monkey_knowledge.md lists the "stat" ones
  for the damage model): mm (Monkey Money), xp (tower/hero XP), stat (a
  tower attack stat: rate, pierce, damage, range, lifespan, size),
  cost (in-game price), cash (in-game income or starting cash), lives,
  hero, power (Powers items), other (targeting options, UI, durations).
* legacy=True marks names still in the text table that the current trees
  may no longer show (older versions' nodes); they are kept so the OCR still
  recognises them, and they are never bought (cost None).

The live discovery pass (mk.Knowledge.discover) records which tree each node
was actually found in, so a wrong tree here does not misdirect the bot.
"""
from __future__ import annotations

from dataclasses import dataclass

from .vision import norm

TREES = ("primary", "military", "magic", "support", "heroes", "powers")


@dataclass(frozen=True)
class Node:
    name: str           # exactly as the game shows it
    tree: str           # one of TREES
    mm: int | None      # Monkey Money for the first purchase; None = unknown
    kind: str           # see the module docstring
    effect: str         # the game's own description
    legacy: bool = False


def _n(name, tree, mm, kind, effect, legacy=False):
    return Node(name, tree, mm, kind, effect, legacy)


NODES: tuple[Node, ...] = (
    # ---------------------------------------------------------------- Primary
    _n("Extra Dart Pops", "primary", 0, "stat", "Dart Monkeys get +1 pierce to all shots."),
    _n("Fast Tack Attacks", "primary", 0, "stat", "Tack Shooter attack speed increased by 8%."),
    _n("Increased Lifespan", "primary", 0, "stat",
       "Longer projectile lifespan for Dart Monkey, Bomb Shooter, Tack Shooter and Glue Gunner."),
    _n("Crossbow Reach", "primary", 0, "stat", "Crossbow range increased."),
    _n("Fast Glue", "primary", 0, "stat", "Glue Gunner 10% increased attack speed."),
    _n("Fraggy Frags", "primary", 0, "stat", "Frag bombs get 2 extra frags."),
    _n("Hard Tacks", "primary", 0, "stat", "Tack Shooter tacks can pop Frozen Bloons."),
    _n("Cheap 'Rangs", "primary", 0, "cost", "Base cost of Boomerang Thrower reduced by 50."),
    _n("Poppy Blades", "primary", 0, "stat", "Blade Shooter upgrade gets +2 pierce."),
    _n("4 and 4", "primary", 0, "stat", "Dart Monkey's triple shot gets 4 darts every 4th shot."),
    _n("Force vs Force", "primary", 0, "stat", "Juggernaut does +2 damage per shot to MOAB-Class Bloons."),
    _n("More Splatty Glue", "primary", 0, "stat", "Glue Splatter can affect 2 extra Bloons per shot."),
    _n("Recurring 'Rangs", "primary", 0, "stat",
       "Boomerangs that return to the Boomerang Monkey will be thrown a second time."),
    _n("Big Inferno", "primary", None, "stat", "Inferno Ring upgrade gets +3 burst radius."),
    _n("Icy Chill", "primary", 250, "stat", "Freeze radius slightly increased."),
    _n("Extra Bounce", "primary", 250, "stat", "Increases Boomerang Ricochet pierce by 30."),
    _n("Aviation Grade Glue", "primary", 250, "other", "MOAB Glue slows more than normal."),
    _n("Master Double Cross", "primary", 250, "other", "Allows you to have TWO Crossbow Masters."),
    _n("Hard Press", "primary", 250, "other", "MOAB Press pushes back 30% further."),
    _n("Mega Mauler", "primary", None, "stat", "MOAB Mauler does more damage per hit."),
    _n("So... Cold...", "primary", 500, "other", "Ice Monkey's Permafrost upgrade slows by 60%."),
    _n("Big Cryo Blast", "primary", 500, "stat", "Cryo Cannon gets increased blast radius."),
    _n("Hypothermia", "primary", None, "other", "Snowstorm freezes Bloons for longer."),
    _n("Cheaper Solution", "primary", 500, "cost", "Bloon Liquefier cost reduced by 1000."),
    _n("Violent Impact", "primary", None, "other", "Bomb Shooter's Bloon Impact stuns for 25% longer."),
    _n("Budget Clusters", "primary", 500, "cost", "Bomb Shooter's Cluster Bombs cost reduced by 100."),
    _n("Bionic Augmentation", "primary", 500, "stat",
       "While Turbo Charge is active, Bionic Boomerang is able to target Camo Bloons."),
    _n("Long Turbo", "primary", 500, "other", "Boomerang Turbo Charge ability lasts 15 seconds."),
    _n("Come On Everybody!", "primary", 500, "stat",
       "Primary towers attack 5% faster if all are below tier 3, and cost 5% less if all are tier 3 or 4."),
    _n("Ambidextrous 'Rangs", "primary", None, "other",
       "Boomerang Monkey can Switch Hands as a targeting option."),
    _n("Bonus Glue Gunner", "primary", 1000, "cash",
       "Start each game with 1 free Glue Gunner! (Only 1 free Monkey Tower per game)"),
    _n("Bonus Monkey!", "primary", 1000, "cash",
       "Start each game with 1 free Dart Monkey! (Only 1 free Monkey Tower per game)"),
    _n("More Cash", "primary", 1000, "cash", "Increase starting cash by 200."),
    # --------------------------------------------------------------- Military
    _n("Naval Upgrades", "military", 0, "stat", "Monkey Buccaneer and Monkey Sub get +1 pierce per shot."),
    _n("Airforce Upgrades", "military", 0, "stat",
       "Monkey Aces and Heli Pilots of Tier 3 or higher get +1 pierce per shot."),
    _n("Elite Military Training", "military", 0, "xp",
       "All Military Monkeys get a one-off +1000xp and earn xp in-game 5% faster permanently."),
    _n("Emergency Unlock", "military", 0, "other",
       "Activated ability: all Dartling Gunners follow cursor and get boosted swivel speed."),
    _n("Explosive Entry", "military", 0, "stat",
       "While the only non-Hero Monkey placed is a tier 0 Mortar, it has double attack rate "
       "but 75% reduced pierce."),
    _n("Big Bunch", "military", 0, "stat", "Grape Shot shoots 6 grapes."),
    _n("Accelerated Aerodarts", "military", 0, "stat", "Darts from Monkey Aces fly faster."),
    _n("Ceramic Shock", "military", 0, "other", "Sniper hits on Ceramic Bloons slow them down briefly."),
    _n("Breaking Ballistic", "military", 0, "stat", "Ballistic Missiles do more damage to Ceramic Bloons."),
    _n("Faster Takedowns", "military", 500, "other", "MOAB Takedown Ability has 5 second faster cooldown."),
    _n("Targeted Pineapples", "military", 0, "other", "Pineapples are only dropped near tracks."),
    _n("Rapid Razors", "military", 0, "stat", "Razor Rotors pop Bloons faster."),
    _n("Extra Burny Stuff", "military", 0, "stat", "Burny Stuff pops every second."),
    _n("Cheaper Maiming", "military", 0, "cost", "Maim MOAB cost reduced by 1000."),
    _n("Gorgon Storm", "military", 0, "other", "Hydra Rocket Storm stuns damaged Bloons for a short time."),
    _n("Comortarated Strike", "military", None, "other",
       "Activated Ability: retargets all of your Mortars to one selected location."),
    _n("Quad Burst", "military", 250, "stat", "Airburst Darts split into 4 instead of 3."),
    _n("Trade Agreements", "military", 250, "cash", "Merchantman generates +$20 per round."),
    _n("Gun Coolant", "military", 250, "stat", "Monkey Aces attack 10% faster."),
    _n("Paint Stripper", "military", 250, "stat",
       "Mortar shattering shells removes Fortification from DDT Bloons."),
    _n("Cross the Streams", "military", 250, "stat",
       "Where Plasma or Doom beams cross on the track they create temporary plasma pools."),
    _n("Flanking Maneuvers", "military", 500, "stat",
       "Sniper, Monkey Sub, & Monkey Buccaneer attack 10% faster when set to 'Last' targeting priority."),
    _n("Wingmonkey", "military", 500, "other",
       "Advanced flight pathing that coordinates multiple Monkey Aces on staggered attack runs."),
    _n("Aeronautic Subsidy", "military", 500, "cost", "Monkey Ace tier 5 upgrades cost 10% less."),
    _n("Charged Chinooks", "military", 1000, "other",
       "Chinook Activated Abilities give 25% more lives and cash."),
    _n("Budget Battery", "military", 500, "cost", "Artillery Battery cost reduced by 600."),
    _n("Master Defender", "military", 500, "stat", "Elite Defender has no cooldown."),
    _n("Sub Admiral", "military", 1000, "stat", "Sub Commander affects all Monkey Subs on screen."),
    _n("Military Conscription", "military", 1000, "cost",
       "Purchase price of first Military Monkey each game is two thirds the normal."),
    _n("Advanced Logistics", "military", 1000, "cost", "All Military Monkeys base costs reduced by 5%."),
    _n("Door Gunner", "military", 1000, "other",
       "Special Poperations Heli allows tier 4 and below Monkey Towers to attack Bloons while in transit."),
    _n("Big Bloon Sabotage", "military", 1000, "stat",
       "All MOAB-Class Bloons spawn in a partially damaged state."),
    _n("Broad Blade Dartlings", "military", None, "stat",
       "Shots from Dartling Guns can hit Bloons more easily.", legacy=True),
    _n("Dartling Coolant", "military", None, "stat", "Dartling Gun attack speed increase by 10%.", legacy=True),
    _n("More Buckshot", "military", None, "stat", "Buckshot shoots 5 projectiles.", legacy=True),
    _n("Focused Plasma", "military", None, "stat", "Plasma Accelerator does damage faster.", legacy=True),
    # ------------------------------------------------------------------ Magic
    _n("SUPER Range", "magic", 0, "stat", "Increased range for the Super Range upgrade."),
    _n("Lingering Magic", "magic", 0, "stat",
       "Longer projectile lifespan for Wizard Monkey, Super Monkey, Skywarden, and Druid."),
    _n("Magic Tricks", "magic", 0, "cost", "Guided Magic and Intense Magic cost 25 less."),
    _n("Cheaper Doubles", "magic", 0, "cost", "Ninja Double Shot cost reduced by 50."),
    _n("Heavy Knockback", "magic", 0, "other",
       "Bloons hit by Knockback from Super Monkey are knocked back slightly harder."),
    _n("Hot Magic", "magic", 0, "stat", "All Magic type towers can pop Frozen Bloons."),
    _n("Speedy Brewing", "magic", 0, "stat", "All Alchemist's potions have 5% faster reload time."),
    _n("Mo' Monkey Money", "magic", 0, "mm", "Earn 10% extra Monkey Money from game wins on any difficulty."),
    _n("Diversion Tactics", "magic", 0, "other",
       "Increased chance to distract Bloons from Distraction upgrade."),
    _n("Strike Down the False", "magic", 0, "stat", "Sun Avatar can pop Purple Bloons."),
    _n("Warm Oak", "magic", 0, "cost", "Heart of Oak cost reduced by 100."),
    _n("Flame Jet", "magic", 0, "stat", "Dragon's Breath flame projectiles move much faster."),
    _n("Strong Tonic", "magic", 0, "other", "Transforming Tonic lasts longer."),
    _n("Coral Sharpening", "magic", 0, "stat",
       "Abyss Dweller grants nearby monkeys a 10% bonus pierce, Abyssal Warrior grants 20% "
       "and Lord of the Abyss 40%."),
    _n("X-ray Ultra", "magic", 250, "other",
       "Ultravision allows Super Monkeys to see through and fire through blocking objects."),
    _n("Cold Front", "magic", 250, "other", "Ball Lightning's additional lightning bolts also freeze Bloons."),
    _n("Arcane Impale", "magic", 250, "stat",
       "Arcane Spike does extra damage to MOAB-Class and Ceramic Bloons."),
    _n("Acid Stability", "magic", None, "other", "Alchemists' acid pools last 5 seconds longer."),
    _n("Make A Splash", "magic", 250, "stat", "Echosense also increases Mermonkey projectile size 3% per stack."),
    _n("Deadly Tranquility", "magic", 500, "stat",
       "1 Ninja at Bloonjitsu, Grandmaster Ninja, or Ascended Shadow, gets an extra shuriken per throw."),
    _n("There Can Be Only One", "magic", 500, "stat", "There can be only one."),
    _n("Vine Rupture", "magic", 500, "other",
       "Grants Spirit of the Forest Druid a new ability to burst all track vines."),
    _n("Tiny Tornadoes", "magic", 1000, "stat", "Druid tornadoes spawn 3 smaller tornadoes when they expire."),
    _n("Mana Shield", "magic", 1000, "lives",
       "Creates a special shield that absorbs up to 25 lives for free."),
    _n("The Ocean's Chosen", "magic", 1000, "stat",
       "Mermonkey have another 10% range in water. While only 1 Mermonkey placed, its upgrades "
       "are 10% cheaper and freezes 50% longer."),
    # ---------------------------------------------------------------- Support
    _n("Flat Pack Buildings", "support", 0, "cost", "Farm and Village cost 2% less and sell for 2% more."),
    _n("One More Spike", "support", 0, "stat", "Spike Factory stacks get +1 spike."),
    _n("Insider Trades", "support", 0, "cost", "Monkey Business discount increases by 2%."),
    _n("More Valuable Bananas", "support", 0, "cash", "Valuable Bananas upgrade increases to 30%."),
    _n("First Last Line of Defense", "support", 0, "cost",
       "Purchase price of first Spike Factory each game is $150 less."),
    _n("Monkey Education", "support", 0, "xp", "All Monkeys XP earn rate increased by 8%."),
    _n("Vigilant Sentries", "support", 0, "stat", "Sentry Turrets last longer than normal."),
    _n("The Early Bird", "support", 0, "cost", "First Golden Eagle each game costs $300 less."),
    _n("Laser Beam Sharks", "support", 0, "other",
       "One simple request: sharks with laser beams attached to their heads!"),
    _n("Philosoraptors", "support", 0, "stat",
       "+1 to all Velociraptor intelligence rolls! If all Dinos are the same tier and unmerged, "
       "they attack 10% faster for each extra placed up to 30%."),
    _n("Bigger Banks", "support", 250, "cash", "Monkey Banks can hold 2500 extra money."),
    _n("Farm Subsidy", "support", 250, "cost", "First Banana Farm each game costs 100 less."),
    _n("Inland Revenue Streams", "support", 250, "cash", "Monkey Town cash bonus increased by 10%."),
    _n("Thicker Foams", "support", 250, "stat", "Cleansing Foam can hit 3 more Bloons before expiring."),
    _n("Very Shreddy", "support", 250, "stat", "MOAB SHREDR spikes do +1 extra damage to MOAB-Class Bloons."),
    _n("To ARMS!", "support", 250, "stat", "Call to Arms duration increased by 3 seconds."),
    _n("Backroom Deals", "support", 500, "cash", "IMF Loan grants $1000 more and repay rate is 40%."),
    _n("Better Sell Deals", "support", 500, "cash", "All Monkeys sell for 5% more."),
    _n("Healthy Bananas", "support", 500, "lives",
       "Marketplaces now produce 1 life per round and Central Markets produce 3."),
    _n("Big Traps", "support", None, "stat", "Bloon Trap can hold 30 more RBE."),
    _n("Hi-Value Mines", "support", 500, "cost", "Spiked Mines cost reduced by 1500."),
    _n("Veteran Monkey Training", "support", 500, "stat", "All Monkeys reload time reduced by 3%."),
    _n("Global Ability Cooldowns", "support", 1000, "stat",
       "All Ability cooldowns for all Monkeys reduced by 3%."),
    _n("Bank Deposits", "support", 1000, "cash",
       "Tier 4 and above Monkey Banks can take deposits from available in game cash."),
    _n("Paragon of Power", "support", 1000, "stat",
       "Paragons attack faster if there are no Tier 5 of the same tower."),
    _n("Degrees Of Insight", "support", 1000, "other",
       "Paragon creation prompts will predict the resulting Paragon degree."),
    _n("Sun's Enlightenment", "support", 1000, "other", "Awaken the true knowledge of the Sun Temple."),
    _n("United In Our Differences", "support", 2500, "stat",
       "While only 1 of any Monkey is placed, all placed Monkeys attack 1% faster."),
    _n("Elite Tutors", "support", None, "xp", "Generates another +15 XP per round for your Hero.", legacy=True),
    _n("Long Graduation", "support", None, "other", "Academy Graduate lasts longer.", legacy=True),
    # ----------------------------------------------------------------- Heroes
    _n("Heroic Reach", "heroes", 0, "hero", "All heroes get slightly increased range."),
    _n("More 'Splody", "heroes", 0, "hero", "Heroes' explosives get +2 pierce per shot."),
    _n("Ability Discipline", "heroes", 0, "hero", "Hero level 10 Ability cooldowns reduced by 10%."),
    _n("Heroic Velocity", "heroes", 0, "hero", "All Heroes' projectile speeds increased slightly."),
    _n("Scholarships", "heroes", 0, "cost", "Hero training costs reduced by 10%."),
    _n("Quick Hands", "heroes", None, "hero", "Makes all heroes attack 4% faster."),
    _n("Self Taught Heroes", "heroes", 0, "xp", "Heroes earn XP 10% faster."),
    _n("Ability Mastery", "heroes", 0, "hero", "At level 20, Heroes' level 3 Ability cooldown reduced by 30%."),
    _n("Hero Favors", "heroes", 250, "cost", "Heroes' base cost reduced by 10%."),
    _n("Empowered Heroes", "heroes", 500, "hero", "Heroes start each game at level 3."),
    _n("Big Bloon Blueprints", "heroes", None, "hero",
       "Heroes do +1 extra damage to MOAB-Class Bloons with their base attack."),
    _n("Monkeys Together Strong", "heroes", 1000, "xp", "Heroes receive 5% more experience per each Hero placed."),
    _n("Weak Point", "heroes", 1000, "hero", "All Heroes deal +1 damage to Ceramic & Fortified Bloons."),
    # ----------------------------------------------------------------- Powers
    _n("Bigger Camo Trap", "powers", 0, "power", "Camo Trap lasts for 600 Bloons."),
    _n("Just One More", "powers", 0, "power", "Road Spike piles have 21 spikes in them."),
    _n("Cheaper Lakes", "powers", 0, "power", "Portable Lake costs 40 Monkey Money."),
    _n("Mauling MOAB Mines", "powers", 0, "power", "MOAB mine does extra damage."),
    _n("Longer Time Stop", "powers", 0, "power", "Time Stop lasts longer than normal."),
    _n("Budget Pontoons", "powers", 0, "power", "Pontoon costs 40 Monkey Money."),
    _n("Supersize Glue Trap", "powers", 0, "power", "Glue Trap can slow MOAB-Class Bloons."),
    _n("Longer Boosts", "powers", 0, "power", "Monkey Boost lasts longer."),
    _n("Powerful Monkey Storm", "powers", 0, "power", "Super Monkey Storm does more damage."),
    _n("Ambush Tech", "powers", 250, "power",
       "Tech Bot gains a targeting option to trigger only when Bloons enter a specific track area."),
    _n("Pre-game Prep", "powers", 250, "lives",
       "Start each game with a pile of permanent Road Spikes at the end of the track."),
    _n("Fit Farmers", "powers", 1000, "power", "Monkey Farmers have larger radius."),
    _n("Budget Cash Drops", "powers", 500, "power", "Cash Drops cost 20 Monkey Money less."),
    _n("Supa-Thrive", "powers", 500, "power", "Thrive adds 30% instead of 25%."),
    _n("Grand Prix Spree", "powers", None, "power", "Monkey Money cost to enter Races is reduced by 10%."),
)

BY_NAME = {n.name: n for n in NODES}
BY_NORM = {norm(n.name): n for n in NODES}

# --------------------------------------------------------------------- priority
# 1. Farming: Monkey Money and XP per game.
FARMING = (
    "Mo' Monkey Money",         # +10% Monkey Money per win
    "Monkey Education",         # +8% XP, towers and heroes
    "Elite Military Training",  # +1000 XP once per military tower, +5% military XP
    "Self Taught Heroes",       # +10% hero XP
    "Monkeys Together Strong",  # +5% hero XP per hero placed
)

# 2. Help for the hard modes the bot plays (Impoppable, Half Cash,
#    Apopalypse): general buffs first, then the towers its builds use most
#    (heli, ninja, sniper, alchemist, spike factory, sub/buccaneer, wizard),
#    then starting cash and lives, then the rest of the hero tree.
HARD_MODES = (
    "Veteran Monkey Training",  # every tower reloads 3% faster
    "Big Bloon Sabotage",       # MOAB-class bloons spawn damaged
    "More Cash",                # +$200 start (+$100 Half Cash)
    "Bonus Monkey!",            # a free Dart Monkey every game
    "Mana Shield",              # 25 free lives
    "Pre-game Prep",            # permanent road spikes at the exit
    "Global Ability Cooldowns",
    "Hot Magic",                # magic towers pop frozen bloons
    "Airforce Upgrades",        # heli/ace +1 pierce (Apopalypse heli core)
    "Rapid Razors",             # Razor Rotors
    "Naval Upgrades",           # sub/buccaneer +1 pierce
    "Speedy Brewing",           # alchemist buffs reload 5% faster
    "One More Spike",           # spike factory
    "Lingering Magic",
    "Quick Hands",
    "Heroic Reach",
    "Heroic Velocity",
    "Big Bloon Blueprints",
    "Weak Point",
    "Empowered Heroes",
    "Ability Discipline",
    "Ability Mastery",
    "More 'Splody",
    "Hero Favors",
    "Flat Pack Buildings",
    "Farm Subsidy",
    "Better Sell Deals",
    "Healthy Bananas",
    "Advanced Logistics",
    "Military Conscription",
    "Extra Dart Pops",
    "Crossbow Reach",
    "Increased Lifespan",
    "Fast Tack Attacks",
    "Fast Glue",
    "Breaking Ballistic",
    "Gun Coolant",
    "Flanking Maneuvers",
    "Sub Admiral",
    "Deadly Tranquility",
    "Arcane Impale",
    "Tiny Tornadoes",
    "Paragon of Power",
    "Insider Trades",
    "Inland Revenue Streams",
    "Bigger Banks",
    "Trade Agreements",
    "Very Shreddy",
    "Coral Sharpening",
    "Philosoraptors",
)

# Order of the trees for everything else (3.): the bot's builds use the
# primary/military/magic/support towers; the Powers tree helps only games
# with powers, which the bot rarely plays.
_REST_TREE_ORDER = ("support", "magic", "military", "primary", "heroes", "powers")


def priority_order() -> list[str]:
    """Every node name in buying order: FARMING, then HARD_MODES, then the rest
    (tree by tree in _REST_TREE_ORDER, catalogue order inside a tree;
    legacy names last). Each name appears once."""
    seen, out = set(), []
    for name in (*FARMING, *HARD_MODES):
        if name in BY_NAME and name not in seen:
            seen.add(name)
            out.append(name)
    rest = [n for n in NODES if n.name not in seen]
    rest.sort(key=lambda n: (n.legacy, _REST_TREE_ORDER.index(n.tree)))
    out.extend(n.name for n in rest)
    return out


def spendable(name: str) -> bool:
    """May the bot assign a point to this node? Only for a known, free node:
    never Monkey Money, never a name the catalogue does not know."""
    node = BY_NAME.get(name)
    return node is not None and node.mm == 0 and not node.legacy


def priority_class(name: str) -> int:
    """1 = farming, 2 = hard modes, 3 = everything else."""
    return 1 if name in FARMING else 2 if name in HARD_MODES else 3


def stat_nodes(learned) -> list[Node]:
    """The learned nodes that change a tower's attack stats (kind "stat"),
    which the damage model (dps_model.py) does not count yet;
    docs/monkey_knowledge.md says what each changes."""
    return [BY_NAME[n] for n in learned if n in BY_NAME and BY_NAME[n].kind == "stat"]
