"""Does a set of towers pop a round? An analytic estimate from the game's own numbers.

This is the evaluator behind tools/optimize_builds.py. It answers, for a map,
a mode and a defence (tower kind + crosspath + world position each):

    * which bloons of round r leak, and how many lives that costs;
    * the safety margin: by how much the defence could be weaker and still
      pop the whole round (2.0 = it would hold at half strength);
    * when the round's last bloon is popped (for game length / XP per hour).

It is an estimate, not a replay of the game. docs/optimizer.md explains the
model, its assumptions and how it was calibrated against the bot's own games.

Where the numbers come from
---------------------------
    data/game_model/attacks.json   attack rate, projectiles, pierce, damage,
                                   damage type, bonuses, sub-projectiles and
                                   sub-towers of every tower crosspath
                                   (tools/export_attacks.py); also each mode's
                                   bloon speed multiplier (Medium 1.1, Hard 1.25)
    data/game_model/bloons.json    every bloon's health, speed, children,
                                   immunities, tags, leak damage
    data/game_data/round_sets.json every round's bloon groups and spawn times
    data/map_geometry/<map>.json   the bloon paths in world units (mapgeom)

The model in short
------------------
Bloons travel each route of the map (mapgeom paths joined by the map's
splitters) as "lots": a slice of one spawn group, one layer at a time.
Every tower is a "station": the stretch of route inside its range is its
zone, so a bloon of speed v spends (covered length / v) seconds there.
A station is a single server with deadlines: a lot's job is released
when its bloons reach the zone and must be done before they leave it, and
the station always works on the job that leaves first (the game's default
"first" targeting; single-target towers - snipers - are planned with
"strong" targeting and work on MOAB-class bloons first). A job's "work" is
the layer's health over the HP per second the station deals to it: attack
rate x projectiles x hits per projectile (pierce, limited by how many
bloons are packed close enough) x damage per hit (with the game's bonuses
vs MOABs / ceramics / fortified, zero if the damage type cannot pop it or
the tower cannot see camo). When a layer pops, its children appear where it
popped as new jobs, with the damage that overflowed (the game passes a
hit's excess damage on to the children). Small layers (all but ceramics
and MOAB-class) are worked as one job with everything inside them, which
keeps a round under ~10 ms. Layers a station cannot pop, and whatever it
does not finish in time, go on to the next station along the route; what
is left after the last station leaks and costs lives (the game's leak
damage, children included).

Deliberate simplifications (each is on the safe side unless noted):
    * Monkey Knowledge and alchemist brews are not counted (they only
      help); heroes (HERO_RATING), abilities by the uses sure to
      land on a bloon (ABILITY_RATING, ABILITY_TIMING), slows, stuns,
      knockback and damage-taken debuffs (STATUS_RATING) and mechanics the export misses
      (UNEXPORTED_RATING) are, each read cautiously
      (docs/model_fix_plan.md phase 2);
    * towers aimed by hand fire at an aim point: a Dartling at the busiest
      track (where the bot parks the cursor), a Mortar only where a plan
      gives it a reticle (AIM_POINT_RATING);
    * overlapping zones are worked one after another along the route
      (total capacity is right, who pops first is approximate);
    * projectiles never miss and towers never waste shots on the same
      bloon (optimistic: calibration absorbs it);
    * regrowing bloons do not regrow (optimistic, small: regrow is slow);
    * a map whose spawn alternates between routes by round is played on
      every alternative and the worst counts.
The model is used as is (TOWER_EFFICIENCY 1.0); the bot's logged games say
how far its margins can be trusted (docs/optimizer.md, "Calibration"),
which is how tools/optimize_builds.py chose its SAFETY_MARGIN.
"""
from __future__ import annotations

import bisect
import heapq
import json
import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
GAME_MODEL = ROOT / "data" / "game_model"
ROUND_SETS = ROOT / "data" / "game_data" / "round_sets.json"
ROUNDS_FILE = ROOT / "data" / "rounds.json"

# --- calibration (see docs/optimizer.md, "Calibration") ---------------------
# Scales every tower's modelled output. Left at 1.0: replaying the bot's
# 2,104 logged rounds (2026-10-21/22, tools/optimize_builds.py --calibrate)
# showed the model as is to be on the safe side (rounds it rated below 1.0
# lost lives 5.4% of the time, 2.0 and above 0.5%, 6.0 and above never), so
# the safety bar is set in the optimizer (SAFETY_MARGIN) rather than by
# shrinking towers.
#
# Re-checked 2026-11-12 after phase 1 of docs/model_fix_plan.md (the
# over-credits: Bomber Ace bombs, instakill overflow, alternative shots,
# per-attack reach, the dip, Spiked Mines). The boards of 690 journals
# (logs/journal, round events; 526 rounds that leaked, 7,185 of ~27,000
# that held) were rated with the code before and after: separation of
# leaked from held rounds (AUC) 0.797 -> 0.805; rounds at or above 2.0 that
# leaked anyway 0.57% -> 0.53% (11 leaked rounds moved under 2.0, none
# over); the median margin moved x0.98 (a quarter of the rounds x0.89 or
# less: boards with Druid of the Jungle, Bomber Aces, submerged subs).
# The new model reaches the old 2.0's leak rate at about 1.7-1.8, but the
# two bands' uncertainty overlaps (0.38-0.74% at 2.0), so SAFETY_MARGIN
# stays 2.0 and this stays 1.0.
#
# Re-checked after phase 2 part A (heroes, abilities, status effects,
# sprays, pierce refresh, vine digest; items 7-11 and 13) on the same rounds:
# AUC 0.805 -> 0.818; rounds at or above 2.0 that leaked 0.52% -> 0.53%
# (1.75: 0.61%, 2.25: 0.51%), while the held rounds under 2.0 fell from
# 58.9% to 48.6% - the same bar asks for less needless defence. Both stay.
#
# Re-checked after phase 2b (status effects on, item 12, Maelstrom reach,
# aim points, the Ace's flight) on the boards of 713 journals (544 leaked
# rounds, 7,487 held sampled): AUC 0.814 -> 0.813; rounds at or above 2.0
# that leaked 0.54% -> 0.54% (1.5: 0.67% -> 0.67%); median margin of the
# leaked rounds 0.58 -> 0.75, of the held 1.87 -> 2.02; held rounds under
# 2.0 52.8% -> 48.8%. Status effects alone: AUC 0.814, 0.54% at 2.0. Three
# parts that moved leaked rounds over the bar are switched off
# (STATUS_GROUP_CAP, GLAIVE_BOUNCE_RATING, ACE_CIRCLE_RADIUS). Both stay.
TOWER_EFFICIENCY = 1.0

# --- modelling constants (assumptions, documented in docs/optimizer.md) -----
LOTS_PER_GROUP = 12         # time slices a spawn group is split into (6 -> 12: AUC +0.015 on CHIMPS 6-39, every held-out fold up, guards not worse; docs/early_round_model.md)
TRACK_STEP = 2.0            # world units between sampled path points
CONTACTS_PER_CARRIER = 2.0  # bloons a carrier projectile touches in a crowd (spawn-on-contact chains)
TRAVEL_OVERLAP = 0.35       # share of a flying projectile's path that runs along the lane
MAX_SUBTOWERS = 6           # sub-towers alive at once (sentries, ...) when the model gives no cap
AIR_PATTERN_EFFICIENCY = 0.4  # share of a circling plane's radial darts that cross the lane
TRACK_ARC_DEG = 180.0       # most of the circle around a tower a track beside it can cover (a straight
                            # line seen from a point off it spans less than half a turn): _sector_shares
LEAK_LIVES_EPS = 0.5        # fluid model: less than half a life lost counts as no leak
CARRIED_STOCK_SECONDS = 30.0  # spikes that outlive the round: production of this long is still lying there
SMALL_LAYER_HP = 4.0        # layers with at most this health (all but ceramics and MOAB-class) are worked
                            # together with their children as one job (speed; see _Rates.subtree)

# Each bot mode is a game difficulty plus mode Mods (ModeType.GetModesForDifficulty:
# Impoppable and CHIMPS are played on Hard). Rules are read from these Mod
# assets in attacks.json "modes" (speed, health, cash).
# CHIMPS is Hard plus the "Clicks" Mod alone, as gamemodel.MODE_MODS prices
# it: Clicks carries its own rounds (6 to 100) and locks the farms, and the
# Impoppable Mod holds nothing else but those rounds and its 1.12 price
# multiplier (no speed, health or cash rule; attacks.json "modes"), so
# listing it here only made CHIMPS towers cost Impoppable prices.
MODE_MODS = {
    "easy": ["Easy"], "primary_only": ["Easy", "PrimaryOnly"], "deflation": ["Easy", "Deflation"],
    "medium": ["Medium"], "military_only": ["Medium", "MilitaryOnly"], "reverse": ["Medium", "Reverse"],
    "apopalypse": ["Medium", "Apopalypse"],
    "hard": ["Hard"], "magic_only": ["Hard", "MagicOnly"], "double_hp": ["Hard", "DoubleMoabHealth"],
    "half_cash": ["Hard", "HalfCash"], "abr": ["Hard", "AlternateBloonsRounds"],
    "impoppable": ["Hard", "Impoppable"], "chimps": ["Hard", "Clicks"],
}


# ===========================================================================
# Data files
# ===========================================================================

@lru_cache(maxsize=None)
def _json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def attacks():
    """data/game_model/attacks.json ({} when it was never exported)."""
    return _json(str(GAME_MODEL / "attacks.json"))


def available():
    """True when the attack export and the bloon table exist."""
    return bool(attacks().get("towers")) and bool(_json(str(GAME_MODEL / "bloons.json")))


def tiers_code(tiers):
    """(0, 2, 4) / [0, 2, 4] / '0-2-4' -> '024' (the model's crosspath key)."""
    if isinstance(tiers, str):
        tiers = [int(x) for x in tiers.replace("-", "")]
    return "".join(str(int(t)) for t in tiers)


def crosspath(kind, tiers):
    """The exported model of one tower crosspath, or None."""
    return ((attacks().get("towers") or {}).get(kind) or {}).get("crosspaths", {}).get(tiers_code(tiers))


def mode_rules(mode):
    """Speed / health / cash rules of a bot mode, combined from its Mods.

    speed:   bloon speed multiplier (product of GlobalSpeedModModel values)
    moab_hp: health multiplier for MOAB-class bloons (Double HP MOABs)
    round_health: [(round, bloon id, multiplier)] one-round changes (Easy R40 MOAB)
    cash:    income multiplier (Half Cash 0.5, Deflation 0)
    start_cash, lives, start_round, end_round, cost_multiplier"""
    mods = (attacks().get("modes") or {})
    out = {"speed": 1.0, "moab_hp": 1.0, "round_health": [], "cash": 1.0, "start_cash": 650.0,
           "lives": None, "start_round": 1, "end_round": None, "cost_multiplier": 1.0}
    for name in MODE_MODS.get(mode, ["Medium"]):
        m = mods.get(name) or {}
        out["speed"] *= m.get("speed_multiplier", 1.0)
        out["moab_hp"] *= (m.get("health_multipliers") or {}).get("Moabs", 1.0)
        out["round_health"] += [(h["round"], h["bloon"], h["multiplier"]) for h in m.get("round_health") or []]
        out["cash"] *= m.get("cash_multiplier", 1.0)
        sc = m.get("starting_cash")
        if sc:
            out["start_cash"] = sc["changeBase"] if sc.get("changeBase") else out["start_cash"] * (sc.get("multiplier") or 1.0)
        for key, src in (("lives", "lives"), ("start_round", "start_round"), ("end_round", "end_round")):
            if m.get(src) is not None:
                out[key] = m[src]
        for c in m.get("cost_multipliers") or []:
            out["cost_multiplier"] += c - 1.0
    return out


# ===========================================================================
# Bloons: the layer tree of every bloon id
# ===========================================================================

@dataclass(frozen=True)
class Layer:
    """One bloon type (one node of a bloon's layer tree)."""
    id: str
    hp: float
    speed: float
    immune: frozenset      # bloon properties: lead, black, white, purple
    camo: bool
    moab: bool             # MOAB-class (cannot be frozen, takes MOAB bonuses)
    tags: frozenset        # the game's tags: "Ceramic", "Moabs", "Fortified", ...
    children: tuple        # ((child id, count), ...)
    leak: float            # lives lost if this bloon (and its children) leak
    radius: float


@lru_cache(maxsize=None)
def bloon_table():
    return _json(str(GAME_MODEL / "bloons.json"))


@lru_cache(maxsize=None)
def layer(bloon_id, moab_hp=1.0):
    """The Layer of a game bloon id ("CeramicRegrowCamo"); MOAB-class health
    scaled by moab_hp (Double HP MOABs, freeplay ramps)."""
    b = bloon_table()[bloon_id]
    moab = bool(b.get("moab_class"))
    children = tuple(sorted((b.get("children") or {}).items()))
    leak = float(b.get("leak_damage") or 0.0) + sum(n * layer(c, moab_hp).leak for c, n in children)
    return Layer(id=bloon_id, hp=float(b["health"]) * (moab_hp if moab else 1.0), speed=float(b["speed"]),
                 immune=frozenset(b.get("immune") or ()), camo=bool(b.get("camo")), moab=moab,
                 tags=frozenset((b.get("tags") or []) + [bloon_id, b.get("base", "").capitalize()]),
                 children=children, leak=leak, radius=float(b.get("radius") or 8.0))


@lru_cache(maxsize=None)
def subtree(bloon_id, moab_hp=1.0):
    """[(Layer, count per top bloon, depth)] for the bloon and all its children."""
    out, stack = [], [(bloon_id, 1.0, 0)]
    while stack:
        bid, n, depth = stack.pop()
        lay = layer(bid, moab_hp)
        out.append((lay, n, depth))
        for child, k in lay.children:
            stack.append((child, n * k, depth + 1))
    return tuple(out)


@lru_cache(maxsize=None)
def rbe(bloon_id, moab_hp=1.0):
    """Total health of the bloon and everything inside it."""
    return sum(lay.hp * n for lay, n, _ in subtree(bloon_id, moab_hp))


# ===========================================================================
# Towers: flattening the attack tree into damage sources
# ===========================================================================

@dataclass
class Source:
    """One kind of projectile that does damage, with how often it comes.

    shots       projectiles per second when bloons are packed (crowd)
    shots_single  projectiles per second against one lone target (chains of
                spawn-on-contact fire less when there is little to touch)
    reach       track length (world units) one projectile can sweep: how
                many bloons it can meet; 0 = only its own target; math.inf =
                it waits on the track and meets everything that passes
    zone_wide   a blast centred on the tower that covers its whole range
                (Ice Monkey): it meets every bloon in the zone
    single_hits hits one projectile can land on the same bloon (lingering
                projectiles that re-hit), at least 1
    placement   "aimed" (fired at targets in range), "track" (laid on the
                track and waiting: spikes), "global" (anywhere on the
                map), "air" (from a plane circling the tower), "drop"
                (dropped under a plane circling the tower: see blast)
    radial      fired all around rather than at a target (tacks, a plane's
                darts): only the share of directions that cross the lane hits
    spray       degrees an aimed volley fans over (Triple Shot 30, Sun
                Avatar 30, thorns 25; 0 = not a spray): all of it flies at the
                target, and only a volley wider than the track's spread
                around the tower loses the part that misses (_hit_rate)
    travel      how far a radial projectile flies (for that share)
    bank        seconds of production a "track" source can stockpile
    lasts_rounds  its projectiles outlive the round (Long Life Spikes): the
                stockpile carries over into the next round
    camo_shared the tower sees no camo itself but shoots the camo bloons
                another tower's detection covers (a Monkey Sub's Advanced
                Intel: attacks.json "camo_shared"); station_for turns it
                into camo when such a tower stands on the board
    off_struck  a piece its carrier throws off where it struck a bloon and
                that flies away from it (a sniper's Shrapnel Shot, a bomb's
                frags): it never hits the struck bloon, only the other
                bloons near that spot and what the carrier's hit left there
                (see _hit_rate)
    carrier     (damage, immune, bonus) of the projectile that throws an
                off_struck piece off, or None
    blast       for placement "drop" (a bomb that falls from a plane where
                the plane is: Monkey Ace pineapples, Bomber Ace): the radius
                of its explosion, which decides how near the track it must
                fall to hit anything (see _drop_parts)
    over_track_only  a "drop" weapon the game fires only while its plane is
                over the track (CheckAirUnitOverTrackModel, the export's
                "over_track_only": Bomber Ace and Ground Zero)
    """
    name: str
    shots: float
    shots_single: float
    pierce: float
    damage: float
    immune: frozenset
    bonus: dict
    camo: bool
    only_tags: frozenset
    excluded_tags: frozenset
    reach: float
    zone_wide: bool = False
    single_hits: float = 1.0
    placement: str = "aimed"
    radial: bool = False
    travel: float = 0.0
    range: float = 0.0
    bank: float = 0.0
    lasts_rounds: bool = False
    dot_total: float = 0.0     # damage over time a hit applies (total)
    dot_rate: float = 0.0      # ... per second on one bloon
    camo_shared: bool = False
    off_struck: bool = False
    carrier: tuple = None
    blast: float = 0.0
    over_track_only: bool = False
    cooldown: float = 0.0      # "drop": seconds between the weapon's volleys
    pierce_cost: dict = field(default_factory=dict)   # extra pierce per hit, by bloon tag (_pierce_cost)
    rear_fov: float = 0.0      # a Buccaneer's second shot behind the boat: degrees of its target cone
    spray: float = 0.0         # an aimed volley's fan in degrees (see the class docstring)
    refresh: float = 0.0       # a lingering patch whose pierce comes back every `refresh` s (_patch_hits)
    life: float = 0.0          # ... and how long it lies there
    patch_radius: float = 0.0  # ... and its radius
    digest: float = 0.0        # a vine that holds its bloon this long after the pop, and the time
                               # to crush it on top (_digest_time); 0 = not a vine
    zone_radius: float = None  # its own attack's reach around the tower (_zone_radius); None = the tower's
    zone_fixed: bool = False   # zone_radius is not changed by range buffs (Glaive Lord's orbit)
    dot_immune: frozenset = frozenset()   # bloon properties its damage over time cannot hurt
                               # (0 = not such a shot; _rear_copies)
    ability: str = ""          # the ability it belongs to, credited by its uses ("" = the tower's
                               # own attack; _ability_attacks)
    grip_rate: float = 0.0     # a hit that holds its bloon and deals this much a second (Psi: _psi_grip)
    effects: dict = field(default_factory=dict)   # what a hit does besides damage (the export's
                               # "effects": stun, slow, freeze, maim, pushback, blowback, debuff,
                               # removes); read by _Controls
    ability_use: str = ""      # for an ability's source: the bot's use of it ("moab": pressed in
                               # blimp rounds only, see _Controls)
    timed: tuple = ()          # the abilities whose presses this source's shots depend on, as
                               # ((every, duration, share, role, use), ...): role "on" for shots
                               # made while the ability is up (its own attacks, a buffed or boosted
                               # copy), "off" for the plain copy beside one (_timing_factor)
    near_plane: bool = False   # a map-wide source that works only near its plane's flight circle:
                               # its rate is cut to that share of the track (_near_plane_share)
    preempt: bool = False      # Pre-emptive Strike's missile: `damage` once on every blimp that
                               # enters the map (_play), no rate of its own

    def can_hit(self, lay):
        """Can this source damage this layer at all?"""
        if lay.camo and not self.camo:
            return False
        if self.only_tags and not (self.only_tags & lay.tags):
            return False
        if self.excluded_tags & lay.tags:
            return False
        return not (self.immune & lay.immune)

    def damage_vs(self, lay):
        """Damage of one hit on this layer, with the game's tag bonuses."""
        d = self.damage
        for key, b in self.bonus.items():
            if key in lay.tags:
                d = d * b["mult"] + b["add"]
        return d


@dataclass
class Profile:
    """Everything the evaluator needs to know about one tower crosspath."""
    kind: str
    tiers: tuple
    range: float
    is_global: bool
    sources: list
    aim_bound: bool = False          # needs a hand-aimed target (does nothing for the bot)
    buffs: list = field(default_factory=list)
    income: float = 0.0              # cash per round it makes itself
    pattern_radius: float = 0.0      # a plane's flight circle (Monkey Ace)
    own_radius: float = 0.0          # circle swept around the tower itself (Glaive Lord's glaives)
    flight_speed: float = 0.0        # a plane's speed along its flight circle (air_unit.speed)
    fire_rate: float = 0.0           # weapon shots a second of its own attacks (an Alchemist dip's budget)
    boosts: list = field(default_factory=list)   # its abilities' boosts to its own attacks (_ability_boosts)
    zones: list = field(default_factory=list)    # slow zones around it (the export's "zones": Arctic Wind)
    aim: str = ""                    # its attacks fire at a point the player sets: "point" (Mortar's
                                     # reticle) or "cursor" (Dartling); see AIM_POINT_RATING
    aim_radius: float = 0.0          # Mortar: deviation + blast radius around its point


# The bloon properties a damage type can be unable to pop (Layer.immune).
IMMUNITIES = ("lead", "black", "white", "purple")


def _immune_set(entry):
    return frozenset(x for x in (entry or {}).get("immune", []) if x in IMMUNITIES)


# An attack that throws a potion at OTHER TOWERS rather than at bloons: the
# Alchemist's Acidic Mixture Dip and Berserker Brew. The export lists them
# as attacks whose projectile hits its target only and carries an
# "Add<Potion>ToProjectileModel" behaviour - the game attaches it to the
# buffed tower's projectiles. Such an attack is no damage source (it has no
# damage of its own, so _flatten_projectile already skips it) but a support
# buff, like a village's.
POTION_MARK = "ToProjectileModel"


def _potion_buffs(entry):
    """Support buffs derived from a crosspath's potion attacks (POTION_MARK):
    [{"kind": "damage_type", "props": [...], "bonus": {...}, "radius": r}].

    The dip's projectile names bonus damage per bloon tag ("Lead": +1,
    "Ceramic": +1, "Moabs": +1); a bonus against a tag that is also an
    immunity (IMMUNITIES: "Lead") means the buffed tower's projectiles pop
    that bloon, so the buff lifts that immunity and adds the bonus to every
    hit on the tag. Without it the model thought a Ninja + Alchemist build
    popped no lead at all: Dark Dungeons Magic Monkeys Only (2026-11-05,
    loss case 20261105_070008) rated every lead round at the floor (0.06)
    from round 23 on although the game held rounds 28 and 30, so reinforce
    could not tell one purchase from another and nothing was bought for
    round 37's 15 leads. A brew whose numbers the export does not carry
    (Berserker Brew: rate, damage, pierce) adds no buff yet."""
    out = []
    for a in entry.get("attacks", []):
        for w in a.get("weapons", []):
            p = w.get("projectile") or {}
            marks = [o for o in p.get("other", []) if isinstance(o, str) and o.endswith(POTION_MARK)]
            if not marks or not p.get("target_only"):
                continue
            bonus = p.get("bonus") or {}
            props = sorted({t.lower() for t in bonus if t.lower() in IMMUNITIES})
            if not props and not bonus:
                continue
            potion = p.get("potion") or {}
            out.append({"kind": "damage_type", "props": props, "bonus": bonus,
                        "radius": a.get("range") or entry.get("range"), "name": marks[0],
                        "shots": potion.get("shots"), "every": w.get("rate")})
    return out


# A potion that lasts at least this many of the buffed tower's shots never
# runs out: Permanent Brew's dip and brew carry 9,999,999.
PERMANENT_POTION_SHOTS = 1e6


def _dip_share(b, supporter, t, placed):
    """Share of tower t's shots an Alchemist's Acidic Mixture Dip (potion
    buff b of `supporter`) covers.

    The dip is not a permanent aura: the Alchemist throws it at ONE tower
    every `every` seconds (10 s) and it lasts `shots` of that tower's shots
    (10, 12 at x-2-x: AcidicMixtureCheckModel.maxCount, the export's
    "potion"; fandom:Acidic_Mixture_Dip). So an Alchemist dips shots / every
    shots a second, shared by the attacking towers in its range, against t's
    own shots a second (Profile.fire_rate). It is permanent only with
    Permanent Brew (5-x-x: shots 9,999,999). Read as permanent, the dip let
    a Bloonjitsu's 11.5 shots/s all pop lead where about one a second does
    (docs/model_audit_magic.md, finding 2)."""
    shots, every = b.get("shots"), b.get("every")
    if not shots or shots >= PERMANENT_POTION_SHOTS or not every:
        return 1.0
    radius = b.get("radius") or 0.0
    takers = [o for o in placed if o.tid != supporter.tid and o.kind != "alchemist"
              and (profile(o.kind, o.tiers) or Profile("", (), 0.0, False, [])).sources
              and buff_covers(supporter, o, radius)]
    rate = profile(t.kind, t.tiers).fire_rate
    if rate <= 0.0:
        return 1.0
    return min(1.0, shots / every / max(1, len(takers)) / rate)


def _target_only(p):
    """Does projectile p touch its own target and nothing else?

    Two game behaviours say so: a FilterAllExceptTargetModel (sniper
    bullets; the export writes it as "target_only") and a
    CollideOnlyWithTargetModel, which the export leaves uninterpreted in
    "other". The second is the Druid of the Jungle's vine (x-3-x): its
    projectile has 9,999,999 pierce and a 4-unit radius, but the game lets
    it collide with the one bloon it grabbed. Read as a 4-unit blast, a
    vine took ~6 bloons of a packed burst at once, so two druids rated
    Bazaar Half Cash's round 63 (40 ceramics spawned in 0.2 s, three
    times) 1.98 where the game lost all 100 lives in seconds with them
    standing (loss case 20261110_114329_Bazaar_half_cash)."""
    return bool(p.get("target_only")) or "CollideOnlyWithTargetModel" in (p.get("other") or ())


def _reach_of(p, placement, attack_range):
    """Track length one projectile sweeps (see Source.reach): its own
    diameter plus a bloon's (8 units radius) on each side, plus a share of
    the distance it flies (TRAVEL_OVERLAP: darts cross the lane at an angle),
    counting at most twice the attack's range of flight (beyond that it is
    past the bloons it was fired at; boomerangs live long but loop back)."""
    if _target_only(p):
        return 0.0                       # hits its target only (sniper bullets, druid vines)
    if placement == "track":
        return math.inf                  # waits on the track: every passing bloon meets it
    radius = p.get("radius", 0.0)
    travel = (p.get("speed") or 0.0) * (p.get("lifespan") or 0.0)
    if attack_range and attack_range < 1000.0:
        travel = min(travel, 2.0 * attack_range)
    return 2.0 * (radius + 8.0) + TRAVEL_OVERLAP * travel


def _zone_wide(p, attack_range):
    """A stationary blast as wide as the tower's range (Ice Monkey's freeze)."""
    return p.get("motion") in ("static", "instant") and attack_range > 0 and p.get("radius", 0.0) >= 0.8 * attack_range


def _single_hits(p):
    """Hits one projectile can land on one bloon: 1, or more for lingering
    projectiles that may hit again (ClearHitBloons / RefreshPierce)."""
    life = p.get("lifespan") or 0.0
    again = p.get("rehit_interval") or p.get("pierce_refresh")
    if again and life:
        return max(1.0, min(p.get("pierce", 1.0), life / max(again, 1e-3)))
    return 1.0


# Lingering patches whose pierce comes back (docs/model_fix_plan.md item 11,
# docs/model_audit_magic.md finding 4): Wall of Fire (10 pierce every
# 0.15 s for 4.5 s), the Druid of the Jungle's brambles (20 pierce every
# 0.3 s for 4.5 s), Mortar Blooncineration's wall, the Mermonkey's trance.
# A patch got one load of pierce and a fixed count of hits: Wall of Fire 10
# where the game gives it up to 300 in a dense stream, a bramble 15 even on
# a lone bloon that crosses its 2-unit circle in three ticks. False reads
# them as before.
#
# Calibrated against item 10: AUC 0.817 -> 0.818, rounds at or above 2.0
# that leaked 0.52% -> 0.53% (0.53% at the matched cut): neutral.
REFRESH_RATING = True


def _refresh_of(p):
    """Seconds between pierce refreshes of a patch that lies still (static
    or instant, with RefreshPierceModel: the export's "pierce_refresh"), 0
    for any other projectile or with REFRESH_RATING off."""
    if not REFRESH_RATING or p.get("motion") not in ("static", "instant"):
        return 0.0
    return float(p.get("pierce_refresh") or 0.0) if p.get("lifespan") else 0.0


# A patch's pierce over a packed group (GROUP_ZONE_CAP's lots): the group
# crosses it once, so the pierce comes back only while it crosses (not for
# the patch's whole life), and the layers of a bloon popped on the patch
# share that pierce instead of each getting all of it. Without these a
# Druid of the Jungle's 12 s bramble (30 pierce every 0.2 s) was credited
# its pierce once per layer of a ceramic's tree - ~1,800 hits on the shells,
# ~1,800 on the Rainbows, ~1,800 on the Pinks ... - and the brambles alone
# lifted round 63 of Bloody Puddles Impoppable from 0.31 to 1.85 on the
# board that leaked it 20+ times (loss case 20261212_120755: a snake of
# Pinks from the first ceramic burst ran past every druid off the middle
# lane's exit 4 s into the round; tests/test_bp_r63_pink_stream_offline.py).
# False reads patches as before.
PATCH_PASSAGE_RATING = True


def _patch_hits(src, lay, rho, group=None):
    """Hits one lingering patch lands over its life (Source.refresh): its
    pierce every refresh, pierce x life / refresh in all, but no more than
    the bloons that cross it while it lies there (1 + rho x (v x life +
    its width)) times the ticks each spends inside ((width) / v / refresh,
    at least 1, at most life / refresh), width = 2 x (patch radius + bloon
    radius). A bloon of base speed v (the layer's: the mode's speed factor
    is not known here) crossing a 15-unit Wall of Fire takes about ten
    ticks; a dense stream fills its 300 hits.

    The bloons that cross it are never more than the spawn group sent down
    this route (group: the lot's Lot.group, GROUP_ZONE_CAP), the same cap
    the zones get (_zone_for_group). Without it a Druid of the Jungle's
    12 s bramble (0-4-x) read a 40-ceramic burst packed 4 to a unit as
    235 ceramics walking over it: the vines of eight druids were credited
    ~10,000 of round 63's 14,413 RBE on Bloody Puddles Impoppable, the
    board was rated 4.6 on every lane, and the middle lane's burst leaked
    in 19 games of 19 (2026-12-10..12; tests/test_bp_r63_bramble_offline.py)."""
    v = max(lay.speed, 1e-3)
    width = 2.0 * (src.patch_radius + lay.radius)
    ticks = max(1.0, min(src.life / src.refresh, math.ceil(width / v / src.refresh)))
    passing = 1.0 + rho * (v * src.life + width)
    budget = src.pierce * src.life / src.refresh
    if GROUP_ZONE_CAP and group is not None:
        passing = min(passing, max(group, 1.0))
        if PATCH_PASSAGE_RATING:
            # the group walks over the patch once: its pierce comes back only
            # while the group is crossing it, not for the patch's whole life
            lying = min(src.life, (passing / max(rho, 1e-9) + width) / v)
            budget = src.pierce * max(1.0, lying / src.refresh)
            # ... and the children the patch pops come out on it and take
            # their hits out of the same pierce: this layer gets its share
            # of the health of the whole tree
            budget *= lay.hp / max(rbe(lay.id), lay.hp, 1e-9)
    return min(budget, passing * ticks)


# The Druid of the Jungle's vine holds one bloon at a time and grabs the
# next only when it has digested the last: its cooldown is the larger of
# its 2.6 s and 1.4 s + (sqrt(lives the bloon costs) + 1, + 2 for a lead)
# / 4 - 4.2 s on a ceramic, 3.35 s on a lead or a rainbow
# (fandom:Druid_of_the_Jungle; docs/model_fix_plan.md item 13,
# docs/model_audit_magic.md finding 11). 1.4 s is the game model's
# destroyAfterPopTime (the export's "digest"); the rest is the wiki's
# formula. False grabs at the plain 2.6 s again.
#
# Calibrated against item 11: AUC 0.818 -> 0.818, rounds at or above 2.0
# that leaked 0.53% -> 0.53% (few logged boards hold the druid).
DIGEST_RATING = True


def _digest_time(src, lay):
    """Seconds a vine (Source.digest) is busy with one bloon of this layer."""
    lead = 2.0 if "lead" in lay.immune else 0.0
    return src.digest + (math.sqrt(max(lay.leak, 0.0)) + 1.0 + lead) / 4.0


def _thrown_off(spawn):
    """Is this spawn a piece thrown off where its carrier struck a bloon,
    flying away from it (Shrapnel, Frag), rather than a blast centred on the
    spot (a bomb's Explosion), which takes in the struck bloon too?"""
    sub = spawn.get("projectile") or {}
    return spawn.get("on") == "contact" and sub.get("motion") not in (None, "static", "instant")


def _carrier_of(p):
    """(damage, immune, bonus) of projectile p's own hit (see Source.carrier)."""
    hit = p.get("damage") or {}
    return float(hit.get("amount", 0.0)), _immune_set(hit), p.get("bonus") or {}


def _left_at_spot(carrier, lay):
    """Does the carrier's hit on a bloon of layer `lay` pop it and leave
    children on the spot? Then the pieces thrown off there have bloons to
    hit next to them: the children (a 7-damage bullet on a lead leaves
    greens; on a pink it leaves nothing)."""
    damage, immune, bonus = carrier
    if immune & lay.immune or lay.moab:
        return False
    for key, b in bonus.items():
        if key in lay.tags:
            damage = damage * b["mult"] + b["add"]
    return lay.hp <= damage < rbe(lay.id)


def _impact_pierce(p):
    """Pierce of projectile p for counting its hits.

    An impact projectile - one that bursts when its pierce runs out (an
    "exhaust" spawn) - is capped at its maxPierce (the export's
    "max_pierce"): the Monkey Sub's Airburst dart has pierce 2 but maxPierce
    1, and the wiki gives it "1 impact" before it splits
    (fandom:Airburst_Darts; docs/model_audit_military.md M4). Other
    projectiles keep their pierce: what maxPierce means for them (Glue
    Gunner globs carry 4 / 1) is not confirmed."""
    pierce = max(1.0, p.get("pierce", 1.0))
    cap = p.get("max_pierce")
    if cap and cap < pierce and any(s.get("on") == "exhaust" for s in p.get("spawn", [])):
        pierce = max(1.0, cap)
    return pierce


def _alternative_spawns(spawns):
    """The spawns of a projectile, with "expire" spawns left out where the
    same projectile is also spawned on "exhaust".

    The two are alternatives: a projectile either uses up its pierce
    (exhaust: it hit) or lives out its lifespan (expire: it missed), never
    both. The model assumes projectiles never miss, so the exhaust one
    stands. Counting both credited every Monkey Sub Airburst dart with two
    bursts of splits (88% of a 2-0-4's crowd rating: docs/model_audit_
    military.md M4) and every Spiked Mine with two explosions
    (docs/model_audit_support_heroes.md S5: "Upon lifespan expiry, create
    two instances of Explosion. Upon pierce expiry, create one instance" -
    on a busy round the mine is exhausted)."""
    on_exhaust = {(sp.get("projectile") or {}).get("name") for sp in spawns if sp.get("on") == "exhaust"}
    return [sp for sp in spawns
            if not (sp.get("on") == "expire" and (sp.get("projectile") or {}).get("name") in on_exhaust)]


def _pierce_cost(p):
    """{bloon tag ("" = every bloon): extra pierce a hit on it uses up} of
    projectile p (CollideExtraPierceReductionModel, the export's
    "extra_pierce_cost"). Frag Bombs' frags have pierce 2 and cost 1 more
    per hit: one hit each, as the wiki gives them "1 pierce"
    (fandom:Frag_Bombs_(BTD6); docs/model_audit_primary.md F11)."""
    return {k: float(v) for k, v in (p.get("extra_pierce_cost") or {}).items() if v}


# The effects of a hit that hold bloons back (_Controls). "removes" (camo)
# and "debuff" act on the damage of other towers instead.
CONTROL_EFFECTS = ("stun", "slow", "freeze", "maim", "pushback", "blowback", "debuff", "removes")


def _controls_of(p):
    """Does projectile p do something to bloons the model counts besides
    damage (CONTROL_EFFECTS)? A glue projectile does no damage and was no
    source at all: every Glue Gunner below 0-0-5 was worth nothing
    (docs/model_audit_primary.md F1)."""
    if not STATUS_RATING:
        return False
    eff = p.get("effects") or {}
    return any(k in eff for k in CONTROL_EFFECTS) and not (
        set(eff) <= {"removes"} and "camo" not in (eff.get("removes") or ()))


def _psi_grip(p):
    """Psi's grip (the export's "psi": PsiEffectModel) as an instakill.

    Psi's projectile does no damage itself: it holds one bloon, which takes
    per_tick every `tick` seconds until it is gone or max_duration ends - an
    instakill that takes time, 0.15 s per layer of health from level 2, 4
    damage per 0.1 s on MOAB-class from level 14 (fandom:Psi_(BTD6);
    docs/model_audit_magic.md finding 16). So one grip destroys a whole
    bloon of up to max_duration / tick x per_tick health (a hit of that
    damage: _Rates._compute counts it as a whole-bloon kill), one grip per
    attack at a time, the cooldown running once it ends; and a held bloon
    loses no more than per_tick / tick a second (Source.grip_rate): a MOAB
    loses 40 HP a second to one attack at level 14, not the 600 a grip can
    deal over its 15 s. Read
    as a 0-damage hit, Psi was worth nothing; read as damage over time on
    every bloon at once, one Psi rated Erosion Reverse's rounds 18-22 near
    15 where the game leaked (docs/model_fix_plan.md item 7 calibration)."""
    g = p["psi"]
    tick = max(float(g.get("tick") or 1.0), 1e-3)
    per_tick = float(g.get("per_tick") or 0.0)
    total = per_tick * max(1.0, math.floor(float(g.get("max_duration") or tick) / tick))
    hit = p.get("damage") or {}
    return dict(p, damage=dict(hit, amount=total), grip_rate=per_tick / tick)


def _flatten_projectile(p, shots, shots_single, attack, camo_chain, placement, radial, travel, out, depth=0,
                        subtower_cap=MAX_SUBTOWERS, carrier=None):
    """Add the damage sources of projectile p (and what it spawns) to out.
    carrier: p was thrown off where this projectile hit struck a bloon
    (_thrown_off; Source.carrier)."""
    if not p or depth > 8:
        return
    if p.get("psi"):
        p = _psi_grip(p)
    camo = camo_chain and p.get("camo", False)
    attack_range = attack.get("range", 0.0)
    if (p.get("damage") or p.get("dot") or _controls_of(p)) and not p.get("hits_nothing"):
        # a damage source: direct damage, damage over time (corrosive glue,
        # burns), or both; a DoT-only projectile does 0 on the hit itself
        dot = p.get("dot") or {}
        ticks = math.floor((dot.get("lifespan") or 0.0) / max(dot.get("interval") or 1.0, 1e-3)) if dot else 0
        hit = p.get("damage") or {"amount": 0.0, "immune": dot.get("immune", [])}
        dot_tags = frozenset(dot.get("only_tags", []))
        out.append(Source(
            name=f"{attack.get('name')}>{p.get('name')}",
            shots=shots, shots_single=shots_single,
            pierce=_impact_pierce(p),
            damage=hit.get("amount", 0.0),
            # The hit's damage type decides what the projectile can touch; a
            # DoT-only projectile (corrosive glue) uses the DoT's. The burn is
            # applied only by a hit that damages, and has immunities of its
            # own (dot_immune). Intersecting the two let Spiked Mines (an
            # explosion immune to black, a burn immune to purple) damage
            # black bloons and DDTs on R95 and R99
            # (docs/model_audit_support_heroes.md S5, fandom:Spiked_Mines).
            immune=_immune_set(hit),
            dot_immune=_immune_set(dot) if dot else frozenset(),
            bonus=p.get("bonus") or {},
            camo=camo,
            only_tags=frozenset(p.get("only_tags", [])) | frozenset(attack.get("only_tags", []))
            | (dot_tags if not p.get("damage") else frozenset()),
            excluded_tags=frozenset(p.get("excluded_tags", [])) | frozenset(attack.get("excluded_tags", [])),
            reach=_reach_of(p, placement, attack_range),
            zone_wide=_zone_wide(p, attack_range),
            single_hits=_single_hits(p),
            placement=placement, radial=radial, travel=travel, range=attack_range,
            bank=(p.get("lifespan") or 0.0) if placement == "track" else 0.0,
            lasts_rounds=bool(p.get("lasts_rounds")),
            dot_total=dot.get("amount", 0.0) * ticks if dot else 0.0,
            dot_rate=(dot.get("amount", 0.0) / max(dot.get("interval") or 1.0, 1e-3)) if dot else 0.0,
            camo_shared=bool(attack.get("camo_shared")) and not camo,
            off_struck=carrier is not None,
            carrier=carrier,
            blast=(p.get("radius") or 0.0) if placement == "drop" else 0.0,
            over_track_only=placement == "drop" and bool(attack.get("over_track_only")),
            cooldown=attack.get("cooldown", 0.0) if placement == "drop" else 0.0,
            pierce_cost=_pierce_cost(p),
            rear_fov=float(attack.get("rear_fov") or 0.0),
            spray=float(attack.get("spray") or 0.0) if depth == 0 else 0.0,
            refresh=_refresh_of(p),
            life=float(p.get("lifespan") or 0.0),
            patch_radius=float(p.get("radius") or 0.0),
            digest=float(attack.get("digest") or 0.0),
            zone_radius=attack.get("zone_radius"),
            zone_fixed=bool(attack.get("zone_fixed")),
            grip_rate=float(p.get("grip_rate") or 0.0),
            effects=dict(p.get("effects") or {}),
        ))
    pierce = max(1.0, _impact_pierce(p) / (1.0 + _pierce_cost(p).get("", 0.0)))
    if "CollideOnlyWithTargetModel" in (p.get("other") or ()):
        # it touches the one bloon it grabbed: one contact, one spawn (a
        # vine's thorn patch), not CONTACTS_PER_CARRIER of its 9,999,999
        # pierce. (Sniper bullets with pierce 3-5 and Shrapnel are
        # target-only too and still count two contacts: left as calibrated.)
        pierce = 1.0
    contacts = min(pierce, CONTACTS_PER_CARRIER)
    contacts_single = min(pierce, _single_hits(p))
    life = p.get("lifespan") or 0.0
    for s in _alternative_spawns(p.get("spawn", [])):
        n = s.get("count", 1.0)
        sub = s.get("projectile")
        on = s.get("on")
        if on == "contact":
            k, k1 = contacts * n * s.get("chance", 1.0), contacts_single * n * s.get("chance", 1.0)
        elif on == "interval" and s.get("once"):
            # emitted a single time, `every` seconds after the carrier appears
            # (CreateProjectileOnIntervalModel.onlyEmitOnce): an Abyss
            # Dweller's tentacle strikes once per rise, not once per 0.15 s of
            # the 1-1.5 s it stays up
            k = k1 = n
        elif on == "interval":
            k = k1 = n * (life / s["every"] if life and s.get("every") else 1.0)
        elif on == "pierce":
            step = s.get("pierce_step") or 1.0
            k = n * min(s.get("max_times", 1e6), pierce / step)
            k1 = n * min(s.get("max_times", 1e6), contacts_single / step)
        elif on == "lightning":
            # a lightning bolt jumps on to `count` more targets: more of the same projectile
            k = k1 = n
            sub = dict(p, spawn=[s2 for s2 in p.get("spawn", []) if s2.get("on") != "lightning"])
        else:                                        # exhaust, expire, blocker: once per projectile
            k = k1 = n
        _flatten_projectile(sub, shots * k, shots_single * k1, attack, camo, placement, radial, travel, out, depth + 1,
                            carrier=_carrier_of(p) if _thrown_off(s) else None)
    for t in p.get("subtowers", []):
        # sub-towers made by this projectile (an Engineer's sentries): as many
        # stand at once as are made during one lifespan, up to the cap
        lifespan = t.get("lifespan")
        alive = min(subtower_cap, shots * lifespan) if lifespan else min(subtower_cap, max(1.0, shots * 30.0))
        alive *= t.get("share", 1.0)         # one of several sentry types per spawn
        for a in t.get("attacks", []):
            _flatten_attack(a, out, multiplier=alive * _plane_share(t, a), depth=depth + 1,
                            parent_camo=camo_chain, tower_range=t.get("range"))


def _plane_share(subtower, attack):
    """Share of a sub-tower attack's shots the model counts.

    A map-wide sub-tower is a plane its tower launches (the Aircraft Carrier's
    and Carrier Flagship's BuccaneerPlane): it circles the way a Monkey Ace's
    plane does, so its attacks get the same share of the track
    (AIR_PATTERN_EFFICIENCY). Its attacks have no range of their own (the
    export gives them the whole map and no flight pattern), and the model
    used to count them at full rate on the whole track; on Frozen Over CHIMPS
    (2026-11-05, lost at round 56) that made two carriers look several times
    stronger than they were. MOAB-only missiles seek their target wherever it
    is and keep their full rate, as the Ace's own Anti-MoabMissile does."""
    if not subtower.get("global"):
        return 1.0                       # sentries and the like stand still in their own range
    if set(attack.get("only_tags") or ()) == {"Moabs"}:
        return 1.0
    return AIR_PATTERN_EFFICIENCY


def _trigger_rates(weapons):
    """{index of a triggered weapon: the rate it really fires at}.

    A weapon fired by another (FireAlternateWeaponModel) shoots at that
    one's rate; its own rate (0.05 s) is only a readiness check. The export's
    `fires_weapon` index is used when it points at a triggered weapon;
    otherwise the trigger is the nearest untriggered weapon before it, as the
    export lists each primary right before its secondary. (The buccaneer's
    Grape Shot and Cannon pairs carried indexes that point at the primary
    itself or past the list: their secondaries were counted at 20 shots a
    second - 100 Grape Shot shots/s instead of 3.7 - and boat builds were
    rated many times too strong.)"""
    rates = {}
    for i, w in enumerate(weapons):
        j = w.get("fires_weapon")
        if j is not None and j != i and 0 <= j < len(weapons) and weapons[j].get("triggered"):
            rates.setdefault(j, w.get("rate", 1.0))
    for i, w in enumerate(weapons):
        if w.get("triggered") and i not in rates:
            prev = next((k for k in range(i - 1, -1, -1) if not weapons[k].get("triggered")), None)
            if prev is not None:
                rates[i] = weapons[prev].get("rate", 1.0)
    return rates


def _attack_range(a, tower_range):
    """The range an attack really works in. An attack without a range check
    of its own (range >= 1000 in the model) reaches what the export's
    "unbounded" says: the whole map ("map", kept as it is), the circle its
    projectiles sweep around the tower ("self": Glaive Lord's orbiting
    glaives, own_radius), or the tower's range ("tower": Master Bomber's
    sticky bombs). An export without the field is read as before: map-wide."""
    unbounded = a.get("unbounded")
    if unbounded == "self":
        return a.get("own_radius") or tower_range or a.get("range", 0.0)
    if unbounded == "tower" and tower_range:
        return tower_range
    return a.get("range", 0.0)


def _sector_shares(a):
    """(crowd, single): the share of its shots an attack fires when it may
    only pick targets inside a sector of the circle around its tower (the
    export's "sector", in degrees; (1, 1) without one).

    single - one lone bloon walking past is inside a sector of s degrees for
    s / 360 of its way through the range, and the attack has nothing to shoot
    at for the rest.
    crowd - with bloons all along the track, the attack fires whenever its
    sector holds a piece of track. Seen from a tower beside it the track
    covers at most TRACK_ARC_DEG of the circle, so of a ring of such attacks
    that share is busy at once.

    The Abyss Dweller (Mermonkey 3-x-x) is the case: eight tentacle attacks
    of 45 degrees each. Counted all round, with every tentacle striking the
    same bloon, three of them were rated at about 450 damage a second against
    a BFB; Quad Deflation (2026-11-11, case 20261111_210232) relied on them,
    was rated 8.18 for round 60 and its BFB crossed untouched."""
    sector = a.get("sector")
    if not sector or sector >= 360.0:
        return 1.0, 1.0
    return min(1.0, max(sector, TRACK_ARC_DEG) / 360.0), sector / 360.0


def _drops_under_plane(a, w):
    """Does weapon w of attack a drop its bombs under a circling plane?

    Monkey Ace pineapples (0-1-x, 0-2-x) and Bomber Ace / Ground Zero bombs
    (0-3-x and up) are an AttackAirUnitModel with no range check: the export
    marks them "unbounded": "map", and the model used to read that as
    "anywhere on the map". In the game the bomb falls to the ground under
    the plane (FallToGroundModel) and explodes there, and the Bomber Ace
    weapon only fires while the plane is over the track
    (CheckAirUnitOverTrackModel, the export's "over_track_only";
    fandom:Bomber_Ace, fandom:Exploding_Pineapple). Read as map-wide, the
    bombs made up 91% of a 2-3-0 ace's rating and Ground Zero's 15-damage,
    40-pierce bombs made a 2-4-0 look like a whole-map carry
    (docs/model_audit_military.md, M1). The plane's darts circle the
    tower (pattern_radius) and keep their "air" reading."""
    p = w.get("projectile") or {}
    return bool(a.get("air") and not a.get("pattern_radius")
                and (w.get("over_track_only") or "FallToGroundModel" in (p.get("other") or ())))


# Aimed sprays read as aimed (docs/model_fix_plan.md item 10): a volley is
# fired all around only when its fan is at least RADIAL_SPRAY_DEG (a Tack
# Shooter's ring is 360). Triple Shot (30), Sun Avatar (30), Bloonjitsu
# (45), Grandmaster (72), the Druid's thorns (25) and the Desperado's
# shotgun (35) fan out from the shot at their target, and were cut to the
# share of all directions that cross the lane - about 40% beside a straight
# track (docs/model_audit_magic.md finding 3, primary F8). False reads every
# volley of 3 or more as before.
#
# Calibrated against item 9: AUC 0.814 -> 0.817, rounds at or above 2.0
# that leaked 0.52% -> 0.52%, held rounds under 2.0 51.2% -> 49.4%.
SPRAY_RATING = True
RADIAL_SPRAY_DEG = 180.0


def _spray(w, p, placement, a):
    """(radial, attack) for weapon w firing projectile p: whether its volley
    is fired all around, and the attack with "spray" set to the fan of an
    aimed volley (Source.spray). Without the export's "spray" (or with
    SPRAY_RATING off) a volley of 3 or more is radial, as before."""
    moving = (p or {}).get("motion") in ("straight", "path") and placement != "track"
    fan = w.get("spray")
    if not SPRAY_RATING or fan is None:
        return w.get("count", 1.0) >= 3 and moving, dict(a, spray=0.0)
    if fan >= RADIAL_SPRAY_DEG:
        return moving and w.get("count", 1.0) >= 2, dict(a, spray=0.0)
    return False, dict(a, spray=float(fan) if moving and w.get("count", 1.0) >= 2 else 0.0)


def _flatten_attack(a, out, multiplier=1.0, depth=0, parent_camo=True, follows=False, tower_range=None):
    """Add an attack's damage sources (per weapon) to out.
    follows: the tower is a helicopter that flies to the bloons (global reach).
    tower_range: the owning tower's range (see _attack_range)."""
    targeting = a.get("targeting", "normal")
    if targeting in ("point", "cursor") and not AIM_POINT_RATING:
        return
    a = dict(a, range=_attack_range(a, tower_range))
    share_crowd, share_single = _sector_shares(a)
    if targeting in ("point", "cursor"):
        placement = "point"               # fired at a set point: _point_station
        camo_chain = a.get("camo", False)
    elif targeting in ("track", "random"):
        placement = "track"
        camo_chain = True                 # thrown onto the track: sees nothing, hits what passes
    elif a.get("air") and a.get("pattern_radius"):
        placement = "air"
        camo_chain = a.get("camo", False)
    elif follows or a.get("air") or a.get("range", 0.0) >= 1000.0:
        placement = "global"
        camo_chain = a.get("camo", False)
    else:
        placement = "aimed"
        camo_chain = a.get("camo", False)
    weapons = a.get("weapons", [])
    trigger_rate = _trigger_rates(weapons)
    attack_placement, attack = placement, a
    for i, w in enumerate(weapons):
        placement, a = attack_placement, attack
        if _drops_under_plane(a, w):
            placement = "drop"
            a = dict(a, over_track_only=bool(w.get("over_track_only")))
        rate = w.get("rate", 1.0)
        if w.get("triggered"):
            if i not in trigger_rate:
                continue      # nothing fires it: its own rate is only a readiness check
            rate = trigger_rate[i]
        rate = max(rate, w.get("rate_min", 0.0), 1e-3)
        if placement == "drop":
            a = dict(a, cooldown=rate)      # for the over-track volleys (_drop_share)
        shots = multiplier * w.get("count", 1.0) * w.get("burst", 1.0) / rate
        p = w.get("projectile")
        life = (p or {}).get("lifespan") or 0.0
        if w.get("projectile_limit") and life > 0:
            # only so many of its projectiles may exist at once
            shots = min(shots, multiplier * w["projectile_limit"] / life)
        cap = w.get("max_subtowers") or MAX_SUBTOWERS
        radial, a = _spray(w, p, placement, a)
        travel = ((p or {}).get("speed") or 0.0) * ((p or {}).get("lifespan") or 0.0)
        if w.get("crit") and p and p.get("damage"):
            # one shot in `every` does crit damage instead: average it in
            c = w["crit"]
            extra = (c["damage"] - p["damage"]["amount"]) / max(c["every"], 1.0)
            p = dict(p, damage=dict(p["damage"], amount=p["damage"]["amount"] + max(0.0, extra)))
        crowd, single = shots * share_crowd, shots * share_single
        if w.get("triggered"):
            # A weapon fired by another one (FireWhenAlternateWeaponIsReady:
            # every such weapon in the export is a Buccaneer's "Secondary"
            # dart, grape shot or cannon) shoots a second copy at 180 degrees
            # "if bloons are detected behind" (fandom:Grape_Shot_(BTD6),
            # fandom:Destroyer_(BTD6)). It used to fire at its trigger's full
            # rate; station_for now keeps it only where the boat's range
            # holds track behind it as well, inside the cone its target must
            # stand in (the export's "target_fov": 90 degrees; _rear_copies,
            # docs/model_audit_military.md M5).
            a = dict(a, rear_fov=w.get("target_fov") or 180.0)
        main_share = 1.0
        if DIGEST_RATING and (p or {}).get("digest"):
            # a Druid of the Jungle's vine: it and the brambles it leaves
            # come no faster than it digests its bloon (_digest_time)
            a = dict(a, digest=float(p["digest"]))
        if w.get("alternate"):
            # every `every`-th shot fires the alternate projectile INSTEAD of
            # the normal one: Recursive Cluster's "every second shot,
            # replaced with Recursive Bomb" (fandom:Recursive_Cluster), the
            # Spectre's barrage that "alternates between launching Dart and
            # Shell" (fandom:Spectre_(BTD6)), a Ninja's every-4th Flash Bomb.
            # Both used to be counted at the normal shot's full rate
            # (docs/model_audit_primary.md F9, military M8).
            main_share = 1.0 - 1.0 / max(w["alternate"].get("every", 1.0), 1.0)
        _flatten_projectile(p, crowd * main_share, single * main_share, a, camo_chain and parent_camo, placement,
                            radial, travel, out, depth, subtower_cap=cap)
        if w.get("alternate"):
            alt = w["alternate"]
            # the replaced shots fire the alternate's own emission instead of the weapon's
            k = alt.get("count", 1.0) / max(w.get("count", 1.0), 1.0) / max(alt.get("every", 1.0), 1.0)
            _flatten_projectile(alt["projectile"], crowd * k, single * k, a, camo_chain, placement, radial, travel,
                                out, depth)
        if w.get("extra_projectile"):
            _flatten_projectile(w["extra_projectile"], crowd, single, a, camo_chain, placement, radial, travel,
                                out, depth)


def _pulse_at_tower(a, entry):
    """An attack the export calls map-wide ("unbounded": "map") whose every
    projectile is a static pulse, on a tower that stays where it stands (no
    air unit, not aimed by hand), works only around the tower: read it as
    "self" with its pulses' radius as own_radius. Returns the attack as it is
    otherwise.

    The case: the Monkey Sub's submerged pulse (3-x-x Submerge and Support,
    4-x-x Bloontonium Reactor). The export marks it "map" because the sub is
    a map-wide tower in the game's model (TowerModel.isGlobalRange, for
    Advanced Intel), so the damage model let one Reactor's 100-pierce
    radiation burn the whole track. Bazaar Half Cash (2026-11-09 08:45 and
    21:03, loss cases 20261109_084520 / 20261109_210310) stood three
    Reactors in the canal; the model rated round 63 2.20 (1.51 without one
    Reactor), and the round's ceramics and leads took 100 lives in nine
    seconds. In the game the pulse is a 52-unit circle around the sub."""
    if a.get("unbounded") != "map" or a.get("air") or entry.get("air_unit") \
            or a.get("targeting") in ("point", "cursor"):
        return a
    projectiles = [w.get("projectile") or {} for w in a.get("weapons", [])]
    if not projectiles or any(p.get("motion") != "static" for p in projectiles):
        return a
    radius = max(p.get("radius") or 0.0 for p in projectiles)
    if radius <= 0.0:
        return a
    return dict(a, unbounded="self", own_radius=radius)


def _zone_radius(a, entry):
    """{"zone_radius", "zone_fixed"} for a tower's own attack a: the circle
    around the tower that attack works in, when it is not the tower's range.

    A station used to give every source of a tower the tower's largest
    reach. Glaive Lord's orbiting glaives (a 30-unit circle, "unbuffable
    range": fandom:Glaive_Lord_(BTD6)) were credited over the 43-unit throw
    circle, and a Desperado's 40-unit pistol over its 80-unit rifle circle
    (docs/model_audit_primary.md F4). Now each attack keeps its own radius:
    its range, or for an attack that sweeps the tower's own spot ("self")
    its projectiles' radius, which range buffs do not change. Attacks of a
    plane (pattern) and map-wide ones keep the tower's reach (None)."""
    if a.get("pattern_radius") or a.get("air"):
        return {}
    if a.get("unbounded") == "self":
        radius = a.get("own_radius") or 0.0
        return {"zone_radius": radius, "zone_fixed": True} if radius > 0.0 else {}
    radius = _attack_range(a, entry.get("range"))
    radius = min(radius, _radial_travel(a))
    if 0.0 < radius < 1000.0:
        return {"zone_radius": radius}
    return {}


def _radial_travel(a):
    """How far the blades of an attack that sprays all around fly (speed x
    lifespan of a straight projectile, spray of 180 degrees or more), or inf.

    Blade and Super Maelstrom have "Full Map Range" (range 999) but are a
    rotating spray from the tack itself: 4 blades every 0.045 s at 150 units
    a second for 2 s (fandom:Super_Maelstrom; the export agrees), so they
    reach 300 units of it. Credited over 999 they swept every track of the
    map (re-check of phase 2's x2.67, docs/model_fix_plan.md phase 2b C)."""
    out = math.inf
    for w in a.get("weapons", []):
        p = w.get("projectile") or {}
        if (w.get("spray") or 0.0) >= 180.0 and p.get("motion") == "straight" and p.get("speed")                 and p.get("lifespan") and not p.get("spawn"):
            out = min(out, float(p["speed"]) * float(p["lifespan"]))
    return out


SUBMERGED_PREFIX = "SubmergedAttack"


def _surfaced_or_submerged(entry):
    """The attacks a tower uses as the bot plays it.

    A Monkey Sub with Submerge and Support (3-x-x and up) has a submerged
    attack (the export's "SubmergedAttack..." pulse) beside its darts.
    Upgrading sets Submerge targeting by itself and the bot never changes
    it, and "while set on Submerge targeting, it cannot attack with darts"
    (fandom:Submerge_and_Support_(BTD6), fandom:Bloontonium_Reactor). The
    darts were counted on top of the pulse (docs/model_audit_military.md
    M12); now such a sub has only its submerged attacks."""
    attacks = entry.get("attacks", [])
    submerged = [a for a in attacks if str(a.get("name", "")).startswith(SUBMERGED_PREFIX)]
    return submerged or attacks


# The Skywarden's export holds two weapons in one attack at the same rate, a
# straight MainWeapon and a seeking LongWeapon, and every crosspath with a
# MainWeapon has its LongWeapon beside it. Counted both, a skywarden pops 3.9
# layers a second at tier 0 where a druid pops 4.5 and a dart 2.1; live it
# popped about half of that, the one-weapon figure (1.9): Encrypted CHIMPS
# 2026-12-06 52 pops against a druid's 102 over rounds 6-7, Ascent 45 against
# 90 a tower-round over rounds 6-14 (docs/backlog.md 116), and the skywarden
# opening boards lost at margins of 1.5-2.5 (docs/early_round_model.md). The
# game fires one of the two at a time, by how far the target is (the
# decompiled SkywardenAttack behaviour was not read; either weapon gives the
# same rate, pierce and damage). True keeps the MainWeapon only.
SKYWARDEN_ONE_WEAPON = True
ONE_OF_TWO_WEAPONS = {"skywarden": ("MainWeapon", "LongWeapon")}   # kind: (kept, dropped)


def _one_weapon(kind, attacks):
    """`attacks` of a tower of this kind with the duplicate weapon of
    ONE_OF_TWO_WEAPONS left out of every attack that holds both."""
    pair = ONE_OF_TWO_WEAPONS.get(kind)
    if not pair or not SKYWARDEN_ONE_WEAPON:
        return attacks
    kept, dropped = pair
    out = []
    for a in attacks:
        names = [w.get("name") for w in a.get("weapons", [])]
        if kept in names and dropped in names:
            a = dict(a, weapons=[w for w in a["weapons"] if w.get("name") != dropped])
        out.append(a)
    return out


# ===========================================================================
# Heroes
# ===========================================================================

# Heroes are rated (docs/model_fix_plan.md item 7, docs/model_audit_support_
# heroes.md finding 1). Before, every consumer dropped the hero: the optimizer
# paid $540-2,160 for it and counted nothing, so it never chose one by value,
# and Etienne's map-wide camo or Obyn's Druid buffs were invisible. A hero is
# a tower of kind "hero:<id>" whose tiers are (level,), at the level the
# bot's own estimate gives for the round (abilities.estimate_hero_level);
# forecast.py and tools/optimize_builds.py add it to the board. False leaves
# every hero out again, as before phase 2.
#
# Calibrated on the same 7,735 journal rounds as phase 1 (526 leaked; the
# hero at its estimated level, Monkey Education counted outside CHIMPS):
# separation of leaked from held rounds (AUC) 0.805 -> 0.815, rounds at or
# above 2.0 that leaked 0.52% -> 0.52%, at or above 1.5 0.63% -> 0.64%,
# and held rounds under 2.0 58.9% -> 56.6% (the planner over-defends fewer
# of them). Obyn boards rose a median x1.03, Quincy x1.01, Psi x1.15.
HERO_RATING = True

HERO_PREFIX = "hero:"

# Heroes whose export cannot be rated as it stands. Corvus's mana spells
# (Ancestral Might, Malevolence) are exported as permanent attacks, while in
# the game they cost mana and drain it every second, and his permanent
# Spirit is missing (fandom:Corvus; audit section 4.2): rated from the
# export he would read as the strongest hero in the game. He stays out
# until his spellbook is modelled.
UNRATED_HEROES = {"corvus": "mana spells exported as permanent attacks; spellbook not modelled"}


def hero_kind(hero):
    """The model's tower kind of a hero ("obyn" -> "hero:obyn")."""
    return HERO_PREFIX + str(hero)


def hero_of(kind):
    """The hero id of a hero kind ("hero:obyn" -> "obyn"), or None for a tower."""
    return kind[len(HERO_PREFIX):] if isinstance(kind, str) and kind.startswith(HERO_PREFIX) else None


def hero_entry(hero, level):
    """The exported model of one hero level (attacks.json "heroes"), or None
    (no such hero, or one of UNRATED_HEROES)."""
    if hero in UNRATED_HEROES:
        return None
    levels = ((attacks().get("heroes") or {}).get(hero) or {}).get("levels") or {}
    if not levels:
        return None
    top = max(int(k) for k in levels)
    return levels.get(str(min(max(int(level), 1), top)))


def _hero_weapons(entry):
    """A hero level with Quincy's LongWeapon left out where a MainWeapon fires
    beside it: since v57 the long shot is his Focus mode, an alternative to
    the main arrow at the same rate, not a second arrow (fandom:Quincy_(BTD6);
    docs/model_audit_primary.md section 4). Counted as well it doubled him."""
    out = []
    for a in entry.get("attacks", []):
        names = {w.get("name") for w in a.get("weapons", [])}
        if "MainWeapon" in names and "LongWeapon" in names:
            a = dict(a, weapons=[w for w in a["weapons"] if w.get("name") != "LongWeapon"])
        out.append(a)
    return dict(entry, attacks=out)


def _subtower_buffs(entry):
    """Support buffs carried by the sub-towers a tower makes (its attacks'
    projectiles' "subtowers"), as buffs of the tower itself.

    Etienne's level-8 UAV is such a sub-tower: "all non-Paragon towers on
    screen will now receive external camo detection" (fandom:Etienne_(BTD6))
    is a camo buff with "global" on the UAV, and the tower's own buffs list
    holds only a range buff. profile() read the tower's list alone, so the
    map-wide camo was lost (docs/model_audit_support_heroes.md G1)."""
    out = []

    def walk(p, depth=0):
        if not p or depth > 8:
            return
        for t in p.get("subtowers", []):
            out.extend(t.get("buffs") or [])
            for a in t.get("attacks", []):
                for w in a.get("weapons", []):
                    walk(w.get("projectile"), depth + 1)
        for s in p.get("spawn", []):
            walk(s.get("projectile"), depth + 1)

    for a in entry.get("attacks", []):
        for w in a.get("weapons", []):
            walk(w.get("projectile"))
    return out


# ===========================================================================
# Abilities, credited by the uses sure to land
# ===========================================================================

# The bot presses the abilities it may blindly press on cooldown, and the
# MOAB ones in blimp rounds (abilities.py), so their effect is part of the
# defence (docs/model_fix_plan.md item 8; docs/model_audit_primary.md F2,
# military M10, support V4/S2). Each pressed ability counts at its uptime,
# min(1, duration / cooldown): MOAB Eliminator's 4,500-damage missile once
# every 10 s, Super Maelstrom's blades 9 s in 20, Call to Arms' x1.5 attack
# speed and pierce 15 s in 45 (+42% on average for a pierce-bound tower),
# Homeland Defense's x2 20 s in 45 (+133%). Abilities the bot never presses
# blind ('never' in abilities.TOWER_ABILITIES and towers.HEROES: Overclock,
# Blood Sacrifice) count nothing. That uptime is then cut, round by round,
# to the uses sure to land on the bloons (ABILITY_TIMING): the bot presses
# on cooldown, not when the blimps come, and a round shorter than the
# cooldown may get no use at all.
# Two more cautious rules came out of the calibration: an ability adds only
# to layers its tower can hit without it (_own_attack_hits), and an
# ability's map-wide blast meets only the bloons on the track (_bloons_met).
# False leaves every ability out again.
#
# Calibrated on the same rounds as the heroes (item 7): AUC 0.815 -> 0.813,
# rounds at or above 2.0 that leaked 0.52% -> 0.54% (0.53% at the cut that
# rejects as many held rounds as 2.0 did before), held rounds under 2.0
# 56.7% -> 54.6%: no clear change either way, so it stays on. Before the two
# rules, three Ground Zero aces rated a lost Quad Impoppable round 16.0.
ABILITY_RATING = True

# Uses of abilities.TOWER_ABILITIES / towers.HEROES that the bot presses
# without a target click.
PRESSED_USES = ("on_cooldown", "moab")

# How a pressed ability counts in one round (_timing_factor, _uses_landed):
#   "uptime" - its average over time, at every moment of every round, as
#              phase 2 had it;
#   "round"  - the uses sure to land while any of the round's bloons are in
#              the tower's reach;
#   "bloon"  - the uses sure to land while one bloon of the layer crosses
#              the tower's reach (an ability meant for blimps - "moab",
#              "strike", "slow" - as "round", on the blimps: it is pressed
#              for them);
#   a number k (calibration only) - k x the uptime.
#
# Calibrated on the 3,368 rated rounds of 2026-11-12's journals (77 leaked,
# every held round; Apopalypse left out), against abilities off:
#   setting   AUC    leak rate at/above 1.0 / 1.5 / 2.0   median leaked / held
#   off       0.797  0.59% / 0.54% / 0.70%                0.56 / 1.53
#   uptime    0.787  0.77% / 0.61% / 0.64%                0.62 / 1.63
#   0.5       0.795  0.69% / 0.51% / 0.66%                0.59 / 1.58
#   round     0.791  0.70% / 0.58% / 0.68%                0.61 / 1.58
#   bloon     0.795  0.63% / 0.54% / 0.69%                0.59 / 1.53
# The uptime lifted 5 leaked rounds over 1.0 that rate under it without
# abilities (and 124 held ones); "round" 3 (and 64), "bloon" 1 (and 27):
# Enchanted Glade Impoppable round 98, three Ground Zero aces, each sure of
# one blast on every ZOMG crossing that long map. "bloon" separates about as
# well as abilities off and keeps the credit only where it is sure, so it
# is the rule. Muddy Puddles round 40 (case 20261112_202137) rates as it
# does without abilities under "round" and "bloon" (tests/
# test_ability_timing_offline.py).
ABILITY_TIMING = "bloon"

# The bot's game speed and its wait before a MOAB ability (abilities.
# AbilityPlanner's default speed, abilities.MOAB_DELAY_S): a "moab" ability
# is first pressed this many game seconds into a MOAB round.
PRESS_GAME_SPEED = 2.0
MOAB_PHASE_STEPS = 24      # first-press times tried between those bounds (_uses_landed)
BLIMP_USES = ("moab", "strike", "slow")    # uses meant for a round's blimps (_timing_factor)


def _squash(text):
    return "".join(c for c in str(text or "").lower() if c.isalnum())


@lru_cache(maxsize=None)
def _tower_ability_uses():
    """{(tower kind, exported ability name): the bot's use of it} for every
    tower ability of abilities.TOWER_ABILITIES (see _tower_ability_names)."""
    from .abilities import TOWER_ABILITIES
    return {key: TOWER_ABILITIES[name][1] for key, name in _tower_ability_names().items()}


@lru_cache(maxsize=None)
def _tower_ability_names():
    """{(tower kind, exported ability name): the bot's name for it} for every
    tower ability of abilities.TOWER_ABILITIES.

    The export names an ability by the game's display name ("Assassinate
    MOAB", "Sabotage") and the bot by the upgrade that brings it ("MOAB
    Assassin", "Bloon Sabotage"). They are matched on the one-path
    crosspath of that upgrade: the ability that appears at that tier and
    not one below (by name where the names agree, else the only new one,
    else the one with the bot's cooldown). An ability that replaces one the
    bot knows on a higher tier of the same path, under a name the bot does
    not list, keeps its button and so its use: Perma Charge (0-5-0) is
    pressed as the Turbo Charge it replaces."""
    from .abilities import TOWER_ABILITIES, TOWER_ABILITY_AT
    out = {}
    towers = attacks().get("towers") or {}
    for kind, entry in towers.items():
        cps = entry.get("crosspaths") or {}
        for path in (1, 2, 3):
            before, last = set(), None
            for tier in range(1, 6):
                code = ["0", "0", "0"]
                code[path - 1] = str(tier)
                here = cps.get("".join(code), {}).get("abilities") or []
                new = [a for a in here if _squash(a.get("name")) not in before and not a.get("interval")]
                before = {_squash(a.get("name")) for a in here}
                name = TOWER_ABILITY_AT.get((kind, path, tier))
                if name is None:
                    if last is not None and len(new) == 1:
                        out[(kind, new[0].get("name"))] = last        # the button stays
                    continue
                same = [a for a in new if _squash(name) in (_squash(a.get("name")), _squash(a.get("upgrade")))
                        or _squash(a.get("name")) in _squash(name)]
                pick = same[0] if same else new[0] if len(new) == 1 else next(
                    (a for a in new if a.get("cooldown") == TOWER_ABILITIES[name][0]), None)
                if pick is not None:
                    out[(kind, pick.get("name"))] = last = name
    return out


def _with_use(ab, kind):
    """The exported ability with the planner's rule for pressing it as
    "use", for _timing: "interval" for one the tower casts by itself, the
    bot's use (abilities.TOWER_ABILITIES / towers.HEROES: "on_cooldown",
    "moab"), and two "moab" abilities the planner holds longer
    (abilities.AbilityPlanner.decide): "slow" for a wave-wide slow pressed
    only in the hand-picked slow rounds, as their blimps come (abilities.
    ROUND_START, is_slow_round: Bloon Sabotage), "strike" for a missile
    pressed once the round's first blimp is on the track (abilities.
    BLIMP_TARGETED: First Strike)."""
    if ab.get("interval"):
        return dict(ab, use="interval")
    if hero_of(kind) is not None:
        return dict(ab, use=_hero_ability_use(hero_of(kind), ab.get("name")) or "")
    from .abilities import BLIMP_TARGETED, ROUND_START, TOWER_ABILITIES
    name = _tower_ability_names().get((kind, ab.get("name")))
    use = TOWER_ABILITIES[name][1] if name else ""
    if name in ROUND_START:
        use = "slow"
    elif name in BLIMP_TARGETED:
        use = "strike"
    return dict(ab, use=use)


def _hero_ability_use(hero, name):
    """The bot's use of a hero ability (towers.HEROES), matched by name; None
    when the bot does not list it."""
    from .towers import HEROES
    for ab in (HEROES.get(hero) or {}).get("abilities", []):
        mine, theirs = _squash(ab["name"]), _squash(name)
        if mine and (mine in theirs or theirs in mine or mine[:8] == theirs[:8]):
            return ab.get("use")
    return None


def _pressed_abilities(kind, tiers, entry):
    """The exported abilities of a tower crosspath or hero level that the bot
    uses: pressed blind (PRESSED_USES) or cast by the tower itself on an
    interval (Carpet of Spikes' Spike Storm every 15 s). [] when
    ABILITY_RATING is off."""
    if not ABILITY_RATING:
        return []
    hero = hero_of(kind)
    out = []
    for ab in entry.get("abilities") or []:
        if ab.get("interval"):
            out.append(ab)
            continue
        use = (_hero_ability_use(hero, ab.get("name")) if hero is not None
               else _tower_ability_uses().get((kind, ab.get("name"))))
        if use in PRESSED_USES:
            out.append(ab)
    return out


@lru_cache(maxsize=None)
def _own_attack_hits(kind, tiers, lay):
    """Can one of the tower's own attacks (no ability) damage this layer?

    An ability is credited only on layers its tower can hit without it. Its
    uptime is an average, and on a layer nothing else of the tower touches
    the average decides alone: Obyn's Brambles (100 pierce of track thorns
    every 30 s) were the only camo answer of a Ship Capture Half Cash board
    and lifted round 24 from the floor to 2.77, a round that lost lives
    (calibration of item 8). The cautious reading: an ability adds strength,
    not a capability the bot would rely on between presses."""
    p = profile(kind, tiers)
    return p is not None and any(s.can_hit(lay) for s in p.sources if not s.ability)


def _uptime(ab, duration):
    """Share of the time an ability's effect of `duration` seconds is up
    when it is pressed on every cooldown (or cast on every interval)."""
    every = ab.get("interval") or ab.get("cooldown") or 0.0
    if every <= 0.0 or not duration:
        return 0.0
    return min(1.0, float(duration) / float(every))


def _timing(ab, duration, share, role):
    """One Source.timed entry for an ability of the export: (every,
    duration, share, role, the bot's use of it)."""
    every = float(ab.get("interval") or ab.get("cooldown") or 0.0)
    return (every, float(duration or 0.0), float(share), role, ab.get("use") or "")


def _uses_landed(every, duration, window, use, rnd_info=None):
    """(uses sure to land on the bloons of `window`, the uses the uptime
    credits there) for an ability pressed every `every` s whose effect lasts
    `duration` s. window: (first in, last out) of the bloons it is meant
    for, in game seconds from the round's start. rnd_info: the round's
    facts (Station.windows[2]: "slow", "blimp_s").

    A use lands when its effect is up while the bloons are there: it starts
    within `duration` before the window or inside it. The uptime credits
    (window + duration) / every uses there - fractions of uses spread over
    every moment.

    When the bot presses (abilities.AbilityPlanner.decide):
      * "on_cooldown" (and a tower's own "interval" cast): whenever it is
        ready. The cooldown runs on only while a round is played, so when
        it comes ready in a round depends on every round before: only
        floor((window + duration) / every) uses are sure to land - none for
        a round whose bloons pass in less than a cooldown.
      * "moab": in MOAB rounds, PRESS_GAME_SPEED x abilities.MOAB_DELAY_S
        game seconds in or as soon as it is ready after that - no later
        than one cooldown in, as the cooldown left from the round before is
        shorter - then on every cooldown. The presses sure to fall in the
        window, whenever in that stretch the first one comes, land.
      * "strike" (First Strike): the same, from BLIMP_ON_TRACK_S after the
        round's first blimp spawns.
      * "slow" (Bloon Sabotage): once, as the round's blimps come, and only
        in a slow round (abilities.is_slow_round); none in any other."""
    a, b = window
    if every <= 0.0 or b <= a:
        return 0.0, 0.0
    span = b - a + duration
    expected = span / every
    info = rnd_info or {}
    if use == "slow":
        return (1.0 if info.get("slow") else 0.0), expected
    if use not in ("moab", "strike"):
        return float(math.floor(span / every + 1e-9)), expected
    from .abilities import BLIMP_ON_TRACK_S, MOAB_DELAY_S
    if use == "strike":
        if info.get("blimp_s") is None:
            return 0.0, expected
        first = info["blimp_s"] + BLIMP_ON_TRACK_S
    else:
        first = MOAB_DELAY_S * PRESS_GAME_SPEED
    last = max(first, every)
    worst = math.inf
    for i in range(MOAB_PHASE_STEPS + 1):
        p = first + (last - first) * i / MOAB_PHASE_STEPS
        lo = max(0, math.ceil((a - duration - p) / every - 1e-9))
        hi = math.floor((b - p) / every + 1e-9)
        worst = min(worst, max(0, hi - lo + 1))
    return float(worst), expected


def _timing_factor(src, st, stay=None):
    """How much of this source's shots a round really gets, given when the
    abilities it depends on (Source.timed) are pressed (ABILITY_TIMING).

    Phase 2 credited every pressed ability at its uptime, as if its effect
    were spread over every second of every round. On Muddy Puddles
    Impoppable (case 20261112_202137, build 8f34eed) that made round 40 -
    one MOAB - rate 1.18, 0.59 without abilities: the centre tack's Blade
    Maelstrom (blades for a few seconds every 20 s) was counted on the MOAB
    however short its pass, and the game was lost there at a blimp ratio of
    0.29. A lone blimp passes a tower in a few seconds; an ability pressed
    on cooldown is up for it only by chance.

    The rules count what is sure to land (_uses_landed) against what the
    uptime credits, never more than the uptime: "round" in the station's
    window (Station.windows: all bloons, or the blimps for an ability meant
    for them), "bloon" in the `stay` seconds one bloon of the layer spends
    in the zone (the blimp abilities as "round"). A Blade Maelstrom pressed
    on cooldown is sure to meet no bloon that passes the tack in under 17 s;
    a Ground Zero (one blast every 35 s) is sure to strike a ZOMG that takes
    over 35 s to cross the map. An "on" source keeps that share f of its
    shots; an "off" source (the plain copy beside a buffed or boosted one,
    at 1 - share of the shots) takes back the shots the buffed copy loses:
    (1 - share x f) / (1 - share). stay: None where it is not known
    (read as "round")."""
    if not src.timed or ABILITY_TIMING == "uptime":
        return 1.0
    out = 1.0
    for every, duration, share, role, use in src.timed:
        if isinstance(ABILITY_TIMING, (int, float)) and not isinstance(ABILITY_TIMING, bool):
            f = float(ABILITY_TIMING)
        else:
            win = st.windows
            if win is None:
                f = 1.0
            elif ABILITY_TIMING == "bloon" and use not in BLIMP_USES and stay is not None:
                landed, expected = _uses_landed(every, duration, (0.0, stay), use)
                f = min(1.0, landed / expected) if expected > 0.0 else 0.0
            else:
                window = win[1] if use in BLIMP_USES else win[0]
                landed, expected = _uses_landed(every, duration, window, use, win[2]) if window else (0.0, 0.0)
                f = min(1.0, landed / expected) if expected > 0.0 else 0.0
        if role == "on":
            out *= f
        elif share < 1.0:
            out *= (1.0 - share * f) / (1.0 - share)
    return out


# Early rounds are rated with a credit per tower kind and per round: the
# factor on a station's strength (the margin search scales it as it does the
# rest). The early rounds of a one-life game are fought by two to five towers
# against a few dozen bloons, where one bloon through is a lost game: the
# model's fluid average credits some kinds more than they deliver there and
# others less (docs/early_round_model.md: fitted on the 11,000 early rounds
# of 460 journals, held out by game and by map). Empty: every kind as modelled.
# {kind: factor} for the rounds up to EARLY_LAST; kinds are the model's
# ("dart", "hero:sauda"). EARLY_ROUND_CREDIT: {round: factor on every
# station} (the discreteness of the first rounds' few bloons).
EARLY_KIND_CREDIT = {}
EARLY_ROUND_CREDIT = {}
EARLY_LAST = 39
# Only the modes played without Monkey Knowledge are fitted (a CHIMPS game
# has none; an Impoppable game has the account's, which the model leaves
# out, and holds early rounds the model rates under 1).
EARLY_CREDIT_MODES = ("chimps",)


def _credit_of(kind, rnd, mode=None):
    """The strength credit of a station of `kind` in round `rnd` of `mode`
    (EARLY_KIND_CREDIT and EARLY_ROUND_CREDIT); 1 outside EARLY_CREDIT_MODES,
    after EARLY_LAST, or for a round that is not known."""
    if rnd is None or rnd > EARLY_LAST or mode not in EARLY_CREDIT_MODES:
        return 1.0
    return EARLY_KIND_CREDIT.get(kind, 1.0) * EARLY_ROUND_CREDIT.get(rnd, 1.0)


def _set_windows(stations, lots_by_scenario, mode=None, rnd=None):
    """Station.windows for one round: per station (local parts too), the
    first entry and last exit of the round's spawned bloons in its zones -
    every bloon, and the blimps - the shortest over the scenarios the round
    is played in, so a window holds in each of them, and the round's facts
    the planner presses by: {"slow": a slow round (abilities.is_slow_round;
    False when the round is not known), "blimp_s": the first blimp's spawn
    (None without blimps), "speed_mult": the mode's and the round's speed
    ramp}. A station that sees none of a kind gets () for
    it. Popped layers' children are left out: they come later, and the
    window stays the shorter, safer one."""
    for st in with_parts(stations):
        st.credit = _credit_of(st.kind, rnd, mode)
    info = {"slow": False, "blimp_s": None}
    if rnd is not None and mode is not None:
        from .abilities import is_slow_round
        from .strategy import MODE_RULES
        info["slow"] = mode in MODE_RULES and is_slow_round(rnd, MODE_RULES[mode])
    spawns = [lot.t0 for lots in lots_by_scenario for lot in lots or () if layer(lot.bloon, lot.moab_hp).moab]
    info["blimp_s"] = min(spawns) if spawns else None
    info["speed_mult"] = max((lot.speed_mult for lots in lots_by_scenario for lot in lots or ()), default=1.0)
    for st in with_parts(stations):
        if not any(s.timed for s in st.sources):
            st.windows = None
            continue
        best = [None, None]
        for lots in lots_by_scenario:
            if not lots:
                continue
            spans = [[math.inf, -math.inf], [math.inf, -math.inf]]
            for lot in lots:
                if lot.count <= 1e-9 or not st.covers(lot.path):
                    continue
                zone = st.zones[lot.path]
                a = lot.t0 + zone.entry / lot.speed
                b = lot.t0 + (zone.entry + zone.length) / lot.speed
                kinds = (0, 1) if layer(lot.bloon, lot.moab_hp).moab else (0,)
                for k in kinds:
                    spans[k][0] = min(spans[k][0], a)
                    spans[k][1] = max(spans[k][1], b)
            for k in (0, 1):
                a, b = spans[k]
                w = (a, b) if b > a else ()
                if best[k] is None or not w or (best[k] and w[1] - w[0] < best[k][1] - best[k][0]):
                    best[k] = w
        st.windows = tuple(w or () for w in best) + (info,)


def _ability_attacks(ab):
    """The attacks of an ability as attacks that fire at their average rate:
    every weapon fires as many volleys per cooldown as it does while the
    ability is up - one for a one-shot ability (MOAB Eliminator: one missile
    every 10 s), duration / rate for one that keeps firing (Super
    Maelstrom: 9 s / 0.045 s = 200 volleys every 20 s; Spike Storm: 2 s /
    0.04 s = 50 piles per attack, 200 in all)."""
    every = ab.get("interval") or ab.get("cooldown") or 0.0
    if every <= 0.0:
        return []
    out = []
    for a in ab.get("attacks") or []:
        weapons = []
        for w in a.get("weapons", []):
            rate = max(w.get("rate", 1.0), w.get("rate_min", 0.0), 1e-3)
            duration = a.get("duration") or 0.0
            volleys = 1.0 if (a.get("one_shot") or duration <= rate) else duration / rate
            weapons.append({k: v for k, v in w.items() if k != "rate_min"} | {"rate": every / volleys})
        out.append(dict(a, weapons=weapons))
    return out


def _ability_buffs(ab):
    """Timed buffs of an ability to other towers (Call to Arms, Homeland
    Defense, Absolute Zero's Ice Monkey speed), as buffs that cover their
    uptime share of the buffed towers' shots (Source shares, see
    _buffed_sources); one "group" per ability, as the game does not let a
    second press stack on an active buff."""
    out = []
    for b in ab.get("buffs") or []:
        share = _uptime(ab, b.get("duration"))
        if share > 0.0:
            out.append(dict(b, share=share, group=_squash(ab.get("name")), ability=True,
                            timing=_timing(ab, b.get("duration"), share, "on")))
    return out


def _ability_boosts(ab, entry, kind):
    """Boosts of an ability to the tower's own attacks: TurboModel (Turbo
    Charge: weapon rate x0.2 and +1 damage for 10 s of 45) and DamageUp
    (Perma Charge: +10 damage for 15 s of 45), and its timed buffs where
    they reach the tower itself (Absolute Zero speeds up its own Ice
    Monkey). [{"share", "rate", "damage_add"}]."""
    out = []
    own = ab.get("self") or {}
    share = _uptime(ab, own.get("duration"))
    if share > 0.0:
        out.append({"share": share, "rate": own.get("rate") or 1.0, "damage_add": own.get("damage_add") or 0.0,
                    "timing": _timing(ab, own.get("duration"), share, "on")})
    game_id = ((attacks().get("towers") or {}).get(kind) or {}).get("game_id")
    for b in ab.get("buffs") or []:
        if b.get("kind") == "rate" and b.get("towers") and game_id in b["towers"]:
            share = _uptime(ab, b.get("duration"))
            if share > 0.0:
                out.append({"share": share, "rate": b.get("value") or 1.0, "damage_add": 0.0,
                            "timing": _timing(ab, b.get("duration"), share, "on")})
    return out


# ===========================================================================
# Mechanics the export does not carry (docs/model_fix_plan.md item 12)
# ===========================================================================
#
# Some of what makes a tier-4/5 upgrade strong hangs off behaviours that
# tools/export_attacks.py never reads: tower-level models (Spirit of the
# Forest's track vines, Wizard Lord Phoenix's bird, the Sub Commander and
# Carrier Flagship auras), bloon behaviours (Ice Shards, Icicles, The
# Blazing Sun's fire) and projectiles without damage (Bloon Master
# Alchemist's shrink potion). Each is added here from the export where the
# export has the numbers, and from the audits otherwise; every number names
# its source. Where an audit gives a range, the low end is taken. False
# leaves every one of them out (the model as before phase 2b).
UNEXPORTED_RATING = True

# Spirit of the Forest (druid x-5-x): vines cover the whole track and tick
# every 0.5 s with infinite pierce: 4 damage within 50 units of the druid,
# 3 within 100, 2 beyond; 30 / 15 / 10 to Ceramics and MOAB-class. They see
# camo; lead needs 1-x-x (docs/model_audit_magic.md finding 5,
# fandom:Spirit_of_the_Forest).
SPIRIT_VINE_TICKS_PER_S = 2.0
SPIRIT_VINE_BANDS = ((None, 2.0, 10.0), (100.0, 3.0, 15.0), (50.0, 4.0, 30.0))   # (radius, damage, ceramic/MOAB)
# Prince of Darkness (wizard 0-0-5): graveyard scaling (magic finding 6).
# A full graveyard gives the bolt +10 and the undead 13 damage, pierce 2-11
# (mean 6.5), 1-4 bloons a summon and up to x2 speed; the graveyard is
# taken half full, all game long (it fills from round ~40 on).
POD_BOLT_EXTRA = 5.0
POD_UNDEAD = {"damage": 8.0, "pierce": 6.5, "per_summon": 2.5, "rate": 1.5}
# Wizard Lord Phoenix (wizard x-5-x): a permanent phoenix circles the map
# centre, flame 20 damage, 50 pierce, every 0.1 s (magic finding 7,
# fandom:Wizard_Lord_Phoenix). Read like a circling plane's darts
# (AIR_PATTERN_EFFICIENCY), map-wide.
PHOENIX = {"rate": 0.1, "pierce": 50.0, "damage": 20.0}
# Comanche Defense / Commander (heli x-x-4 / x-x-5): mini-Comanches with a
# spray of 3 darts every 0.228 s, 3 damage, 4 pierce (military M6). x-x-5
# keeps 3 for good; x-x-4 calls 1, 2, 3 for 15 s each once a round, read as
# half a mini-heli on average [EST, low].
MINI_COMANCHE = {"rate": 0.228, "count": 3.0, "pierce": 4.0, "damage": 3.0}
MINI_COMANCHES = {4: 0.5, 5: 3.0}
# Pre-emptive Strike (sub x-5-x): one 750-damage missile at every blimp
# that enters the map, BADs included in the game but read without them here
# (military M10, bw:Pre-emptive_Strike_(BTD6)). Applied in _play.
PREEMPT_DAMAGE = 750.0
# Sub Commander (sub x-x-5): +4 pierce and x2 damage to every Sub in its
# 42 radius, itself included; Carrier Flagship (buccaneer 5-x-x): attack
# cooldown -15% (the wikis say 15-20%) for water towers and Aces on screen
# (military M11).
SUB_COMMANDER = {"radius": 42.0, "pierce": 4.0, "damage_mult": 2.0}
FLAGSHIP_RATE = 0.85
FLAGSHIP_TOWERS = ("sub", "buccaneer", "ace")
# Ice Shards (ice 3-x-x / 4-x-x: 3 shards of 2 damage, 3 pierce; 5-x-x: 6
# of 5) and Icicles (ice x-x-4 / x-x-5: 3 damage, 3 pierce) come off frozen
# bloons (primary F6, fandom:Ice_Shards_(BTD6), fandom:Icicles). How many
# frozen bloons a pulse leaves to be popped is not in the data: two per
# freeze shot [EST], far under the 40 a pulse can freeze.
FROZEN_POPPED_PER_SHOT = 2.0
ICE_SHARDS = {3: (3.0, 2.0), 4: (3.0, 2.0), 5: (6.0, 5.0)}   # top tier -> (shards, damage)
SHARD_PIERCE = 3.0
ICICLE = {"pierce": 3.0, "damage": 3.0}
# The Blazing Sun (desperado 5-x-x): every 50th shot sets its target ablaze,
# 75 damage per 1.5 s for 12 s (600), spreading to 8 bloons nearby (primary
# F6, the v50 notes in fandom:Desperado). Purple bloons are left out, and
# so is the spread: with it, one ignition a second burned ~4,000 health a
# second off a dense round, several times the gun itself, where the audit
# puts the fire at about +50% [EST]; the target alone gives about that.
BLAZING_SUN = {"every": 50.0, "spread": 0.0, "total": 600.0, "per_s": 50.0}
# Glaive Ricochet (3-x-x) and M.O.A.R. Glaives (4-x-x) bounce up to 60 /
# 180 units from the glaive, so their throw reaches that much further
# (primary F5). Glaive Lord (5-x-x) keeps the bounce, and its glaives also
# "seek to the closest bloon within infinite range"
# (fandom:Glaive_Lord_(BTD6)); but read map-wide at the audit's 0.5 [EST]
# one Glaive Lord lifted Quiet Street Impoppable round 98 from 0.32 to 0.87,
# and with the bounce alone to 1.20 - the loss case that made its orbit
# local (tests/test_moab_model_offline.py: map-wide it read 0.18 -> 1.63
# and the round was lost). Neither is credited at 5-x-x until a game shows
# how far they reach.
GLAIVE_BOUNCE = {3: 60.0, 4: 180.0}
# Off after calibration: with the bounce, three leaked Primary Only rounds
# of 3-0-2 Glaive Ricochet boards moved over the 2.0 bar (Last Resort R18,
# Erosion R18 and R36, 36-107 lives lost) and none under. The bounce goes
# only as far as the next bloon, which the extra 60 units overstate.
GLAIVE_BOUNCE_RATING = False


def _made(name, shots, pierce, damage, **kw):
    """A Source the export does not carry, with plain defaults."""
    base = dict(name=name, shots=shots, shots_single=shots, pierce=pierce, damage=damage,
                immune=frozenset(), bonus={}, camo=False, only_tags=frozenset(), excluded_tags=frozenset(),
                reach=0.0)
    base.update(kw)
    return Source(**base)


def _game_ids(kinds):
    towers = attacks().get("towers") or {}
    return [towers[k]["game_id"] for k in kinds if k in towers]


def _unexported(kind, tiers, entry, sources):
    """(sources, extra buffs) of a tower crosspath with the mechanics above
    added: sources is the profile's list, changed or added to."""
    if not UNEXPORTED_RATING or hero_of(kind) is not None or len(tiers) != 3:
        return sources, []
    top, mid, bot = tiers
    buffs = []
    if kind == "druid" and mid == 5:
        immune = frozenset() if top >= 1 else frozenset({"lead"})
        for radius, dmg, big in SPIRIT_VINE_BANDS:
            # each band adds to the ones outside it: 2 everywhere, +1 within
            # 100, +1 more within 50 (and 10 / +5 / +15 to Ceramics and blimps)
            outer = {None: (0.0, 0.0), 100.0: (2.0, 10.0), 50.0: (3.0, 15.0)}[radius]
            add, add_big = dmg - outer[0], big - outer[1]
            sources.append(_made(
                f"Spirit vines{'' if radius is None else f' within {radius:.0f}'}", SPIRIT_VINE_TICKS_PER_S,
                1e9, add, immune=immune, camo=True, zone_wide=True,
                bonus={tag: {"mult": 1.0, "add": add_big - add} for tag in ("Ceramic", "Moabs")},
                placement="global" if radius is None else "aimed",
                zone_radius=radius, zone_fixed=radius is not None))
    if kind == "wizard" and bot == 5:
        out = []
        for s in sources:
            if s.ability:
                out.append(s)
            elif "Necromancer>Projectile" in s.name and "Moab" not in s.name:
                k = POD_UNDEAD["per_summon"] * POD_UNDEAD["rate"]
                out.append(Source(**{**s.__dict__, "shots": s.shots * k, "shots_single": s.shots_single * k,
                                     "pierce": POD_UNDEAD["pierce"], "damage": POD_UNDEAD["damage"]}))
            elif s.name == "Attack>BaseProjectile":
                out.append(Source(**{**s.__dict__, "damage": s.damage + POD_BOLT_EXTRA}))
            else:
                out.append(s)
        sources = out
    if kind == "wizard" and mid == 5:
        like = next((s for s in sources if s.ability and s.pierce == PHOENIX["pierce"]), None)
        shots = AIR_PATTERN_EFFICIENCY / PHOENIX["rate"]
        sources.append(_made("Wizard Lord Phoenix", shots, PHOENIX["pierce"], PHOENIX["damage"],
                             immune=like.immune if like else frozenset({"purple"}),
                             reach=like.reach if like else 0.0, placement="global"))
    if kind == "heli" and bot in MINI_COMANCHES:
        darts = next((s for s in sources if not s.ability and s.damage > 0.0), None)
        if darts is not None:
            n = MINI_COMANCHES[bot] * MINI_COMANCHE["count"] / MINI_COMANCHE["rate"]
            sources.append(Source(**{**darts.__dict__, "name": "Mini-Comanche darts", "shots": n,
                                     "shots_single": n, "pierce": MINI_COMANCHE["pierce"],
                                     "damage": MINI_COMANCHE["damage"]}))
    if kind == "sub" and mid == 5:
        sources.append(_made("Pre-emptive Strike missile", 0.0, 1.0, PREEMPT_DAMAGE, camo=True,
                             only_tags=frozenset({"Moabs"}), excluded_tags=frozenset({"Bad"}),
                             placement="global", preempt=True))
    if kind == "sub" and bot == 5:
        towers = _game_ids(("sub",))
        buffs += [{"kind": "damage_mult", "value": SUB_COMMANDER["damage_mult"], "radius": SUB_COMMANDER["radius"],
                   "towers": towers, "self": True, "key": "sub_commander_damage"},
                  {"kind": "pierce", "value": SUB_COMMANDER["pierce"], "radius": SUB_COMMANDER["radius"],
                   "towers": towers, "self": True, "key": "sub_commander_pierce"}]
    if kind == "buccaneer" and top == 5:
        buffs.append({"kind": "rate", "value": FLAGSHIP_RATE, "global": True, "towers": _game_ids(FLAGSHIP_TOWERS),
                      "self": True, "key": "carrier_flagship"})
    if kind == "alchemist":
        sources += _shrink_potion(entry)
    if kind == "ice":
        freeze = next((s for s in sources if not s.ability and "freeze" in s.effects), None)
        if freeze is not None:
            n = freeze.shots * FROZEN_POPPED_PER_SHOT
            if top in ICE_SHARDS:
                count, dmg = ICE_SHARDS[top]
                sources.append(Source(**{**freeze.__dict__, "name": "Ice Shards", "shots": n * count,
                                         "shots_single": n * count, "pierce": SHARD_PIERCE, "damage": dmg,
                                         "effects": {}, "zone_wide": False, "bonus": {}}))
            if bot >= 4:
                sources.append(Source(**{**freeze.__dict__, "name": "Icicles", "shots": n, "shots_single": n,
                                         "pierce": ICICLE["pierce"], "damage": ICICLE["damage"],
                                         "effects": {}, "zone_wide": False, "bonus": {}}))
    if kind == "desperado" and top == 5:
        gun = max((s for s in sources if not s.ability and s.damage > 0.0), key=lambda s: s.shots, default=None)
        if gun is not None:
            fire = BLAZING_SUN
            sources.append(_made("The Blazing Sun fire", gun.shots / fire["every"], 1.0 + fire["spread"], 0.0,
                                 immune=frozenset({"purple"}), camo=gun.camo, reach=0.0,
                                 dot_total=fire["total"], dot_rate=fire["per_s"],
                                 zone_radius=gun.zone_radius))
    if kind == "boomerang" and top in GLAIVE_BOUNCE and GLAIVE_BOUNCE_RATING:
        out = []
        for s in sources:
            if s.ability or not s.name.startswith("Attack>"):
                out.append(s)
            elif s.zone_radius is not None:
                out.append(Source(**{**s.__dict__, "zone_radius": s.zone_radius + GLAIVE_BOUNCE[top]}))
            else:
                out.append(s)
        sources = out
    return sources, buffs


def _shrink_potion(entry):
    """Bloon Master Alchemist's shrink potion (alchemist x-x-5), from the
    export's "ShrinkPotion" attack: every `rate` s a splash of 200 pierce
    turns the strongest blimps on screen (not BADs) into Red Bloons
    (MorphBloonModel), MOAB / BFB / DDT / ZOMG costing 19 / 49 / 49 / 99
    pierce more (magic finding 8). Read as a hit that destroys the whole
    blimp (its damage is the blimp's), map-wide. The export's 10 s is kept
    (the wiki says 7.5 s)."""
    out = []
    for a in entry.get("attacks", []):
        if a.get("name") != "ShrinkPotion":
            continue
        for w in a.get("weapons", []):
            splash = next((sp["projectile"] for sp in (w.get("projectile") or {}).get("spawn") or ()
                           if "MorphBloonModel" in (sp["projectile"].get("other") or ())), None)
            if splash is None:
                continue
            out.append(_made("Bloon Master shrink potion", 1.0 / max(w.get("rate", 10.0), 1e-3),
                             float(splash.get("pierce") or 1.0), 9999999.0, only_tags=frozenset({"Moabs"}),
                             excluded_tags=frozenset(a.get("excluded_tags") or ()) | frozenset({"Bad"}),
                             reach=2.0 * float(splash.get("radius") or 0.0), placement="global",
                             pierce_cost=_pierce_cost(splash)))
    return out


# ---------------------------------------------------------------------------
# The Monkey Ace's flight (docs/model_audit_military.md M8)
# ---------------------------------------------------------------------------
# The export's flight pattern (40) is the figure-eight's loop; the game's
# default Circle has radius 80 (kept at 40 below: ACE_CIRCLE_RADIUS), and from x-x-2 (Centered Path, set by the
# upgrade itself) the Ace circles the map centre - world (0, 0) - at radius
# 90 (fandom:Monkey_Ace_(BTD6), fandom:Centered_Path). The Neva-Miss darts
# (x-x-3 on, kept by Spectre and Flying Fortress) home in on bloons anywhere
# and "practically never miss" (fandom:Neva-Miss_Targeting_(BTD6)): from
# x-x-3 they are map-wide at their full rate, without the circling plane's
# AIR_PATTERN_EFFICIENCY. What does not home keeps the flight's coverage:
# bombs and pineapples (drops along the flight circle), the Spectre's
# shells (they fire at the bloons near the plane: the share of the map's
# track within the flight circle plus the Ace's range, _near_plane_share;
# they stay in the darts' station, so the leads the shells open are left to
# the darts as in the game) and the darts below x-x-3. The
# Spectre's barrage darts reach the whole map (locked to First, infinite
# range) as before, alternating with the shells (_flatten_attack).
ACE_FLIGHT_RATING = True
# Below x-x-2 the export's 40 is kept: read at the default Circle's 80 the
# two Bomber Aces (1-3-0) of Quad Deflation round 60 (2026-11-11 20:51)
# flew over far more track, the round rated 0.74 -> 2.59, and its BFB
# leaked whole (200 lives). The bot may fly them as a figure-eight
# (strategy.GLOBAL_BUT_LOCAL); until a game shows the circle, 40 stays.
ACE_CIRCLE_RADIUS = None
ACE_CENTERED_RADIUS = 90.0
MAP_CENTRE = (0.0, 0.0)


def _ace_flight(kind, tiers, sources, pattern):
    """(sources, flight radius) of a Monkey Ace crosspath read as above."""
    if not ACE_FLIGHT_RATING or kind != "ace" or len(tuple(tiers)) != 3:
        return sources, pattern
    bot = tuple(tiers)[2]
    out = []
    for s in sources:
        if s.placement == "air" and bot >= 3:
            s = Source(**{**s.__dict__, "placement": "global", "radial": False, "spray": 0.0})
        elif s.placement == "global" and s.name.startswith("Spectre") and not s.name.endswith("DartProjectile"):
            s = Source(**{**s.__dict__, "near_plane": True})
        out.append(s)
    return out, (ACE_CENTERED_RADIUS if bot >= 2 else (ACE_CIRCLE_RADIUS or pattern))


def _near_plane_share(t, p, range_mult, track):
    """Share of the map's track within the flight circle plus the range of
    tower t's plane (Source.near_plane): where it flies decides how much of
    a map's track its shells reach."""
    fc = flight_centre(t)
    near = track.zones(fc.x, fc.z, (p.pattern_radius or 0.0) + range_mult(p.range))
    every = track.zones(t.x, t.z, None)
    total = sum(z.length for z in every if z is not None)
    return sum(z.length for z in near if z is not None) / total if total > 0.0 else 0.0


def flight_centre(t):
    """Where a tower's plane circles: the map centre for an Ace with
    Centered Path (x-x-2 and up), else the tower itself."""
    if ACE_FLIGHT_RATING and t.kind == "ace" and len(tuple(t.tiers)) == 3 and tuple(t.tiers)[2] >= 2:
        return Placed(t.tid, t.kind, tuple(t.tiers), *MAP_CENTRE)
    return t


@lru_cache(maxsize=None)
def profile(kind, tiers):
    """Profile of a tower crosspath, or of a hero at a level (kind
    "hero:<id>", tiers (level,)); None when the game has no such model."""
    hero = hero_of(kind)
    if hero is not None:
        entry = hero_entry(hero, tuple(tiers)[0] if tiers else 1)
        if entry is None:
            return None
        entry = _hero_weapons(entry)
        tiers = tuple(int(t) for t in tiers)
    else:
        entry = crosspath(kind, tiers)
        if entry is None:
            return None
        tiers = tuple(int(t) for t in tiers_code(tiers))
    sources = []
    aim_bound = False
    follows = (entry.get("air_unit") or {}).get("movement") == "follows"
    entry = dict(entry, attacks=[_pulse_at_tower(a, entry)
                                 for a in _one_weapon(kind, _surfaced_or_submerged(entry))])
    aim = ""
    for a in entry.get("attacks", []):
        if a.get("targeting") in ("point", "cursor") and any(
                (w.get("projectile") or {}) for w in a.get("weapons", [])):
            aim_bound = True
            aim = aim or a["targeting"]
        _flatten_attack(dict(a, **_zone_radius(a, entry)), sources, follows=follows, tower_range=entry.get("range"))
    income = (entry.get("income") or {})
    pattern = max((a.get("pattern_radius") or 0.0 for a in entry.get("attacks", [])), default=0.0)
    own = max((a.get("own_radius") or 0.0 for a in entry.get("attacks", []) if a.get("unbounded") == "self"),
              default=0.0)
    # The export calls an ace with pineapples or Bomber Ace bombs map-wide
    # ("global") only because of those bombs' "unbounded": "map"; they fall
    # under the plane (_drops_under_plane), so the ace itself is not map-wide.
    map_wide = [a for a in entry.get("attacks", []) if a.get("unbounded") == "map"]
    is_global = bool(entry.get("global")) and not (
        map_wide and all(_drops_under_plane(a, w) for a in map_wide for w in a.get("weapons", [])))
    pressed = _pressed_abilities(kind, tiers, entry)
    for ab in pressed:
        # the ability's attacks and the towers it makes, at their uptime;
        # marked (Source.ability) so a board whose abilities the bot does
        # not press can leave them out (station_for: pressed)
        extra = []
        timed = _with_use(ab, kind)
        for a, raw in zip(_ability_attacks(ab), ab.get("attacks") or []):
            n = len(extra)
            _flatten_attack(dict(a, **_zone_radius(a, entry)), extra, tower_range=entry.get("range"))
            for s in extra[n:]:
                s.timed = (_timing(timed, raw.get("duration"), 1.0, "on"),)
        for made in ab.get("towers") or ():
            share = _uptime(ab, made.get("duration"))
            n = len(extra)
            for a in made.get("attacks", []):
                _flatten_attack(a, extra, multiplier=share, tower_range=made.get("range"))
            for s in extra[n:]:
                s.timed = (_timing(timed, made.get("duration"), 1.0, "on"),)
        # the bot's own use of it (_Controls reads "moab"), not the press rule of _with_use
        use = (_hero_ability_use(hero_of(kind), ab.get("name")) if hero_of(kind) is not None
               else _tower_ability_uses().get((kind, ab.get("name")))) or ""
        for s in extra:
            s.ability = ab.get("name") or "ability"
            s.ability_use = "interval" if ab.get("interval") else use
        sources += extra
    sources, unexported_buffs = _unexported(kind, tiers, entry, sources)
    sources, pattern = _ace_flight(kind, tiers, sources, pattern)
    return Profile(kind=kind, tiers=tiers, range=entry.get("range", 0.0),
                   is_global=is_global, sources=sources, aim_bound=aim_bound,
                   buffs=list(entry.get("buffs", [])) + _subtower_buffs(entry) + _potion_buffs(entry)
                   + [b for ab in pressed for b in _ability_buffs(_with_use(ab, kind))] + unexported_buffs,
                   boosts=[b for ab in pressed for b in _ability_boosts(_with_use(ab, kind), entry, kind)],
                   zones=list(entry.get("zones") or []),
                   income=income.get("per_round", 0.0) + income.get("bananas_per_round", 0.0),
                   pattern_radius=pattern, own_radius=own,
                   aim=aim, aim_radius=_mortar_aim_radius(entry, tiers) if aim == "point" else 0.0,
                   flight_speed=float((entry.get("air_unit") or {}).get("speed") or 0.0),
                   fire_rate=sum(w.get("burst", 1.0) / max(w.get("rate", 1.0), w.get("rate_min", 0.0), 1e-3)
                                 for a in entry.get("attacks", []) for w in a.get("weapons", [])
                                 if not w.get("triggered") and w.get("projectile")))


# ===========================================================================
# Map geometry: where a tower's range meets the track
# ===========================================================================

@dataclass
class Zone:
    """The part of one path inside a tower's reach.
    entry: distance along the path (world units) where bloons first enter
    length: covered length (sum of all covered stretches)
    angular: share of directions from the tower that cross this path within
             the radial projectile travel (for tacks), 0..1"""
    entry: float
    length: float
    angular: float = 1.0


# A zone holds no more bloons than the spawn group sent down its route.
# The packing rho is how close the group's bloons follow each other; times a
# zone's length it says how many are in the zone at once - but a group
# spawned over a few seconds is only span x speed long, and a zone longer
# than that (a map-wide plane's whole track) holds the group, no more.
# Without the cap, round 93's ten fortified BFBs (spawned over 20 s at
# 9.8 units a second, 197 units of track, five on each lane of Firing
# Range) read as 23 BFBs at once on each 900-unit lane, and a Carrier
# Flagship's Hot Shot burn (18 HP a second on each burning blimp) was
# credited 411 HP a second on them instead of 90 - more than its darts,
# radial shots and missiles together. Firing Range CHIMPS (2026-11-12,
# cases 20261112_140140 and 20261112_152730) and Haunted CHIMPS
# (2026-11-12 20:07) were rated 1.74, 1.70 and 1.18 for round 93, and the
# camo DDTs sent among the BFBs leaked each time; the Flagship's planes
# were the only towers that could pop them on the far lane. The cap alone
# rates those boards 1.15 and 0.94 (live, status effects off); with
# BLIMP_SPACING_RATING 0.80 and 0.66 (tests/test_fortified_bfb_r93_offline.py).
# The same count feeds every term that counts the bloons of a zone: damage
# over time, blasts over the whole zone (_bloons_met) and grips. False reads
# the zone at the packing alone, as before.
GROUP_ZONE_CAP = True


def _zone_for_group(zone, rho, group):
    """The zone as the bloons of one lot fill it: no longer than the stretch
    of track their whole spawn group covers (group / rho, see
    GROUP_ZONE_CAP). The zone itself when it is shorter, when the group is
    not known (None) or with the cap off."""
    if not GROUP_ZONE_CAP or zone is None or group is None or rho <= 0.0:
        return zone
    stretch = max(group, 1.0) / rho
    if zone.length <= stretch:
        return zone
    return Zone(entry=zone.entry, length=stretch, angular=zone.angular)


def _group_key(group):
    """A lot's group for the rate caches: groups within about 20% of each
    other share an answer, as packings do (None: not known)."""
    return None if group is None else round(math.log2(max(group, 1.0)) * 4)


JOIN_DISTANCE = 6.0   # world units: a path starting this close to another's end continues it


def _moab_only_paths(splitters):
    """Path ids a MoabOnlySplitter sends MOAB-class bloons down."""
    return {p for s in splitters if s.get("type") == "MoabOnlySplitter"
            for p, f in zip(s.get("paths") or [], s.get("moabOnlyPath") or []) if f}


def _is_boss_path(path, splitters):
    """Paths only boss bloons take (no bosses in the modes the bot plays).

    A splitter's overrideBossPath sends bosses down a path, but when a
    MoabOnlySplitter also flags that path as the MOAB-class lane, every MOAB,
    BFB, ZOMG and DDT takes it too, so it is not boss-only. Sunset Gulch's
    bridge (PathSpecial) is both: read as boss-only, the model rated its
    blimps on the long canyon road past every tower, 1.51 for round 58, and
    the five MOABs crossed the 390-unit bridge and ended the game (loss case
    20261112_122752_SunsetGulch_impoppable). Cargo, Quarry and Castle
    Revenge carry the same pairing."""
    pid = path.get("id")
    if "boss" in str(path.get("name", "")).lower():
        return True
    if pid in _moab_only_paths(splitters):
        return False
    for s in splitters:
        if s.get("overrideBossPath") == pid:
            return True
        tags = s.get("tagOnlyPath") or []
        for p, tag in zip(s.get("paths") or [], tags):
            if p == pid and tag == "Boss":
                return True
    return False


def map_routes(geom, with_keys=False):
    """How bloons cross the map: (routes, scenarios), and with `with_keys`
    (routes, scenarios, keys).

    routes: [{"paths": [path ids in order], "moab": None | True | False}]
        a route is the sequence of paths one bloon follows from its spawn to
        the exit; "moab" True = only MOAB-class bloons take it (Quiet
        Street's MOAB lane), False = only non-MOAB bloons, None = all.
    scenarios: [[route indices]] - each round uses ONE scenario. Maps whose
        spawn alternates by round (Luminous Cove, Enchanted Glade, Last
        Resort: AlternateRoundSplitter) have one scenario per alternative;
        the evaluator plays each round in the scenarios it really uses
        (Track.scenarios_in; every one when the round is unknown) and
        keeps the worst. Within a scenario bloons are shared evenly by the routes
        open to their class (Party Parade's two lanes, Castle Revenge's
        four gates).
    keys: [path id or None] per scenario - the alternative path it was made
        for (None: the map has one scenario), so Track.scenarios_in can
        tell which scenarios a round really uses.

    Read from the map's own data (mapgeom / gamefiles splitters):
      * paths bloons can take without the player (mapgeom.bloon_paths),
        minus boss-only paths; on maps with splitters only the paths some
        splitter names (Castle Revenge keeps old unused gate paths);
      * a plain or toggle splitter named after a path X lists where bloons
        go at X's end (Ancient Portal's portal; spawn-type splitters that sit
        on a path's object are not continuations); a path that starts where
        another ends continues it, unless both join each other end to end
        (Quiet Street's two entrances share one road in opposite directions);
      * routes start at paths nothing leads into (else at the spawn
        splitter's paths); MoabOnlySplitter flags say which class goes where;
      * the branches of an AlternateRoundSplitter (or, failing that, of a
        ToggleSplitter that the map flips by itself) are alternatives."""
    from . import mapgeom as G
    mech = geom.get("mechanics") or {}
    splitters = mech.get("splitters") or []
    # a RuleSplitter sends whole rounds down other paths by a rule (Bloonarius
    # Prime: prime-numbered rounds take the whirl path), so its paths count
    # even while switched off at the start
    by_rule = {p for s in splitters if s.get("type") == "RuleSplitter" for p in s.get("paths") or []}
    usable = {p["id"] for p in G.bloon_paths(geom)} | by_rule
    for s in splitters:      # and the paths those continue into
        if s.get("type") == "Splitter" and any(p.get("name") == s.get("name") and p["id"] in by_rule
                                               for p in geom.get("paths", [])):
            usable |= set(s.get("paths") or [])
    paths = {p["id"]: p for p in geom.get("paths", []) if p["id"] in usable
             if len(p.get("points") or ()) >= 2 and not p.get("hidden") and not _is_boss_path(p, splitters)}
    referenced = {p for s in splitters for p in s.get("paths") or []}
    if referenced & set(paths):
        paths = {pid: p for pid, p in paths.items() if pid in referenced}
    if not paths:
        return ([], [], []) if with_keys else ([], [])
    names = {p.get("name"): pid for pid, p in paths.items()}
    ends = {pid: np.asarray(p["points"][-1][:2], float) for pid, p in paths.items()}
    starts_xy = {pid: np.asarray(p["points"][0][:2], float) for pid, p in paths.items()}

    def leads_back(src, p):
        """Path p ends where src starts and does not start where src ends:
        it comes before src, so a splitter naming it is for Reverse."""
        return (np.linalg.norm(ends[p] - starts_xy[src]) <= JOIN_DISTANCE
                and np.linalg.norm(ends[src] - starts_xy[p]) > JOIN_DISTANCE)
    # continuations: named plain/toggle splitters first, then geometry. A map
    # may carry a second set of splitters for Reverse, naming each path's
    # predecessor (Workshop: "P1" -> PathMiddle1 and "P1" -> PathStart); those
    # are not continuations. Kept, they turned Workshop's belt into a loop
    # whose only routes were two short stretches (78 and 100 units of 440),
    # and the live model rated Workshop Medium's rounds 0.06-0.8 while no
    # bloon got past 37% of the track (loss case 20261108_184916).
    follow = {pid: [] for pid in paths}
    for s in splitters:
        src = names.get(s.get("name"))
        if src is not None and s.get("type") in ("Splitter", "ToggleSplitter"):
            follow[src] += [p for p in s.get("paths") or [] if p in paths and p != src
                            and not leads_back(src, p)]
    # paths a spawn splitter offers side by side are alternatives, never one
    # after the other (Pat's Pond's two lanes start at opposite ends)
    siblings = [set(s.get("paths") or []) for s in splitters
                if s.get("type") in ("BloonTagOnlySplitter", "AlternateRoundSplitter", "RuleSplitter")]
    for a in paths:
        for b in paths:
            if a != b and np.linalg.norm(ends[a] - starts_xy[b]) <= JOIN_DISTANCE \
                    and np.linalg.norm(ends[b] - starts_xy[a]) > JOIN_DISTANCE and b not in follow[a] \
                    and not any(a in sib and b in sib for sib in siblings):
                follow[a].append(b)
    targets = {b for a in follow for b in follow[a]}
    roots = [pid for pid in paths if pid not in targets or pid in by_rule]
    if not roots:   # everything leads somewhere (a loop): start from the spawn splitter
        spawn = [s for s in splitters if s.get("name") not in names]
        roots = [p for s in spawn for p in s.get("paths") or [] if p in paths][:1] or [next(iter(paths))]
    # which class each path is for (MoabOnlySplitter flags)
    moab_flag = {}
    for s in splitters:
        flags = s.get("moabOnlyPath") or []
        if s.get("type") == "MoabOnlySplitter" and any(flags):
            for p, f in zip(s.get("paths") or [], flags):
                moab_flag[p] = bool(f)
    routes = []

    def walk(route):
        nxt = [p for p in follow[route[-1]] if p not in route]
        if not nxt:
            classes = {moab_flag[p] for p in route if p in moab_flag}
            routes.append({"paths": route, "moab": classes.pop() if len(classes) == 1 else None})
            return
        for p in nxt:
            walk(route + [p])

    for r in roots:
        walk([r])
    # A MOAB-only branch onto a hidden path (Workshop's chute, switched on
    # after round 39): MOAB-class bloons drop out of sight and come out on
    # the belt where the chute ends. Their route is what follows the chute,
    # for MOAB-class bloons only - without it they rode the whole belt in
    # the model, which is far longer than the real drop.
    by_id = {p["id"]: p for p in geom.get("paths", [])}
    for pid, is_moab in list(moab_flag.items()):
        hp = by_id.get(pid)
        if not is_moab or pid in paths or hp is None or not hp.get("hidden") or pid not in usable:
            continue
        drop = np.asarray(hp["points"][-1][:2], float)
        nxt = [p for s in splitters if s.get("name") == hp.get("name") and s.get("type") == "Splitter"
               for p in s.get("paths") or [] if p in paths
               and np.linalg.norm(starts_xy[p] - drop) <= JOIN_DISTANCE]
        for p in nxt:
            before = len(routes)
            walk([p])
            for r in routes[before:]:
                r["moab"] = True
    # alternating spawns / branches: one scenario per alternative
    alternating = [s for s in splitters if str(s.get("type", "")).startswith("AlternateRound")]
    alt_paths = [p for s in alternating for p in s.get("paths") or [] if p in paths]
    if not alt_paths:
        rules = [s for s in splitters if s.get("type") == "RuleSplitter"]
        alt_paths = [p for s in rules[:1] for p in s.get("paths") or [] if p in paths]
        if len(alt_paths) < 2:
            alt_paths = []
    if not alt_paths:
        toggles = [s for s in splitters if s.get("type") == "ToggleSplitter"]
        alt_paths = [p for s in toggles[:1] for p in s.get("paths") or [] if p in paths]
        if len(alt_paths) < 2:
            alt_paths = []
    scenarios, keys = [], []
    if alt_paths:
        for p in dict.fromkeys(alt_paths):
            idx = [i for i, r in enumerate(routes) if p in r["paths"]]
            if idx:
                scenarios.append(idx)
                keys.append(p)
        others = [i for i, r in enumerate(routes) if not any(p in r["paths"] for p in alt_paths)]
        scenarios = [sorted(set(s) | set(others)) for s in scenarios]
    if not scenarios:
        scenarios, keys = [list(range(len(routes)))], [None]
    return (routes, scenarios, keys) if with_keys else (routes, scenarios)


# Maps whose towers are switched off for part of the game: (rounds off,
# cycle length in rounds). Glacial Trail freezes every tower in ice for 2
# rounds in 10, counted from that tower's own placement round
# (docs/placement.md, "Map specials"). The model does not know each tower's
# phase, so it counts the average: a tower works (cycle - off) / cycle of
# the time, and every round is rated at that share of the build's strength.
# (Glacial Trail Medium 2026-11-03 was rated safe and lost at round 25 with
# most boomerangs frozen.)
TOWER_FREEZE = {"Glacial Trail": (2, 10)}

# The first frozen round, counted from the round a tower was placed in (the
# round on the HUD when it was bought). Read off two lost games whose whole
# defence was bought in one round: placed in round 22 -> free in round 30,
# frozen in round 31 (Glacial Trail ABR 2026-11-09, end_025/end_028.jpg);
# placed in round 15 -> free in 22, frozen in 25 (Medium 2026-11-07). So a
# tower placed in round p is frozen in rounds p+9, p+10, p+19, p+20, ...
FREEZE_FIRST_OFFSET = 9


def _freeze_cycle(map_name):
    """(rounds off, cycle length) of the map's tower freeze, (0, 1) where
    towers never freeze. Takes the display name or the file key, with or
    without the " reverse" of a Reverse game's map model: the ice is the
    same either way. Glacial Trail Reverse (2026-11-11, loss case
    20261111_080458_GlacialTrail_reverse) looked up "Glacial Trail reverse",
    found no freeze, and forgot the frozen sp1 as "not on the map" - its
    Spiked Mines, the round-40+ answer, was never bought."""
    name = str(map_name)
    if name.lower().endswith(" reverse"):
        name = name[:-len(" reverse")]
    key = "".join(c for c in name.lower() if c.isalnum())
    if key.endswith("reverse") and key[:-len("reverse")] in {
            "".join(c for c in m.lower() if c.isalnum()) for m in TOWER_FREEZE}:
        key = key[:-len("reverse")]        # the file key of a Reverse model ("glacialtrailreverse")
    by_key = {"".join(c for c in m.lower() if c.isalnum()): v for m, v in TOWER_FREEZE.items()}
    return by_key.get(key, (0, 1))


def tower_uptime(map_name):
    """Share of the time a tower on this map can attack (1.0 on maps that
    never switch towers off; see TOWER_FREEZE). Takes the display name or
    the file key ("Glacial Trail" or "glacialtrail")."""
    off, cycle = _freeze_cycle(map_name)
    return (cycle - off) / cycle


def frozen_in(map_name, placed_round, rnd):
    """True when a tower placed in `placed_round` sits in ice during round
    `rnd` on this map (False on maps without a freeze, or when either round
    is unknown). Towers bought in the same round share one phase, so a
    Fast Track opening bought in one round freezes all at once - the
    average uptime hides that round (backlog 18)."""
    off, cycle = _freeze_cycle(map_name)
    if not off or placed_round is None or rnd is None:
        return False
    since = rnd - placed_round - FREEZE_FIRST_OFFSET
    return since >= 0 and since % cycle < off


class Track:
    """A map's bloon routes in world units, sampled every TRACK_STEP units,
    and the conversions between screen fractions and world positions.

    Built from data/map_geometry (mapgeom.load) and map_routes(). Stretches
    where bloons cannot be hit (tunnels, gates: a path's "invulnerable"
    ranges) and the part outside the screen are left out of every zone.
    self.paths holds one entry per ROUTE (the name is kept from the first
    version of this class, when maps were one path each)."""

    def __init__(self, map_name, reverse=False):
        from . import mapgeom as G
        from .layout import LAYOUTS
        from .maplearn import GRID
        self.map_name = map_name
        self.reverse = reverse
        self.uptime = tower_uptime(map_name)   # < 1 where towers freeze
        self.geom = G.load(map_name)
        if self.geom is None:
            raise ValueError(f"no geometry for map {map_name!r}")
        self.playfield = LAYOUTS["16:10"]["playfield"]
        self.proj = G.Projection(self.playfield)
        by_id = {p["id"]: p for p in self.geom.get("paths", [])}
        routes, self.scenarios, self.scenario_paths = map_routes(self.geom, with_keys=True)
        self.paths = []
        for route in routes:
            samples, hittable = [], []
            for pid in route["paths"]:
                path = by_id[pid]
                pts = np.asarray(path["points"], float)
                if pts.shape[1] < 3:
                    pts = np.hstack([pts, np.zeros((len(pts), 1))])
                hidden = path.get("invulnerable") or []
                for i in range(len(pts) - 1):
                    seg = pts[i + 1] - pts[i]
                    n = max(1, int(math.ceil(np.linalg.norm(seg[:2]) / TRACK_STEP)))
                    ok = not (G._in_ranges(i, hidden) or G._in_ranges(i + 1, hidden))
                    for k in range(n):
                        samples.append(pts[i] + seg * (k / n))
                        hittable.append(ok)
            samples.append(samples[-1])
            hittable.append(False)
            xyz = np.asarray(samples)
            # off-screen stretches cannot be hit either (a long first segment
            # that starts off screen is still hittable once it is on screen)
            cells = self.proj.to_cells(xyz)
            w, h = GRID
            on_screen = (cells[:, 0] >= 0) & (cells[:, 0] < w) & (cells[:, 1] >= 0) & (cells[:, 1] < h)
            hittable = np.asarray(hittable, bool) & on_screen
            step = np.linalg.norm(np.diff(xyz[:, :2], axis=0), axis=1)
            dist = np.concatenate([[0.0], np.cumsum(step)])
            self.paths.append({"xyz": xyz, "dist": dist, "length": float(dist[-1]),
                               "hittable": hittable, "moab": route["moab"],
                               "name": "+".join(str(by_id[p].get("name")) for p in route["paths"])})
        if not self.paths:
            raise ValueError(f"map {map_name!r} has no visible bloon path")
        self._heights = None

    def visible_end(self, route):
        """Distance along route `route` (a Track.paths index) of the last point
        a bloon can be hit at - what bloonwatch counts as the end of the
        route (progress 1); the route's length when none of it is hittable."""
        p = self.paths[route]
        hittable = np.asarray(p["hittable"], bool)
        return float(np.asarray(p["dist"])[hittable].max()) if hittable.any() else float(p["length"])

    def routes_for(self, scenario, moab):
        """Route indices of a scenario that bloons of this class (MOAB-class
        or not) take; all of the scenario's routes if none is reserved."""
        open_ = [i for i in self.scenarios[scenario] if self.paths[i]["moab"] in (None, moab)]
        return open_ or list(self.scenarios[scenario])

    def scenarios_in(self, rnd):
        """Indices of the scenarios round `rnd` really uses: those whose
        alternative path carries bloons that round (mapgeom.
        live_alternatives - Erosion's phase path, with the next one from
        PHASE_LEAD rounds before it starts; the path of the round on maps
        that alternate every round; Bloonarius Prime's prime lane on prime
        rounds). Every scenario when the round is unknown or the map does
        not say.

        Rated against all of them, a round was as weak as the worst path
        it never takes: two 2-0-2 ninjas beside Erosion's Path1 rated
        round 5 at the 0.0625 floor and 5.97 on Path1 alone, so every
        Erosion round read as a crisis (panic and reinforce spending,
        Deflation's too_weak_to_start); Last Resort rated each round
        against all four loops of its 4-round cycle."""
        every = list(range(len(self.scenarios)))
        if len(every) < 2:
            return every
        from . import mapgeom as G
        live = G.live_alternatives(self.geom, rnd)
        if not live:
            return every
        used = [k for k, p in enumerate(self.scenario_paths) if p is None or p in live]
        return used or every

    # -- screen <-> world -------------------------------------------------------
    def heights(self):
        """Grid (as MapModel cells) of the height of the highest non-track
        area at each cell: a tower standing there is that high, which the
        tilted camera shows HEIGHT_FACTOR x height further up the screen.

        Areas present at the start count, except unplaceable ones the map
        removes by itself (mapgeom.dynamics().vanish): no tower stands on
        one while it is there, so a tower in its outline was placed after
        it went, on the ground below. One Two Tree's BlockerPlots stand 60
        high and open during the game; counted, a tower on an opened plot
        was read 60 high, about 33 units off on the screen (dynamic-map
        audit 2026-11-12, item 14). Ground that vanishes but holds towers
        while it lasts (Erosion's ice, 10 high) is kept: the towers on it
        stand at its height, and only a sub put in the water after the
        melt reads a few units high."""
        if self._heights is None:
            from . import mapgeom as G
            from .maplearn import GRID
            top = np.zeros((GRID[1], GRID[0]), np.float32)
            present = G.starting_areas(self.geom)
            goes = set(G.dynamics(self.geom).vanish)
            for i, area in enumerate(self.geom.get("areas", [])):
                aid = G._area_id(area, i)
                if area.get("type") == "unplaceable" and aid in goes:
                    continue
                if aid in present and area.get("type") != "track":
                    m = G._poly_mask(area["polygons"], self.proj)
                    top[m] = np.maximum(top[m], G.area_height(area))
            self._heights = top
        return self._heights

    def frac_to_world(self, fx, fy):
        """Screen fractions of the window -> world (x, z, height) of a tower
        standing there (on the highest area under that point)."""
        from .mapgeom import HEIGHT_FACTOR
        from .maplearn import GRID
        x0, y0, x1, y1 = self.playfield
        col = int(np.clip((fx - x0) / (x1 - x0) * GRID[0], 0, GRID[0] - 1))
        row = int(np.clip((fy - y0) / (y1 - y0) * GRID[1], 0, GRID[1] - 1))
        h = float(self.heights()[row, col])
        x = (fx - self.proj.cx) / self.proj.ux
        z = (self.proj.cy - fy) / self.proj.uy - HEIGHT_FACTOR * h
        return x, z, h

    def world_to_frac(self, x, z, h=0.0):
        f = self.proj.to_frac([[x, z, h]])[0]
        return float(f[0]), float(f[1])

    # -- zones ---------------------------------------------------------------------
    def near_track(self, pts, radius):
        """Bool per (x, z) point of `pts`: lies within `radius` of a hittable
        stretch of some route (see Track: tunnels and off-screen parts do
        not count)."""
        hit = getattr(self, "_hittable_xz", None)
        if hit is None:
            hit = self._hittable_xz = np.concatenate([p["xyz"][p["hittable"], :2] for p in self.paths])
        pts = np.asarray(pts, float).reshape(-1, 2)
        if not len(hit) or not len(pts):
            return np.zeros(len(pts), bool)
        d2 = ((pts[:, None, 0] - hit[None, :, 0]) ** 2 + (pts[:, None, 1] - hit[None, :, 1]) ** 2).min(axis=1)
        return d2 <= radius * radius

    def behind_share(self, x, z, radius, fov=180.0):
        """Share of the hittable track within `radius` of (x, z) that has more
        track on the far side of the tower: seen from the tower, some other
        covered point lies inside the cone of `fov` degrees pointing straight
        away from it (behind the tower when it faces that point). 0 when the
        circle covers no track. Used for a Buccaneer's rear shot
        (_rear_copies), with bloons all along the covered track."""
        pts = np.concatenate([p["xyz"][p["hittable"], :2] for p in self.paths])
        d2 = (pts[:, 0] - x) ** 2 + (pts[:, 1] - z) ** 2
        pts = pts[d2 <= radius * radius]
        if not len(pts):
            return 0.0
        bins = 72                                   # 5-degree sectors
        ang = np.arctan2(pts[:, 1] - z, pts[:, 0] - x)
        idx = ((ang + math.pi) / (2.0 * math.pi) * bins).astype(int) % bins
        count = np.bincount(idx, minlength=bins)
        occupied = count > 0
        half_cone = int(round(fov / 2.0 / (360.0 / bins)))
        behind = np.zeros(bins, bool)
        for i in range(bins):
            far = [(i + bins // 2 + k) % bins for k in range(-half_cone, half_cone + 1)]
            behind[i] = occupied[far].any()
        return float(count[behind].sum() / count.sum())

    def total_length(self):
        """Hittable length of each path (world units)."""
        return [float(np.sum(np.diff(p["dist"])[p["hittable"][:-1]])) for p in self.paths]

    def zones(self, x, z, radius, travel=0.0, sight=None, lent=()):
        """[Zone or None per path] for a reach of `radius` around (x, z).
        radius None or inf = the whole hittable path. sight(x0, z0, pts) ->
        bool mask of points visible from the tower (line of sight), optional.
        lent: more (x, z, radius) circles the tower may also shoot into
        (an Advanced Intel sub borrows other towers' ranges, station_for)."""
        out = []
        for p in self.paths:
            xyz, dist, ok = p["xyz"], p["dist"], p["hittable"]
            if radius is None or not math.isfinite(radius):
                inside = ok.copy()
            else:
                d2 = (xyz[:, 0] - x) ** 2 + (xyz[:, 1] - z) ** 2
                inside = ok & (d2 <= radius * radius)
                for lx, lz, lr in lent:
                    inside |= ok & (((xyz[:, 0] - lx) ** 2 + (xyz[:, 1] - lz) ** 2) <= lr * lr)
            if sight is not None and inside.any():
                # map-wide or not, a tower that needs sight hits only what it sees
                vis = sight(x, z, xyz[inside])
                idx = np.nonzero(inside)[0]
                inside[idx[~vis]] = False
            if not inside.any():
                out.append(None)
                continue
            steps = np.diff(dist)
            covered = float(np.sum(steps[inside[:-1]]))
            if self.reverse:
                entry = p["length"] - float(dist[np.nonzero(inside)[0][-1]])
            else:
                entry = float(dist[np.nonzero(inside)[0][0]])
            angular = 1.0
            if travel:
                ang = np.arctan2(xyz[inside, 1] - z, xyz[inside, 0] - x)
                near = ((xyz[inside, 0] - x) ** 2 + (xyz[inside, 1] - z) ** 2) <= travel * travel
                sectors = np.unique(((ang[near] + math.pi) / (2 * math.pi) * 36).astype(int) % 36)
                angular = len(sectors) / 36.0
            out.append(Zone(entry=entry, length=covered, angular=angular))
        return out


# ===========================================================================
# Rounds: bloon lots
# ===========================================================================

@dataclass
class Lot:
    """A slice of one spawn group on one route: `count` bloons of one id
    (one layer: a ceramic's rainbows are a lot of their own once it pops).
    t0: the time the slice would be at distance 0 of its route at its speed
    (a station computes arrival = t0 + distance / speed).
    rho: bloons per world unit (how tightly packed), for pierce.
    speed: this layer's speed in world units per second, mode and round
    ramps included; speed_mult: those ramps     ramps (children move at their own base
    speed x speed_mult).
    group: bloons of its whole spawn group on its route (children counted
    by the layers they came from), or None when not known. A burst packs
    its bloons a quarter of a width apart (groups_lots), so rho alone says
    a lone MOAB has some 28 others beside it in a sniper's zone; status
    effects share their hits among at most `group` bloons (_segment_terms)."""
    path: int
    t0: float
    bloon: str
    count: float
    rho: float
    speed: float
    speed_mult: float = 1.0
    moab_hp: float = 1.0
    group: float = None
    free: float = 0.0      # damage already dealt before the first station (Pre-emptive Strike: _play)


class _Delays(tuple):
    """The delays on one lot's route: ((a, b, seconds), ...), each spread
    evenly over [a, b] (_Controls.segments), with what the round needs to
    ask of them made ready once.

    Their sum is piecewise linear in x with a bend at every segment end, so
    the bends (xs) and the delay reached at each (cum) answer _delay_at by a
    binary search, and the time to reach each bend at the lot's own speed
    (tau = x / speed + cum) answers _pos_at the same way. A round asks this
    millions of times for a few thousand distinct delay lists: summing the
    segments afresh each time made a rating with status effects twice as
    slow (docs/model_fix_plan.md item 9)."""

    def __new__(cls, segs, speed=None):
        self = super().__new__(cls, segs)
        xs = sorted({0.0} | {a for a, _, _ in segs} | {b for _, b, _ in segs})
        self.xs = xs
        self.cum = [_sum_delays(segs, x) for x in xs]
        self.speed = speed
        self.tau = [x / speed + c for x, c in zip(xs, self.cum)] if speed else None
        self.memo = {}             # x -> delay: the zones' ends are asked again and again
        return self

    def delay_at(self, x):
        d = self.memo.get(x)
        if d is None:
            d = self.memo[x] = self._delay_at(x)
        return d

    def _delay_at(self, x):
        xs, cum = self.xs, self.cum
        if x <= xs[0]:
            return 0.0
        if x >= xs[-1]:
            return cum[-1]
        i = bisect.bisect_right(xs, x)
        x0, x1 = xs[i - 1], xs[i]
        return cum[i - 1] + (cum[i] - cum[i - 1]) * (x - x0) / (x1 - x0)

    def pos_at(self, u):
        """Distance reached u seconds after the lot's t0 (speed must be
        the lot's own)."""
        tau, xs, speed = self.tau, self.xs, self.speed
        if u <= tau[0]:
            return u * speed
        if u >= tau[-1]:
            return xs[-1] + (u - tau[-1]) * speed
        i = bisect.bisect_left(tau, u)
        t0, t1 = tau[i - 1], tau[i]
        return xs[i - 1] + (xs[i] - xs[i - 1]) * (u - t0) / max(t1 - t0, 1e-12)


def _sum_delays(segs, x):
    d = 0.0
    for a, b, sec in segs:
        if x >= b:
            d += sec
        elif x > a:
            d += sec * (x - a) / (b - a)
    return d


def _times(group, k):
    """A child lot's Lot.group: k children per bloon (None stays None)."""
    return None if group is None else group * k


def _delay_at(segs, x):
    """Seconds a lot has lost by distance x to the controls on its route:
    segs = ((a, b, seconds), ...), each spread evenly over [a, b]."""
    if isinstance(segs, _Delays):
        return segs.delay_at(x)
    return _sum_delays(segs, x)


def _time_at(lot, segs, x):
    """When the lot is at distance x of its route (t0 is its time at 0
    without delays, Lot)."""
    return lot.t0 + x / lot.speed + (_delay_at(segs, x) if segs else 0.0)


def _pos_at(lot, segs, t):
    """Distance along its route the lot has reached at time t (the inverse
    of _time_at; piecewise linear between the segments' ends)."""
    if not segs:
        return (t - lot.t0) * lot.speed
    if not (isinstance(segs, _Delays) and segs.speed == lot.speed):
        segs = _Delays(segs, lot.speed)
    return segs.pos_at(t - lot.t0)


@lru_cache(maxsize=None)
def _round_groups(set_name, rnd):
    rs = _json(str(ROUND_SETS))
    return tuple((rs.get(set_name) or {}).get(str(rnd), {}).get("groups") or ())


def _round_extra(set_name, rnd):
    """Freeplay ramps from data/rounds.json (speed_mult, blimp_hp_mult)."""
    rd = ((_json(str(ROUNDS_FILE)).get(set_name) or {}).get(str(rnd))) or {}
    return float(rd.get("speed_mult") or 1.0), float(rd.get("blimp_hp_mult") or 1.0)


def round_lots(mode, rnd, track, scenario=0, turn=None):
    """The lots of round `rnd` in `mode`, on the routes of one scenario of
    the track: each group is shared evenly by the routes its class takes
    (turn: see groups_lots)."""
    set_name = "abr" if mode == "abr" else "standard"
    speed_ramp, hp_ramp = _round_extra(set_name, rnd)
    return groups_lots(mode, _round_groups(set_name, rnd), track, scenario, rnd=rnd,
                       speed_ramp=speed_ramp, hp_ramp=hp_ramp, turn=turn)


def _undivided(top, count, routes):
    """Does a spawn group go down its routes as whole bloons rather than as
    an even share? True for blimps that are fewer than the routes open to
    them: one BFB on a map with four lanes takes one lane, whole.

    Sharing it evenly put a quarter of a BFB (175 health and one MOAB) on
    each lane of Quad, so the towers beside every lane were each rated
    against a quarter of the blimp that really passes one of them. Quad
    Deflation (2026-11-11, cases 20261111_164906 and 20261111_210232) was
    rated 4.22 and 8.18 for round 60; both times the BFB went in at the left
    gate and out at the top one with hardly a scratch. Smaller bloons come
    in numbers, and for them the even share is what the lanes see."""
    return top.moab and 1 < len(routes) and count < len(routes)


def round_turns(mode, rnd, track, scenario=0):
    """The `turn` values round `rnd` has to be played with (groups_lots):
    one per route when the round has a blimp group that is not shared
    (_undivided) - which lane the game sends it down is not known, so every
    lane gets its turn and the worst counts - and (None,) otherwise."""
    set_name = "abr" if mode == "abr" else "standard"
    most = 0
    for g in _round_groups(set_name, rnd):
        bid = g.get("id") or g["bloon"].capitalize()
        if bid not in bloon_table():
            continue
        top = layer(bid)
        routes = track.routes_for(scenario, top.moab)
        if _undivided(top, float(g["count"]), routes):
            most = max(most, len(routes))
    return tuple(range(most)) if most else (None,)


def groups_lots(mode, groups, track, scenario=0, rnd=None, speed_ramp=1.0, hp_ramp=1.0, turn=None):
    """The lots of any list of spawn groups ({"id" or "bloon", "count",
    "start_s", "end_s"}, the shape of data/game_data/round_sets.json) in
    `mode`: round_lots for a standard round, btd6bot/apopalypse.py for the
    random rounds of Apopalypse. rnd: the round, for one-round health
    changes (Easy's round-40 MOAB); speed_ramp / hp_ramp: freeplay ramps.

    turn: None shares every group evenly by its routes. A number sends the
    blimps of a group too small to share (_undivided) down the routes whole,
    one each, starting with route number `turn` of those open to them."""
    rules = mode_rules(mode)
    duration = max((g.get("end_s", 0.0) for g in groups), default=0.0)
    lots = []
    for g in groups:
        bid = g.get("id") or g["bloon"].capitalize()
        if bid not in bloon_table():
            continue
        moab_hp = rules["moab_hp"] * hp_ramp
        for r, b, mult in rules["round_health"]:
            if r == rnd and b == bid:
                moab_hp *= mult
        moab_hp = round(moab_hp, 4)
        top = layer(bid, moab_hp)
        speed_mult = rules["speed"] * speed_ramp
        speed = top.speed * speed_mult
        start, end = float(g.get("start_s", 0.0)), float(g.get("end_s", 0.0))
        if mode == "reverse":           # the round's groups come in reverse order
            start, end = duration - end, duration - start
        span = max(end - start, 0.0)
        count = float(g["count"])
        # bloons per world unit of track as they come out; a burst spawned
        # all at once is packed a quarter of a bloon's width apart at most
        spacing = max(span * speed / max(count, 1.0), 2.0 * top.radius / 4.0)
        rho = 1.0 / spacing
        k = max(1, min(LOTS_PER_GROUP, int(count)))
        routes = track.routes_for(scenario, top.moab)
        n = len(routes)
        if turn is not None and _undivided(top, count, routes):
            whole = max(1, int(round(count)))
            for j in range(whole):
                lots.append(Lot(path=routes[(turn + j) % n], t0=start + span * (j + 0.5) / whole, bloon=bid,
                                count=count / whole, rho=rho, speed=speed, speed_mult=speed_mult, moab_hp=moab_hp,
                                group=float(math.ceil(whole / n))))
            continue
        for route in routes:
            for i in range(k):
                t = start + span * (i + 0.5) / k
                lots.append(Lot(path=route, t0=t, bloon=bid, count=count / k / n, rho=rho / n,
                                speed=speed, speed_mult=speed_mult, moab_hp=moab_hp, group=max(1.0, count / n)))
    return lots


# ===========================================================================
# Stations and the round simulation
# ===========================================================================

@dataclass
class Station:
    """A tower on the map, as the round simulation sees it.
    zones: Zone or None per route; sources: Source list (buffs applied);
    order: where along the track it starts working (for the processing order);
    strong: it works on MOAB-class bloons before anything else (single-target
    towers set to "strong" targeting: snipers - the plans say so);
    banked / bank_seconds / bank_start: a spike pile (see _Server)."""
    tid: str
    kind: str
    tiers: tuple
    zones: list
    sources: list
    order: float
    banked: bool = False
    bank_seconds: float = 0.0
    bank_start: float = 0.0      # stock carried over from the last round (seconds of production)
    strong: bool = False
    strength: float = 1.0
    # paths where this tower's shared camo sight (Advanced Intel, see
    # Source.camo_shared) holds: those some camo-detecting tower reaches.
    # None = no limit (the tower shares no camo).
    camo_paths: frozenset = None
    # the same tower's local sources as a station of their own, when its
    # other sources reach the whole map (station_for); played with it
    parts: list = field(default_factory=list)
    # slow zones around the tower (Profile.zones: Arctic Wind's 40% slow)
    slow_zones: list = field(default_factory=list)
    # damage-taken debuffs and camo removal from other towers that reach
    # this one's zones, set by _Controls before a round is played
    influence: object = None
    # when the round's bloons are in this station's zones: ((first in, last
    # out) of every bloon, (first in, last out) of the blimps, the round's
    # facts), in game seconds from the round's start, or None; set by
    # _set_windows before a round is played, read by _timing_factor
    windows: tuple = None
    # where the tower stands (world x, z)
    home: tuple = None
    # a Pursuit heli (or the clump of them, _pursuit_clump): it flies to the
    # bloon it works on at this speed (world units a second), and hits it
    # from `roam_reach` away; 0 = a tower that stays where it stands
    roam_speed: float = 0.0
    roam_reach: float = 0.0
    # the share of its modelled strength the round gets from it (_credit_of),
    # set by _set_windows before a round is played; 1 = as modelled
    credit: float = 1.0

    def covers(self, path):
        return path < len(self.zones) and self.zones[path] is not None and self.zones[path].length > 0


def _bloons_met(src, rho, zone):
    """How many bloons one projectile of this source can reach, given the
    packing rho (bloons per world unit of track)."""
    if src.reach == 0.0:                       # its own target only (sniper bullets)
        return 1.0
    if src.zone_wide:                          # a blast over the whole range (Ice Monkey)
        return 1.0 + rho * (zone.length if zone is not None else 0.0)
    if math.isinf(src.reach):                  # waits on the track (spikes): all that pass
        return math.inf
    if src.ability and src.reach >= MAP_BLAST_REACH and zone is not None:
        # an ability's blast that covers the whole map (Ground Zero's
        # 9,999,999-unit explosion) meets the bloons on the covered track,
        # not rho times its 20,000,000-unit "reach": uncapped, three Ground
        # Zero aces' one bomb each 35 s destroyed 57 whole bloons a second
        # each and rated Quad Impoppable's round 93 16.0 (calibration of
        # item 8, docs/model_fix_plan.md; the round lost a life). Towers'
        # own attacks keep the phase-1 reading.
        return 1.0 + rho * zone.length
    return 1.0 + rho * src.reach


# A projectile reach (Source.reach) at least this long is a map-wide blast
# (_bloons_met).
MAP_BLAST_REACH = 1000.0


# Blimps come one by one, evenly spaced: a projectile meets the next one
# only if it lies within its reach. For a crowd of small bloons the packing
# times the reach (_bloons_met) is the right average, but blimps are few and
# far apart and that average credits a share of a neighbour that is never
# there. Round 93's six camo DDTs (2026-11-12) come three to a lane of Firing
# Range, 69 units apart; a Carrier Flagship missile's 30-unit blast was
# credited 2.1 of them a missile, where a blast that hits one DDT reaches
# no other. With the blimp's own size counted and the spacing read whole,
# that round is rated 1.40 and 0.90 on the Firing Range and Haunted boards
# that lost it (1.74 and 1.18 before); with GROUP_ZONE_CAP 0.80 and 0.66,
# while every round from 80 to 92 of the same games, all held, stays at
# 1.09 or more. False reads blimps as a crowd.
#
# Calibrated with GROUP_ZONE_CAP, SLOW_TO_EXIT and DEBUFF_STRETCH_RATING on
# the journals' boards (764 journals, 591 leaked rounds, 2026-11-12): AUC
# 0.812 -> 0.819; rounds at or above 2.0 that leaked 0.54% -> 0.54%, at or
# above 1.5 0.67% -> 0.60%, at or above 1.0 0.92% -> 0.82%; held rounds
# under 2.0 49.5% -> 52.4%. Median margin of held rounds 2.00 -> 1.89, of
# leaked ones 0.73 -> 0.64.
BLIMP_SPACING_RATING = True


def _blimps_met(src, lay, rho, group=None):
    """Blimps of one lot a projectile of this source meets: the one it
    strikes and the neighbours within its reach on either side, the reach
    widened from a small bloon's size to this blimp's (Layer.radius) and the
    neighbours counted whole, never more than the group sent down this route
    (Lot.group). None when the crowd reading stands: sources with no reach
    of their own, map-wide blasts, blasts over the whole zone and track
    piles (_bloons_met)."""
    if (not BLIMP_SPACING_RATING or src.reach <= 0.0 or src.zone_wide or math.isinf(src.reach)
            or src.reach >= MAP_BLAST_REACH):
        return None
    window = src.reach + 2.0 * max(0.0, lay.radius - 8.0)      # _reach_of counts an 8-unit bloon
    met = 1.0 + 2.0 * math.floor(rho * window / 2.0)
    if group is not None:
        met = min(met, max(1.0, group))
    return met


def _hit_rate(src, lay, rho, zone, group=None):
    """Hits per second this source lands on bloons of this layer.

    projectiles per second (fewer for spawn-on-contact chains when bloons
    are sparse, see Source.shots_single), times hits per projectile: its
    pierce, but no more than the bloons it can meet - except that a
    lingering projectile may hit one bloon several times (single_hits).
    Blimps are met one by one (_blimps_met; group: the lot's Lot.group)."""
    met = _bloons_met(src, rho, zone)
    if lay.moab:
        spaced = _blimps_met(src, lay, rho, group)
        if spaced is not None:
            met = spaced
    if src.off_struck and not src.zone_wide and not math.isinf(met):
        # thrown off the bloon its carrier struck and flying away from it:
        # the game's frags and shrapnel never hit the struck bloon, only the
        # other bloons near that spot and the children the carrier's hit
        # left there. Counting the struck bloon itself credited every piece
        # with a hit even on a lone bloon - five Shrapnel hits per sniper
        # bullet - and rated sniper boards several times too strong on
        # spread-out rounds (Sanctuary, 2026-11-08/09; docs/optimizer.md
        # "Thrown-off pieces")
        if not _left_at_spot(src.carrier, lay):
            met -= 1.0
    sparse = lay.moab or met < 2.0
    shots = src.shots_single if sparse else src.shots
    if src.radial:
        shots *= zone.angular if zone is not None else 1.0
    elif src.spray and zone is not None:
        # an aimed fan of src.spray degrees: the track spans zone.angular of
        # the circle around the tower; a fan wider than that loses the rest
        shots *= min(1.0, zone.angular * 360.0 / src.spray)
    if src.placement == "air":
        shots *= AIR_PATTERN_EFFICIENCY
    pierce = src.pierce
    if src.pierce_cost:
        # every hit on this layer uses up 1 + its extra cost (_pierce_cost);
        # the first hit is always made
        cost = sum(c for tag, c in src.pierce_cost.items() if tag == "" or tag in lay.tags)
        pierce = max(1.0, pierce / (1.0 + cost))
    if src.refresh and src.life > 0.0:
        per_shot = _patch_hits(src, lay, rho, group) * pierce / max(src.pierce, 1e-9)
    elif src.off_struck:
        per_shot = min(pierce, met)
    else:
        per_shot = min(pierce, max(met, src.single_hits))
    return shots * per_shot


def _dot_key(src):
    """The damage over time a source applies, as one status on a bloon.

    A bloon carries one glue or burn of a kind: the game refreshes it when
    the bloon is struck again, it does not stack. The pieces of one attack
    that carry the same damage over time - a Glue Gunner's glob and the
    Splat it throws off, a Ray of Doom's first hit and its beam - put that
    one status on the same crowd, so only the piece that reaches the most
    bloons is credited (Rates._compute). Summed, a 4-2-0 glue's glob and
    splat counted 42 glued bloons a second from 2.35 shots of pierce 6.
    A Buccaneer's rear dart (rear_fov) flies the other way, at other
    bloons, and keeps its own key."""
    return (src.name.split(">")[0], src.ability, src.dot_total, src.dot_rate, src.rear_fov)


def _dot_hp_rate(src, hits, lay, rho, zone):
    """HP per second a source's damage over time takes off one layer.

    Only bloons the attack strikes carry it: `hits` a second (_hit_rate:
    shots times pierce, no more than the bloons each shot can meet). Each
    of them takes at most the damage over time's whole amount (dot_total:
    its rate for its lifespan) and at most the layer's own health: what is
    left when the layer pops is not credited to other bloons. The bloons
    burning at once are also no more than those in the zone, each at
    dot_rate a second.

    Without the health cap every glued bloon was credited the full amount:
    a Bloon Liquefier glob (110 damage over 11 s) counted as 110 HP off the
    10-HP ceramic shell in front of the station, popping eleven shells per
    glue. On Ancient Portal CHIMPS (2026-11-12, lost round 63 to its 160
    ceramics) one 4-2-0 glue was rated 1,422 HP a second on ceramics and
    carried the round to 5.19; without it the board rated 0.45. Capped, it
    takes about 280 HP a second off ceramic shells and the board rates
    about 0.5, as the game played out.

    The children of a popped layer are not credited the leftover here:
    Glue Soak's glue does stay on them, and the station's own hits on the
    children (which are in the zone too) carry that part."""
    in_zone = max(1.0, rho * zone.length)
    per_bloon = min(src.dot_total, lay.hp)
    return min(hits * per_bloon, in_zone * src.dot_rate)


class _Rates:
    """Per station: how fast it takes health off one layer (bloon id) at a
    given packing, and how much damage overflows into the children."""

    def __init__(self, station):
        self.station = station
        self.cache = {}

    def get(self, bloon_id, moab_hp, rho, path, group=None):
        """(HP per second, mean overflow per ordinary pop, share of pops that
        destroy the whole bloon, mean overflow per pop of every kind) on this
        layer, or None when no source of the station can damage it (immune,
        camo, MOAB filter). group: the lot's Lot.group (_zone_for_group).
        See _compute."""
        key = (bloon_id, moab_hp, round(math.log2(max(rho, 1e-4)) * 2), path, _group_key(group))
        if key not in self.cache:
            self.cache[key] = self._compute(bloon_id, moab_hp, rho, path, group)
        return self.cache[key]

    def _compute(self, bloon_id, moab_hp, rho, path, group=None):
        """See get(). A station's pops are of two kinds.

        Ordinary hits pass their damage beyond the layer's health on to the
        children (DamageModel.distributeToChildren): a 3-damage tack pops a
        lead and two more layers with one hit. That carry is averaged over
        the station's ordinary pops.

        A hit whose damage is at least the whole bloon's health (rbe) destroys
        the bloon and everything inside it: Druid of the Jungle's vine
        (9,999,999 damage). Such pops are kept apart as a share: their
        bloons leave no children. Averaged in with the rest, the vine's
        ~10,000,000 of overflow gave every 1-damage bramble pop beside it a
        carry of ~625,000, so one 1-3-0 druid popped ~6 whole Rainbows or
        Leads a second; the game gets ~0.4 (docs/model_audit_magic.md,
        finding 1). The last value, for the layers inside a bloon (subtree),
        averages every pop's carry, a whole-bloon hit counting what is left
        inside the bloon (its expected damage to the children)."""
        zone = _zone_for_group(self.station.zones[path], rho, group)
        lay = layer(bloon_id, moab_hp)
        whole = rbe(bloon_id, moab_hp)
        hp_rate = overflow = kill_rate = kill_carry = 0.0
        dots = {}            # damage over time per glue/burn (_dot_key): HP per second
        camo_paths = self.station.camo_paths
        infl = self.station.influence
        bonus, seen = infl.on(lay, path, rho) if infl is not None else (0.0, 0.0)
        plain = None
        for src in self.station.sources:
            share = 1.0
            if not src.can_hit(lay):
                # camo bloons another tower stripped of their camo upstream
                # (Embrittlement, Shimmer: _Influence) are hit as plain ones
                if not (seen > 0.0 and lay.camo and not src.camo):
                    continue
                if plain is None:
                    plain = _decamo(lay)
                if not src.can_hit(plain):
                    continue
                share = seen
            if src.ability and not _own_attack_hits(self.station.kind, self.station.tiers, lay):
                continue     # an ability adds to what its tower can hit, no more (_own_attack_hits)
            if lay.camo and src.camo_shared and camo_paths is not None and path not in camo_paths:
                continue     # Advanced Intel sees camo only where a detector reaches
            hits = _hit_rate(src, lay, rho, zone, group) * share
            if src.timed:
                win = self.station.windows
                stay = self.station.zones[path].length / max(lay.speed * win[2]["speed_mult"], 1e-6) if win else None
                hits *= _timing_factor(src, self.station, stay)    # when its abilities are pressed
            if src.digest and src.shots > 0.0:
                # one grab per digest at most (and the brambles with it)
                hits *= min(1.0, 1.0 / (_digest_time(src, lay) * src.shots))
            d = src.damage_vs(lay)
            if bonus and d > 0.0:
                d += bonus           # a debuffed bloon takes more from every hit (_Influence)
            if src.grip_rate:
                # a grip holds its bloon for (what it deals) / grip_rate
                # seconds, and the attack waits for it before its cooldown
                # starts again: 1 / (cooldown + 0.15 s per layer of health)
                # grips a second at level 2 (docs/model_audit_magic.md
                # finding 16); and one grip per bloon in the zone (_psi_grip)
                held = min(d, whole) / src.grip_rate
                hits = min(hits / (1.0 + src.shots * held), max(1.0, rho * zone.length) / max(held, 1e-6))
            rate = hits * min(d, lay.hp)
            hp_rate += rate
            if lay.children and d >= whole:
                kill_rate += rate          # destroys the whole bloon: no children, no carry
                kill_carry += rate * (whole - lay.hp)
            else:
                overflow += rate * max(0.0, d - lay.hp)
            if src.dot_total and not (src.dot_immune & lay.immune):
                key = _dot_key(src)
                dots[key] = max(dots.get(key, 0.0), _dot_hp_rate(src, hits, lay, rho, zone))
        hp_rate += sum(dots.values())
        if hp_rate <= 0.0:
            return None
        ordinary = hp_rate - kill_rate
        carry = overflow / ordinary if ordinary > 0.0 else 0.0
        return (hp_rate * self.station.strength * TOWER_EFFICIENCY, carry, kill_rate / hp_rate,
                (overflow + kill_carry) / hp_rate)

    def subtree(self, bloon_id, moab_hp, rho, path, free, group=None):
        """(seconds of work per bloon, ((id, count), ...) handed on) to pop a
        small bloon and everything inside it that this station can pop.

        Small layers (see SMALL_LAYER_HP) are worked as one job with their
        children instead of a job per layer, which keeps the simulation fast:
        the walk adds each layer's health (less the damage carried in from
        its parent) over the HP per second on it, and stops at layers the
        station cannot damage, which are handed on to the next station.

        Hits that destroy the whole bloon it starts on (_compute) work beside
        the walk: they take `kills` whole bloons a second, the ordinary hits
        one bloon per walk, so the station gets through kills + 1 / walk
        bloons a second. Inside the bloon every hit counts at its expected
        carry (a bomb that destroys a whole Green carries its health on). A Druid of the Jungle 1-3-0 (vine every 2.6 s, brambles of 1
        damage) gets 0.38 + 5.8 / 47 = 0.51 whole Rainbows a second, the
        audit's "about 0.4" with the model's vine rate
        (docs/model_audit_magic.md, finding 1; the vine's longer digest of
        big bloons is not modelled).
        group: the lot's Lot.group; a layer inside counts k times as many
        bloons for k per top bloon (_zone_for_group)."""
        key = (bloon_id, moab_hp, round(math.log2(max(rho, 1e-4)) * 2), path, round(free, 1), _group_key(group))
        hit = self.cache.get(("subtree",) + key)
        if hit is not None:
            return hit
        top = self.get(bloon_id, moab_hp, rho, path, group)
        kills = 0.0
        if top is not None and max(0.0, layer(bloon_id, moab_hp).hp - free) > 0.0:
            kills = top[0] * top[2] / layer(bloon_id, moab_hp).hp
        work, passed = 0.0, {}
        ground = 0.0         # sum of (seconds of work on a layer x that layer's base speed): pace
        stack = [(bloon_id, 1.0, rho, free)]   # (id, bloons per top bloon, packing, damage carried in)
        while stack:
            bid, n, r, f = stack.pop()
            rate = self.get(bid, moab_hp, r, path, _times(group, n))
            if rate is not None and bid == bloon_id and n == 1.0 and kills > 0.0:
                hp, overflow = rate[0] * (1.0 - rate[2]), rate[1]    # the kills are counted apart
            elif rate is not None:
                hp, overflow = rate[0], rate[3]
            else:
                hp = overflow = 0.0
            if hp <= 0.0:
                passed[bid] = passed.get(bid, 0.0) + n
                continue
            lay = layer(bid, moab_hp)
            need = max(0.0, lay.hp - f)
            carry = max(0.0, f - lay.hp) + (overflow if need > 0.0 else 0.0)
            work += n * need / hp
            ground += n * need / hp * lay.speed
            kids = sum(k for _, k in lay.children) or 1
            for child, k in lay.children:
                stack.append((child, n * k, r * k, carry / kids))
        if kills > 0.0:
            ordinary = 0.0 if bloon_id in passed else (1.0 / work if work > 0.0 else math.inf)
            if math.isinf(ordinary):
                out = (work, tuple(sorted(passed.items())))
            else:
                share = ordinary / (kills + ordinary)        # bloons the ordinary hits handle
                passed = {} if bloon_id in passed else {k: v * share for k, v in passed.items()}
                out = (1.0 / (kills + ordinary), tuple(sorted(passed.items())))
        else:
            out = (work, tuple(sorted(passed.items())))
        # how much faster than its top layer the bloon tree moves while it
        # is worked: the work-weighted speed of its layers over the top's
        pace = ground / work / layer(bloon_id, moab_hp).speed if work > 0.0 else 1.0
        if kills > 0.0 and not math.isinf(ordinary):
            pace = share * pace + (1.0 - share)      # whole-bloon kills leave no children to outrun
        self.cache[("subtree",) + key] = out
        self.cache[("pace",) + key] = max(1.0, pace)
        return out

    def pace(self, bloon_id, moab_hp, rho, path, free, group=None):
        """How many times faster than its top layer a small bloon's tree
        crosses the zone while this station pops it (subtree works it as one
        job), never under 1.0.

        A Lead (25 units a second) holds 2 Blacks (45), 4 Pinks (87.5) and
        4 Yellows (80): 22 of its 23 layers are faster than the Lead, and a
        station busy with the tree has the Pinks and Yellows running for the
        zone's end at 3x the Lead's speed. Worked to the Lead's deadline, a
        lane where the tree was in fact half popped by the zone's end read as
        holding: round 63 of Bloody Puddles Impoppable (loss case
        20261212_120755) was rated 1.83 while the children of the first
        ceramic burst (Rainbows, 55, and their Pinks and Yellows) ran off the
        middle lane's exit 4 s into the round, a Yellow (-4) leaking. The
        pace is the work-weighted mean speed of the layers worked, over the
        top layer's speed; job() shortens a small layer's deadline by it."""
        key = (bloon_id, moab_hp, round(math.log2(max(rho, 1e-4)) * 2), path, round(free, 1), _group_key(group))
        if ("pace",) + key not in self.cache:
            self.subtree(bloon_id, moab_hp, rho, path, free, group)
        return self.cache[("pace",) + key]


@dataclass
class RoundResult:
    leaked: dict           # bloon id -> count that reached the exit
    lives_lost: float
    leaked_rbe: float
    end_time: float        # when the last bloon was popped (seconds of game time at 1x)
    # Diagnostics of the play, read by tools/early_calibration.py (nothing in
    # the model or the bot uses them): how far along its route (0 entrance ..
    # 1 the last point a bloon can be hit at, as bloonwatch measures it) the
    # deepest bloon got before it was popped (1.0: some leaked), and the
    # layers each tower popped, {tid: layers}.
    deepest: float = 0.0
    pops: dict = field(default_factory=dict)

    @property
    def safe(self):
        return self.lives_lost < LEAK_LIVES_EPS


@lru_cache(maxsize=None)
def _layers_popped(bloon_id, moab_hp, passed):
    """Layers a station pops in one bloon of a small-layer job (_Job.passed):
    the layers of its whole tree less those inside the pieces it hands on."""
    whole = sum(n for _, n, _ in subtree(bloon_id, moab_hp))
    return whole - sum(k * sum(n for _, n, _ in subtree(child, moab_hp)) for child, k in passed)


@dataclass
class _Job:
    """Popping one lot's layer at one station."""
    release: float         # its bloons enter the zone (or appear in it)
    deadline: float        # ... and leave it
    work: float            # seconds of the station's time to pop them all
    remaining: float
    lot: Lot
    zone: Zone
    pos: float             # distance along the route at `release`
    carry: float           # damage each popped bloon passes on to its children
    priority: int          # 0 first (MOAB-class at a "strong" station), then 1
    passed: tuple = None   # small layers: ((id, count per bloon), ...) handed on when popped
    killed: float = 0.0    # share of the popped bloons destroyed whole (no children; _Rates._compute)
    segs: tuple = ()       # the delays on the lot's route (_Controls.segments), looked up once
    pace: float = 1.0      # small layers: how much faster than the lot its tree moves (_Rates.pace)


class _Server:
    """One station working through its jobs: always the unfinished job of
    the best priority that leaves the zone first (the game's "first"
    targeting; "strong" stations put MOAB-class bloons first), one second
    of work per second. A popped layer's children appear where it popped,
    as new jobs (or are handed on when the station cannot hurt them).

    A banked station (spike piles) is never idle: while no bloon is in its
    zone it builds stock, up to bank_seconds of production, starting from
    bank_start left over from the last round, and spends it instantly."""

    def __init__(self, station, out, controls=None, track=None):
        self.st = station
        self.controls = controls       # _Controls: delays on the lots' routes (None: no status effects)
        self.rates = _Rates(station)
        self.out = out                 # lots handed on to the next station
        self.pending, self.active = [], []
        self.seq = 0
        self.last_pop = 0.0
        # a roaming station (Station.roam_speed: Pursuit helis) is somewhere:
        # beside the bloons it last worked on. It starts beside the round's
        # first ones: between rounds a heli in Pursuit hovers where the last
        # bloons were, and charging a flight from its pad every round rated
        # the helis that held Last Resort ABR rounds 32-36 at the floor.
        self.track = track
        self.roams = bool(station.roam_speed > 0.0 and track is not None)
        self.where = None
        self.working = None            # the job it is beside
        self.route = None              # the route (Track.paths index) it last worked on
        self.deep = {}                 # route -> the farthest point it popped bloons at (diagnostic, RoundResult.deepest)
        self.pops = 0.0                # layers it popped (diagnostic, RoundResult.pops)

    def job(self, lot, zone, release, pos, free, segs=None, r=None):
        """A job for a lot entering (or appearing in) the zone, or None when
        the station cannot damage its layer. segs, r: the lot's delays and
        the station's rates on it when the caller has them already (None:
        looked up here)."""
        if r is None:
            r = self.rates.get(lot.bloon, lot.moab_hp, lot.rho, lot.path, lot.group)
        if r is None:
            return None
        hp_rate, overflow, killed, _ = r
        lay = layer(lot.bloon, lot.moab_hp)
        end = zone.entry + zone.length
        if segs is None:
            segs = self.controls.segments(lot) if self.controls is not None else ()
        if segs:
            far = max(end, pos)
            # the same sums as _time_at (deadlines are compared to 1e-9)
            t0, v = lot.t0, lot.speed
            deadline = release + max(0.0, (t0 + far / v + segs.delay_at(far)) - (t0 + pos / v + segs.delay_at(pos)))
        else:
            deadline = release + max(0.0, end - pos) / lot.speed
        prio = 0 if (self.st.strong and lay.moab) else 1
        if not lay.moab and lay.hp <= SMALL_LAYER_HP:
            per_bloon, passed = self.rates.subtree(lot.bloon, lot.moab_hp, lot.rho, lot.path, free, lot.group)
            pace = self.rates.pace(lot.bloon, lot.moab_hp, lot.rho, lot.path, free, lot.group)
            # the tree's faster layers leave the zone sooner than its top one (_Rates.pace)
            deadline = release + (deadline - release) / pace
            work = lot.count * per_bloon
            return _Job(release, deadline, work, work, lot, zone, pos, 0.0, prio, passed, segs=segs, pace=pace)
        need = max(0.0, lay.hp - free)               # health left after the carried damage
        carry = max(0.0, free - lay.hp) + (overflow if need > 0.0 else 0.0)
        work = lot.count * need / hp_rate
        return _Job(release, deadline, work, work, lot, zone, pos, carry, prio,
                    killed=killed if need > 0.0 else 0.0, segs=segs)

    def enter(self, lot, zone):
        """The job for a lot that reaches the zone from upstream, or None
        when the station cannot damage its layer. The rate is asked first:
        most lots pass most stations untouched, and those need no delays."""
        r = self.rates.get(lot.bloon, lot.moab_hp, lot.rho, lot.path, lot.group)
        if r is None:
            return None
        segs = self.segs(lot)
        release = lot.t0 + zone.entry / lot.speed + (segs.delay_at(zone.entry) if segs else 0.0)
        return self.job(lot, zone, release, zone.entry, lot.free, segs, r)

    def segs(self, lot):
        """The delays on this lot's route (_Controls.segments), () without.
        Kept on the lot for this play (lots are shared between plays of a
        margin search, each with its own controls)."""
        if self.controls is None:
            return ()
        return self.controls.segments(lot)

    def push(self, job):
        self.seq += 1
        heapq.heappush(self.pending, (job.release, self.seq, job))

    def run(self):
        banked, cap = self.st.banked, self.st.bank_seconds
        credit = self.st.bank_start if banked else 0.0
        t = 0.0
        while self.pending or self.active:
            if not self.active:
                nxt = self.pending[0][0]
                if banked and nxt > t:
                    credit = min(cap, credit + (nxt - t))
                t = max(t, nxt)
            while self.pending and self.pending[0][0] <= t + 1e-9:
                _, seq, job = heapq.heappop(self.pending)
                heapq.heappush(self.active, (job.priority, job.deadline, seq, job))
            if not self.active:
                continue
            entry = self.active[0]
            _, deadline, _, job = entry
            if deadline <= t + 1e-9 or job.remaining <= 1e-12:
                heapq.heappop(self.active)
                self._leave(job, t)
                self.finish(job, t)
                continue
            if self.roams:
                entry = self._stay(entry, t)
                _, deadline, _, job = entry
            if self.roams and job is not self.working:
                # a Pursuit heli first flies to the bloon it goes for; the
                # bloons go on meanwhile (_flight)
                fly = self._flight(job, t)
                self.working = job
                if fly > 0.0:
                    t = min(t + fly, deadline)
                    continue
            if banked and credit > 0.0:
                use = min(credit, job.remaining)
                credit -= use
                job.remaining -= use
            nxt = self.pending[0][0] if self.pending else math.inf
            step = min(job.remaining, deadline - t, nxt - t)
            job.remaining -= step
            t += step
            if job.remaining <= 1e-12:
                self._drop(entry)
                self._leave(job, t)
                self.finish(job, t)

    def _drop(self, entry):
        """Take a finished job's entry out of the active heap (a roaming
        station may work one that is not on top, _stay)."""
        if self.active and self.active[0] is entry:
            heapq.heappop(self.active)
        else:
            self.active.remove(entry)
            heapq.heapify(self.active)

    def _stay(self, top, t):
        """The active entry a roaming station works next: the first job on
        the route it is on, unless the first job of all (`top`) is on
        another route and would leave sooner than that one even counting
        the flight there. A heli in Pursuit pops the stream it is beside
        and goes to another lane when a bloon there is about to get out;
        switching at every job, as the plain first-out rule did, had the
        clump fly between Dark Dungeons' rooms all round long and rated
        boards that held rounds 16-35 live at the floor."""
        if self.route is None or top[3].lot.path == self.route:
            return top
        here = [e for e in self.active if e[3].lot.path == self.route and e[1] > t + 1e-9
                and e[3].remaining > 1e-12 and e[0] == top[0]]
        if not here:
            return top
        best = min(here, key=lambda e: e[1])
        where = self._at(self.working, t) if self.working is not None else self.where
        there = self._at(top[3], t)
        fly = 0.0 if where is None else max(0.0, math.hypot(there[0] - where[0], there[1] - where[1])
                                            - self.st.roam_reach) / self._speed()
        return best if best[1] <= top[1] + fly else top

    def _at(self, job, t):
        """The world (x, z) of the job's bloons at time t (the head of the
        lot), on its route."""
        lot = job.lot
        if job.segs:
            s = max(job.pos, job.segs.pos_at(t - lot.t0))
        else:
            s = job.pos + lot.speed * max(0.0, t - job.release)
        p = self.track.paths[lot.path]
        s = min(max(s, 0.0), p["length"])
        xyz, dist = p["xyz"], p["dist"]
        return float(np.interp(s, dist, xyz[:, 0])), float(np.interp(s, dist, xyz[:, 1]))

    def _speed(self):
        """The clump's flying speed at the strength the round is played at:
        the margin search makes every tower that much weaker or stronger,
        flying included. A flight that did not shrink with strength put
        boards at the margin floor that lose nothing at full strength (the
        won Bloonarius Prime Half Cash build's round 79, Dark Dungeons round
        45 of case 20261205_211102 on the reworked board)."""
        return self.st.roam_speed * max(self.st.strength, 1e-6)

    def _leave(self, job, t):
        """A roaming station is done with a job at time t: it stays where
        the job's bloons were then."""
        if self.roams and job is self.working:
            self.where = self._at(job, t)
            self.working = None

    def _flight(self, job, t):
        """Seconds a roaming station (a Pursuit heli) flies before it can hit
        the job's bloons, which it goes for at time t.

        Along one route it flies with the stream: the next bloons of a
        route come up behind the ones it is popping, so going from one lot
        of a route to the next costs nothing (a lot is a slice of a group,
        and the gap between two slices is the model's, not the game's:
        charged, it rated the three helis that held Last Resort ABR rounds
        32-36 at the floor). Going to another route costs the straight line
        from where it is to where those bloons are, less its reach, at its
        speed - on forks that share their first stretch nothing while both
        lots are still on it. Where they will be by then is not chased
        further: the bloons' progress during the flight is what it costs (a
        heli at 70 units a second does not catch a pink at 87.5 running
        away from it - it meets the next one)."""
        here = self._at(self.working, t) if self.working is not None else self.where
        there = self._at(job, t)
        self.where = there
        route, self.route = self.route, job.lot.path
        if here is None or route == job.lot.path:
            return 0.0
        gap = math.hypot(there[0] - here[0], there[1] - here[1]) - self.st.roam_reach
        return max(0.0, gap) / self._speed()

    def born(self, lot, pos):
        """A lot that appears at distance pos (children of a popped bloon,
        made with t0 = t - pos / speed): its t0 moved back by the delays its
        own route has before pos, so that _time_at(lot, pos) is t.
        Returns (lot, its delays)."""
        if self.controls is None:
            return lot, ()
        segs = self.controls.segments(lot)
        if segs:
            lot.t0 -= segs.delay_at(pos)
        return lot, segs

    def finish(self, job, t):
        """The job is done or its bloons left the zone at time t: what was
        not popped goes on; the popped bloons' children appear here."""
        lot = job.lot
        done = 1.0 if job.work <= 0.0 else max(0.0, 1.0 - job.remaining / job.work)
        if done < 1.0 - 1e-9:
            self.out.append(Lot(lot.path, lot.t0, lot.bloon, lot.count * (1.0 - done), lot.rho, lot.speed,
                                lot.speed_mult, lot.moab_hp, lot.group, lot.free))
        if done <= 1e-9:
            return
        self.last_pop = max(self.last_pop, t)
        popped = lot.count * done
        end = job.zone.entry + job.zone.length
        segs = job.segs
        if segs:
            pos = min(end, max(job.pos, segs.pos_at(t - lot.t0)))
        else:
            pos = min(end, job.pos + lot.speed * job.pace * (t - job.release))
        self.deep[lot.path] = max(self.deep.get(lot.path, 0.0), pos)
        self.pops += popped * (_layers_popped(lot.bloon, lot.moab_hp, job.passed) if job.passed is not None else 1.0)
        if job.passed is not None:
            # a small bloon's whole tree was worked at once: hand on the layers
            # this station cannot pop, from where the bloon was popped
            for child, k in job.passed:
                speed = layer(child, lot.moab_hp).speed * lot.speed_mult
                self.out.append(self.born(Lot(lot.path, t - pos / speed, child, popped * k, lot.rho * k, speed,
                                              lot.speed_mult, lot.moab_hp, _times(lot.group, k)), pos)[0])
            return
        lay = layer(lot.bloon, lot.moab_hp)
        kids = sum(k for _, k in lay.children) or 1
        popped *= 1.0 - job.killed          # destroyed whole: no children
        for child, k in lay.children:
            speed = layer(child, lot.moab_hp).speed * lot.speed_mult
            child_lot, child_segs = self.born(Lot(lot.path, t - pos / speed, child, popped * k, lot.rho * k, speed,
                                                  lot.speed_mult, lot.moab_hp, _times(lot.group, k)), pos)
            child_job = self.job(child_lot, job.zone, t, pos, job.carry / kids, child_segs)
            if child_job is None or child_job.deadline <= t + 1e-9:
                self.out.append(child_lot)
            else:
                self.push(child_job)


def _lots(mode, rnd, track):
    """The lot lists round `rnd` is played with, remembered on the track
    (lots are never changed in place): one per scenario the round really
    uses (Track.scenarios_in: alternating spawns, Erosion's phases,
    Bloonarius Prime's prime rounds) and, within it, one per turn of a
    blimp too few to share between the lanes (round_turns)."""
    cache = track.__dict__.setdefault("_lot_cache", {})
    key = (mode, rnd)
    if key not in cache:
        cache[key] = [round_lots(mode, rnd, track, sc, turn)
                      for sc in track.scenarios_in(rnd)
                      for turn in round_turns(mode, rnd, track, sc)]
    return cache[key]


# ===========================================================================
# Status effects: time added on the track, damage-taken debuffs, decamo
# ===========================================================================

# Stuns, slows, freezes and knockback hold bloons back, and a slowed bloon
# spends longer in every tower's reach - the way the model already counts
# time in range (docs/model_fix_plan.md item 9; docs/model_audit_primary.md
# F1, military M3, magic finding 13). Each controlling tower adds a delay
# to the lots it can touch, spread over the stretch of route where it
# holds them: a stun of s seconds per hit at h hits a second on the n
# bloons of its zone holds each for a share u = h / n * s of the time
# there (Maim MOAB's 3 s per 1.59 s keeps a lone MOAB held for good, a
# BFB's 1.5 s 94% of the time: fandom:Maim_MOAB); a slow to m for L s
# costs a bloon it hits L * (1 - m) s; a push of d units costs d / v.
# Debuffs make every hit on a debuffed bloon count more: Cripple MOAB +5
# (bw:Cripple_MOAB_(BTD6)), Embrittlement +1, Super Brittle +4, Glue
# Strike +2, at their uptime on the bloons of the debuffer's zone, for the
# towers whose zones overlap it; Embrittlement's and Shimmer's camo removal
# lets towers further on hit the share it touched as plain bloons.
# Conservative on purpose: a stun holds a bloon at most MAX_HOLD of the time
# in its zone, all delays together add at most MAX_STALL x the lot's own
# time on the track, BADs ignore every control the game does not let
# through (a "Bad" slow modifier, Cripple's BAD duration), effects do not
# carry into a popped bloon's children, and frozen bloons stay hittable by
# sharp towers; a slow reaches blimps only with a MOAB modifier or none at
# all (_moab_slowable). False plays every round as before.
#
# Calibrated on the same rounds, against items 7-8: AUC 0.813 -> 0.814,
# rounds at or above 2.0 that leaked 0.54% -> 0.52% (0.53% at the matched
# cut), held rounds under 2.0 54.6% -> 51.2%; at or above 1.0 0.81% ->
# 0.88% (0.84% matched): neutral at the safety bar. The median margin of
# held rounds rose 1.81 -> 1.94, of leaked ones 0.55 -> 0.69.
#
# Off at first (2026-11-12): the lots' delays made a rating about twice as
# slow. On since phase 2b (docs/model_fix_plan.md): the strength-free terms
# are worked out once per board for every play of a margin search
# (_ControlBoard), the delays of a route are summed once (_Delays), looked
# up once per job, and only for lots the station can hurt (_Server.enter).
# Twelve Quad Impoppable rounds (late game, 30+ towers) rate about 1.2x
# the time they take with it off.
# Calibrated on the journals' boards against status effects off: AUC
# 0.814 -> 0.814, rounds at or above 2.0 that leaked 0.54% -> 0.54% (1.5:
# 0.67% -> 0.66%), held rounds under 2.0 52.8% -> 49.3%.
#
# The live bot turns it OFF (runner.Bot, LIVE_STATUS_RATING): on a big late
# board a rating still takes about 1.45x as long, and a reinforce look then
# no longer fits its time budget (tests/test_reinforce_budget_offline.py
# "busy" after 7.9 s); a look cut short buys the wrong thing in a crisis.
# Offline (build design, the optimizer, calibration) time does not matter,
# so builds are chosen with Ice, Glue, stuns and pushes counted.
STATUS_RATING = True
LIVE_STATUS_RATING = False
# ... except in CHIMPS, where the live bot rates with status effects on
# (live_status_rating). Firing Range CHIMPS (2026-11-13, loss case
# 20261113_053533_FiringRange_chimps, backlog 111 (a)): the build was chosen
# on replays with status effects on, which rated round 95 at 0.84-0.86 on the
# lost board; the live forecast rated the same board 0.44, because the late
# game's Maim MOAB and Cripple MOAB stuns counted for nothing. The board then
# read as lost whatever was bought: Sub Commander moved round 95 0.44 -> 0.44
# live, and from round 93 every reinforce look ended in "nothing $9,502 buys
# helps round 95 (0.44)", where with the stuns counted a $7,345 Maim MOAB
# path lifts it 0.84 -> 0.91. CHIMPS boards are small enough for the cost:
# on the biggest one in the journals (Alpine Run, 33 towers, round 95) ten
# margins take 2.2 s with them against 1.5 s without; the 37-tower Impoppable
# boards the budget was set for stay as they were.
LIVE_STATUS_MODES = ("chimps",)


def live_status_rating(mode):
    """STATUS_RATING for a live game of `mode` (a bot mode key, e.g.
    "chimps"): on in LIVE_STATUS_MODES, LIVE_STATUS_RATING elsewhere. The
    runner sets it before every game (runner.Bot.play)."""
    return True if mode in LIVE_STATUS_MODES else LIVE_STATUS_RATING
# A stun, slow or push is shared among the bloons in a zone - the packing
# rho says how many. A burst is packed a quarter of a width apart, so rho
# reads a lone MOAB as one of ~28 in a sniper's zone; True shares the hits
# among at most the lot's own group (Lot.group) instead. It is the honest
# count, but on the journals' boards it moved 10 leaked rounds over the 2.0
# bar (Maim MOAB snipers and Flash Bomb ninjas on Impoppable R93-R98, lost
# by one life; phase 2b calibration) and none under: off until the stun's
# reading of a blimp layer is checked against a game.
STATUS_GROUP_CAP = False
MAX_HOLD = 2.0 / 3.0         # a stun keeps a bloon at most this share of its time in the zone (x3 time)
MAX_STALL = 1.0              # all delays add at most this many times the lot's undelayed time on its route
MIN_DELAY_S = 0.05           # delays shorter than this are left out (they only cost time to play)
MAIM_KEYS = {"Moab": "moabDuration", "Bfb": "bfbDuration", "Zomg": "zomgDuration", "Ddt": "ddtDuration",
             "Bad": "badDuration"}


@lru_cache(maxsize=None)
def _decamo(lay):
    """The layer as a bloon stripped of its camo."""
    return Layer(**{**lay.__dict__, "camo": False})


def _is_bad(lay):
    return "Bad" in lay.tags


def _control_applies(eff, kind, lay):
    """Does effect `kind` of a hit's effects reach a bloon of this layer?
    The effect's own filters (only_tags / excluded_tags), MOAB-class only
    where the game lets it (a freeze needs "moabs"; a slow on MOAB-class
    needs a MOAB slow modifier (_moab_slowable); a BAD needs a "Bad" one)."""
    e = eff.get(kind) or {}
    if isinstance(e, dict):
        if e.get("only_tags") and not (set(e["only_tags"]) & lay.tags):
            return False
        if set(e.get("excluded_tags") or ()) & lay.tags:
            return False
    mods = eff.get("slow_modifier") or {}
    if kind == "maim":
        key = next((MAIM_KEYS[t] for t in MAIM_KEYS if t in lay.tags), None)
        return key is not None and (e.get(key) or 0.0) > 0.0
    if kind == "freeze":
        return (not lay.moab or bool(e.get("moabs"))) and not _is_bad(lay)
    if kind in ("stun", "slow"):
        # a BAD ignores slows and stuns unless the effect names it (Bloon
        # Sabotage's and MOAB Glue's "Bad" modifier)
        if _is_bad(lay):
            return "Bad" in mods
        if not lay.moab:
            return True
        return _moab_stunnable(eff) if kind == "stun" else _moab_slowable(eff)
    if kind == "debuff" and "slow" in eff and lay.moab:
        return _moab_slowable(eff)          # Glue Strike's +2 is for glued bloons
    if kind == "pushback":
        tag = e.get("tag") or ""
        return not _is_bad(lay) and (not tag or tag in lay.tags)
    if kind == "blowback":
        return not _is_bad(lay) and (not lay.moab or bool(e.get("moabs")))
    return True


def _moab_slowable(eff):
    """Does a slow reach MOAB-class bloons? Only with a "Moabs" slow
    modifier other than 1 (MOAB Glue's x2.5: the 37.5% blimp slow,
    fandom:MOAB_Glue), or with no "Moabs" entry at all (Bloon Sabotage's
    wave-wide slow). Every glue carries "Moabs": 1.0, and a glue without
    MOAB Glue glues no blimp - read as a slow, two glues (one with Glue
    Storm) rated a Peninsula Primary Only round 40 at 3.29 that lost 60
    lives (calibration of item 9)."""
    mods = eff.get("slow_modifier") or {}
    return "Moabs" not in mods or float(mods["Moabs"]) != 1.0


def _moab_stunnable(eff):
    """Does a stun hold MOAB-class bloons? Not when it carries a "Moabs"
    slow modifier of 1 or 0: the game's way of leaving blimps out, as for
    slows (_moab_slowable). Bloon Impact (bomb 4-x-x) and the Ninja's Flash
    Bomb (x-x-3) stun "non-MOAB-class" bloons only (fandom:Flash_Bomb,
    fandom:Bloon_Impact), and both carry "Moabs": 1.0. A stun with no
    "Moabs" entry (Bloon Crush), one naming the blimp types (Moab, Bfb,
    ...: The Biggest One, Striker Jones) or another factor (Glue's 2.5)
    still holds them.

    Why: Dark Dungeons Impoppable lost round 40 to its MOAB on the middle
    lane twice on 2026-12-12 (journals 20261212_050522 and _081221) while
    the build's rating, with status effects on, read 1.09-1.23 there. A
    2-0-3 ninja (nm) by the exit made 0.87 of that margin by stunning the
    lone MOAB with its Flash Bomb; without that stun the board rated
    0.35, as the live forecast (status effects off) had it at 0.5."""
    mods = eff.get("slow_modifier") or {}
    return "Moabs" not in mods or float(mods["Moabs"]) not in (0.0, 1.0)


def _slow_factor(eff, lay):
    """Speed multiplier of a slow on this layer (its slow modifier for the
    layer's tags: MOAB Glue x2.5 -> 37.5% on MOAB-class)."""
    m = float((eff.get("slow") or {}).get("multiplier", 1.0))
    for tag, mod in (eff.get("slow_modifier") or {}).items():
        if tag in lay.tags:
            m *= float(mod)
    return min(1.0, max(0.0, m))


class _Influence:
    """Damage-taken debuffs and camo removal that reach one station from
    the debuffing towers whose zones overlap its own (set by _Controls).
    Not cached here: _Rates caches what it asks on the same key."""

    def __init__(self, ctl, station):
        self.ctl, self.station = ctl, station

    def on(self, lay, path, rho):
        """(extra damage per hit, share of camo bloons seen as plain) on this
        layer at this packing."""
        return self.ctl.influence(self.station, lay, path, rho)


class _ControlBoard:
    """The status effects of one board, as far as they do not depend on the
    strength a round is played at: which stations hold bloons back, debuff
    them or strip their camo, and per lot (or per layer and station) the
    terms its delays and debuffs are made of.

    A margin search plays one round about a dozen times at different
    strengths (lots_margin), and every term below is that strength times a
    number that never changes: the hits a second a controlling tower lands
    on one bloon (_per_bloon_at_one). Working those numbers out once per
    board instead of once per play is part of what lets status effects be
    on by default (docs/model_fix_plan.md item 9)."""

    def __init__(self, stations, track):
        self.track = track
        self.holders = []          # (station, source) with a stun / slow / freeze / maim / push
        self.debuffers = []        # (station, source) with a debuff or Cripple's damage_add
        self.decamo = []           # (station, source) that removes camo
        self.zoned = [st for st in stations if st.slow_zones]
        for st in stations:
            for src in st.sources:
                eff = src.effects
                if not eff:
                    continue
                if any(k in eff for k in ("stun", "slow", "freeze", "maim", "pushback", "blowback")):
                    self.holders.append((st, src))
                if "debuff" in eff or (eff.get("maim") or {}).get("damage_add"):
                    self.debuffers.append((st, src))
                if "camo" in (eff.get("removes") or ()):
                    self.decamo.append((st, src))
        self.active = bool(self.holders or self.debuffers or self.decamo or self.zoned)
        self.terms = {}            # segments key -> _segment_terms
        self.influence_terms = {}  # (station id, layer, path, packing) -> _influence_terms


def _control_board(stations, track):
    """The _ControlBoard of these stations (local parts included), or None
    when status effects are off or nothing on the board controls bloons."""
    if not STATUS_RATING:
        return None
    board = _ControlBoard(sorted(with_parts(stations), key=lambda s: s.order), track)
    return board if board.active else None


class _Controls:
    """The status effects of a board for one play of a round: which stations
    hold bloons back, which debuff them, which strip camo; and per lot the
    delays on its route (segments). The strength-free terms live on the
    _ControlBoard, shared by every play of a margin search."""

    def __init__(self, stations, track, strength, board=None):
        self.board = board if board is not None else _ControlBoard(stations, track)
        self.track, self.strength = track, strength
        self.holders, self.debuffers = self.board.holders, self.board.debuffers
        self.decamo, self.zoned = self.board.decamo, self.board.zoned
        self.active = self.board.active
        self.cache = {}
        self.exact = {}
        if self.debuffers or self.decamo:
            for st in stations:
                st.influence = _Influence(self, st)

    @staticmethod
    def _reaches(src, lay):
        """Can this controlling source touch the layer at all (camo, tags,
        damage type - a slow rides on its projectile's hit)?"""
        return src.can_hit(lay) or (not src.immune and not src.damage and src.can_hit(
            Layer(**{**lay.__dict__, "immune": frozenset()})))

    def _per_bloon(self, st, src, lay, rho, path):
        """(hits a second on one bloon of the zone, seconds a bloon spends
        in the zone) for a controlling source of station st."""
        per, stay = _per_bloon_at_one(st, src, lay, rho, path)
        return per * self.strength, stay

    def segments(self, lot):
        """((a, b, seconds), ...) of delays on this lot's route (a _Delays,
        or () when there are none), cached by bloon, route and packing.

        Two caches: lots of one round repeat the same exact values (children
        are made by fixed multiples), so the exact key answers most calls
        without the rounding the packing bucket needs."""
        exact = (lot.bloon, lot.moab_hp, lot.path, lot.rho, lot.speed, lot.group)
        hit = self.exact.get(exact)
        if hit is not None:
            return hit
        key = (lot.bloon, lot.moab_hp, lot.path, round(math.log2(max(lot.rho, 1e-4)) * 2),
               round(lot.speed, 2), None if lot.group is None else round(math.log2(max(lot.group, 1.0)) * 2))
        segs = self.cache.get(key)
        if segs is None:
            terms = self.board.terms.get(key)
            if terms is None:
                terms = self.board.terms[key] = _segment_terms(self.board, lot)
            segs = self.cache[key] = self._segments(lot, terms)
        hit = self.exact[exact] = _Delays(segs, lot.speed) if segs else ()
        return hit

    def _segments(self, lot, terms):
        """The delays of _segment_terms at this play's strength: one per
        stretch of route (towers side by side add up), the short ones left
        out, all together capped at MAX_STALL x the lot's own time."""
        k = self.strength
        merged = {}
        for a, b, per1, stay, hold, slow_cost, push_s, fixed in terms:
            per = per1 * k
            delay = fixed
            if hold > 0.0:
                u = min(MAX_HOLD, per * hold)
                delay += stay * u / (1.0 - u)
            if slow_cost:
                delay += min(1.0, per * stay) * slow_cost
            if push_s:
                delay += per * stay * push_s        # every touch pushes it back
            if delay > 0.0:
                merged[(a, b)] = merged.get((a, b), 0.0) + delay
        out = [(a, b, d) for (a, b), d in merged.items() if d >= MIN_DELAY_S]
        if not out:
            return ()
        cap = MAX_STALL * self.track.paths[lot.path]["length"] / max(lot.speed, 1e-6)
        total = sum(d for _, _, d in out)
        if total > cap:
            out = [(a, b, d * cap / total) for a, b, d in out]
        return tuple(sorted(out))

    def influence(self, station, lay, path, rho):
        """(extra damage per hit, decamo share) that reaches `station`'s zone
        on `path` for bloons of this layer (see _Influence)."""
        key = (id(station), lay.id, path, round(math.log2(max(rho, 1e-4)) * 2))
        terms = self.board.influence_terms.get(key)
        if terms is None:
            terms = self.board.influence_terms[key] = _influence_terms(self.board, station, lay, path, rho)
        debuffs, strips = terms
        k = self.strength
        bonus = sum(add * min(1.0, per1 * k * life) for add, per1, life in debuffs)
        seen = max((min(1.0, x * k) for x in strips), default=0.0)
        return bonus, seen


def _per_bloon_at_one(st, src, lay, rho, path, group=None):
    """(hits a second on one bloon of the zone at strength 1, seconds a
    bloon spends in the zone) for a controlling source of station st. The
    hits are shared by the bloons in the zone: its length at the packing
    rho, but no more than the lot's whole group (Lot.group) - one MOAB is
    one MOAB however tightly a burst is packed."""
    zone = st.zones[path]
    hits = _hit_rate(src, lay, rho, zone)
    if src.ability_use == "moab" and not lay.moab:
        hits = 0.0             # pressed in blimp rounds, for the blimps (abilities.py)
    if src.timed:
        stay = zone.length / max(lay.speed * st.windows[2]["speed_mult"], 1e-6) if st.windows else None
        hits *= _timing_factor(src, st, stay)    # when its abilities are pressed
    n = rho * zone.length
    if group is not None and STATUS_GROUP_CAP:
        n = min(n, group)
    n = max(1.0, n)
    return hits / n, zone.length / max(lay.speed, 1e-6)


def _push_distance(kind, e):
    """World units one touch of a push effect moves a bloon back:
    "pushback" its amount (MOAB Press), "blowback" its chance x the mean of
    its distance range (tornadoes)."""
    if kind == "pushback":
        return float(e.get("amount") or 0.0)
    return float(e.get("chance") or 1.0) * 0.5 * (float(e.get("distance_min") or 0.0)
                                                  + float(e.get("distance_max") or 0.0))


SLOW_TO_EXIT = True          # a slow lasts until the bloon is out at most (_route_end); False: its lifespan


def _route_end(track, path):
    """Distance along route `path` of its last point a tower can hit: past
    it a delay helps no station.

    A slow lasts its lifespan or until the bloon is out, whichever comes
    first: it costs at most the rest of the bloon's way at the slowed speed
    times (1 - its speed multiplier). It used to cost the whole lifespan
    (60 s at most) wherever it was struck. Super Brittle's permanent 25%
    blimp slow, struck by the exit of Firing Range's right-hand lane, then
    held each DDT 15 s - more than its 9 s across the map - and that time
    went to every map-wide tower: the Carrier Flagship's planes had the
    lane's camo DDTs twice as long as the game gives them. With status
    effects on (build design, calibration) round 93 of case
    20261112_140140 was rated 2.57; the other fixes of that loss bring it
    to 1.30, and this one to 0.84 (the DDTs leaked in the game)."""
    cache = track.__dict__.setdefault("_route_ends", {})
    if path not in cache:
        p = track.paths[path]
        hit = np.flatnonzero(p["hittable"])
        cache[path] = float(p["dist"][hit[-1]]) if hit.size else float(p["length"])
    return cache[path]


def _segment_terms(board, lot):
    """[(a, b, per1, stay, hold, slow_cost, push_s, fixed)] for one lot: per
    controlling tower whose zone [a, b] the lot crosses, its hits a second
    on one bloon at strength 1 (per1), the seconds a bloon stays there, the
    seconds one hit holds it (stun, freeze, maim), the seconds one touch of
    a slow costs (lifespan x (1 - speed multiplier)), the seconds one push
    costs (distance / speed); and slow zones' fixed delays.

    Per play (_Controls._segments): a stun holds a bloon a share u = per x
    hold of its stay (at most MAX_HOLD) and adds stay x u / (1 - u); a slow
    adds min(1, per x stay) x slow_cost (one slowed spell per bloon); a push
    adds per x stay x push_s (every touch); see the section comment above."""
    lay = layer(lot.bloon, lot.moab_hp)
    lay = Layer(**{**lay.__dict__, "speed": lot.speed})
    path = lot.path
    out = []
    for st, src in board.holders:
        if not st.covers(path) or not _Controls._reaches(src, lay):
            continue
        zone = st.zones[path]
        per1, stay = _per_bloon_at_one(st, src, lay, lot.rho, path, lot.group)
        if per1 <= 0.0:
            continue
        eff = src.effects
        hold = 0.0
        for kind in ("stun", "freeze"):
            if kind in eff and _control_applies(eff, kind, lay):
                hold += float(eff[kind].get("lifespan") or 0.0)
        if "maim" in eff and _control_applies(eff, "maim", lay):
            key = next(MAIM_KEYS[t] for t in MAIM_KEYS if t in lay.tags)
            hold += float(eff["maim"].get(key) or 0.0)
        slow_cost = 0.0
        if "slow" in eff and _control_applies(eff, "slow", lay):
            m = _slow_factor(eff, lay)
            slowed = min(float(eff["slow"].get("lifespan") or 0.0), 60.0)
            if m > 0.0 and SLOW_TO_EXIT:
                # slowed no longer than the rest of its way out (_route_end)
                left = max(0.0, _route_end(board.track, path) - zone.entry)
                slowed = min(slowed, left / (m * lot.speed))
            slow_cost = slowed * (1.0 - m)
        push = 0.0
        for kind in ("pushback", "blowback"):
            if kind in eff and _control_applies(eff, kind, lay) and not _is_bad(lay):
                push += _push_distance(kind, eff[kind]) * (0.5 if "Zomg" in lay.tags else 1.0)
        if hold or slow_cost or push:
            out.append((zone.entry, zone.entry + max(zone.length, TRACK_STEP), per1, stay, hold, slow_cost,
                        push / max(lot.speed, 1e-6), 0.0))
    for st in board.zoned:
        if not st.covers(path):
            continue
        zone = st.zones[path]
        for z in st.slow_zones:
            if set(z.get("excluded_tags") or ()) & lay.tags:
                continue
            if z.get("only_tags") and not (set(z["only_tags"]) & lay.tags):
                continue
            scale = max(float(z.get("speed_scale") or 1.0), 0.05)
            delay = zone.length / max(lot.speed, 1e-6) * (1.0 / scale - 1.0)
            out.append((zone.entry, zone.entry + max(zone.length, TRACK_STEP), 0.0, 0.0, 0.0, 0.0, 0.0, delay))
    return out


DEBUFF_STRETCH_RATING = True  # a debuff counts on the stretch its bloons carry it (_debuffed_share); False: everywhere


def _debuffed_share(lo, hi, start, end):
    """Share of a station's zone (lo..hi along the route) where the bloons a
    debuffer touches still carry its debuff: from where they enter its zone
    (start) to where the debuff wears off (end: the zone's end plus the
    debuff's lifespan at the bloon's speed). The station's hits on the rest
    of its zone fall on bloons not debuffed yet, or no longer.

    A map-wide station's zone is the whole route, and every one of its hits
    used to take the whole bonus: on Firing Range CHIMPS (2026-11-12, case
    20261112_140140) a Super Brittle ice by the exit (41 units of a 900-unit
    lane) added 4 damage to every Carrier Flagship plane hit on that lane.
    With status effects on, round 93 rated 0.91 with the other fixes of
    that loss and 0.84 with this one; the round leaked."""
    if hi <= lo or not DEBUFF_STRETCH_RATING:
        return 1.0
    return max(0.0, min(hi, end) - max(lo, start)) / (hi - lo)


def _influence_terms(board, station, lay, path, rho):
    """([(add, per1, life)], [per1 x stay]) for one station's zone and one
    layer: per debuffing tower whose debuffed bloons stand in the zone, the
    damage it adds, its hits a second on one bloon at strength 1 and how
    long a debuff lasts (bonus = add x min(1, per x life)); per camo
    stripper upstream of or at the zone, the share of bloons it touches at
    strength 1 (seen = min(1, per x stay), the largest counts)."""
    zone = station.zones[path] if path < len(station.zones) else None
    if zone is None:
        return (), ()
    lo, hi = zone.entry, zone.entry + zone.length
    debuffs = []
    for st, src in board.debuffers:
        if st is station or not st.covers(path) or not _Controls._reaches(src, lay):
            continue
        eff = src.effects
        z = st.zones[path]
        if "debuff" in eff:
            add, life = float(eff["debuff"].get("add") or 0.0), float(eff["debuff"].get("lifespan") or 0.0)
            if not _control_applies(eff, "debuff", lay):
                continue
        elif _control_applies(eff, "maim", lay):
            add = float(eff["maim"]["damage_add"])
            life = float(eff["maim"].get(next(MAIM_KEYS[t] for t in MAIM_KEYS if t in lay.tags)) or 0.0)
        else:
            continue
        reach = z.entry + z.length + life * lay.speed
        if hi < z.entry or lo > reach:
            continue          # the debuffed bloons never stand in this zone
        per1, _ = _per_bloon_at_one(st, src, lay, rho, path)
        debuffs.append((add * _debuffed_share(lo, hi, z.entry, reach), per1, life))
    strips = []
    if lay.camo:
        plain = _decamo(lay)
        for st, src in board.decamo:
            # a tower's own Shimmer counts for its own bolts too: an Archmage
            # (wizard 5-x-x) or Shimmer (x-x-3) has no camo sight of its own,
            # strips the camo off what is in its range and shoots it
            # (docs/model_audit_magic.md finding 7, fandom:Shimmer)
            if not (UNEXPORTED_RATING or st is not station):
                continue
            if not st.covers(path) or not _Controls._reaches(src, plain):
                continue
            if st.zones[path].entry > hi:
                continue          # strips camo only after this zone
            per1, stay = _per_bloon_at_one(st, src, plain, rho, path)
            strips.append(per1 * stay)
    return tuple(debuffs), tuple(strips)


def simulate_round(stations, mode, rnd, track, strength=1.0):
    """Play round `rnd` against the stations (see the module docstring) in
    every scenario of the track the round uses and every turn of its
    blimps (_lots) and return the worst. strength scales every station's output (margin
    search)."""
    worst = None
    _set_windows(stations, _lots(mode, rnd, track), mode, rnd)
    board = _control_board(stations, track)
    for lots in _lots(mode, rnd, track):
        res = _play(stations, track, lots, strength, board)
        if worst is None or (res.lives_lost, res.end_time) > (worst.lives_lost, worst.end_time):
            worst = res
    return worst


def with_parts(stations):
    """The stations with their local parts (Station.parts) listed too."""
    out = []
    for st in stations:
        out.append(st)
        out.extend(getattr(st, "parts", None) or ())
    return out


def _preempted(lots, stations, strength):
    """The lots with Pre-emptive Strike's missile (Source.preempt) dealt to
    every blimp as it enters the map: `free` damage its first station's job
    starts from (and passes on to its children what is left over). Only the
    lots that spawn get it, not the blimps that come out of others; BADs
    never (the model leaves them out to be safe)."""
    damage = sum(s.damage for st in stations for s in st.sources if s.preempt) * strength
    if damage <= 0.0:
        return lots
    out = []
    for lot in lots:
        lay = layer(lot.bloon, lot.moab_hp)
        if lay.moab and not _is_bad(lay) and lot.free == 0.0:
            lot = Lot(**{**lot.__dict__, "free": damage})
        out.append(lot)
    return out


def heli_attack_range(tiers):
    """The range a Heli Pilot's darts are aimed within, around the heli
    itself: the export's "Attack" range (42 world units, 54.6 with the
    bottom path's longer range; the tower's own "range", 22, is not what
    it shoots in; Apache missiles reach further but are not its main fire)."""
    entry = crosspath("heli", tuple(tiers)) or {}
    for a in entry.get("attacks", []):
        if a.get("name") == "Attack" and 0.0 < float(a.get("range") or 0.0) < 1000.0:
            return float(a["range"])
    return PURSUIT_REACH


def _locked_heli(t):
    """Is t a heli the bot keeps in Lock in Place (below Pursuit,
    strategy.Executor._aim)? LOCKED_HELI_RATING off: never."""
    return (LOCKED_HELI_RATING and t.kind == "heli" and len(tuple(t.tiers)) == 3
            and tuple(t.tiers)[0] < PURSUIT_TIER)


# Pursuit helis (backlog 108(a)). The bot sets a heli to Pursuit once it has
# Pursuit (2-x-x, strategy.Executor.HELI_PURSUIT_TIER), and a heli in Pursuit
# flies to the first bloon. The model used to rate it as a map-wide station
# that works on any bloon anywhere at once, as if it were in every lane, and
# rated two or more helis as if each took its own share of the bloons. Live,
# Pursuit helis go for the same bloon and fly as one clump: Dark Dungeons
# Apopalypse (cases 20261112_175304, 20261206_001118 and the 38 games
# between) shows three and four helis stacked over one room while the other
# two lanes walk out - round 36's 140 pinks took 98 lives with the board
# rated 3.22. So every Pursuit heli of a board is played as one station
# with all their damage (_pursuit_clump), and that station has a place: it
# starts beside the round's first bloons, works along with the stream of the
# route it is on, and flies to another route when a bloon there would get
# out sooner than the next one here (_Server._stay), at the helis' own speed
# (the export's air_unit speed: 40 a second, 70 with Bigger Jets, 80 as an
# Apache), hitting from its darts' attack range (_Server._flight,
# heli_attack_range). A lane-switch on Dark Dungeons is 150-250 units, two
# to three seconds the other lanes' bloons walk on unpopped; a pink runs at
# 87.5, faster than any heli. Checked against the journals' leak events
# (the real groups of each lethal round): Dark Dungeons Apopalypse, 36 of
# 41 lethal rounds now rated under 1 (0 before); of the 25 lethal standard
# rounds with Pursuit helis in the journals, 10 (0 before). The price: 88 of
# the 778 standard rounds that held and were rated 1 or more now rate under
# 1, most on two-lane maps (Mesa Half Cash 29 of 81, Ravine Double HP 13 of
# 43, Dark Castle and Pat's Pond Half Cash 10 each) - the clump is too
# pessimistic where lanes are close or share a stretch. The speed, reach and
# stay rule are reasoned from the export and the stills, not measured
# (docs/backlog.md 115(b)). And builds that WON live rate far lower with it:
# hard_ninja_alch_sun's Half Cash games on Quad (round 37 0.88 -> 0.30,
# round 25 0.21), Mesa (opening 0.99 -> 0.48), Castle Revenge (0.62 ->
# 0.31), Party Parade (round 37 1.48 -> 0.68). So it is OFF by default
# until it is fitted to both kinds of evidence: the live forecast, the
# planner and the build tools rate helis as before, and the clump is used
# where it is switched on by hand (tests/test_darkdungeons_apopalypse_
# rooms_offline.py, the Dark Dungeons Apopalypse rework).
PURSUIT_RATING = False      # off by default: see the calibration above and docs/backlog.md 115(b)
PURSUIT_TIER = 2           # strategy.Executor.HELI_PURSUIT_TIER: Pursuit from 2-x-x
# How far from a bloon a heli in Pursuit hits it, when its attack range is
# not in the export (heli_attack_range: 42 world units).
PURSUIT_REACH = 42.0
# A heli below Pursuit is set to Lock in Place where it was placed
# (strategy.Executor._aim): it was rated map-wide like a Pursuit heli, and
# the build search put a bare 1-0-2 heli first on Ravine Half Cash, rated
# 1.46 for round 22 from a pad that reaches one fork (2026-12-06). Now it is
# a station on its own pad, with its attack's range (heli_attack_range).
LOCKED_HELI_RATING = False  # off with PURSUIT_RATING until measured (docs/backlog.md 115(b))


def _pursuit_clump(stations):
    """The stations with every Pursuit heli (heli, top path >= PURSUIT_TIER)
    merged into one roaming station (Station.roam_speed): all their damage,
    one place, the slowest heli's speed (they go for the same bloon and
    arrive together as the slowest does). A heli's ability sources (Support
    Chinook, Special Poperations) and helis whose sources hold bloons back
    (Downdraft's blow-back) stay stations of their own, as before. The
    stations themselves are not changed (they are shared between plays)."""
    if not PURSUIT_RATING:
        return stations
    helis = [st for st in stations if st.kind == "heli" and len(st.tiers) == 3 and st.tiers[0] >= PURSUIT_TIER
             and st.home is not None and not st.parts and not any(s.effects for s in st.sources)]
    if not helis:
        return stations
    speeds = []
    for st in helis:
        prof = profile(st.kind, st.tiers)
        speeds.append(prof.flight_speed if prof is not None and prof.flight_speed > 0 else 40.0)
    sources = [s for st in helis for s in st.sources if not s.ability]
    if not sources:
        return stations
    first = helis[0]
    clump = Station(tid="+".join(st.tid for st in helis), kind="heli", tiers=first.tiers,
                    zones=first.zones, sources=sources, order=min(st.order for st in helis),
                    strong=any(st.strong for st in helis), camo_paths=first.camo_paths,
                    windows=first.windows, home=first.home, roam_speed=min(speeds),
                    roam_reach=min(heli_attack_range(st.tiers) for st in helis))
    merged = {id(st) for st in helis}
    out = [st for st in stations if id(st) not in merged]
    out.append(clump)
    for st in helis:
        own = [s for s in st.sources if s.ability]
        if own:
            out.append(Station(**{**st.__dict__, "sources": own, "parts": []}))
    return out


def _play(stations, track, lots, strength, board=None):
    """One scenario of one round: lots flow through the stations in track
    order; what is left after the last one leaks. board: the stations'
    _ControlBoard when the caller plays them more than once (None: made
    here when status effects are on)."""
    lots = list(lots)
    end_time = 0.0
    # towers frozen part of the time (Glacial Trail) attack at that share
    strength *= getattr(track, "uptime", 1.0)
    every = sorted(_pursuit_clump(with_parts(stations)), key=lambda s: s.order)
    lots = _preempted(lots, every, strength)
    controls = None
    if STATUS_RATING:
        controls = _Controls(every, track, strength, board)
        if not controls.active:
            controls = None
    deep_by_route, pops_by_tower = {}, {}
    for st in every:
        st.strength = strength * st.credit
        out = []
        server = _Server(st, out, controls, track)
        for lot in lots:
            if lot.count <= 1e-9:
                continue
            if not st.covers(lot.path):
                out.append(lot)
                continue
            job = server.enter(lot, st.zones[lot.path])
            if job is None:
                out.append(lot)             # cannot touch this layer: passes untouched
            else:
                server.push(job)
        server.run()
        end_time = max(end_time, server.last_pop)
        for route, far in server.deep.items():
            deep_by_route[route] = max(deep_by_route.get(route, 0.0), far)
        pops_by_tower[st.tid] = pops_by_tower.get(st.tid, 0.0) + server.pops
        lots = out
    path_len = [p["length"] for p in track.paths]
    leaked, lives, leak_rbe = {}, 0.0, 0.0
    for lot in lots:
        if lot.count <= 1e-9:
            continue
        leaked[lot.bloon] = leaked.get(lot.bloon, 0.0) + lot.count
        lives += lot.count * layer(lot.bloon, lot.moab_hp).leak
        leak_rbe += lot.count * rbe(lot.bloon, lot.moab_hp)
        segs = controls.segments(lot) if controls is not None else ()
        end_time = max(end_time, _time_at(lot, segs, path_len[lot.path]))
    for st in every:
        st.influence = None
    deepest = 1.0 if lives >= LEAK_LIVES_EPS else 0.0     # a fluid residue of a bloon's tenth is a pop, not a leak
    for route, far in deep_by_route.items():
        deepest = max(deepest, min(1.0, far / max(track.visible_end(route), 1e-6)))
    return RoundResult(leaked=leaked, lives_lost=lives, leaked_rbe=leak_rbe, end_time=end_time,
                       deepest=deepest, pops=pops_by_tower)


# The margin search looks between these strengths. A round that leaks even
# with every tower MARGIN_HI times stronger is reported at MARGIN_FLOOR: at
# the floor every board reads the same, whatever it is bought (reinforce.py
# then judges purchases by the lives they save instead, see at_floor).
MARGIN_LO = 1 / 16
MARGIN_HI = 16.0
MARGIN_FLOOR = 1.0 / MARGIN_HI


def at_floor(margin):
    """Is `margin` the margin search's floor (MARGIN_FLOOR) - a round so far
    out of reach that the margin cannot tell two boards apart? False for
    None (not rated)."""
    return margin is not None and margin <= MARGIN_FLOOR * 1.001


def round_margin(stations, mode, rnd, track, lo=MARGIN_LO, hi=MARGIN_HI, iterations=9):
    """The safety margin of round rnd: the factor by which every tower could
    be weaker and the round still pop without a leak (2.0 = holds at half
    strength; below 1.0 = leaks at full strength). Bisection on strength,
    worst over the track's scenarios this round uses and the turns of its
    blimps (_lots)."""
    return lots_margin(stations, track, _lots(mode, rnd, track), lo, hi, iterations, mode=mode, rnd=rnd)


def lots_margin(stations, track, lots_by_scenario, lo=MARGIN_LO, hi=MARGIN_HI, iterations=9, mode=None, rnd=None):
    """round_margin for lots built by the caller (groups_lots), one list per
    scenario of the track: the worst margin over them. mode, rnd: the round
    played, when it is one of the mode's own (_set_windows).

    Only the worst scenario needs its own search. Once one scenario has
    given a margin (the bisection's safe strength exp(b)), a later one can
    only lower it if it is unsafe at that same strength: safe there, its
    own bisection - on the same grid of strengths - would end at or below
    b, so it is skipped after one play. The scenario that was the worst the
    last time this round was rated goes first (_WORST_SCENARIO), so the
    others are usually skipped. The answer is the full search's whenever
    safety grows with strength, which the bisection assumes anyway. A late
    Impoppable round has up to eight scenarios (lanes and blimp turns): on
    Balance's round 78 (loss case 20261206_000500, 2026-12-06) one margin
    took 88 plays, 31 s on a loaded machine, and reinforce looks ran out of
    their 6 s budget with 0-8 of 20 purchases rated."""
    if SCENARIO_QUANTILE > 0.0 and sum(1 for lots in lots_by_scenario if lots) > 1:
        return _quantile_margin(stations, track, lots_by_scenario, lo, hi, iterations, mode, rnd)
    worst = 1.0 / lo
    worst_b = None                              # the log strength the worst margin is safe at
    _set_windows(stations, lots_by_scenario, mode, rnd)
    board = _control_board(stations, track)
    order = list(range(len(lots_by_scenario)))
    first = _WORST_SCENARIO.get(id(lots_by_scenario))
    if first is not None and first < len(order):
        order.remove(first)
        order.insert(0, first)
    for i in order:
        lots = lots_by_scenario[i]
        if not lots:
            continue

        def safe(strength):
            return _play(stations, track, lots, strength, board).safe

        if worst_b is not None and safe(math.exp(worst_b)):
            continue                            # holds where the worst so far holds: cannot lower it
        if not safe(hi):
            _WORST_SCENARIO[id(lots_by_scenario)] = i
            return 1.0 / hi
        if safe(lo):
            continue
        a, b = math.log(lo), math.log(hi)       # unsafe at exp(a), safe at exp(b)
        for _ in range(iterations):
            m = (a + b) / 2
            if safe(math.exp(m)):
                b = m
            else:
                a = m
        if 1.0 / math.exp(b) < worst:
            worst, worst_b = 1.0 / math.exp(b), b
            _WORST_SCENARIO[id(lots_by_scenario)] = i
    return worst


def _quantile_margin(stations, track, lots_by_scenario, lo, hi, iterations, mode, rnd):
    """lots_margin with SCENARIO_QUANTILE > 0: every scenario's own margin
    (bisection as lots_margin), and their SCENARIO_QUANTILE-quantile (the
    lower of the two around it)."""
    _set_windows(stations, lots_by_scenario, mode, rnd)
    board = _control_board(stations, track)
    margins = []
    for lots in lots_by_scenario:
        if not lots:
            continue

        def safe(strength):
            return _play(stations, track, lots, strength, board).safe

        if not safe(hi):
            margins.append(1.0 / hi)
            continue
        if safe(lo):
            margins.append(1.0 / lo)
            continue
        a, b = math.log(lo), math.log(hi)
        for _ in range(iterations):
            m = (a + b) / 2
            if safe(math.exp(m)):
                b = m
            else:
                a = m
        margins.append(1.0 / math.exp(b))
    margins.sort()
    return margins[int(SCENARIO_QUANTILE * (len(margins) - 1))]


# {id of a round's scenario lot lists (_lots keeps them per track and
# round): the index of the scenario that was the worst when last rated} -
# lots_margin tries it first. Only an order: a stale or reused id costs
# plays, never a different answer.
_WORST_SCENARIO = {}


# ===========================================================================
# Building stations for towers on a map
# ===========================================================================

@dataclass
class Placed:
    """A tower of a plan: kind, crosspath, world position; aim: the world
    point (x, z) a Mortar or Dartling fires at, None for the model's own
    choice (aim_point, AIM_POINT_RATING)."""
    tid: str
    kind: str
    tiers: tuple
    x: float
    z: float
    aim: tuple = None


def _buffed_sources(p, buffs_here):
    """A profile's sources with support buffs applied: rate, pierce, camo,
    and damage_type - a Monkey Intelligence Bureau village lets its towers
    pop every bloon, an Alchemist's dip (_potion_buffs) the properties it
    names ("props") and adds its bonus damage per tag.

    A buff with a "share" under 1 (an Alchemist's dip, _dip_share) covers
    only that share of the tower's shots: each source is split into a
    dipped copy at that share of its rate and a plain one at the rest.
    Several dips add their shares. An ability's timed buff (its "group":
    Call to Arms, _ability_buffs) is a share of its own: a source is split
    once per group, at the group's largest share (the game lets no second
    press stack on an active one), with all of that group's buffs on the
    buffed copy - Call to Arms' rate and pierce together."""
    groups = {}
    steady = []
    for b in buffs_here:
        if b.get("share", 1.0) >= 1.0:
            steady.append(b)
        else:
            groups.setdefault(b.get("group", "dip"), []).append(b)
    splits = []
    for name, bs in groups.items():
        share = min(1.0, sum(b["share"] for b in bs)) if name == "dip" else max(b["share"] for b in bs)
        if share >= 1.0:
            steady += bs
        elif share > 0.0:
            splits.append((name, share, bs))
    out = [_with_buffs(s, steady) for s in p.sources]
    for name, share, bs in splits:
        tag = " (dipped)" if name == "dip" else f" ({name})"
        nxt = []
        for full in out:
            buffed = _with_buffs(full, bs)
            timing = next((b["timing"] for b in bs if b.get("timing")), None)
            on = off = full.timed
            if timing is not None:     # an ability's buff: its copies follow its presses (_timing_factor)
                every, duration, _, _, use = timing
                on = full.timed + ((every, duration, share, "on", use),)
                off = full.timed + ((every, duration, share, "off", use),)
            nxt.append(Source(**{**full.__dict__, "shots": full.shots * (1.0 - share),
                                 "shots_single": full.shots_single * (1.0 - share), "timed": off}))
            nxt.append(Source(**{**buffed.__dict__, "name": buffed.name + tag, "shots": buffed.shots * share,
                                 "shots_single": buffed.shots_single * share, "timed": on}))
        out = nxt
    credit = KIND_CREDIT.get(p.kind, 1.0)
    if credit != 1.0:
        out = [Source(**{**s.__dict__, "shots": s.shots * credit, "shots_single": s.shots_single * credit})
               for s in out]
    return out


def _boosted_sources(sources, boosts):
    """sources with a tower's own ability boosts (Profile.boosts: Turbo
    Charge, Perma Charge, Absolute Zero on its own Ice Monkey) at their
    uptime: each of the tower's own attacks is split into a boosted copy at
    the boost's share of its shots - weapon rate x "rate" (a shorter
    interval: more shots), "damage_add" more per hit - and a plain one at
    the rest."""
    out = list(sources)
    for b in boosts:
        share, rate, add = b["share"], max(b.get("rate") or 1.0, 1e-3), b.get("damage_add") or 0.0
        nxt = []
        for s in out:
            if s.ability:
                nxt.append(s)
                continue
            on = off = s.timed
            if b.get("timing"):        # its copies follow the ability's presses (_timing_factor)
                every, duration, _, _, use = b["timing"]
                on = s.timed + ((every, duration, share, "on", use),)
                off = s.timed + ((every, duration, share, "off", use),)
            nxt.append(Source(**{**s.__dict__, "shots": s.shots * (1.0 - share),
                                 "shots_single": s.shots_single * (1.0 - share), "timed": off}))
            nxt.append(Source(**{**s.__dict__, "name": s.name + " (boosted)",
                                 "shots": s.shots * share / rate, "shots_single": s.shots_single * share / rate,
                                 "damage": s.damage + (add if s.damage > 0.0 else 0.0), "timed": on}))
        out = nxt
    return out


def _with_buffs(s, buffs):
    """Source s with these support buffs applied (see _buffed_sources)."""
    shots, single, pierce, camo, damage = s.shots, s.shots_single, s.pierce, s.camo, s.damage
    immune, bonus = s.immune, dict(s.bonus)
    for b in buffs:
        if b["kind"] == "damage_mult" and b.get("value"):
            damage *= b["value"]                # Sub Commander: x2 damage
            bonus = {tag: {"mult": v.get("mult", 1.0), "add": v.get("add", 0.0) * b["value"]}
                     for tag, v in bonus.items()}
            continue
        if b["kind"] == "rate" and b.get("value"):
            shots /= b["value"]
            single /= b["value"]
        elif b["kind"] == "pierce" and b.get("value"):
            pierce += b["value"]
        elif b["kind"] == "pierce_mult" and b.get("value"):
            pierce *= b["value"]                # Call to Arms: +50% pierce
        elif b["kind"] == "camo":
            camo = True
        elif b["kind"] == "damage_type":
            props = b.get("props")
            immune = immune - frozenset(props) if props else frozenset()
            for tag, extra in (b.get("bonus") or {}).items():
                cur = bonus.get(tag, {"mult": 1.0, "add": 0.0})
                bonus[tag] = {"mult": cur.get("mult", 1.0), "add": cur.get("add", 0.0) + extra.get("add", 0.0)}
    return Source(**{**s.__dict__, "shots": shots, "shots_single": single, "pierce": pierce, "camo": camo,
                     "immune": immune, "bonus": bonus, "damage": damage})


MAP_WIDE_NEEDS_SIGHT = ("sniper",)

# The strict reading (station_for strict=True) of towers the model lets work
# map-wide although they fight in a circle of their own: an Advanced Intel
# sub (2-x-x) shoots what other towers see but stands in one place, and an
# ace's pineapples and Bomber Ace bombs fall along its flight circle. The
# Beginner map builds were checked this way (docs/map_strategies/beginner.md,
# "sight-strict" and gap 3); strict limits them to their own range and flight
# circle (range + pattern radius).
STRICT_OWN_REACH = ("sub", "ace")

# Advanced Intel (Monkey Sub 2-x-x): the game lets the sub shoot bloons
# inside the range of its other towers, which attacks.json records as a
# map-wide reach (profile.is_global). The model used to give such a sub the
# whole track. Two games of 2026-11-08 lost 105 and 143 lives by round 21
# with the defence rated 5-16x: Spillway Medium (two 2-0-x subs and an
# alchemist, nothing else attacking) and Erosion Reverse (two Intel subs
# and a map-wide sniper; 80 greens of round 18 leaked). An Intel sub now
# reaches its own circle plus the circles of the other attacking towers
# (intel_lent_circles); map-wide towers lend nothing, since the leak with a
# sniper on the board shows the sub did not shoot along its sight.
INTEL_KINDS = ("sub",)


@lru_cache(maxsize=None)
def detects_camo(kind, tiers):
    """Does a tower crosspath see camo bloons on its own - some aimed
    source of its profile targets them (the game's camo detection)? Spikes
    laid on the track pop camo bloons without seeing them and do not count:
    an Advanced Intel sub shares what a tower *targets*. Nor do its
    abilities (Source.ability): they are up part of the time only."""
    p = profile(kind, tiers)
    return bool(p) and any(s.camo and s.placement != "track" and not s.ability for s in p.sources)


@lru_cache(maxsize=None)
def tower_set(kind):
    """The game's tower set of a tower kind ("primary", "military", "magic",
    "support"), from data/game_model/towers.json "category"; None if unknown."""
    return (_json(str(GAME_MODEL / "towers.json")).get(kind) or {}).get("category")


def buff_reaches(b, kind, tiers=None):
    """Does support buff b (an attacks.json "buffs" entry) apply to a tower of
    this kind (and crosspath)? Its "sets" filter (Primary Training / Primary
    Mentoring: Primary towers only), "towers" filter (game tower ids) and
    "min_tiers" filter (Obyn's +40% range: Druids of the Jungle, x-3-x and
    up) must let the tower through; a buff without filters reaches every
    tower, heroes included. Set and tower filters never let a hero through
    (its kind is "hero:<id>", in no tower set)."""
    if b.get("sets") and tower_set(kind) not in b["sets"]:
        return False
    if b.get("towers"):
        game_id = ((attacks().get("towers") or {}).get(kind) or {}).get("game_id")
        if game_id not in b["towers"]:
            return False
    if b.get("min_tiers"):
        if tiers is None or hero_of(kind) is not None or len(tuple(tiers)) != len(b["min_tiers"]):
            return False
        if any(int(have) < int(need) for have, need in zip(tiers, b["min_tiers"])):
            return False
    return True


def buff_covers(supporter, t, radius):
    """Does a support buff of this radius, from a tower standing at
    `supporter`, reach tower t? Only when t's centre lies inside the radius.

    The game's exact rule (centre, or any part of the footprint) is not
    confirmed, and with one life the strict reading is the safe one: it can
    only make the bot buy more defence. The model used to add the buffed
    tower's footprint radius (8 for a buccaneer) to the buff radius. On
    Frozen Over CHIMPS (2026-11-05 14:34) the village's planned spot was
    refused, the Radar Scanner (radius 48) stood 49.3 units from an Aircraft
    Carrier, the model still gave the carrier camo and rated round 56 at 16;
    in the recording the carrier did not shoot the camo pinks beside it and
    the 40 camo rainbows of round 56 ended the game."""
    return math.hypot(supporter.x - t.x, supporter.z - t.z) <= radius


def _joined(main, parts):
    """`main` with `parts` added to its Station.parts; the first of the parts
    stands in for a missing main (None when there is nothing at all)."""
    parts = [s for s in parts if s is not None]
    if main is None:
        if not parts:
            return None
        main, parts = parts[0], parts[1:]
    main.parts = list(main.parts) + parts
    return main


def station_for(t, placed, track, sight=None, strict=False, pressed=True):
    """The Station of one Placed tower, or None when it does no damage or
    reaches no track. strict: STRICT_OWN_REACH towers reach only their own
    circle, not the whole map. Support buffs of the other towers in `placed`
    (villages: camo, attack rate, range, pierce) apply when this tower's
    centre stands inside the supporter's buff radius (buff_covers) and the
    buff's filters let its kind through (buff_reaches). sight(x, z, pts) ->
    visible mask, used for towers that need line of sight
    (placement.needs_sight).

    Bombs dropped under a plane (placement "drop": pineapples, Bomber Ace)
    are stations of their own along the flight circle (_drop_parts).

    pressed: the bot presses abilities on this board. False when a
    destructive hero ability may be unlocked (abilities.DESTRUCTIVE_
    ABILITIES: with Adora at level 7 or more the bot presses no hotkey at
    all) - then no ability counts (Source.ability, Profile.boosts and the
    ability buffs of the supporters)."""
    p = profile(t.kind, t.tiers)
    if p is None:
        return None
    main = _station_for(t, placed, track, sight, strict, pressed)
    if not any(s.placement in ("drop", "point") for s in p.sources):
        return main
    camo_paths = None if main is None else main.camo_paths
    buffed = _buffed_sources(p, _buffs_at(t, placed, pressed)[0])
    drops = [s for s in buffed if s.placement == "drop"]
    parts = _drop_parts(t, drops, p, track, camo_paths) if drops else []
    pointed = [s for s in buffed if s.placement == "point" and (pressed or not s.ability)]
    if pointed:
        parts = parts + [_point_station(t, pointed, p, track, camo_paths)]
    return _joined(main, [x for x in parts if x is not None])


@dataclass(frozen=True)
class RangeBuff:
    """The range buffs a tower gets from its supporters: its range becomes
    range x mult + add. mult is the largest percentage buff (several are not
    added up: the cautious reading of docs/model_audit_support_heroes.md G3);
    add is the largest additive one - Primary Mentoring's +5, Obyn level
    11's +5 to Magic towers, Silas's +5 to Ice Monkeys - which the game
    applies after the multipliers ("Range buffs apply after all other range
    multipliers", fandom:Obyn_Greenfoot_(BTD6)). The additive buffs used to
    be dropped."""
    mult: float = 1.0
    add: float = 0.0

    def __call__(self, radius):
        return radius * self.mult + self.add


def _buffs_at(t, placed, pressed=True):
    """(support buffs that reach tower t, RangeBuff) from the other towers
    in `placed` (see station_for)."""
    buffs_here = []
    mult, add = 1.0, 0.0
    keys = set()
    for o in placed:
        q = profile(o.kind, o.tiers)
        if q is None:
            continue
        for b in q.buffs:
            if o.tid == t.tid and not b.get("self"):
                continue      # a tower's buffs are for the others, unless the game says itself too
            if b.get("key") and b["key"] in keys:
                continue      # the game does not stack two of the same aura (two Sub Commanders)
            if not buff_reaches(b, t.kind, t.tiers):
                continue
            if b.get("ability") and not pressed:
                continue
            if b.get("global") or buff_covers(o, t, b.get("radius") or q.range):
                if b.get("key"):
                    keys.add(b["key"])
                if b["kind"] == "range" and b.get("value"):
                    mult = max(mult, 1.0 + b["value"])
                elif b["kind"] == "range" and b.get("additive"):
                    add = max(add, float(b["additive"]))
                elif b.get("shots"):
                    buffs_here.append(dict(b, share=_dip_share(b, o, t, placed)))
                else:
                    buffs_here.append(b)
    return buffs_here, RangeBuff(mult, add)


def _station_for(t, placed, track, sight=None, strict=False, pressed=True):
    """station_for without the "drop" sources."""
    from .placement import needs_sight
    p = profile(t.kind, t.tiers)
    if p is None:
        return None
    buffs_here, range_mult = _buffs_at(t, placed, pressed)
    sources = [s for s in _buffed_sources(p, buffs_here)
               if s.placement not in ("drop", "point") and (pressed or not s.ability)]
    if pressed and p.boosts:
        sources = _boosted_sources(sources, p.boosts)
    sources = [s for s in _rear_copies(sources, t, range_mult(p.range), track)
               if s.shots > 0.0 or not s.rear_fov]
    if not sources:
        return None
    camo_paths = None
    detectors = [o for o in placed if o.tid != t.tid and detects_camo(o.kind, o.tiers)]
    if any(s.camo_shared and not s.camo for s in sources) and detectors:
        # Advanced Intel: the sub shoots the camo bloons another tower's
        # detection covers - but only there. The model used to give it camo
        # on the whole map: Muddy Puddles Impoppable (2026-11-06 08:46) had
        # one camo dart in a corner reaching two of the four lanes, two
        # Advanced Intel subs, round 33 rated 16.0, and the camo yellows of
        # the other lanes ended the game. Limited per path (a detector's
        # reach on a path counts for all of that path - coarse, but it
        # catches separate lanes).
        camo_paths = frozenset().union(*(_reach_paths(o, track, sight) for o in detectors))
        sources = [Source(**{**s.__dict__, "camo": True}) if s.camo_shared else s for s in sources]
    if any(s.near_plane for s in sources):
        share = _near_plane_share(t, p, range_mult, track)
        sources = [Source(**{**s.__dict__, "shots": s.shots * share, "shots_single": s.shots_single * share})
                   if s.near_plane else s for s in sources]
    # all of a tower's sources share one station: its time is spent once
    reach_radius = range_mult(p.range)
    if p.pattern_radius:
        reach_radius = p.pattern_radius + range_mult(p.range)
    # orbiting glaives sweep their own circle, which may reach past the range
    reach_radius = max(reach_radius, p.own_radius)
    is_global = p.is_global or any(s.placement == "global" for s in sources)
    if strict and t.kind in STRICT_OWN_REACH:
        is_global = False
    if is_global and _locked_heli(t):
        # a heli below Pursuit hovers where it was placed (Lock in Place) and
        # shoots what comes within its attack's range: a tower like any other
        return _make_station(t, sources, False, range_mult(heli_attack_range(t.tiers)), track, None, camo_paths)
    lent = ()
    if is_global and t.kind in INTEL_KINDS and not any(s.placement == "global" for s in sources):
        # Advanced Intel: the sub's darts reach its own circle and the
        # circles of the other towers - not the whole map (see INTEL_KINDS)
        is_global = False
        lent = intel_lent_circles(t, placed)
        own = [s for s in sources if not s.camo_shared]
        shared = [s for s in sources if s.camo_shared]
        if not shared:
            lent = ()      # a submerged sub (_surfaced_or_submerged): its pulse works around it only
        if own and shared and lent:
            # the submerged pulse (_pulse_at_tower) works around the sub
            # only; the borrowed circles are for its darts
            main = _make_station(t, shared, False, reach_radius, track, sight, camo_paths, lent)
            part = _make_station(t, own, False, reach_radius, track, sight, camo_paths)
            if main is None:
                return part
            if part is not None:
                main.parts = [part]
            return main
    # A tower with map-wide AND local sources (Inferno Ring: meteor + ring of
    # fire; Aircraft Carrier / Carrier Flagship: planes + the boat's own
    # cannons; Druid of the Jungle: vines + thorns; ace planes + a map-wide
    # drop) is two stations: the map-wide sources over the whole map and the
    # local ones only in the tower's own reach (Station.parts). Before, one
    # map-wide source gave every source of the tower the whole map: Lost
    # Crevasse CHIMPS (2026-11-08 01:37, loss case 20261108_014123) had an
    # Inferno Ring on the lake shore whose ring reached no track (the bot read
    # 0 pops at 4-0-2), the model let the ring burn the whole track, rated
    # round 93 2.95, and a fortified MOAB of round 93 leaked at the exit.
    glob = [s for s in sources if s.placement == "global"]
    local = [s for s in sources if s.placement != "global"]
    if is_global and glob and local:
        main = _make_station(t, glob, True, reach_radius, track, sight, camo_paths)
        if t.kind in INTEL_KINDS:
            parts = [_make_station(t, local, False, reach_radius, track, sight, camo_paths,
                                   intel_lent_circles(t, placed))]
        else:
            parts = _local_stations(flight_centre(t), local, p, range_mult, track, sight, camo_paths)
        return _joined(main, parts)
    if is_global or lent:
        return _make_station(t, sources, is_global, reach_radius, track, sight, camo_paths, lent)
    return _joined(None, _local_stations(flight_centre(t), sources, p, range_mult, track, sight, camo_paths))


# ---------------------------------------------------------------------------
# Towers that fire at a set point: Mortar and Dartling (item 14)
# ---------------------------------------------------------------------------
# A Mortar's shells land around a reticle the player sets; a Dartling fires
# at the cursor (or a locked point). They used to be rated zero, as if the
# bot could not aim them (docs/model_audit_military.md M2). The model now
# rates them at an aim point: the tower's own (Placed.aim) or, when none is
# given, the track point with the most track around it - the way
# Match._park_point picks where the cursor rests for Dartlings.
#
# The bot parks the cursor there for Dartlings, so they are rated at it by
# default. No code sets a Mortar's reticle yet: until the executor does,
# a Mortar is rated only with an explicit aim (AIM_MORTARS_BY_DEFAULT
# False), so the planner does not buy Mortars that would shoot at nothing.
AIM_POINT_RATING = True
AIM_MORTARS_BY_DEFAULT = False
# Mortar shells land uniformly within 18 units of the reticle, 8 with
# Increased Accuracy (x-x-1 and up) (fandom:Mortar_Monkey_(BTD6), military M2).
MORTAR_DEVIATION = (18.0, 8.0)
# A Dartling's darts fan +-11.5 degrees (the export's "spray": 23) about the
# line to its aim: at distance d they cover d x tan(11.5 deg) to each side,
# never less than this (a bloon's width either side of the line).
DARTLING_MIN_AIM = 12.0
# Share of a Dartling's fire that goes into the track at its aim point (the
# busiest track, where Match._park_cursor rests the cursor). The bot does
# not lock Dartlings on a point (strategy.Executor.DARTLING_LOCK is off,
# unconfirmed in game): they follow the cursor, which rests on the track
# only while the bot has nothing to click - and late in a one-life game it
# clicks most of the time (reinforce, abilities, surplus). Rated at 1.0, the
# Dartling was the kind whose share of the spend predicted leaks most beyond
# the margin (tools/late_calibration.py --kinds, coefficient +3.15 over the
# rounds 75+ of 424 one-life journals), and its removal moved most of
# Cargo's and Dark Path's late lost rounds rated over 1 (Dark Path r76 2.16
# -> 0.77). Calibrated 2026-12-06 on the same rounds (rounds 75+, 141 leaked
# and 396 held Impoppable; earlier rounds have no Dartlings and do not move):
#   share  AUC    leak rate >= 1.0  held < 1  leaked rated >= 1
#   1.0    0.846  1.1%              39.9%     15
#   0.5    0.853  0.9%              40.9%     12
#   0.35   0.855  0.7%              41.2%     10
#   0.25   0.855  0.7%              41.7%      9
# A fitted share, not a measurement; a recording of the cursor through a
# late round would give the real one.
DARTLING_AIM_SHARE = 0.35
# How a round's scenarios (its lanes, and the turns a blimp may take,
# _lots) make one margin: 0 is the worst of them; q > 0 the q-quantile of
# their margins (every scenario then searched in full). Calibration setting
# (tools/late_calibration.py).
SCENARIO_QUANTILE = 0.0
# {tower kind: factor on its own sources' shots} - a calibration setting
# (tools/late_calibration.py --set "dps_model.KIND_CREDIT={'super': 1.3}");
# empty: every kind as modelled.
KIND_CREDIT = {}


def _mortar_deviation(tiers):
    return MORTAR_DEVIATION[1] if len(tuple(tiers)) == 3 and tuple(tiers)[2] >= 1 else MORTAR_DEVIATION[0]


def _mortar_aim_radius(entry, tiers):
    """The track a Mortar can hit around its reticle: its shells' landing
    spread plus the largest blast radius among what they spawn."""
    blast = 0.0

    def walk(p, depth=0):
        nonlocal blast
        if not p or depth > 6:
            return
        if p.get("damage"):
            blast = max(blast, float(p.get("radius") or 0.0))
        for sp in p.get("spawn") or ():
            walk(sp.get("projectile"), depth + 1)

    for a in entry.get("attacks", []):
        if a.get("targeting") == "point":
            for w in a.get("weapons", []):
                walk(w.get("projectile"))
    return _mortar_deviation(tiers) + blast


def _deviation_share(blast, deviation):
    """How much track a blast of radius `blast` covers on average when it
    lands uniformly within `deviation` of a point on a straight track, as a
    share of the 2 x blast it covers landing on the point: the mean chord
    2 sqrt(blast^2 - y^2) over the offset y across the track (y spread like
    one coordinate of a point uniform in the deviation disc)."""
    if deviation <= 0.0 or blast <= 0.0:
        return 1.0
    n, total, weight = 64, 0.0, 0.0
    for i in range(n):
        y = (i + 0.5) / n * deviation
        w = math.sqrt(max(0.0, deviation * deviation - y * y))     # density of the offset y
        total += w * math.sqrt(max(0.0, blast * blast - y * y))
        weight += w
    return (total / weight) / blast if weight else 1.0


def aim_point(track, radius):
    """World (x, z) of the track point with the most track within `radius`
    (a bend, or a stretch where lanes meet): where a Mortar or Dartling
    fires into the thick of the bloons. Cached on the track per radius.
    Routes that share a stretch count it once (points closer than
    TRACK_STEP merged)."""
    cache = track.__dict__.setdefault("_aim_cache", {})
    key = round(radius, 1)
    if key not in cache:
        pts = np.concatenate([p["xyz"][p["hittable"], :2] for p in track.paths if p["hittable"].any()])
        pts = np.unique(np.round(pts / TRACK_STEP), axis=0) * TRACK_STEP
        cand = pts[::max(1, len(pts) // 600)]
        d2 = ((cand[:, None, :] - pts[None, :, :]) ** 2).sum(axis=2)
        best = int(np.argmax((d2 <= radius * radius).sum(axis=1)))
        cache[key] = (float(cand[best, 0]), float(cand[best, 1]))
    return cache[key]


def _point_station(t, sources, p, track, camo_paths):
    """The station of a tower's sources that fire at its aim point (Source
    placement "point"), or None when it has no aim (a Mortar without one,
    AIM_MORTARS_BY_DEFAULT) or the point is off the track.

    Mortar: the track within deviation + blast of the reticle, each shell's
    reach scaled by _deviation_share (shells that land off the track's
    centre line cover less of it). Dartling: the track within the darts'
    fan around the aim point; its darts and beams keep their own reach."""
    if p.aim == "point":
        aim = t.aim or (aim_point(track, p.aim_radius) if AIM_MORTARS_BY_DEFAULT else None)
        if aim is None:
            return None
        radius = p.aim_radius
        dev = _mortar_deviation(t.tiers)
        sources = [Source(**{**s.__dict__, "reach": s.reach * _deviation_share(
            max(s.reach / 2.0, 1e-6), dev)}) for s in sources]
    else:
        aim = t.aim or aim_point(track, DARTLING_MIN_AIM * 2.0)
        spray = max((s.spray for s in sources), default=0.0) or 23.0
        radius = max(DARTLING_MIN_AIM, math.hypot(aim[0] - t.x, aim[1] - t.z) * math.tan(math.radians(spray / 2.0)))
        if DARTLING_AIM_SHARE != 1.0:
            sources = [Source(**{**s.__dict__, "shots": s.shots * DARTLING_AIM_SHARE,
                                 "shots_single": s.shots_single * DARTLING_AIM_SHARE}) for s in sources]
    sources = [Source(**{**s.__dict__, "placement": "aimed", "spray": 0.0, "radial": False}) for s in sources]
    at = Placed(t.tid, t.kind, tuple(t.tiers), float(aim[0]), float(aim[1]))
    return _make_station(at, sources, False, radius, track, None, camo_paths)


def _local_stations(t, sources, p, range_mult, track, sight, camo_paths):
    """Stations for a tower's local sources, one per reach (_zone_radius):
    sources of the same reach share one station (one server), as all of a
    tower's sources used to. A source without a reach of its own works in
    the tower's: its range (with range buffs), or a plane's flight pattern
    plus its range. range_mult: the tower's RangeBuff."""
    base = (p.pattern_radius or 0.0) + range_mult(p.range)
    groups = {}
    for s in sources:
        if s.zone_radius is None:
            radius = base
        elif s.zone_fixed:
            radius = s.zone_radius
        else:
            radius = range_mult(s.zone_radius)
        groups.setdefault(round(radius, 1), []).append(s)
    return [_make_station(t, group, False, radius, track, sight, camo_paths)
            for radius, group in sorted(groups.items(), reverse=True)]


# How far from a route's centre line a plane still counts as "over the
# track" for CheckAirUnitOverTrackModel (Bomber Ace). The maps' own track
# areas (data/map_geometry, areas of type "track") are narrow strips around
# the bloon path: the median distance from the path to their edge measured
# 2.4 (Cubism) to 9.1 (Dark Path), about 5 on most maps (Monkey Meadow 5.0,
# Logs 4.4, Bazaar 4.3, Peninsula 4.9, Skates 5.3; 2026-11-12).
OVER_TRACK_HALF_WIDTH = 5.0


def _flight_circle(t, radius):
    """(x, z) points every TRACK_STEP along the circle a plane flies around
    tower t (the model's flight pattern: Profile.pattern_radius)."""
    n = max(24, int(math.ceil(2.0 * math.pi * radius / TRACK_STEP)))
    ang = np.arange(n) * (2.0 * math.pi / n)
    return np.stack([t.x + radius * np.cos(ang), t.z + radius * np.sin(ang)], axis=1)


def _runs(flags):
    """Lengths (in points) of the runs of True in a circular bool array."""
    flags = np.asarray(flags, bool)
    if flags.all():
        return [len(flags)]
    start = int(np.argmin(flags))           # begin at a False point, so no run wraps round
    rolled = np.roll(flags, -start)
    runs, n = [], 0
    for f in rolled:
        if f:
            n += 1
        elif n:
            runs.append(n)
            n = 0
    if n:
        runs.append(n)
    return runs


def _drop_share(src, circle, track, speed):
    """(share of its full rate a "drop" source keeps, bool mask of the circle
    points its bombs fall from) for a plane flying `circle` at `speed`.

    Pineapples fall wherever the plane is: a bomb counts when it falls
    within its blast radius of the track, so the share is the part of the
    circle that close to it.

    A Bomber Ace fires only while the plane is over the track
    (src.over_track_only). Its weapon still waits `cooldown` seconds between
    volleys, so it does not fire for the share of TIME spent over the track:
    each pass over the track (a run of circle points within
    OVER_TRACK_HALF_WIDTH of it) gets one volley when the plane arrives
    (the weapon has reloaded during the flight in between), plus one more
    for every cooldown the pass lasts. The share is those volleys per lap
    against the lap time over the cooldown (one volley per cooldown when
    the whole circle lies on the track). A circle of radius 40 at speed 60
    takes 4.2 s; crossing one straight lane twice gives 2 volleys a lap
    against 3.5 at full rate."""
    if src.over_track_only:
        over = track.near_track(circle, OVER_TRACK_HALF_WIDTH)
        step = float(np.hypot(*(circle[1] - circle[0])))      # flight between two circle points
        lap = step * len(circle) / speed if speed > 0 else 0.0
        if lap <= 0.0 or src.cooldown <= 0.0:
            return float(over.mean()), over      # no speed known: the share of time over the track
        volleys = sum(1 + math.floor(n * step / speed / src.cooldown) for n in _runs(over))
        return min(1.0, volleys * src.cooldown / lap), over
    near = track.near_track(circle, max(src.blast, OVER_TRACK_HALF_WIDTH))
    return float(near.mean()), near


def _drop_parts(t, drops, p, track, camo_paths):
    """Stations for the "drop" sources of tower t (profile p): one per kind
    of drop (over-track or not, blast radius), each covering the track
    within the blast radius of the circle points its bombs fall from, with
    the sources' rate cut to the share that falls there (_drop_share)."""
    radius = p.pattern_radius or p.range
    circle = _flight_circle(flight_centre(t), radius)
    groups = {}
    for s in drops:
        groups.setdefault((s.over_track_only, s.blast, s.cooldown), []).append(s)
    out = []
    for group in groups.values():
        share, falls = _drop_share(group[0], circle, track, p.flight_speed)
        if share <= 0.0 or not falls.any():
            continue
        blast = max(group[0].blast, OVER_TRACK_HALF_WIDTH)
        discs = tuple((float(x), float(z), blast) for x, z in circle[falls])
        sources = [Source(**{**s.__dict__, "shots": s.shots * share, "shots_single": s.shots_single * share})
                   for s in group]
        st = _make_station(t, sources, False, 0.0, track, None, camo_paths, discs)
        if st is not None:
            out.append(st)
    return out


def _rear_copies(sources, t, radius, track):
    """sources with each Buccaneer rear shot (Source.rear_fov) cut to the
    share of the time a second target stands behind the boat: the share of
    the covered track with more track in the cone straight behind the boat
    (Track.behind_share; the game's FilterTargetAngleFilterModel, 90 degrees).
    A boat on a shore with the lane on one side gets no rear shots; one
    between two lanes keeps them (docs/model_audit_military.md M5: "Can
    shoot a second copy of Dart at 180 degrees from first Dart if bloons
    are detected behind", fandom:Grape_Shot_(BTD6))."""
    shares = {}
    out = []
    for s in sources:
        if s.rear_fov:
            if s.rear_fov not in shares:
                shares[s.rear_fov] = track.behind_share(t.x, t.z, radius, s.rear_fov)
            share = shares[s.rear_fov]
            s = Source(**{**s.__dict__, "shots": s.shots * share, "shots_single": s.shots_single * share})
        out.append(s)
    return out


def intel_lent_circles(t, placed):
    """The (x, z, radius) circles an Advanced Intel sub t borrows from the
    other towers in `placed`: each tower that attacks, with its own reach
    (range or flight pattern, no range buffs). Map-wide towers (snipers,
    mortars, heli pilots) lend nothing, and another Intel sub lends only its
    own circle (see INTEL_KINDS)."""
    out = []
    for o in placed:
        if o.tid == t.tid:
            continue
        q = profile(o.kind, o.tiers)
        if q is None or not q.sources:
            continue
        if o.kind in INTEL_KINDS:
            out.append((o.x, o.z, q.range))
            continue
        if q.is_global or any(s.placement == "global" for s in q.sources if not s.ability):
            continue
        out.append((o.x, o.z, max((q.pattern_radius or 0.0) + q.range, q.own_radius)))
    return tuple(out)


def _make_station(t, sources, is_global, reach_radius, track, sight, camo_paths, lent=()):
    """The Station of tower t for these sources: over the whole map when
    is_global, else within reach_radius and the `lent` circles (None when
    that reaches no track)."""
    from .placement import needs_sight
    travel = max((s.travel for s in sources if s.radial or s.spray), default=0.0)
    # Snipers reach the whole map but still need line of sight; the other
    # map-wide towers (planes, helis, mortars, Advanced Intel subs) do not.
    # Skipping the sight test for snipers let the optimizer line them up in
    # corners that see little of the track (Balance's top row).
    sees = needs_sight(t.kind) and (not is_global or t.kind in MAP_WIDE_NEEDS_SIGHT)
    blocked = sight if (sight is not None and sees) else None
    zones = track.zones(t.x, t.z, None if is_global else reach_radius, travel=travel, sight=blocked,
                        lent=() if is_global else lent)
    if not any(zones):
        return None
    order = min((z.entry / max(pl["length"], 1e-6) for z, pl in zip(zones, track.paths) if z), default=1.0)
    banked = all(s.placement == "track" for s in sources)
    bank = max((s.bank for s in sources), default=0.0)
    start = min(bank, CARRIED_STOCK_SECONDS) if banked and any(s.lasts_rounds for s in sources) else 0.0
    # single-target towers (sniper bullets) are set to "strong" targeting by
    # the plans: they shoot MOAB-class bloons first
    strong = any(s.reach == 0.0 for s in sources)
    prof = profile(t.kind, t.tiers)
    slow_zones = [z for z in (prof.zones if prof is not None else []) if z.get("kind") == "slow"
                  and z.get("follows_range") and z.get("speed_scale", 1.0) < 1.0] if STATUS_RATING else []
    return Station(tid=t.tid, kind=t.kind, tiers=tuple(t.tiers), zones=zones, sources=sources,
                   order=order, banked=banked, bank_seconds=bank, bank_start=start, strong=strong,
                   camo_paths=camo_paths, slow_zones=slow_zones, home=(t.x, t.z))


def _reach_paths(t, track, sight=None):
    """The path indexes a tower's own attacks reach (its range, flight
    pattern or the whole map), without range buffs from other towers -
    the cautious reading, used for where it lends camo sight."""
    from .placement import needs_sight
    p = profile(t.kind, t.tiers)
    if p is None:
        return frozenset()
    radius = max((p.pattern_radius or 0.0) + p.range, p.own_radius)
    is_global = p.is_global or any(s.placement == "global" for s in p.sources if not s.ability)
    sees = needs_sight(t.kind) and (not is_global or t.kind in MAP_WIDE_NEEDS_SIGHT)
    zones = track.zones(t.x, t.z, None if is_global else radius,
                        sight=sight if (sight is not None and sees) else None)
    return frozenset(i for i, z in enumerate(zones) if z is not None and z.length > 0)


def sight_test(grid, track, samples=12, heights=None):
    """A sight(x, z, pts) function for station_for from a MapModel's bool
    sight grid (True = blocks sight): a track point is visible from a tower
    when no blocking cell lies on the straight line between (sampled
    `samples` times). None when the map has no sight blockers.

    heights: (MapModel.sight_height, MapModel.ground_height) when known, so
    a tower on raised ground sees over blockers no higher than that ground
    (placement.sight_blockers)."""
    if grid is None or not grid.any():
        return None
    h, w = grid.shape
    t = np.linspace(0.1, 0.9, samples)[:, None]
    from .mapgeom import HEIGHT_TIE
    blocker_h, ground_h = heights if heights is not None else (None, None)
    if blocker_h is None or ground_h is None:
        blocker_h = None

    def blockers_for(x, z):
        """The grid of cells that block sight for a tower at world (x, z)."""
        if blocker_h is None:
            return grid
        cx, cy = np.rint(track.proj.to_cells([[x, z, 0.0]])[0][:2]).astype(int)
        return blocker_h > ground_h[min(max(cy, 0), h - 1), min(max(cx, 0), w - 1)] + HEIGHT_TIE

    def sight(x, z, pts):
        block = blockers_for(x, z)
        px = x + (pts[:, 0][None, :] - x) * t
        pz = z + (pts[:, 1][None, :] - z) * t
        ph = pts[:, 2][None, :] * t
        cells = np.rint(track.proj.to_cells(np.stack([px.ravel(), pz.ravel(), ph.ravel()], axis=1))).astype(int)
        cells[:, 0] = np.clip(cells[:, 0], 0, w - 1)
        cells[:, 1] = np.clip(cells[:, 1], 0, h - 1)
        return ~block[cells[:, 1], cells[:, 0]].reshape(samples, -1).any(axis=0)
    return sight


def stations_for(placed, track, sight=None, strict=False, pressed=True):
    """Stations for a list of Placed towers on a Track (see station_for)."""
    return [st for st in (station_for(t, placed, track, sight, strict, pressed) for t in placed) if st is not None]


def evaluate(placed, mode, rounds, track, sight=None, margins=False):
    """{round: RoundResult} (and {round: margin} when margins=True) for a
    fixed defence over a list of rounds."""
    st = stations_for(placed, track, sight)
    results = {r: simulate_round(st, mode, r, track) for r in rounds}
    if not margins:
        return results
    return results, {r: round_margin(st, mode, r, track) for r in rounds}
