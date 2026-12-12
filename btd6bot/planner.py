"""Progression planner: decides what the bot does next on the account.

Public API (every function also returns human readable reasons for logs):

* :func:`choose_tower_unlock` - which tower to take on a level-up choice
* :func:`choose_upgrade_unlocks` - which upgrades to buy with tower XP
* :func:`choose_mk` - Monkey Knowledge priority list
* :func:`next_game` - the next (map, difficulty, mode, strategy, hero), or
  None when nothing is left to play
* :func:`paragon_status` - towers still short of their paragon (tower XP)

The owner's hard rule: NEVER play a map/mode whose medal is already earned.
A replay pays only ~20% of the first-time Monkey Money (MM_REPEAT_FRAC) and
no medal, unlock or black-border progress, so beaten (map, mode) pairs are
never candidates for normal strategies (:func:`_candidates` skips them): no
tier, fallback or achievement bonus can bring such a replay back.

The one exception (owner, 2026-11-07: "work on achievements"): an
achievement plan (strategies/achievements, ``StrategySpec.achievement``)
pinned to a beaten map/mode may replay it while the achievement scan shows
that achievement in progress and the plan's wins since that scan have not
finished it yet (:func:`_replay_allowed`). Such a game is tier "ACH": after
every first-time medal that clears its bar, before the last-resort "LAST"
games, and only when its own p clears the mode's bar. When no first-time medal is
winnable, :func:`next_game` returns None with the reason "nothing left to
play: every unlocked map/mode is beaten or not winnable yet"
(:data:`NOTHING_LEFT`). The runner never idles while medals are open (the
owner's rule): it asks :func:`rank_games` for the medals under every bar
too (``below_bar=True``, tier "LAST") and plays the surest of them.

Progression policy (the owner's order: Hard first, levelled up through the
Hard sub-modes until CHIMPS, Medium and Easy only afterwards). Every
candidate is a first-time medal and falls in one tier; the best tier wins,
the score only ranks within a tier (see :data:`PHASES` and :func:`_tier`):

    H    Hard standard medal, p >= min_p_new_hard (0.8), on every open map -
         unique Hard wins also open the next map category
    HS   Hard sub-mode medal, p >= its threshold: Magic Monkeys Only ->
         Double HP -> Half Cash, and ABR -> Impoppable -> CHIMPS
    HF   nothing Hard-family clears 0.8: the highest-p Hard-family medal with
         p >= hard_fallback_p (0.7; never CHIMPS)
    B    Hard is blocked by missing upgrades: a Medium/Easy medal (p >= 0.7)
         whose towers are mostly the ones the Hard roster still needs XP for
    M    Medium family medal (Medium, Military Only, Apopalypse, Reverse),
         p >= min_p_new (0.75)
    E    Easy family medal (Easy, Primary Only, Deflation), p >= min_p_new

Within a tier, games with p >= CONFIDENT_P (0.85) go first. (Ranking the
0.7-0.8 Hard fallback below Medium/Easy was tried: in the long simulation
it did not lower the loss rate - those games are only delayed - and it
stalled progress, because Hard wins open map categories and earn the most
tower XP: 340 instead of 560 medals.)

A medal below every bar that applies to it is "not winnable yet" and is not
played at all (losses are never acceptable); it comes back once tower XP,
unlocked upgrades or the strategy's record raise its p. M/E are reached
while the roster is too weak for Hard (they then serve as XP/unlock games)
or once the winnable Hard-family medals are used up. In H/HS, maps whose
track is already learned (no placement scan) go first.

Objective (the bot runs unattended; it maximises Monkey Money + XP + CHIMPS
black borders per hour). Within a tier candidates are ranked by expected
points per hour::

    V_win  = w_xp*XP*(1 + hard_build_xp_weight*build + paragon_xp_weight*paragon)
             + w_mm*MM + black-border progress + CHIMPS medal value
             + unlock/unique-map value + achievement value
    V_loss = w_xp*XP_partial*(same multiplier) - loss_penalty
    points/h = 60 * (p*V_win + (1-p)*V_loss) / (p*T_win + (1-p)*T_loss)

Tower XP is split between tower types by the cash invested in them
(docs/tower_xp.md; StrategySpec.cost_share estimates it from the YAML plan),
and two kinds of tower XP count extra:

    build    share of the game's tower XP going to towers whose missing
             upgrades keep a Hard-family strategy below the fallback bar
    paragon  share going to towers that still lack their paragon, each
             weighted by how close it is to it (1.0 when at most one Hard
             game's XP is missing, 0.5 at twice that, ...), so the nearest
             paragon is finished before XP is spread thin. Counted only in
             games with p >= paragon_min_p (0.85, above every medal
             threshold), so it never makes a riskier game look better and
             never changes p or the tier. See :func:`paragon_status`.

Weights (PlannerConfig; 1 point = 1 player XP):

    w_xp = 1        XP = sum of per-round XP x map multiplier (beginner 1.0,
                    intermediate 1.1, advanced 1.2, expert 1.3); Impoppable/
                    CHIMPS (R6-100) are the best XP per game when winnable
    w_mm = 250      a first-time Hard beginner win (200 MM) ~ 50k points,
                    an expert one (800 MM) ~ 200k
    w_bb = 600,000  per black-bordered map (all 14 medals), spread over its
                    medals on a convex curve (bb_linear_share=0.3 linear,
                    rest quadratic): the 1st medal on a map ~15k, the 14th
                    ~71k, so finishing maps beats spreading thin
    chimps_medal_value = 150,000  the CHIMPS medal itself is the prize
    loss_penalty = 30,000         lost opportunity on top of the wasted time
    achievement_value = 30,000    per achievement, split over its wins

``p`` comes from a Beta posterior over this (map, mode, strategy)'s record,
with a prior from the strategy's declared success rates, the map's
category/ease (scaled by how hard the mode is), how much of the strategy's
upgrade build is unlocked, and the strategy's calibration on other maps.
``T`` is learned from observed game durations incl. menus and the first-visit
placement scan (see :class:`_Durations`). MM is the observed reward for this
(map, mode) when the account has one (``map_stats[map].observed_rewards``),
else the MM_FIRST_BASE x MM_CATEGORY_MULT estimate.

The runner only needs to::

    plan = next_game(account, strategies)
    if plan is None: ... wait and plan again later (nothing winnable is left) ...
    ... play plan ...
    account.record_result(plan.map, plan.mode_key, plan.strategy_id, won, ...)

Strategies are described with :class:`StrategySpec` (or dicts / objects with
the same attributes). ``EXAMPLE_STRATEGIES`` is a reference roster used by the
tests and as a fallback; the real roster should come from the strategy layer.
"""

from __future__ import annotations

import difflib
import functools
import json
import logging
import math
import os
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from .account import (
    CATEGORY_UNLOCK_WINS, CATEGORY_XP_MULT, EXCLUDED_MAPS, EXCLUDED_MODES,
    GIFT_BOX_TOWERS, MAPS, MODES, PROJECT_ROOT, TOWER_CATEGORIES, TOWER_TO_CATEGORY,
    AccountState, canonical_map, mode_unlocks, rounds_xp,
)

log = logging.getLogger("planner")

# Learned map tracks (btd6bot/maplearn.py writes data/maps/<slug>.npz after
# the placement scan of a map's first visit).
MAPS_DIR = PROJECT_ROOT / "data" / "maps"
# Tower-XP prices of every upgrade and paragon (docs/tower_xp.md).
TOWER_XP_FILE = PROJECT_ROOT / "data" / "tower_xp.json"

# The one line logged when there is no first-time medal the bot may play.
NOTHING_LEFT = "nothing left to play: every unlocked map/mode is beaten or not winnable yet"

# PlannerConfig.achievements_state_path value meaning "the scan of the
# account the bot last signed in with" (see account_scan_path).
ACCOUNT_SCAN = "<account>"
# The pre-2026-10-22 single-account scan, used only while no account is known.
LEGACY_SCAN = PROJECT_ROOT / "data" / "achievements_state.json"


def account_scan_path() -> str:
    """The achievement scan of the current account.

    identity.load_for (the runner, at sign-in) writes the account's ID to
    data/current_account.txt and points achievements.STATE - where
    Achievements.scan() saves - at data/accounts/<id>.achievements.json.
    The planner follows the same ID, so it reads the scan the bot keeps
    up to date (not imported from achievements.py: that pulls in cv2).
    Falls back to the legacy data/achievements_state.json."""
    from .identity import current_path
    acct = current_path()
    scan = acct.with_name(acct.stem + ".achievements.json")
    return str(scan if scan.exists() else LEGACY_SCAN)


def map_slug(name: str) -> str:
    """Same slug as maplearn.slug (not imported: maplearn pulls in cv2)."""
    return "".join(c for c in name.lower() if c.isalnum())

# ---------------------------------------------------------------------------
# Tunables
# ---------------------------------------------------------------------------


@dataclass
class PlannerConfig:
    # ---- objective weights (points; 1 point = 1 player XP), see module doc
    w_xp: float = 1.0
    w_mm: float = 250.0              # points per Monkey Money
    w_bb: float = 600_000            # points per black-bordered map (all 14 medals)
    bb_linear_share: float = 0.3     # rest of the black-border value is quadratic in medals
    chimps_medal_value: float = 150_000
    unlock_value: float = 3_000      # per mode a medal unlocks
    unique_win_value: float = 25_000  # first win on a map while < 20 unique wins
    threshold_win_bonus: float = 1.5  # multiplier when the win crosses 5/12/20
    overhead_minutes: float = 1.0    # menus, loading, collecting rewards
    first_visit_minutes: float = 2.5  # one-time placement scan on a never-played map
    fail_time_frac: float = 0.7      # a loss costs this fraction of the full time
    fail_round_frac: float = 0.6     # ... and reaches this fraction of the rounds
    loss_penalty: float = 30_000     # points lost per loss on top of the wasted time
    prior_strength: float = 3.0      # Beta prior pseudo-games
    # Losses are expensive (time, no rewards): only attempt confident games.
    # (Beaten map/modes are never played at all, see the module docstring.)
    min_p_new: float = 0.75          # minimum p to attempt an unearned Easy/Medium-group medal
    min_p_new_hard: float = 0.80     # ... an unearned Hard-group medal
    min_p_chimps: float = 0.80
    # A Hard standard medal with p >= hard_ready_p counts as "reliable" (logs/tests;
    # the tier order itself puts Hard first).
    hard_ready_p: float = 0.80
    # No Hard-family medal clears its threshold: still play the highest-p one
    # (not CHIMPS) if p >= this, rather than dropping to Medium/Easy.
    hard_fallback_p: float = 0.70
    # Where learned map tracks live (None: only maps already played count as
    # learned - used by tests so they do not depend on data/maps).
    maps_dir: str | None = str(MAPS_DIR)
    # Maps whose geometry was read from the game files need no first-visit
    # scan either (False: ignore data/map_geometry - used by tests).
    use_game_geometry: bool = True
    # Achievements: catalog + live scan (None: no achievement planning).
    # A win that advances an incomplete achievement is worth
    # achievement_value / wins_needed extra (moderate: medals still lead).
    achievements_path: str | None = str(PROJECT_ROOT / "data" / "achievements.json")
    # ACCOUNT_SCAN: the signed-in account's own scan (account_scan_path).
    # It used to be data/achievements_state.json, a scan from 2026-10-21 that
    # the bot no longer writes (identity.load_for points achievements.STATE
    # at data/accounts/<id>.achievements.json): the planner credited wins to
    # achievements finished weeks ago (Thrifty) and never saw the new scans.
    achievements_state_path: str | None = ACCOUNT_SCAN
    achievement_value: float = 30_000
    # Observed durations: Beta-like shrinkage of observed (EW) averages toward
    # the default estimate with this many pseudo-games, observations clipped
    # to [lo, hi] x the mode default (one-off stalls should not dominate).
    duration_prior_games: float = 2.0
    duration_obs_cap: int = 12       # an EW average is worth at most this many games
    pace_prior_games: float = 3.0
    duration_clip: tuple[float, float] = (0.6, 1.5)
    explore_bonus: float = 0.04      # UCB-style bonus for little-tried combos
    # XP into towers whose missing upgrades hold back a Hard-family strategy
    # counts this much extra (per unit of the game's XP share they receive):
    # while Hard is blocked, Medium/Easy games should build the Hard roster.
    hard_build_xp_weight: float = 1.5
    # Paragon focus (see paragon_status): XP into towers still short of their
    # paragon counts this much extra, times how close each tower is. With 3.0,
    # XP into a tower at most one Hard game away from its paragon counts four
    # times. The owner: "a large part of the script should be to help unlock
    # needed paragons" - among confident games, the build that feeds the
    # nearest paragon wins (every tower has a solo build: strategies/generated).
    paragon_xp_weight: float = 3.0
    # "Close" means at most this much tower XP missing: one full Hard game
    # (rounds 3-80) on a beginner map, from the round XP table (126,150).
    paragon_reach_xp: float = float(rounds_xp(MODES["hard"].start_round, MODES["hard"].end_round))
    # Paragon XP is a bonus goal: it only counts in games the planner is quite
    # sure of (above every medal threshold), so it never trades win chance
    # for tower XP in a marginal game.
    paragon_min_p: float = 0.85
    # Upgrade/paragon XP prices (None: no paragon focus - used by tests).
    tower_xp_path: str | None = str(TOWER_XP_FILE)


DEFAULT_CONFIG = PlannerConfig()

# Map-category success multiplier applied to a strategy's base (beginner) rate
# (full strength in Hard; see MODE_GROUP_MAP_WEIGHT).
CATEGORY_SUCCESS = {"beginner": 1.0, "intermediate": 0.9, "advanced": 0.8, "expert": 0.68}
# How strongly map difficulty (category + ease) matters per medal group: an
# Easy game on an expert map is still easy, Hard/CHIMPS feel the full map.
MODE_GROUP_MAP_WEIGHT = {"easy": 0.45, "medium": 0.75, "hard": 1.0, "chimps": 1.15}
# Modes whose map weight differs from their group's. Deflation counts as an
# Easy medal but plays rounds 31-60 on a fixed $20,000 with no income, so
# the opening must hold the hardest rounds: map difficulty matters as in
# Hard. (Ancient Portal Deflation, rated 0.86 with the Easy weight, leaked
# 91 lives in one wave at round 52; Bloonarius Prime died to one blimp.)
MODE_MAP_WEIGHT = {"deflation": 0.9}
# Share of the map-difficulty penalty a map's own build still takes (its
# base_success was set for that map; a little caution remains until played).
OWN_MAP_WEIGHT = 0.25
# Win-rate factor of a strategy whose upgrade build is entirely locked
# (towers placed at low tiers; the executor skips what it cannot buy). It
# rises linearly to 1.0 as the build's tower-XP cost gets unlocked.
READINESS_FLOOR = {"easy": 0.9, "medium": 0.75, "hard": 0.45, "chimps": 0.2}

# Relative ease hints within a category (1.0 = typical). Subjective community
# consensus; they only shape the prior - real win/loss stats take over fast.
MAP_EASE: dict[str, float] = {
    # beginner: long single lanes first
    "Monkey Meadow": 1.10, "Logs": 1.10, "Tree Stump": 1.05, "Town Center": 1.05,
    "In The Loop": 1.05, "Park Path": 1.05, "Alpine Run": 1.05, "Resort": 0.95,
    "Skates": 0.95, "Lotus Island": 0.95, "Candy Falls": 0.95, "The Cabin": 0.95,
    "Scrapyard": 0.95, "Skull Tweak": 0.95,
    # intermediate
    "Bloonarius Prime": 1.05, "Rake": 1.0, "Spice Islands": 1.0, "Quarry": 1.0,
    "Firing Range": 0.9, "Chutes": 0.9, "Haunted": 0.95, "Encrypted": 0.95,
    # advanced
    "Geared": 0.8, "Sunken Columns": 0.85, "Cargo": 0.85, "Cornfield": 0.85,
    "Underground": 0.85, "Spillway": 0.85,
    # expert (Dark Castle / Sanctuary / Glacial Trail are the gentlest)
    "Dark Castle": 1.05, "Sanctuary": 1.05, "Glacial Trail": 1.0, "Infernal": 0.95,
    "Ravine": 0.95, "Tricky Tracks": 0.9, "Quad": 0.85, "Flooded Valley": 0.8,
    "Muddy Puddles": 0.8, "Bloody Puddles": 0.75, "Workshop": 0.75,
    "Dark Dungeons": 0.75, "#Ouch": 0.65,
}

# MM rewards: first completion base by reward tier x category multiplier;
# replays pay 20% (the reason the planner never replays a beaten map/mode).
# Beginner first-time Easy/Medium/Hard/Impoppable+CHIMPS =
# 75/125/200/300 (as the difficulty screen shows), replays 15/25/40/60;
# intermediate/advanced/expert x2/x3/x4 (community tables, UNVERIFIED for
# v57). Whether "first time" is per mode or per difficulty is UNVERIFIED -
# observed rewards (account map_stats observed_rewards) override.
MM_FIRST_BASE = {"easy": 75, "medium": 125, "hard": 200, "impoppable": 300}
MM_CATEGORY_MULT = {"beginner": 1, "intermediate": 2, "advanced": 3, "expert": 4}
MM_REPEAT_FRAC = 0.2
MO_MONKEY_MONEY = "Mo' Monkey Money"
MO_MONKEY_MONEY_BONUS = 0.10

HARD_GROUP = ("hard", "magic_only", "double_hp", "half_cash", "abr", "impoppable")
# Medal families in the owner's order. The Hard sub-mode chains (account.MODES
# ``requires``): hard -> magic_only -> double_hp -> half_cash and
# hard -> abr -> impoppable -> chimps.
HARD_FAMILY = HARD_GROUP + ("chimps",)
MEDIUM_FAMILY = ("medium", "military_only", "apopalypse", "reverse")
EASY_FAMILY = ("easy", "primary_only", "deflation")
NORMAL_GROUP = EASY_FAMILY + MEDIUM_FAMILY

# Tiers, best first (index = rank); every candidate in them is a first-time
# medal. See the module docstring.
# Progression, best first. The owner's order since the evening of
# 2026-10-22: "go back to prioritizing hard mode and hard maps" - Hard
# medals, then the Hard sub-modes, then the safer fallbacks, Medium-family
# and Easy-family last (they pay the least XP and Monkey Money per minute).
# Within a tier, harder maps first (HARD_MAPS_FIRST). Safety stays ahead
# of both: confident games (p >= CONFIDENT_P) sort first in every tier, and
# after repeated losses the circuit breaker (safety.py) allows Easy-family
# medals only. (The morning's warm-up order is TIERS_WARM_UP.)
TIERS_HARD_FIRST = ("H", "HS", "HF", "B", "M", "E")

# The owner's order inside the Hard family (2026-10-23): "beating all maps on
# hard, then all maps on hard's next medal, then next, then next, then work
# on chimps". One medal at a time across every map, in the order the game's
# Hard screen shows them (it also respects both unlock chains above):
# a Magic Monkeys Only game waits until no Hard medal is left that the bot
# can play, and so on. H, HS and HF (see _tier) are one group for this.
# Never losing still comes first: the order applies among the games the
# planner is confident of (CONFIDENT_P), then again among the rest - with
# one Hard medal left at p=0.82, the strict order would have played Magic
# Monkeys Only games at p=0.71 next.
HARD_MEDAL_ORDER = ("hard", "magic_only", "double_hp", "half_cash", "abr", "impoppable", "chimps")
HARD_TIERS = ("H", "HS", "HF")
TIERS_WARM_UP = ("E", "M", "H", "HS", "HF", "B")
TIERS = TIERS_HARD_FIRST
HARD_MAPS_FIRST = True
# The owner's order since 2026-11-05 13:20 ("the bot seems to be stuck in
# some kind of limbo the last few days with little improvement"): black
# borders map tier by tier - every Beginner map first (all fourteen medals,
# CHIMPS included), then every Intermediate map, then Advanced, then Expert.
# With BLACK_BORDER_FIRST the map's category is the first sort key (the
# easiest category first), then confident games (CONFIDENT_P), then the
# maps that lack the fewest medals (closest to their black border); TIERS
# and HARD_MAPS_FIRST order the games within that. Every bar still applies:
# a medal only becomes a candidate when its p clears it.
BLACK_BORDER_FIRST = True
# Map categories by ease: 3 beginner .. 0 expert.
CATEGORY_EASE = {"beginner": 3, "intermediate": 2, "advanced": 1, "expert": 0}
PHASES = {
    "H": "Hard standard medal on every open map (learned tracks first; "
         "unique Hard wins open the next map category)",
    "HS": "Hard sub-mode chains: Magic Only -> Double HP -> Half Cash, "
          "ABR -> Impoppable -> CHIMPS",
    "HF": "no Hard-family medal clears its threshold: highest-p Hard medal (p >= 0.7)",
    "B": "Hard blocked by missing upgrades: Medium/Easy games (p >= 0.7) that level "
         "the Hard roster's towers",
    "M": "Medium family medals (Medium, Military Only, Apopalypse, Reverse)",
    "E": "Easy family medals (Easy, Primary Only, Deflation)",
    "NONE": NOTHING_LEFT,   # rank_games found nothing playable: next_game is None
    # rank_games(below_bar=True) only: nothing clears a bar, the runner plays
    # the surest open medal rather than idling (owner's rule, 2026-11-03)
    "LAST": "last resort: no open medal clears its bar - the surest one is played rather than idling",
    # rank_games only: an achievement plan replaying a beaten map/mode (see
    # the module docstring); after the tiers above, before LAST
    "ACH": "achievement replay: no first-time medal clears its bar - an achievement plan "
           "on its beaten map/mode while the achievement is still in progress",
}

# ---------------------------------------------------------------------------
# Tower unlock priorities
# ---------------------------------------------------------------------------

TOWER_UNLOCK_PRIORITY: dict[str, list[str]] = {
    # L2-6 (all five primaries are unlocked by L6, order only matters briefly).
    #  boomerang: long range + placement tolerant; 0-0-2 Red Hot 'Rangs pops lead
    #    (Easy r28) and 3-0-2 Glaive Ricochet carries early games on its own.
    #  bomb: lead/ceramic/MOAB answer (0-3-2 MOAB Mauler) needed for Medium/Hard.
    #  tack: cheap, strong at track bends; 2-0-4 Overdrive is a solid carry.
    #  glue: support only (MOAB glue/corrosive) - matters from Hard onward.
    #  ice: needs precise placement and pairs badly with simple bot logic.
    "primary": ["boomerang", "bomb", "tack", "glue", "ice"],
    # L7-12.
    #  sniper: global range = zero placement risk; core of the Deflation farm
    #    (0-2-4) so its tower XP should start accruing as early as possible.
    #  heli: can sit anywhere and chases bloons (pursuit); Apache/Comanche carry.
    #  ace: also placement-free, strong 2-0-3/0-0-4 later.
    #  sub: needs water (map-restricted) but 2-0-4 is excellent where usable.
    #  mortar: needs a target point (more fragile), buccaneer: water only.
    "military": ["sniper", "heli", "ace", "sub", "mortar", "buccaneer"],
    # L15-17,19,20.
    #  alchemist: 4-2-0 Stronger Stimulant is the farm buffer - unlock first so
    #    it gains XP. ninja: cheap camo DPS (4-0-2). druid: Obyn synergy, the
    #    Dark Castle CHIMPS/XP route. wizard: 0-2-4 necro is placement tolerant.
    #  super: very strong but expensive; by L20 all five are unlocked anyway.
    "magic": ["alchemist", "ninja", "druid", "wizard", "super"],
    # L22-24,26. village 2-0-2 (farm discount + camo via radar) is in the farm,
    # farm gives income for Hard modes, spike for leak defence, engineer last.
    "support": ["village", "farm", "spike", "engineer"],
}

# ---------------------------------------------------------------------------
# Upgrade needs (what the strategy roster wants unlocked, in priority order)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Need:
    priority: int          # lower = earlier
    label: str
    tower: str
    crosspath: tuple[int, int, int]


STRATEGY_NEEDS: list[Need] = [
    Need(10, "early camo dart", "dart", (0, 0, 2)),
    Need(12, "lead-popping rangs", "boomerang", (0, 0, 2)),
    Need(14, "glaive ricochet carry", "boomerang", (3, 0, 2)),
    Need(16, "MOAB mauler", "bomb", (0, 3, 2)),
    Need(18, "crossbow dart", "dart", (0, 2, 3)),
    Need(20, "deflation farm: sniper full auto", "sniper", (0, 2, 4)),
    Need(21, "deflation farm: alchemist stimulant", "alchemist", (4, 2, 0)),
    Need(22, "deflation farm: village commerce", "village", (2, 0, 2)),
    Need(25, "tack overdrive", "tack", (2, 0, 4)),
    Need(26, "MOAB glue support", "glue", (0, 2, 3)),
    Need(28, "M.O.A.R. glaives", "boomerang", (4, 0, 2)),
    Need(30, "heli pursuit/apache", "heli", (4, 0, 2)),
    Need(31, "sniper maim MOAB", "sniper", (4, 0, 2)),
    Need(32, "ninja bloonjitsu", "ninja", (4, 0, 2)),
    Need(33, "druid of the jungle (Obyn)", "druid", (1, 3, 0)),
    Need(34, "wizard necromancer", "wizard", (0, 2, 4)),
    Need(36, "MOAB assassin", "bomb", (0, 4, 2)),
    Need(38, "banana marketplace", "farm", (2, 0, 3)),
    Need(40, "ace neva-miss", "ace", (2, 0, 3)),
    Need(41, "sub armor piercing", "sub", (2, 0, 4)),
    Need(42, "village MIB", "village", (2, 3, 0)),
    Need(44, "super dark knight", "super", (2, 0, 4)),
    Need(46, "spike MOAB SHREDR", "spike", (0, 3, 2)),
    Need(50, "tack overdrive T5", "tack", (2, 0, 5)),
    Need(52, "druid spirit of the forest", "druid", (0, 4, 0)),
    Need(54, "super sun temple", "super", (4, 0, 2)),
    Need(56, "alchemist permanent brew", "alchemist", (5, 2, 0)),
]

# Tower XP per (tier) - generic estimate; observed costs override.
# UNVERIFIED: real costs differ per tower/upgrade.
UPGRADE_XP_ESTIMATE = {1: 120, 2: 400, 3: 1_500, 4: 7_000, 5: 40_000}

# ---------------------------------------------------------------------------
# Monkey Knowledge priority
# ---------------------------------------------------------------------------

# Names follow community guides (tree/tier layout may have changed since;
# UNVERIFIED for v57 - runner should fuzzy-match on screen). MK does not apply
# in CHIMPS, so the list favours MM/XP gain and robustness in other modes.
MK_PRIORITY: list[tuple[str, str, str]] = [
    (MO_MONKEY_MONEY, "magic", "+10% MM from every win (not CHIMPS)"),
    ("More Cash", "primary", "+$200 starting cash: early-round safety for every strategy"),
    ("Monkey Education", "support", "+XP for monkeys and heroes"),
    ("Bonus Monkey!", "primary", "free Dart Monkey each game"),
    ("Mana Shield", "magic", "extra shield lives - forgiving for bot leaks (non-Impoppable)"),
    ("Big Bloon Sabotage", "military", "MOAB-class spawn with less HP: Hard/Double HP"),
    ("Self Taught Heroes", "heroes", "faster hero levelling"),
    ("Elite Military Training", "military", "XP for military towers (sniper farm)"),
    ("Ceramic Shock", "military", "sniper shots slow ceramics"),
    ("Hot Magic", "magic", "magic towers pop frozen bloons"),
    ("Speedy Brewing", "magic", "alchemist attack speed (farm)"),
    ("Military Conscription", "military", "cheaper military towers"),
    ("Advanced Logistics", "military", "cheaper military towers"),
    ("Flat Pack Buildings", "support", "cheaper villages/farms"),
    ("Veteran Monkey Training", "support", "all monkeys reload faster"),
    ("Better Sell Deals", "support", "better sell value (half cash / repositioning)"),
    ("Increased Lifespan", "primary", "primary projectile lifespan"),
    ("Extra Dart Pops", "primary", "+1 dart pierce"),
    ("Lingering Magic", "magic", "magic projectile lifespan"),
    ("Airforce Upgrades", "military", "ace/heli pierce"),
    ("Heroic Reach", "heroes", "hero range"),
    ("Quick Hands", "heroes", "hero attack speed"),
    ("Global Ability Cooldowns", "support", "ability cooldowns"),
]
# When a target is locked behind tree prerequisites, buy these cheap entry
# nodes in that tree first (tier-1 names per tree, UNVERIFIED for v57).
MK_TREE_ENTRY: dict[str, list[str]] = {
    "primary": ["Increased Lifespan", "Extra Dart Pops", "Fast Tack Attacks"],
    "military": ["Elite Military Training", "Airforce Upgrades", "Naval Upgrades"],
    "magic": ["Lingering Magic", "Super Range", "Magic Tricks"],
    "support": ["Flat Pack Buildings", "One More Spike"],
    "heroes": ["Heroic Reach", "More 'Splody", "Ability Discipline"],
    "powers": ["Bigger Camo Trap", "Just One More", "Cheaper Lakes"],
}

def hero_priority() -> list[str]:
    """Hero preference when a strategy does not name one: every hero best
    first on merit, land heroes before water ones, the fresh-account heroes
    after the ranked ones (towers.hero_fallback_order). It replaced the
    fixed list of the four free heroes (docs/tower_exclusions_audit.md
    item 1). towers is imported here, lazily, like elsewhere in this module."""
    from .towers import hero_fallback_order
    return list(hero_fallback_order())

# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

_TOWER_ALIASES = {
    "dart_monkey": "dart", "boomerang_monkey": "boomerang", "bomb_shooter": "bomb",
    "tack_shooter": "tack", "ice_monkey": "ice", "glue_gunner": "glue",
    "sniper_monkey": "sniper", "monkey_sub": "sub", "monkey_buccaneer": "buccaneer",
    "monkey_ace": "ace", "heli_pilot": "heli", "mortar_monkey": "mortar",
    "dartling_gunner": "dartling", "wizard_monkey": "wizard", "super_monkey": "super",
    "ninja_monkey": "ninja", "druid_monkey": "druid", "banana_farm": "farm",
    "spike_factory": "spike", "monkey_village": "village", "engineer_monkey": "engineer",
    # The Beast Handler's id is the game's (towers.TOWERS) "beast_handler":
    # it is what the Monkeys-menu sync writes to unlocked_towers and
    # unlocked_upgrades. It used to be canonicalised to "beast", which no
    # account file contains, so every build with a Beast Handler read
    # "tower beast locked" and was never planned.
    "beast": "beast_handler",
}


def canon_tower(name: str) -> str:
    n = name.strip().lower().replace(" ", "_").replace("-", "_")
    if n in TOWER_TO_CATEGORY:
        return n
    if n in _TOWER_ALIASES:
        return _TOWER_ALIASES[n]
    try:  # optional richer alias table from towers.py (written separately)
        from . import towers as _towers  # noqa: WPS433 - lazy on purpose
        aliases = getattr(_towers, "TOWER_ALIASES", None) or {}
        if n in aliases:
            return str(aliases[n])
    except Exception:  # towers.py missing or broken: not our problem here
        pass
    return n


@dataclass
class StrategySpec:
    id: str
    towers: dict[str, tuple[int, int, int]]          # required unlocked crosspaths
    modes: frozenset[str] = frozenset({"easy", "medium"})
    base_success: dict[str, float] = field(default_factory=dict)  # per mode, beginner map
    heroes: tuple[str, ...] = ()                     # preference order
    hero_required: bool = False
    maps: frozenset[str] | None = None               # allowlist
    excluded_maps: frozenset[str] = frozenset()
    # maps excluded in one mode only ({mode: maps}): the build stays a
    # candidate there in every other mode (YAML planner.excluded_by_mode)
    excluded_by_mode: dict[str, frozenset[str]] = field(default_factory=dict)
    categories: frozenset[str] | None = None         # allowed map categories
    # Tower XP split = cash invested per tower type; the runner passes the
    # YAML plan's cash (strategy.invested_cash). Default: an equal split.
    cost_share: dict[str, float] | None = None
    # The towers that do the plan's damage (placed with role "dps"): whether
    # they can reach a map's track decides how well the plan fits the map
    # (mapfit). Empty: not known, no map-fit adjustment.
    dps_kinds: tuple[str, ...] = ()
    # How many towers of each kind the plan places (runner.placed_counts):
    # a water build needs that much room on the map's water (mapfit "room").
    placed: dict[str, int] = field(default_factory=dict)
    minutes: dict[str, float] = field(default_factory=dict)  # per-mode runtime override
    notes: str = ""
    # Achievement strategies (strategies/achievements/*.yaml): the achievement
    # this plan earns. Planned only while that achievement is single-player,
    # incomplete and ``bot_ready`` is True (unknown readiness = not ready).
    achievement: str | None = None
    bot_ready: bool | None = None
    wins_needed: int | None = None
    # Generated solo XP builds (strategies/generated, one per tower) name the
    # tower they level up. They share one generator and one plan shape, so
    # the calibration treats them as one family (_Calibration.family).
    xp_target: str | None = None
    # When the build was last repaired (ISO time, `planner: revised:` in its
    # file): only games played after it count as its record (build_record).
    revised: str | None = None
    # An achievement plan built on a map's proven build (`extends:` in its
    # file, checked by strategy.extends_problems): that build's id. Such a
    # plan counts as the map's own build (is_own_map_build).
    extends: str | None = None

    @classmethod
    def from_any(cls, obj: Any) -> "StrategySpec":
        if isinstance(obj, StrategySpec):
            return obj
        get = (lambda k, d=None: obj.get(k, d)) if isinstance(obj, Mapping) else \
              (lambda k, d=None: getattr(obj, k, d))
        towers_raw = get("towers") or {}
        towers = {canon_tower(t): tuple(int(x) for x in cp) for t, cp in dict(towers_raw).items()}
        maps = get("maps")
        if not maps and get("map"):  # achievement yaml pins a single map
            maps = [get("map")]
        cats = get("categories")
        cons = get("constraints") or {}
        wins = get("wins_needed") or (cons.get("wins_needed") if isinstance(cons, Mapping) else None)
        ready = get("bot_ready")
        sid = str(get("id") or get("strategy_id") or get("name"))
        ach = get("achievement")
        if not ach and sid.startswith("ach_"):
            # achievement plan passed without its tag: never treat it as a
            # normal strategy (its constraints would be ignored) - unplannable
            ach = "?" + sid
        return cls(
            id=sid,
            towers=towers,
            modes=frozenset(get("modes") or ("easy", "medium")),
            base_success=dict(get("base_success") or {}),
            heroes=tuple(get("heroes") or ()),
            hero_required=bool(get("hero_required", False)),
            maps=frozenset(canonical_map(m) for m in maps) if maps else None,
            excluded_maps=frozenset(canonical_map(m) for m in (get("excluded_maps") or ())),
            excluded_by_mode={str(md): frozenset(canonical_map(m) for m in (ms or ()))
                              for md, ms in dict(get("excluded_by_mode") or {}).items()},
            categories=frozenset(cats) if cats else None,
            cost_share=dict(get("cost_share")) if get("cost_share") else None,
            dps_kinds=tuple(canon_tower(k) for k in (get("dps_kinds") or ())),
            placed={canon_tower(k): int(v) for k, v in dict(get("placed") or {}).items()},
            minutes=dict(get("minutes") or {}),
            notes=str(get("notes") or ""),
            achievement=str(ach) if ach else None,
            bot_ready=None if ready is None else bool(ready),
            wins_needed=int(wins) if wins else None,
            xp_target=str(get("xp_target")) if get("xp_target") else None,
            revised=str(get("revised")) if get("revised") else None,
            extends=str(get("extends")) if get("extends") else None,
        )

    def share(self) -> dict[str, float]:
        if self.cost_share:
            tot = sum(self.cost_share.values()) or 1.0
            return {t: v / tot for t, v in self.cost_share.items()}
        n = max(1, len(self.towers))
        return {t: 1.0 / n for t in self.towers}


def _S(id: str, towers: dict[str, tuple[int, int, int]], base: dict[str, float], **kw: Any) -> StrategySpec:
    return StrategySpec(id=id, towers=towers, modes=frozenset(base), base_success=base, **kw)


# Reference roster (what the strategy layer is expected to provide). Rates are
# priors on a *beginner* map; category/ease multipliers scale them down.
EXAMPLE_STRATEGIES: list[StrategySpec] = [
    _S("dart_quincy", {"dart": (0, 0, 0)},
       {"easy": 0.75, "primary_only": 0.70, "medium": 0.40, "hard": 0.12},
       heroes=("quincy",)),
    _S("dart_boomer", {"dart": (0, 0, 2), "boomerang": (3, 0, 2)},
       {"easy": 0.92, "primary_only": 0.90, "medium": 0.80, "reverse": 0.75,
        "hard": 0.50, "abr": 0.40, "deflation": 0.45},
       heroes=("quincy", "striker_jones", "gwendolin")),
    _S("primary_moab", {"dart": (0, 2, 3), "boomerang": (4, 0, 2), "bomb": (0, 3, 2),
                        "glue": (0, 2, 3)},
       {"easy": 0.97, "primary_only": 0.95, "deflation": 0.80, "medium": 0.92,
        "reverse": 0.90, "apopalypse": 0.65, "hard": 0.85, "abr": 0.75,
        "double_hp": 0.60, "half_cash": 0.55},
       heroes=("striker_jones", "gwendolin", "quincy")),
    _S("military_snipe_heli", {"sniper": (4, 0, 2), "heli": (4, 0, 2)},
       {"medium": 0.88, "military_only": 0.85, "apopalypse": 0.70, "reverse": 0.85,
        "hard": 0.75, "abr": 0.70, "double_hp": 0.55},
       heroes=("striker_jones", "obyn", "quincy")),
    _S("deflation_farm", {"sniper": (0, 2, 4), "alchemist": (4, 2, 0), "village": (2, 0, 2)},
       {"deflation": 0.97}, categories=frozenset({"expert", "advanced"}),
       heroes=("obyn", "gwendolin", "quincy"), minutes={"deflation": 5.0},
       cost_share={"sniper": 0.55, "alchemist": 0.2, "village": 0.25}),
    _S("magic_core", {"ninja": (4, 0, 2), "wizard": (0, 2, 4), "alchemist": (4, 2, 0),
                      "druid": (1, 3, 0)},
       {"hard": 0.88, "magic_only": 0.85, "double_hp": 0.75, "half_cash": 0.65,
        "abr": 0.80, "impoppable": 0.55, "medium": 0.92, "reverse": 0.9},
       heroes=("obyn", "gwendolin")),
    _S("late_game_chimps", {"ninja": (4, 0, 2), "alchemist": (4, 2, 0), "village": (2, 3, 0),
                            "super": (2, 0, 4), "sniper": (4, 0, 2), "glue": (0, 2, 3)},
       {"chimps": 0.88, "impoppable": 0.88, "half_cash": 0.80, "double_hp": 0.85,
        "hard": 0.92, "abr": 0.88},
       heroes=("obyn", "striker_jones")),
    _S("obyn_druid_dark_castle", {"druid": (1, 3, 0), "village": (2, 3, 0), "alchemist": (4, 2, 0)},
       {"chimps": 0.85, "impoppable": 0.9, "hard": 0.95},
       heroes=("obyn",), hero_required=True, maps=frozenset({"Dark Castle"})),
]

# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


@dataclass
class UpgradeStep:
    tower: str
    path: int          # 0..2
    tier: int          # 1..5
    est_cost: float
    affordable: bool
    reason: str


@dataclass
class MKPick:
    name: str
    tree: str
    reason: str


@dataclass
class GamePlan:
    map: str
    difficulty: str          # easy/medium/hard button
    mode: str                # mode button ("standard" for the base mode)
    mode_key: str            # account medal key (pass to record_result)
    strategy_id: str
    hero: str | None
    reason: str
    reasons: list[str]
    phase: str
    p_win: float
    expected_minutes: float
    expected_xp: float
    expected_mm: float
    score: float
    first_time: bool         # always True: beaten map/modes are never planned
    # the build and play code version the game is played on (retry.play_version),
    # set by the runner and written to logs/results.jsonl with the result
    version: str | None = None


# ---------------------------------------------------------------------------
# Tower / upgrade / MK choices
# ---------------------------------------------------------------------------


def choose_tower_unlock(category: str, account: AccountState,
                        options: Sequence[str] | None = None) -> tuple[str | None, list[str]]:
    """Pick the tower to unlock for a level-up choice in ``category``.

    ``options`` are the towers the game offers (OCR); if omitted all locked
    non-gift-box towers of the category are assumed available."""
    reasons: list[str] = []
    if options is None:
        options = [t for t in TOWER_CATEGORIES.get(category, [])
                   if t not in GIFT_BOX_TOWERS and t not in account.unlocked_towers]
    opts = [canon_tower(o) for o in options if canon_tower(o) not in account.unlocked_towers]
    if not opts:
        return None, [f"no locked {category} tower offered"]
    prio = TOWER_UNLOCK_PRIORITY.get(category, [])
    for t in prio:
        if t in opts:
            rank = prio.index(t) + 1
            reasons.append(f"{category} pick #{rank} in priority {prio}: {t}")
            needs = [n.label for n in STRATEGY_NEEDS if n.tower == t]
            if needs:
                reasons.append(f"{t} feeds strategy needs: {', '.join(needs[:3])}")
            return t, reasons
    # unknown/new tower (e.g. one added after this list was written)
    pick = sorted(opts)[0]
    reasons.append(f"no priority entry for offered {opts}; taking {pick}")
    return pick, reasons


def _upgrade_cost(account: AccountState, tower: str, path: int, tier: int) -> float:
    obs = account.observed_upgrade_costs.get(tower, {}).get(f"{path}-{tier}")
    return float(obs) if obs is not None else float(UPGRADE_XP_ESTIMATE[tier])


def _unmet_needs(account: AccountState) -> list[Need]:
    out = []
    for n in STRATEGY_NEEDS:
        ups = account.upgrades(n.tower)
        if any(ups[i] < n.crosspath[i] for i in range(3)):
            out.append(n)
    return out


def choose_upgrade_unlocks(account: AccountState, tower_xp: Mapping[str, float] | None = None
                           ) -> tuple[list[UpgradeStep], list[str]]:
    """Ordered upgrade unlocks still wanted by STRATEGY_NEEDS (unlocked towers
    only). Steps are path-sequential (tier n needs tier n-1). ``affordable`` is
    computed by spending each tower's XP in list order."""
    txp = dict(account.tower_xp if tower_xp is None else tower_xp)
    reasons: list[str] = []
    steps: list[UpgradeStep] = []
    planned: dict[str, list[int]] = {}
    for need in sorted(STRATEGY_NEEDS, key=lambda n: n.priority):
        t = need.tower
        if t not in account.unlocked_towers:
            continue
        cur = planned.setdefault(t, account.upgrades(t))
        for path in range(3):
            for tier in range(cur[path] + 1, need.crosspath[path] + 1):
                cost = _upgrade_cost(account, t, path, tier)
                afford = txp.get(t, 0.0) >= cost
                if afford:
                    txp[t] = txp.get(t, 0.0) - cost
                steps.append(UpgradeStep(t, path, tier, cost, afford,
                                         f"needed for '{need.label}' ({t} "
                                         f"{'-'.join(map(str, need.crosspath))})"))
                cur[path] = tier
    n_aff = sum(s.affordable for s in steps)
    reasons.append(f"{len(steps)} upgrade unlocks wanted, {n_aff} affordable now")
    if steps:
        s = steps[0]
        reasons.append(f"top: {s.tower} path{s.path + 1} tier{s.tier} - {s.reason}")
    return steps, reasons


def choose_mk(account: AccountState) -> tuple[list[MKPick], list[str]]:
    """Remaining MK targets in priority order (runner buys the first one that is
    purchasable; if blocked by prerequisites it buys MK_TREE_ENTRY nodes of
    that tree first)."""
    have = set(account.mk_unlocked)
    picks = [MKPick(n, tree, why) for n, tree, why in MK_PRIORITY if n not in have]
    reasons = [f"{account.mk_points} MK point(s) available, {len(picks)} targets left"]
    if picks:
        reasons.append(f"next MK target: {picks[0].name} ({picks[0].tree}) - {picks[0].reason}")
        entry = [e for e in MK_TREE_ENTRY.get(picks[0].tree, []) if e not in have]
        if entry:
            reasons.append(f"if locked, path via {picks[0].tree} entry nodes {entry}")
    return picks, reasons


# ---------------------------------------------------------------------------
# Value model
# ---------------------------------------------------------------------------


def game_xp(mode: str, category: str, *, fail_frac: float | None = None) -> float:
    mi = MODES[mode]
    end = mi.end_round
    if fail_frac is not None:
        end = mi.start_round + int((mi.end_round - mi.start_round) * fail_frac)
    return rounds_xp(mi.start_round, end) * CATEGORY_XP_MULT[category]


def estimate_mm(account: AccountState, map_name: str, mode: str) -> tuple[float, bool, str]:
    """(MM for a win, first_time, source). The planner only asks about
    first-time medals; the replay figure documents why it never replays."""
    first = not account.has_medal(map_name, mode)
    obs = account.map_stats.get(map_name, {}).get("observed_rewards", {}).get(mode, {})
    slot = "first" if first else "repeat"
    if slot in obs:
        return float(obs[slot]), first, "observed"
    cat = account.map_category(map_name)
    base = MM_FIRST_BASE[MODES[mode].reward_tier] * MM_CATEGORY_MULT[cat]
    mm = base if first else base * MM_REPEAT_FRAC
    if MO_MONKEY_MONEY in account.mk_unlocked and mode != "chimps":
        mm *= 1 + MO_MONKEY_MONEY_BONUS
    return mm, first, "estimate"


def _strategy_available(s: StrategySpec, account: AccountState) -> tuple[bool, str]:
    """Playable at all: every tower and a required hero unlocked. Missing
    upgrade tiers do not block (the executor plays what it can, and the game
    is how those towers earn the XP for their upgrades); they lower p via
    :func:`strategy_readiness` instead."""
    for t in s.towers:
        if t not in account.unlocked_towers:
            return False, f"tower {t} locked"
    if s.hero_required and s.heroes and not any(h in account.unlocked_heroes for h in s.heroes):
        return False, f"needs hero {s.heroes}"
    return True, "ok"


def build_fraction(s: StrategySpec, account: AccountState) -> float:
    """Share of the strategy's upgrade build (weighted by tier XP cost) that is
    unlocked: 1.0 = everything the strategy wants is available."""
    need = have = 0.0
    for t, cp in s.towers.items():
        ups = account.upgrades(t)
        for path in range(3):
            for tier in range(1, cp[path] + 1):
                w = UPGRADE_XP_ESTIMATE[tier]
                need += w
                if ups[path] >= tier:
                    have += w
    return 1.0 if need <= 0 else have / need


def strategy_readiness(s: StrategySpec, account: AccountState, mode: str) -> float:
    """Win-rate multiplier for missing upgrades (1.0 when the build is complete)."""
    floor = READINESS_FLOOR[MODES[mode].group]
    return floor + (1.0 - floor) * build_fraction(s, account)


def _strategy_fits(s: StrategySpec, map_name: str, category: str, mode: str) -> bool:
    if mode not in s.modes:
        return False
    if s.maps is not None and map_name not in s.maps:
        return False
    if map_name in s.excluded_maps or map_name in s.excluded_by_mode.get(mode, ()):
        return False
    if s.categories is not None and category not in s.categories:
        return False
    restr = MODES[mode].restriction
    if restr and any(TOWER_TO_CATEGORY.get(t) != restr for t in s.towers):
        return False
    if _water_towers_have_no_spot(s, map_name):
        return False
    if _land_towers_have_no_spot(s, map_name):
        return False
    if s.maps is None and _towers_freeze(map_name):
        return False
    return True


def _towers_freeze(map_name: str) -> bool:
    """Does the map freeze towers in turn (dps_model.TOWER_FREEZE: Glacial
    Trail)? Only a build written for the map fits it then.

    A general build buys towers without timing them around the ice, so the
    defence freezes together. On Glacial Trail general builds won 1 game of
    11 (results.jsonl to 2026-11-12) and the map's own builds 4 of 9; once
    glacialtrail_medium had lost Reverse three times the planner fell back
    to military_heli_sniper, which lost round 25 in 2.5 minutes (2026-11-11
    23:34, loss case 20261111_233448) with both its rounds rated at the
    floor."""
    try:
        from .dps_model import tower_uptime
        return tower_uptime(map_name) < 1.0
    except Exception:
        return False


# A build whose towers stand nowhere on a map for at least this share of its
# cost (StrategySpec.share) cannot be built there: the given-up steps take
# most of the defence with them, and what is left was never meant to hold
# alone (snipers without the village that gives them camo, say).
NO_SPOT_SHARE_MAX = 0.25
# Map mechanics (mapgeom, data/map_fit.json "mechanics") whose ground
# carries towers around: Geared's gears, Sanctuary's platforms.
MOVING_GROUND = frozenset({"rotating_area", "moving_platform"})


def _land_towers_have_no_spot(s: StrategySpec, map_name: str) -> bool:
    """True when the build's towers that reach no track at all on this map
    (map-fit 0.0 from both ends, so not one legal cell reaches the bloons)
    carry NO_SPOT_SHARE_MAX or more of its cost.

    map_fit_factor only weighs the damage towers and only scales p down, so
    a mixed build looked half-buildable on Geared: hard_ninja_alch_sniper
    (fit 0.47 from its snipers) was the last-resort pick for Medium at
    p=0.37 (2026-11-05, loss case 20261105_192400). Every tower that is not
    global range keeps off Geared's turning gears, so the dart opener, all
    four ninjas, the alchemist and the hero were given up within a second
    and one sniper lost round 18 with 104 lives. double_hp_sniper_sun had
    lost Geared ABR the same way (round 27). Global-range builds
    (military_heli_sniper, geared_medium) still fit, so Geared stays open.

    Buffers (village, alchemist) are left out: their value is the towers
    around them, not the track, and a fit of 0.0 does not tell whether they
    have ground to stand on (Flooded Valley has 2,816 legal village cells,
    none in a village's range of the track). Water towers have their own
    gate (_water_towers_have_no_spot).

    On maps with moving ground (MOVING_GROUND) losing NO_SPOT_SHARE_MAX of
    the cost is enough. There the bot's own placement rule keeps every
    short-range tower off the moving parts, so reinforce buys cannot make
    up for the lost towers with other land kinds either. Elsewhere they
    can: High Finance Double HP was won at 12:40 the same day with both of
    double_hp_sniper_sun's supers given up.

    Elsewhere a build is gated only when NONE of its towers reaches the
    track: then nothing of it stands, and the reinforce buys come from the
    same unreachable kinds. Flooded Valley Primary Only (2026-11-10, lost at
    10:08:57) played primary_core at p=0.02 as a last resort:
    the dam hides the river track from all land, map-fit is 0.0 for tack,
    dart, bomb, boomerang and glue, the tack, dart and bomb steps were given
    up within seconds, two boomerangs and a glue on the far bank leaked 200
    lives by round 11. Builds with a tower that does reach (solo_ice, ice
    fit 0.59) stay open there."""
    from .mapfit import load
    from .strategy import Executor
    from .towers import TOWERS
    entry = load().get(map_name) or {}
    moving = bool(set(entry.get("mechanics") or ()) & MOVING_GROUND)
    fits = entry.get("towers") or {}
    lost = counted = 0.0      # cost share unreachable / cost share weighed
    for kind, share in s.share().items():
        if kind in Executor.BUFFERS or kind not in TOWERS:
            continue          # buffers (see above) and the hero
        counted += share
        if TOWERS[kind].get("placement") == "water":
            continue          # weighed (a reachable sub keeps the build), gated elsewhere
        fit = fits.get(kind)
        if fit and not fit.get("early", 1.0) and not fit.get("late", 1.0):
            lost += share
    if moving:
        return lost >= NO_SPOT_SHARE_MAX
    # every land tower of the build is unreachable (a tiny epsilon for float sums)
    return counted > 0 and lost >= counted - 1e-9


def _water_towers_have_no_spot(s: StrategySpec, map_name: str) -> bool:
    """True when one of the build's water-only towers (sub, buccaneer) has
    nowhere to stand on this map: the map-fit table (mapfit.py, from the
    game's own geometry) gives it 0.0 from both ends of the track, so not
    one legal cell reaches the bloons. Such a build is not merely a poor fit
    (map_fit_factor would only scale its chance down) - it cannot be built.
    Sanctuary Medium (2026-11-05, loss case 20261105_031041) played the
    four-sub military_sub_sniper_water at p=0.49: the fountain basin is too
    small for a sub's footprint, all ten sub steps were given up at once and
    the snipers alone lost round 53 with $11-33k idle.

    Also true when the water holds fewer towers of the kind than the plan
    places (the table's "room" against StrategySpec.placed): Castle Revenge
    Impoppable (2026-11-05, loss case 20261105_063635) played the two-sub
    chimps_sub_druid_water on a moat with room for one sub - the second sub
    and its upgrades were given up, the plan went on with one 2-0-4 sub and
    lost round 33 two minutes into the game. Maps the table does not know,
    and tables measured before "room" was recorded, keep the benefit of
    the doubt."""
    from .mapfit import WATER_ROOM_MAX, load
    from .towers import TOWERS
    fits = (load().get(map_name) or {}).get("towers") or {}
    for kind in s.towers:
        if TOWERS.get(kind, {}).get("placement") != "water":
            continue
        fit = fits.get(kind)
        if not fit:
            continue
        if not fit.get("early", 1.0) and not fit.get("late", 1.0):
            return True
        room = fit.get("room")
        # mapfit counts room only up to WATER_ROOM_MAX: a room at the cap is
        # "that many or more", not a limit. Flooded Valley's river holds far
        # more than 8 buccaneers (floodedvalley_medium won Medium with 13 on
        # it), yet its 13-boat ABR build was dropped here as "no room".
        if room is not None and room < WATER_ROOM_MAX and s.placed.get(kind, 0) > room:
            return True
    return False


def _pick_hero(s: StrategySpec, account: AccountState) -> str | None:
    for h in list(s.heroes) + hero_priority():
        if h in account.unlocked_heroes:
            return h
    return None


def is_own_map_build(s: StrategySpec, map_name: str) -> bool:
    """True for a build researched for this one map (strategies/maps,
    strategies/optimized): its allowlist is exactly this map. A general
    build with a long map allowlist (e.g. a water build for 24 maps) is not,
    nor is an achievement plan, whose single pinned map is where the
    achievement is earned rather than where the build was proven - unless
    the plan `extends` that map's proven build (its plan opens with the
    proven plan, checked by strategy.extends_problems, and only surplus cash
    buys the achievement's extra steps: ach_axis_of_havoc on Candy Falls)."""
    return (s.maps is not None and len(s.maps) == 1 and map_name in s.maps
            and (not s.achievement or bool(s.extends)))


def _prior(s: StrategySpec, map_name: str, category: str, mode: str) -> float:
    """Declared success rate scaled by map difficulty (complete build)."""
    base = s.base_success.get(mode, 0.0)
    w = MODE_MAP_WEIGHT.get(mode, MODE_GROUP_MAP_WEIGHT[MODES[mode].group])
    if is_own_map_build(s, map_name):
        # a map's own researched build (strategies/maps): its declared rate
        # is already about THIS map, so its difficulty is not counted twice
        w *= OWN_MAP_WEIGHT
    cat_f = max(0.05, 1.0 - (1.0 - CATEGORY_SUCCESS[category]) * w)
    ease_f = max(0.05, 1.0 + (MAP_EASE.get(map_name, 1.0) - 1.0) * w)
    return min(0.98, max(0.01, base * cat_f * ease_f))


# Double Cash (boosts.py) pays every pop twice. Hard-family games are lost
# when the defence cannot be afforded in time - and map difficulty mostly
# acts through that - so with twice the money the chance of LOSING is
# multiplied by this factor. An estimate: the per-strategy calibration and the
# win/loss record correct it as games are played. First set to 0.35 after
# two clean Hard wins; the next hour lost 6 of 7 Hard games rated 0.85-0.92
# (bad placement and unspent cash, not money), so it is 0.6 until the
# record shows better.
DOUBLE_CASH_LOSS_FACTOR = 0.6

# Fast Track starts a Hard-family game at round ~22 with the cash of the
# skipped rounds - halved in a half-cash mode. Sulfur Springs Half Cash
# (2026-11-04) began round 22 with $4,420 against zebras, purples and camo;
# the damage model rated the opening 0.06 and the game was lost at round 27
# with all 100 lives. In Half Cash the early rounds are where the money is
# built up, and Fast Track skips them, so the win chance there is scaled by
# this factor (the half-cash record so far: 1 win, 3 losses).
FAST_TRACK_HALF_CASH_FACTOR = 0.5

# Fast Track also hands the executor every skipped round at once: a plan
# written for a round-1 start is bought in one go at round 22 and the first
# rounds come dense and mixed - in ABR densest of all. Up to 2026-11-05, 11 of
# ABR's 26 losses fell in rounds 22-30 (Hard 4 of 13, every other Hard-family
# mode 0 or 1): Dark Dungeons, Bloody Puddles, Infernal, Muddy Puddles, each
# rated 0.06 before Play was pressed (backlog 42). How often a mode's Fast
# Track opening is survived is read from the account's game history and scales
# the prior of every build in that mode - above all the untested ones a
# last-resort pick reaches for; a build with games of its own in the mode is
# corrected back by the calibration (_Calibration measures against this
# prior). The factor fades by itself as the openings go better.
FAST_TRACK_OPENING_ROUNDS = 9          # rounds from the start that count as the opening
FAST_TRACK_OPENING_PRIOR_GAMES = 6.0   # pseudo-games survived: a thin record moves p little

# {id(account): ((history length, last entry's time), {mode: (games, opening losses)})}
_OPENING_RECORD_MEMO: dict[int, tuple[tuple[int, Any], dict[str, tuple[int, int]]]] = {}


def _fast_track_opening_record(account: AccountState) -> dict[str, tuple[int, int]]:
    """{mode: (games played, games lost inside the Fast Track opening)} from
    the account's game history (AccountState.history keeps the round each
    game ended at). Computed once per history state: rank_games asks for
    every candidate, and prior_win_probability is also behind the calibration.
    The history does not say whether a game ran with Fast Track on; the
    boost has been on for every game of the main account."""
    from .boosts import fast_track_start
    hist = getattr(account, "history", None) or []
    stamp = (len(hist), hist[-1].get("t") if hist else None)
    memo = _OPENING_RECORD_MEMO.get(id(account))
    if memo is not None and memo[0] == stamp:
        return memo[1]
    starts: dict[str, int | None] = {}
    table: dict[str, tuple[int, int]] = {}
    for h in hist:
        mode = h.get("mode")
        if mode not in MODES:
            continue
        if mode not in starts:
            starts[mode] = fast_track_start(mode)
        start = starts[mode]
        if start is None:
            continue
        rnd = h.get("round")
        lost_early = (not h.get("won") and rnd is not None
                      and int(rnd) < start + FAST_TRACK_OPENING_ROUNDS)
        games, lost = table.get(mode, (0, 0))
        table[mode] = (games + 1, lost + int(lost_early))
    _OPENING_RECORD_MEMO[id(account)] = (stamp, table)
    return table


def fast_track_opening_factor(account: AccountState, mode: str) -> float:
    """The share of the account's games in ``mode`` that got past the Fast
    Track opening (FAST_TRACK_OPENING_ROUNDS rounds from the Fast Track start),
    shrunk towards 1 by FAST_TRACK_OPENING_PRIOR_GAMES survived pseudo-games;
    1.0 when the account has no Fast Track or the mode has no such opening."""
    from .boosts import fast_track_start
    boosts = getattr(account, "boosts", {}) or {}
    if not boosts.get("fast_track") or fast_track_start(mode) is None:
        return 1.0
    games, lost = _fast_track_opening_record(account).get(mode, (0, 0))
    k = FAST_TRACK_OPENING_PRIOR_GAMES
    return (games - lost + k) / (games + k)


# A build's first game in a one-life mode (CHIMPS) is its riskiest: its
# declared rate comes from offline replays of the damage model, and one
# leaked bloon ends the game. Up to 2026-11-05 the account's CHIMPS builds
# won 1 of their 5 first games (Alpine Run, Frozen Over, Carved and Winter
# Park lost, Park Path won), each priced at p 0.82-0.85 untested - the model
# rated Winter Park's opening round 2.8 with a lone buccaneer, and a red got
# through. So an untested build in such a mode has its prior scaled by how
# the account's builds did in their first game there, shrunk towards 1 by
# FIRST_GAME_PRIOR_GAMES won pseudo-games. A build with a game of its own in
# the mode is judged by its record and the calibration instead (factor 1),
# and the factor rises by itself as first games are won.
FIRST_GAME_PRIOR_GAMES = 4.0

# {id(account): ((history length, last entry's time),
#                ({mode: (first games, first-game wins)}, {(strategy, mode) played}))}
_FIRST_GAME_MEMO: dict[int, tuple[tuple[int, Any], tuple[dict[str, tuple[int, int]], set]]] = {}


def _first_game_record(account: AccountState) -> tuple[dict[str, tuple[int, int]], set]:
    """({mode: (first games, of them won)}, {(strategy, mode) with a game})
    from the account's game history, oldest game first. Computed once per
    history state, like _fast_track_opening_record."""
    hist = getattr(account, "history", None) or []
    stamp = (len(hist), hist[-1].get("t") if hist else None)
    memo = _FIRST_GAME_MEMO.get(id(account))
    if memo is not None and memo[0] == stamp:
        return memo[1]
    played: set = set()
    table: dict[str, tuple[int, int]] = {}
    for h in hist:
        key = (h.get("strategy"), h.get("mode"))
        if None in key or key in played:
            continue                      # only each build's first game in a mode counts
        played.add(key)
        games, won = table.get(key[1], (0, 0))
        table[key[1]] = (games + 1, won + int(bool(h.get("won"))))
    _FIRST_GAME_MEMO[id(account)] = (stamp, (table, played))
    return table, played


# The map category whose games with the map's own build the owner puts first
# (2026-11-05 15:30, "CHIMPS first"; every open medal there since 2026-11-06):
# ahead of safe mode's confident games (runner.beginner_before_safe_mode),
# and not scaled by first_game_factor or the Fast Track doubt.
CHIMPS_FIRST_CATEGORY = "beginner"


def owner_first_build(account: AccountState, s: StrategySpec, map_name: str) -> bool:
    """True for a game on a CHIMPS_FIRST_CATEGORY map with a build made for
    that map (strategies/maps): its gate (base_success) comes from offline
    replays on the account's own opening - Fast Track's start included - with
    the map's refused spots and drifted spots, so the planner's general doubts
    about untested one-life builds (first_game_factor) and Fast Track
    openings (FAST_TRACK_HALF_CASH_FACTOR, fast_track_opening_factor), which
    were measured on general builds, are not applied to it again.

    The owner chose to play these first, knowing a first game is a gamble
    (CHIMPS 2026-11-05: 2 of 5 won). A loss benches the map for a while and
    costs no Monkey Money; a win moves a Beginner black border, the owner's
    first goal. Their own gate still has to clear the mode's bar: on
    2026-11-06 the Beginner Half Cash map builds passed every replay at 0.85
    and were halved to 0.45 by the Fast Track doubt alone."""
    return (account.map_category(map_name) == CHIMPS_FIRST_CATEGORY
            and is_own_map_build(s, map_name))


def first_game_factor(account: AccountState, s: StrategySpec, mode: str) -> float:
    """How far to trust an untested build in a one-life mode: the share of
    the account's first games won in ``mode``, shrunk towards 1 by
    FIRST_GAME_PRIOR_GAMES; 1.0 for modes with lives to spare and for builds
    that have played the mode already."""
    from .strategy import MODE_RULES
    if not MODE_RULES.get(mode, {}).get("one_life"):
        return 1.0
    table, played = _first_game_record(account)
    if (s.id, mode) in played:
        return 1.0
    games, won = table.get(mode, (0, 0))
    k = FIRST_GAME_PRIOR_GAMES
    return (won + k) / (games + k)


# Map fit (mapfit.py): the share of the early track that the plan's damage
# towers can reach from cells where they may stand. At FULL_FIT or more the
# plan fits; below it the win chance shrinks in proportion, down to
# MIN_FIT_FACTOR. Money does not help a plan whose towers cannot reach the
# bloons, so this applies after Double Cash. (Luminous Cove Hard with a land
# plan - ninjas 0.33, super monkeys 0.09 - was rated 0.86 and lost.)
FULL_FIT = 0.6
MIN_FIT_FACTOR = 0.3


@functools.lru_cache(maxsize=None)
def has_cycling_panes(map_name: str) -> bool:
    """Does the map have ground that opens one round in turn (Covered
    Garden's glass panes, mapgeom.dynamics().panes)?"""
    from . import mapgeom
    try:
        geom = mapgeom.load(map_name)
        return bool(geom and mapgeom.dynamics(geom).panes)
    except Exception:   # a map-file problem must never stop planning
        return False


def map_fit_factor(s: StrategySpec, map_name: str, mode: str) -> float:
    """1.0 when the plan's damage towers reach enough of the track (or when
    that is not measured), less when they do not.

    The fit table (mapfit) measures ground open all game. On a map with
    cycling panes a map's own build stands on garden ground in its pane's
    round (Executor._pane_shut; its spots are checked for that round and its
    damage is replayed with the pane timing), so the table says nothing about
    it: coveredgarden_medium's mermonkeys and skywardens under the panes
    measured 0.35 there."""
    if is_own_map_build(s, map_name) and has_cycling_panes(map_name):
        return 1.0
    from .mapfit import strategy_fit
    fit = strategy_fit(map_name, s.dps_kinds, reverse=(mode == "reverse"), weights=s.cost_share,
                       last_round=MODES[mode].end_round)
    if fit is None:
        return 1.0
    return min(1.0, max(MIN_FIT_FACTOR, fit / FULL_FIT))


def prior_win_probability(account: AccountState, s: StrategySpec, map_name: str, mode: str,
                          map_losses: bool = True) -> float:
    """Prior p before any record/calibration: declared rate x map x readiness,
    then the account's Double Cash (when it pays in this mode), then how well
    the plan's towers can reach this map's track.

    map_losses=False leaves out the doubt a general build gets from the
    losses on record for this map and mode (MAP_LOSS_FACTOR). _Calibration
    measures a build's wins against this prior, and the losses it measures
    must not first lower what it expects (see _Calibration)."""
    from .boosts import double_cash_applies
    from .strategy import MODE_RULES
    boosts = getattr(account, "boosts", {}) or {}
    p = _prior(s, map_name, account.map_category(map_name), mode)
    p *= strategy_readiness(s, account, mode)
    if double_cash_applies(boosts, mode):
        p = 1.0 - (1.0 - p) * DOUBLE_CASH_LOSS_FACTOR
    owner_first = owner_first_build(account, s, map_name)
    if boosts.get("fast_track") and not owner_first:
        # the hand-set Half Cash doubt or the mode's own opening record,
        # whichever doubts the Fast Track start more
        hand = FAST_TRACK_HALF_CASH_FACTOR if MODE_RULES.get(mode, {}).get("half_cash") else 1.0
        p *= min(hand, fast_track_opening_factor(account, mode))
    # an untested build in a one-life mode, by how first games went there -
    # except the Beginner map builds the owner put first
    if not owner_first:
        p *= first_game_factor(account, s, mode)
    p *= map_fit_factor(s, map_name, mode)
    # the bot could not build its defence on this map before (any mode, any
    # build): every mode there is doubted like a lost one until a win
    if trouble_applies(s, map_name):
        trouble = getattr(account, "placement_trouble", {}).get(canonical_map(map_name), 0)
        p *= max(MAP_LOSS_FLOOR, MAP_LOSS_FACTOR ** trouble)
    if s.maps is None and map_losses:
        # a general build answers for the map's record too: Last Resort Hard
        # was lost by three general builds in turn, each of them rated 0.8-0.9
        # untested there because only its own record counted
        lost = map_mode_losses(account).get((canonical_map(map_name), mode), 0)
        p *= map_loss_factor(mode, lost)
    p = no_income_cap(p, s, mode)
    p = ceiling_cap(p, map_name, mode, account)
    return min(0.98, max(0.01, p))


def trouble_applies(s: StrategySpec, map_name: str) -> bool:
    """Does the map's placement trouble (AccountState.placement_trouble)
    doubt build ``s`` there?

    Not for the map's own build (is_own_map_build) on ground that holds
    still: its spots are exact and checked offline against the map's
    geometry and the refusals the live game taught the bot
    (tests/test_map_hints_offline.py), and its own losses already count
    through its record and the calibration. The trouble was mostly earned
    by general builds picking spots by role: Peninsula Deflation's own build
    (prior 0.81) sat at p=0.40 behind two such counts, one from an
    Apopalypse ninja that found no spot at all (2026-11-06).

    On moving ground (Geared's gears, Sanctuary's platforms) the learned
    refusals mean little - a cell refused in one round is ground in
    another - so there it doubts every build."""
    if not is_own_map_build(s, map_name):
        return True
    from .mapfit import load
    mechanics = set((load().get(canonical_map(map_name)) or {}).get("mechanics") or ())
    return bool(mechanics & MOVING_GROUND)


def no_income_cap(p: float, s: StrategySpec, mode: str) -> float:
    """Cap a general build's ``p`` at NO_INCOME_GENERAL_CAP in modes with no
    income: nothing can be fixed after Play, so a general build is only as
    sure as its record in such modes, not as the map's best build.
    Map-specific builds (``s.maps`` set) keep their own number."""
    if s.maps is None and _no_income(mode):
        return min(p, NO_INCOME_GENERAL_CAP)
    return p


def ceiling_cap(p: float, map_name: str, mode: str, account: AccountState | None = None) -> float:
    """Cap ``p`` for a map/mode where no build the map research found holds.

    The cap is CEILING_P_CAP scaled by how far the ceiling falls short of
    CEILING_PLAYABLE, so among such games (played only as a last resort) the
    nearly-holding ones come first: Mesa Primary Only (ceiling 0.8) before
    Last Resort Primary Only (0.09) before Muddy Puddles Deflation (0.06).
    Only a win on record raises the posterior above it (win_probability).

    With ``account`` the cap is measured instead of assumed: the account's
    record in games under a ceiling of the same band and life class
    (:func:`ceiling_band_cap`), shrunk towards that formula."""
    ceiling = model_ceiling(map_name, mode)
    if ceiling is None or ceiling >= CEILING_PLAYABLE:
        return p
    if account is not None:
        return min(p, ceiling_band_cap(account, ceiling, mode))
    return min(p, _formula_ceiling_cap(ceiling))


def _formula_ceiling_cap(ceiling: float) -> float:
    """The assumed cap for a ceiling under CEILING_PLAYABLE (ceiling_cap)."""
    return CEILING_P_CAP * max(0.0, ceiling) / CEILING_PLAYABLE


# The measured ceiling cap (ceiling_band_cap) pools the account's games by
# the model ceiling of their map/mode in bands under CEILING_PLAYABLE: under
# HOPELESS_CEILING, then from there and from each of these edges up.
CEILING_BAND_EDGES = (0.5, 1.0)
# pseudo-games of the formula cap (_formula_ceiling_cap) in each band's record
CEILING_BAND_PRIOR_GAMES = 4.0


def _ceiling_band(ceiling: float) -> int:
    """The band holding ``ceiling``: 0 under HOPELESS_CEILING, then one more
    for it and for each CEILING_BAND_EDGES edge the ceiling reaches."""
    return sum(ceiling >= lo for lo in (HOPELESS_CEILING, *CEILING_BAND_EDGES))


def _one_life(mode: str) -> bool:
    from .strategy import MODE_RULES
    return bool(MODE_RULES.get(mode, {}).get("one_life"))


def _ceiling_band_record(account: AccountState) -> dict[tuple[bool, int], tuple[int, int]]:
    """{(one-life mode, band): (games, wins)} over the account's game history
    on map/modes whose model ceiling is under CEILING_PLAYABLE, rebuilt when
    a game was added."""
    history = [h for h in getattr(account, "history", None) or [] if isinstance(h, Mapping)]
    key = (len(history), str(history[-1].get("t")) if history else "")
    cached = getattr(account, "_ceiling_band_record", None)
    if cached is not None and cached[0] == key:
        return cached[1]
    out: dict[tuple[bool, int], list[int]] = {}
    for h in history:
        mode = h.get("mode")
        if mode not in MODES or not h.get("map"):
            continue
        ceiling = model_ceiling(str(h["map"]), mode)
        if ceiling is None or ceiling >= CEILING_PLAYABLE:
            continue
        rec = out.setdefault((_one_life(mode), _ceiling_band(ceiling)), [0, 0])
        rec[0] += 1
        rec[1] += bool(h.get("won"))
    record = {k: (g, w) for k, (g, w) in out.items()}
    try:
        account._ceiling_band_record = (key, record)
    except AttributeError:
        pass
    return record


def ceiling_band_cap(account: AccountState, ceiling: float, mode: str) -> float:
    """The cap for a game under model ceiling ``ceiling`` (< CEILING_PLAYABLE),
    measured on the account's own games in the same band and life class.

    The formula cap (_formula_ceiling_cap) was a guess, and the record
    showed it far too low where a leak only costs lives: up to 2026-11-11,
    multi-life games under a ceiling of 0.5-1.5 were won 39 times in 70
    (56%, as often as games under no ceiling at all, 60%) while rated 0.2-0.3;
    in one-life modes a ceiling under 0.2 was won once in 43 games. So the
    band's record (games, wins) is shrunk towards the formula cap of this
    ceiling with CEILING_BAND_PRIOR_GAMES pseudo-games; a band with no games
    keeps the formula, and within a band a higher ceiling still ranks first."""
    games, wins = _ceiling_band_record(account).get((_one_life(mode), _ceiling_band(ceiling)), (0, 0))
    k = CEILING_BAND_PRIOR_GAMES
    return (wins + k * _formula_ceiling_cap(ceiling)) / (games + k)


# Every loss on a (map, mode), by any strategy, scales the prior of the
# general builds there by MAP_LOSS_FACTOR (two losses: 0.49), down to
# MAP_LOSS_FLOOR. Map-specific builds keep only their own record.
# Placement trouble on a map (AccountState.placement_trouble) scales every
# build in every mode there the same way: one event takes p=0.98 to 0.69,
# under the safe-mode bar (0.85).
MAP_LOSS_FACTOR = 0.7
MAP_LOSS_FLOOR = 0.3

# ... but in a mode with lives to spare only the first loss says that much.
# Up to 2026-11-11 (logs/results.jsonl, first-time medals only), multi-life
# map/modes were won 75% of the time at the first try, 50% after one loss,
# then 45%, 52% and 33% after two, three and four or more: the first loss
# halved the chance like MAP_LOSS_FACTOR says, the later ones barely moved
# it, while 0.7^n went on to 0.49, 0.34 and 0.30. Each loss after the first
# counts this factor there instead (0.7 x 0.9^(n-1): 0.63, 0.57, 0.51 of the
# first-try chance). One-life modes keep 0.7^n, which their record matches
# (35%, 23%, 30%, then 1 win in 23 games after three losses).
MAP_LOSS_REPEAT_FACTOR = 0.9


def map_loss_factor(mode: str, losses: int) -> float:
    """How much ``losses`` lost games on a map/mode, by any build, lower a
    general build's prior there (MAP_LOSS_FACTOR, MAP_LOSS_REPEAT_FACTOR),
    never under MAP_LOSS_FLOOR."""
    if losses <= 0:
        return 1.0
    repeat = MAP_LOSS_FACTOR if _one_life(mode) else MAP_LOSS_REPEAT_FACTOR
    return max(MAP_LOSS_FLOOR, MAP_LOSS_FACTOR * repeat ** (losses - 1))

# No-income modes (Deflation: the whole defence is bought before Play) give a
# general build no way to recover. Its prior there is capped at its record:
# general solo builds won 29 of 38 Deflation games (0.76) up to 2026-11-02,
# map-specific optimized builds 9 of 10. Dark Path Deflation was played with
# solo_dartling at p=0.90 and lost at round 35. Below 0.85 such a game waits
# until the confident ones are played, and match.WeakBuild still checks the
# finished build before Play.
NO_INCOME_GENERAL_CAP = 0.76


def boost_applies(boosts: Mapping[str, Any], mode: str) -> bool:
    """Does Double Cash or Fast Track change a game in ``mode`` for an
    account with these ``boosts``? Double Cash as boosts.double_cash_applies
    says; Fast Track everywhere the game allows powers (CHIMPS switches both
    off: MODE_RULES "no_powers")."""
    from .boosts import double_cash_applies
    from .strategy import MODE_RULES
    if double_cash_applies(boosts, mode):
        return True
    from .boosts import fast_track_wanted
    return (bool(boosts.get("fast_track")) and not MODE_RULES.get(mode, {}).get("no_powers")
            and fast_track_wanted(mode))


def _no_income(mode: str) -> bool:
    """True for modes whose cash never grows after the first purchase."""
    from .strategy import rules
    return bool(rules(mode).get("buy_all_upfront"))


def build_family(s: StrategySpec) -> str | None:
    """The family of builds ``s`` belongs to for calibration, or None for a
    build that stands alone. The generated solo XP builds (one per tower,
    ``xp_target`` set) come from one generator with one plan shape - a main
    line of one tower kind plus helpers - so how they do in a kind of game
    says something about every member.

    The builds of tools/optimize_builds.py (ids OPTIMIZED_PREFIX + map +
    mode) carry an ``xp_target`` too, but they are a family of their own:
    one greedy search on the damage model, which the solo builds' record
    says nothing about. Quad Deflation (2026-11-11 20:51) was played with
    opt_quad_deflation at p=0.76, carried by the solo builds' Deflation
    record, and lost at round 60 with all 200 lives; the optimizer's builds
    had then won 3 of 5 games."""
    if s.id.startswith(OPTIMIZED_PREFIX):
        return "optimized"
    return "solo" if s.xp_target else None


# id prefix of the builds tools/optimize_builds.py writes (plan_yaml)
OPTIMIZED_PREFIX = "opt_"


def map_mode_losses(account: AccountState) -> dict[tuple[str, str], int]:
    """{(map, mode): losses by any strategy}, rebuilt when a game was added."""
    key = (id(account), account.games_played, len(account.strategy_stats))
    cached = getattr(account, "_map_mode_losses", None)
    if cached is None or cached[0] != key:
        out: dict[tuple[str, str], int] = {}
        for m, mode, _sid, st in account.iter_strategy_stats():
            if st.get("losses"):
                out[(m, mode)] = out.get((m, mode), 0) + int(st["losses"])
        cached = (key, out)
        try:
            account._map_mode_losses = cached
        except AttributeError:
            pass
    return cached[1]


# Map/modes where even the best build found rates under this margin
# (data/model_ceiling.json and the optimized builds) are capped at CEILING_P_CAP - below every play
# threshold - until a win is on record. Bazaar Hard (best 1.76) and Balance
# Hard (1.63) were won the same night; Party Parade Hard (1.33) and Pat's
# Pond Hard (1.35) were lost at their last rounds.
CEILING_PLAYABLE = 1.5
CEILING_P_CAP = 0.5
_CEILINGS = None


def _load_ceilings(root=None) -> dict[str, float]:
    """{"Map|mode": best margin} from both sources of measured builds, under
    the project folder ``root`` (default: this checkout).

    1. data/model_ceiling.json - the hand-run map research ("Map|*" = every mode).
    2. strategies/optimized/*.yaml - every build tools/optimize_builds.py wrote
       records its lowest round margin in `optimizer.worst_margin`. The
       optimizer keeps the best of its targets, so that number is how far the
       damage model thinks the (map, mode) can be made safe at all.

    The best of the two is kept per key. On the bot's own record up to
    2026-10-27, (map, mode)s whose optimized build rated under 1.5 were won
    19 times and lost 19 times (Dark Dungeons Primary Only 0.68, Glacial
    Trail Easy 0.06 twice), against 74 wins in 87 games at 2.0 or more."""
    from pathlib import Path
    import yaml
    root = Path(root) if root is not None else Path(__file__).resolve().parents[1]
    try:
        out = dict(json.loads((root / "data" / "model_ceiling.json").read_text(encoding="utf-8"))
                   .get("ceilings", {}))
    except (OSError, ValueError):
        out = {}
    for f in sorted((root / "strategies" / "optimized").glob("*.yaml")):
        try:
            d = yaml.safe_load(f.read_text(encoding="utf-8"))
            worst = float((d.get("optimizer") or {})["worst_margin"])
            m = canonical_map(d["map"])
        except Exception:  # a half-written or foreign file is simply not counted
            continue
        for mode in d.get("modes") or ():
            key = f"{m}|{mode}"
            # a researched "Map|*" value also stands for this mode
            known = out.get(key, out.get(f"{m}|*"))
            out[key] = worst if known is None else max(known, worst)
    return out


# Game modifiers (the game's Mods, as dps_model.MODE_MODS lists them per
# mode) that only take something away from the player: fewer towers to
# choose from, tougher MOABs, less cash, fewer lives or dearer towers. A
# mode made of another mode's Mods plus only these can never be held better
# than that mode, so a ceiling measured for the easier mode bounds it too
# (see _inherited_ceiling). Reverse and Alternate Bloons Rounds are not
# here: they change the track direction or the rounds, which can go either
# way.
HANDICAP_MODS = frozenset({"MagicOnly", "MilitaryOnly", "PrimaryOnly", "DoubleMoabHealth",
                           "HalfCash", "Deflation", "Impoppable", "Clicks"})


def _inherited_ceiling(ceilings: Mapping[str, float], map_name: str, mode: str) -> float | None:
    """The lowest ceiling measured for an easier version of ``mode`` on
    ``map_name``: a mode whose Mods are a subset of this mode's, the extra
    ones all HANDICAP_MODS. None when no such mode was measured.

    Why: Party Parade Hard was measured at 1.33 (no researched build holds
    it), but Party Parade Double HP MOABs had no number of its own, so
    hard_ninja_alch_sun was rated p=0.98 there on one Double HP win on
    another map - and lost the round-40 MOAB with 100 lives (case
    20261106_051629). The same MOAB with twice the health cannot be held
    better than in Hard."""
    from .dps_model import MODE_MODS
    mine = set(MODE_MODS.get(mode, ()))
    best = None
    for base, mods in MODE_MODS.items():
        extra = mine - set(mods)
        if base == mode or not mine.issuperset(mods) or not extra or not extra <= HANDICAP_MODS:
            continue
        c = ceilings.get(f"{map_name}|{base}")
        if c is not None:
            best = c if best is None else min(best, c)
    return best


def model_ceiling(map_name: str, mode: str) -> float | None:
    """The best margin any measured build reached for (map, mode), or None
    when it was not measured (see :func:`_load_ceilings`). A (map, mode)
    with no number of its own takes the ceiling of an easier version of the
    mode on the same map (:func:`_inherited_ceiling`)."""
    global _CEILINGS
    if _CEILINGS is None:
        _CEILINGS = _load_ceilings()
    m = canonical_map(map_name)
    own = _CEILINGS.get(f"{m}|{mode}", _CEILINGS.get(f"{m}|*"))
    return own if own is not None else _inherited_ceiling(_CEILINGS, m, mode)


class _Calibration:
    """Per (strategy, mode): observed wins vs. prior-expected wins on all maps.

    A strategy's record in its other modes is evidence for a mode it has not
    played much: it is pooled into one factor per strategy, and a (strategy,
    mode) factor is shrunk towards that factor instead of towards 1.0. Before
    2026-11-03 a mode with no games used the bare hand-written prior, so
    military_heli_sniper (131 of 137 games won in Easy, Medium, Military Only
    and Reverse) ranked below chimps_ninja_sun on Hard (1 of 2) only because
    the latter's YAML guessed higher."""

    SHRINK = 2.0   # pseudo-games (in expected wins) that pull a factor to its parent

    def __init__(self, account: AccountState, strategies: Mapping[str, StrategySpec]):
        self.f: dict[tuple[str, str], float] = {}
        self.pooled: dict[str, float] = {}
        # third level, (strategy, mode, map category), shrunk towards the
        # mode's factor. One factor per mode hid how differently a mode goes
        # on easy and hard maps: double_hp_sniper_sun in ABR won 9 of 10 on
        # beginner maps but 6 of 15 on advanced and 0 of 4 on expert ones,
        # and Muddy Puddles ABR (expert) was still rated 0.68 - and lost at
        # the Fast Track start (case 20261104_195247).
        self.by_cat: dict[tuple[str, str, str], float] = {}
        acc: dict[tuple[str, str], list[float]] = {}
        acc_cat: dict[tuple[str, str, str], list[float]] = {}
        for m, mode, sid, st in account.iter_strategy_stats():
            s = strategies.get(sid)
            if s is None or m not in MAPS or mode not in MODES:
                continue
            # a repaired build counts only its games since the repair, as in
            # win_probability: the old version's losses held the repaired
            # Carved CHIMPS build at p 0.29 here while its own record read 0.85
            wins, losses = (build_record(account, s, m, mode) if s.revised
                            else (st.get("wins", 0), st.get("losses", 0)))
            games = wins + losses
            # Measured against the prior WITHOUT the map's own losses
            # (MAP_LOSS_FACTOR): with them, every loss lowered the wins
            # expected on its map, so the losses all but cancelled out of
            # the factor. apopalypse_ninja_sniper had won 13 of 22 games on
            # Advanced maps (59%), yet the eight maps it had lost on counted
            # at 0.7^n of their prior, the factor came out 1.24, and untried
            # Spillway Apopalypse was played at p=0.82 and lost at round 46
            # (2026-11-09, its fifth Advanced loss in a row).
            exp = prior_win_probability(account, s, m, mode, map_losses=False) * games
            for a in (acc.setdefault((sid, mode), [0.0, 0.0]),
                      acc_cat.setdefault((sid, mode, account.map_category(m)), [0.0, 0.0])):
                a[0] += wins
                a[1] += exp
        k = self.SHRINK
        # The strategy's record is also pooled per economy (income modes vs
        # no-income modes like Deflation), because winning with the whole
        # defence bought up front says little about a game that must grow
        # with its income: solo_dartling won 13 of 18 Deflation games, which
        # lifted it to p=0.88 in Infernal Reverse - lost at round 47 with the
        # strategy's only other income game (Workshop Medium) also lost
        # (case 20261104_232745).
        self.pooled_econ: dict[tuple[str, bool], float] = {}
        per_strategy: dict[str, list[float]] = {}
        per_econ: dict[tuple[str, bool], list[float]] = {}
        for (sid, mode), (w, e) in acc.items():
            for t in (per_strategy.setdefault(sid, [0.0, 0.0]),
                      per_econ.setdefault((sid, _no_income(mode)), [0.0, 0.0])):
                t[0] += w
                t[1] += e
        for sid, (w, e) in per_strategy.items():
            self.pooled[sid] = self._clip((w + k) / (e + k))
        for key, (w, e) in per_econ.items():
            self.pooled_econ[key] = self._clip((w + k) / (e + k))
        # Fourth: the generated solo XP builds are one family (build_family).
        # Its record in a kind of game - economy x difficulty family - stands
        # in for a member that has never played that kind, and may only
        # lower it. Pooling per economy alone let solo_bomb's 13 Primary Only
        # wins (40-round games) vouch for Bazaar Reverse (60 rounds) at
        # p=0.93, while the solo builds together had lost all six of their
        # Medium-family income games (case 20261105_010059).
        self.family: dict[tuple[str, bool, str], float] = {}
        self._family_of = {sid: build_family(s) for sid, s in strategies.items()}
        per_family: dict[tuple[str, bool, str], list[float]] = {}
        for (sid, mode), (w, e) in acc.items():
            fam = self._family_of.get(sid)
            if fam is None:
                continue
            t = per_family.setdefault((fam, _no_income(mode), MODES[mode].difficulty), [0.0, 0.0])
            t[0] += w
            t[1] += e
        for key, (w, e) in per_family.items():
            self.family[key] = self._clip((w + k) / (e + k))
        for (sid, mode), (w, e) in acc.items():
            parent = self._parent(sid, mode)
            self.f[(sid, mode)] = self._clip((w + k * parent) / (e + k))
        for (sid, mode, cat), (w, e) in acc_cat.items():
            self.by_cat[(sid, mode, cat)] = self._clip((w + k * self.f[(sid, mode)]) / (e + k))
        # Kept for get(): the raw records, the modes each strategy played and
        # the account's boosts, to tell whether a borrowed factor was earned
        # with Double Cash / Fast Track in a mode that has neither.
        self._acc, self._acc_cat = acc, acc_cat
        self._boosts = getattr(account, "boosts", {}) or {}
        self._modes_played: dict[str, set[str]] = {}
        for sid, mode in acc:
            self._modes_played.setdefault(sid, set()).add(mode)

    @staticmethod
    def _clip(f: float) -> float:
        return min(1.6, max(0.3, f))

    @staticmethod
    def _transfer(f: float) -> float:
        """How much of a strategy's pooled factor carries over to one mode:
        doing worse than expected carries over in full, doing better only
        half (in log terms) - winning Easy and Medium says less about Hard
        than losing them does."""
        return f if f <= 1.0 else f ** 0.5

    def _parent(self, sid: str, mode: str) -> float:
        """The factor a mode borrows from the strategy's other modes: its
        record in modes of the same economy (see _transfer), or - with no
        game in that economy - its record in the other economy, which may
        only lower it (a Deflation record cannot vouch for an income game)."""
        same = self.pooled_econ.get((sid, _no_income(mode)))
        if same is not None:
            own = self._transfer(same)
        else:
            own = min(1.0, self.pooled.get(sid, 1.0))
        # the build's family in this kind of game may only lower it
        fam = self._family_of.get(sid)
        if fam is not None:
            shared = self.family.get((fam, _no_income(mode), MODES[mode].difficulty))
            if shared is not None:
                own = min(own, shared)
        return own

    def boosted_elsewhere(self, sid: str, mode: str) -> bool:
        """True when the strategy's games in other modes were played with a
        boost (boost_applies) that ``mode`` does not have - CHIMPS, where the
        game switches Double Cash and Fast Track off."""
        if boost_applies(self._boosts, mode):
            return False
        return any(boost_applies(self._boosts, m)
                   for m in self._modes_played.get(sid, ()) if m != mode)

    def get(self, sid: str, mode: str, category: str | None = None) -> float:
        """The factor for a strategy in a mode - on maps of `category` when
        given and the strategy has games there, else over all maps.

        A record earned with Double Cash or Fast Track may lower a mode that
        has neither, never lift it: the factor borrowed from the other modes
        is capped at 1.0 there, and the mode's own record (boost-free, like
        the mode) is shrunk towards that capped factor. All 31
        chimps_ninja_sun Impoppable games ran with both boosts; CHIMPS
        starts at round 6 with $650 and no boost at all."""
        if self.boosted_elsewhere(sid, mode):
            k = self.SHRINK
            f = min(1.0, self._parent(sid, mode))
            if (sid, mode) in self._acc:
                w, e = self._acc[(sid, mode)]
                f = self._clip((w + k * f) / (e + k))
                if category is not None and (sid, mode, category) in self._acc_cat:
                    w, e = self._acc_cat[(sid, mode, category)]
                    f = self._clip((w + k * f) / (e + k))
            return f
        if category is not None and (sid, mode, category) in self.by_cat:
            return self.by_cat[(sid, mode, category)]
        if (sid, mode) in self.f:
            return self.f[(sid, mode)]
        return self._parent(sid, mode)


def win_probability(account: AccountState, s: StrategySpec, map_name: str, mode: str,
                    cfg: PlannerConfig = DEFAULT_CONFIG, calib: _Calibration | None = None
                    ) -> tuple[float, int]:
    """Beta posterior mean and number of games for (map, mode, strategy)."""
    prior = prior_win_probability(account, s, map_name, mode)
    if calib is not None:
        prior = min(0.98, max(0.01, prior * calib.get(s.id, mode, account.map_category(map_name))))
        # a record from other modes can make a build likely in a Hard-family
        # mode it has never played, never confident (CONFIDENT_P): that takes
        # games in the mode itself
        if MODES[mode].difficulty == "hard" and (s.id, mode) not in calib.f:
            cap = UNTESTED_HARD_P
            # CHIMPS (one life, no income towers, no boosts) with no game of
            # its own: UNTESTED_HARD_P (0.84) sits above the CHIMPS bar
            # (min_p_chimps 0.80), so a general build would clear it on its
            # other modes' record alone. Only a build made for this map
            # (is_own_map_build: strategies/maps, strategies/optimized) may
            # reach the bar untested; any other build, including a general
            # one with a multi-map allowlist or an achievement plan pinned to
            # its map, stays just under it until it has CHIMPS games of its own.
            if MODES[mode].group == "chimps" and not is_own_map_build(s, map_name):
                cap = min(cap, p_threshold(mode, cfg) - 0.01)
            prior = min(prior, cap)
        # calibration must not lift a prior over its map-ceiling cap: Last
        # Resort Primary Only (ceiling 0.33) was capped at 0.5, then x1.38 for
        # how primary_only plays on expert maps, played at p=0.69 and lost at
        # round 20 (2026-11-04)
        prior = max(0.01, ceiling_cap(prior, map_name, mode, account))
        # nor over the no-income cap: Ravine Deflation (solo_dartling, never
        # played there) was capped at 0.76, lifted by how the build does in
        # Deflation on beginner maps to p=0.93, played as a "confident" game
        # and lost at round 52 with the damage model rating round 60 at 0.29
        # (2026-11-04)
        prior = no_income_cap(prior, s, mode)
    prior = freeze_cap(prior, s, map_name)
    w, l = build_record(account, s, map_name, mode)
    k = cfg.prior_strength
    p = (prior * k + w) / (k + w + l)
    return min(p, lifetime_cap(account, s, map_name, mode)), w + l


# A build's `revised` stamp is its version's birth, and the version includes
# the play code (retry.version_stamps): every commit to a play module starts
# every build's record again at n=0. That is right for one or two losses (a
# repair deserves a fresh look) but not for a long losing record. On
# 2026-12-12 ravine_half_cash had lost Ravine Half Cash 57 times without a
# win and solo_ace 9 times, yet both were rated p=0.34 and p=0.10 "(n=0)"
# because a commit had landed since their last game; the idle fallback
# (pick_policy.choose_fallback, multi-life medals by medals/h) then played
# them before everything else, 140 Ravine/#Ouch Half Cash losses in a week
# and about 3.5 hours a day. With LIFETIME_MIN_LOSSES or more games lost
# over the build's whole life on this map/mode, p is held to
# LIFETIME_SLACK x the lifetime win rate (Laplace: (wins + 1) / (games + 2)),
# so a repair can still lift it a little but cannot erase the record. The
# bar is high on purpose: a build rebuilt after a handful of losses (the
# Impoppable map builds of 2026-12-06, 2-4 losses each) still starts from
# its prior (tests/test_version_record_offline.py).
LIFETIME_MIN_LOSSES = 15
LIFETIME_SLACK = 3.0


def lifetime_cap(account: AccountState, s: StrategySpec, map_name: str, mode: str) -> float:
    """The highest p a build's whole record on ``map_name`` / ``mode`` allows
    (see LIFETIME_MIN_LOSSES); 1.0 while it has lost fewer games than that.

    Examples: 0-15 -> 0.18, 0-31 -> 0.09, 0-57 -> 0.05, 3-20 -> 0.48."""
    wins, losses = build_map_record(account, s.id, map_name, mode)
    if losses < LIFETIME_MIN_LOSSES:
        return 1.0
    return min(1.0, LIFETIME_SLACK * (wins + 1) / (wins + losses + 2))


# A general build on a map that freezes towers (dps_model.TOWER_FREEZE:
# Glacial Trail, every tower but the Ice Monkey frozen two rounds in ten,
# counted from its placement round) is held to this p.
FREEZE_GENERAL_P = 0.2


def freeze_cap(p: float, s: StrategySpec, map_name: str) -> float:
    """p capped at FREEZE_GENERAL_P for a build that is not the map's own on
    a map that freezes towers; the map's own builds (and achievement plans)
    keep theirs.

    General builds buy their opening in one round, so on Glacial Trail the
    whole defence freezes at once (rounds p+9, p+10: R31 for a Hard start at
    22, R19/R29 for Easy from 10), and every general build has lost there.
    Glacial Trail Reverse (2026-11-10 19:52): solo_ace, rated p=0.98 by its
    record elsewhere and Double Cash, was played over glacialtrail_medium
    (which covers Reverse and won Medium an hour before) and lost round 34.
    Modes without a map build are still played - after the rest."""
    try:
        from . import dps_model as D
        freezes = D.tower_uptime(map_name) < 1.0
    except Exception:
        return p
    if freezes and not is_own_map_build(s, map_name) and not s.achievement:
        return min(p, FREEZE_GENERAL_P)
    return p


def build_record(account: AccountState, s: StrategySpec, map_name: str, mode: str) -> tuple[int, int]:
    """(wins, losses) of build ``s`` on this map and mode. For a build with a
    ``revised`` time only the games played after it count, from the game
    history: a game lost on the version before the repair says nothing about
    the repaired one.

    2026-11-06: Carved, Winter Park and Lotus Island CHIMPS each lost once
    on 2026-11-05 (a village buff the model counted out of reach, a lone
    opening tower, refused spots), were repaired and re-checked that
    evening, and the one old loss still held each at p 0.63-0.64 under the
    0.80 CHIMPS bar, so the repaired builds were never played again."""
    if not s.revised:
        st = account.strategy_record(map_name, mode, s.id)
        return st.get("wins", 0), st.get("losses", 0)
    games = _history_index(account).get((s.id, mode, canonical_map(map_name)), ())
    games = [won for t, won in games if t >= s.revised]
    wins = sum(games)
    return wins, len(games) - wins


def _history_index(account: AccountState) -> dict[tuple[str, str, str], list[tuple[str, bool]]]:
    """{(strategy, mode, map): [(time, won)]} of the account's game history,
    rebuilt when a game is added. Every build has a `revised` stamp since
    2026-12-06 (its version's birth, runner.planner_specs), so build_record
    reads the history for each of them, many times per pick."""
    history = getattr(account, "history", None) or []
    key = (id(history), len(history))
    cached = getattr(account, "_history_index", None)
    if cached is not None and cached[0] == key:
        return cached[1]
    out: dict[tuple[str, str, str], list[tuple[str, bool]]] = {}
    for h in history:
        if not isinstance(h, Mapping):
            continue
        try:
            m = canonical_map(h.get("map") or "")
        except KeyError:
            continue
        out.setdefault((str(h.get("strategy")), str(h.get("mode")), m), []).append(
            (str(h.get("t") or ""), bool(h.get("won"))))
    try:
        account._history_index = (key, out)
    except AttributeError:
        pass
    return out


def p_threshold(mode: str, cfg: PlannerConfig = DEFAULT_CONFIG) -> float:
    """Minimum p for a first-time medal in ``mode`` to be played in its normal
    tier (the HF/B fallbacks of :func:`_tier` accept down to hard_fallback_p)."""
    group = MODES[mode].group
    if group == "chimps":
        return cfg.min_p_chimps
    if group == "hard":
        return cfg.min_p_new_hard
    return cfg.min_p_new


# ---------------------------------------------------------------------------
# Game durations
# ---------------------------------------------------------------------------


def _shrink(prior: float, obs: float | None, n: float, k: float) -> float:
    """Blend an observed average worth ``n`` games into ``prior`` (worth ``k``)."""
    if obs is None or n <= 0:
        return prior
    return (k * prior + n * obs) / (k + n)


class _Durations:
    """Expected minutes of a *won* game for (map, mode, strategy).

    Sources, from general to specific, each blended into the previous level
    with ``duration_prior_games`` pseudo-games so a single observation moves
    the estimate but does not replace it:

    1. default: strategy ``minutes`` override, else ``MODES[mode].minutes``
    2. x account pace: how fast games actually run relative to the defaults,
       pooled over every mode (so Easy observations also calibrate Hard)
    3. this mode's observed average over all maps
    4. this (map, mode)'s exponentially weighted average (``map_stats``)
    5. this (map, mode, strategy)'s exponentially weighted average

    Observations are the EW averages ``AccountState.record_result`` keeps
    (wins only) and count as ``min(n, duration_obs_cap)`` games.
    """

    def __init__(self, account: AccountState, cfg: PlannerConfig):
        self.cfg = cfg
        lo, hi = cfg.duration_clip
        cap = cfg.duration_obs_cap
        wins: dict[tuple[str, str], int] = {}
        self.strat: dict[tuple[str, str, str], tuple[float, float]] = {}
        for m, mode, sid, st in account.iter_strategy_stats():
            if mode not in MODES:
                continue
            wins[(m, mode)] = wins.get((m, mode), 0) + int(st.get("wins", 0))
            avg = st.get("avg_minutes")
            if avg:
                d = MODES[mode].minutes
                n = min(cap, int(st.get("minutes_n") or st.get("wins") or 1))
                self.strat[(m, mode, sid)] = (min(hi * d, max(lo * d, float(avg))), n)
        self.map: dict[tuple[str, str], tuple[float, float]] = {}
        mode_acc: dict[str, list[float]] = {}
        pace_acc = [0.0, 0.0]
        for m, ms in account.map_stats.items():
            for mode, avg in (ms.get("avg_minutes") or {}).items():
                if mode not in MODES or not avg:
                    continue
                d = MODES[mode].minutes
                n = min(cap, int((ms.get("minutes_n") or {}).get(mode) or wins.get((m, mode)) or 1))
                obs = min(hi * d, max(lo * d, float(avg)))
                self.map[(m, mode)] = (obs, n)
                a = mode_acc.setdefault(mode, [0.0, 0.0])
                a[0] += n * obs
                a[1] += n
                pace_acc[0] += n * obs / d
                pace_acc[1] += n
        self.mode = {md: (a[0] / a[1], min(cap, a[1])) for md, a in mode_acc.items() if a[1]}
        self.pace_n = pace_acc[1]
        self.pace = _shrink(1.0, pace_acc[0] / pace_acc[1] if pace_acc[1] else None,
                            min(cap, pace_acc[1]), cfg.pace_prior_games)
        self.visited = {m for m, ms in account.map_stats.items()
                        if ms.get("wins", 0) or ms.get("losses", 0)}
        self._learned: dict[str, bool] = {}

    def learned(self, map_name: str) -> bool:
        """Track already known: played before, data/maps/<slug>.npz exists, or
        the map's geometry was read from the game files (no scan needed)."""
        if map_name in self.visited:
            return True
        if map_name not in self._learned:
            d = self.cfg.maps_dir
            known = bool(d) and os.path.exists(os.path.join(d, map_slug(map_name) + ".npz"))
            if d and not known and self.cfg.use_game_geometry:
                from . import mapgeom
                known = mapgeom.map_id_for(map_name) is not None
            self._learned[map_name] = known
        return self._learned[map_name]

    def game_minutes(self, s: StrategySpec, map_name: str, mode: str) -> tuple[float, str]:
        """Minutes of a won game (no menus/scan) and where the number came from."""
        k = self.cfg.duration_prior_games
        default = s.minutes.get(mode) or MODES[mode].minutes
        est = default * self.pace
        src = [f"default {default:g}x pace {self.pace:.2f}"]
        for label, entry in (("mode", self.mode.get(mode)),
                             ("map", self.map.get((map_name, mode))),
                             ("strat", self.strat.get((map_name, mode, s.id)))):
            if entry is not None:
                est = _shrink(est, entry[0], entry[1], k)
                src.append(f"{label} {entry[0]:.1f}(n={entry[1]:g})")
        return est, " + ".join(src)

    def scan_minutes(self, map_name: str) -> float:
        """One-time placement scan the first time the bot plays a map."""
        return 0.0 if self.learned(map_name) else self.cfg.first_visit_minutes


def expected_minutes(account: AccountState, s: Any, map_name: str, mode: str,
                     config: PlannerConfig | None = None) -> float:
    """Full expected minutes of a won game incl. menus and a first-visit scan."""
    cfg = config or DEFAULT_CONFIG
    d = _Durations(account, cfg)
    m = canonical_map(map_name)
    return d.game_minutes(StrategySpec.from_any(s), m, mode)[0] + cfg.overhead_minutes \
        + d.scan_minutes(m)


# ---------------------------------------------------------------------------
# Achievements
# ---------------------------------------------------------------------------

ACH_DONE = ("complete", "collect")   # "collect" = finished, reward not claimed yet
_ACH_WINS_RE = re.compile(r"\b(?:win|beat|complete)\s+(\d+)\s+(?:games?|maps?|times)", re.I)
_json_cache: dict[str, tuple[float, Any]] = {}   # path -> (mtime, parsed JSON)


def _norm_text(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _load_json_cached(path: str | None) -> Any:
    """JSON file, re-read only when its mtime changes; None if missing/broken.
    Used for the achievement files and data/tower_xp.json."""
    if not path:
        return None
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return None
    hit = _json_cache.get(path)
    if hit and hit[0] == mt:
        return hit[1]
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    _json_cache[path] = (mt, data)
    return data


def load_achievements(cfg: PlannerConfig | None = None) -> tuple[list[dict] | None, dict | None]:
    """(catalog, live state) from the paths in the config (None when absent)."""
    cfg = cfg or DEFAULT_CONFIG
    cat = _load_json_cached(cfg.achievements_path)
    if isinstance(cat, Mapping):
        cat = cat.get("achievements")
    state_path = cfg.achievements_state_path
    if state_path == ACCOUNT_SCAN:
        state_path = account_scan_path()
    return (cat if isinstance(cat, list) else None), _load_json_cached(state_path)


def _card_rank(card: Mapping[str, Any]) -> tuple[int, float]:
    st = card.get("status")
    return (2 if st in ACH_DONE else 1 if st == "progress" else 0, float(card.get("progress") or 0))


def match_achievement_state(catalog: Sequence[Mapping[str, Any]],
                            state: Mapping[str, Any] | None) -> dict[str, dict]:
    """Catalog name -> scanned card. Card names are OCR'd, so they are matched
    fuzzily on the name and, failing that, on the description."""
    cards = (state or {}).get("cards") or {}
    by_name = {_norm_text(e["name"]): e["name"] for e in catalog if e.get("name")}
    by_desc = {_norm_text(e.get("description") or ""): e["name"] for e in catalog
               if e.get("description")}
    out: dict[str, dict] = {}
    for card_name, card in cards.items():
        if not isinstance(card, Mapping):
            continue
        n = _norm_text(card_name)
        hit = by_name.get(n)
        if hit is None and n:
            m = difflib.get_close_matches(n, list(by_name), n=1, cutoff=0.8)
            hit = by_name[m[0]] if m else None
        if hit is None and len(n) >= 6:  # banner titles get cut off: unique prefix
            pre = [full for k, full in by_name.items() if k.startswith(n)]
            hit = pre[0] if len(pre) == 1 else None
        if hit is None and card.get("desc"):
            m = difflib.get_close_matches(_norm_text(card["desc"]), list(by_desc), n=1, cutoff=0.9)
            hit = by_desc[m[0]] if m else None
        if hit is None:
            continue
        if hit not in out or _card_rank(card) > _card_rank(out[hit]):
            out[hit] = dict(card)
    return out


@dataclass
class AchievementGoal:
    name: str
    kind: str
    status: str                 # complete/collect/progress/unknown
    progress: float             # percent from the live scan (0 if unknown)
    modes: tuple[str, ...]      # planner modes whose wins advance it passively
    map: str | None             # only on this map (None = any)
    strategy: str | None        # catalog's suggested strategy id
    passive: bool
    wins_needed: int
    # The catalog's `assume_open`: the scan cannot read this card (a hidden
    # achievement shows as a "???" card until it is earned) or keeps missing
    # it, but other evidence says it is still open (e.g. World League
    # Training: the account shows 133,191 of the 150,000 Beast Handler XP).
    # See _replay_allowed.
    assume_open: bool = False
    # The catalog's `assume_open_max_wins`: for an assume_open card, the
    # most wins its plan may ever get (wins_needed more after each full scan
    # that still does not read the card); 0 = wins_needed in all.
    assume_open_max_wins: int = 0

    @property
    def plannable(self) -> bool:
        return bool(self.modes) or bool(self.strategy)

    def per_game_value(self, cfg: PlannerConfig) -> float:
        """XP-equivalent bonus for one win that advances this achievement."""
        return cfg.achievement_value / max(1, self.wins_needed)


def _wins_needed(entry: Mapping[str, Any]) -> int:
    m = _ACH_WINS_RE.search(entry.get("description") or "")
    if m:
        return int(m.group(1))
    # lifetime counters (pops, kills) need many games; a single win is a step
    return 10 if entry.get("kind") == "cumulative" else 1


def wanted_achievements(account: AccountState, state: Mapping[str, Any] | None,
                        catalog: Sequence[Mapping[str, Any]] | None) -> list[AchievementGoal]:
    """Single-player achievements not complete yet (excluded categories such
    as co-op/boss/race/odyssey/contested territory/daily challenge/events/
    purchase are never returned). ``plannable`` ones have modes or a strategy
    the planner can steer towards; the rest accrue passively. Most advanced
    first."""
    if not catalog:
        return []
    cards = match_achievement_state(catalog, state)
    out: list[AchievementGoal] = []
    for e in catalog:
        if e.get("category") != "single_player" or not e.get("name"):
            continue
        card = cards.get(e["name"], {})
        status = str(card.get("status") or "unknown")
        if status in ACH_DONE:
            continue
        if status == "unknown" and evidence_complete(account, e):
            continue     # not read, but the account's own data shows it earned
        mode = e.get("mode")
        modes = (mode,) if e.get("passive") and mode in MODES and mode not in EXCLUDED_MODES else ()
        mp = e.get("map")
        try:
            mp = canonical_map(mp) if mp else None
        except KeyError:
            mp = None
        if mp in EXCLUDED_MAPS:
            continue
        out.append(AchievementGoal(
            name=e["name"], kind=str(e.get("kind") or ""), status=status,
            progress=float(card.get("progress") or 0), modes=modes, map=mp,
            strategy=e.get("strategy"), passive=bool(e.get("passive")),
            wins_needed=_wins_needed(e), assume_open=bool(e.get("assume_open")),
            assume_open_max_wins=int(e.get("assume_open_max_wins") or 0)))
    # a CHIMPS/Impoppable medal etc. already earned on the account means the
    # one-win achievements of that mode are done even if the scan lags behind
    out = [g for g in out if not (g.wins_needed == 1 and g.kind == "game_win_constraint"
                                  and g.modes and g.map is None
                                  and _account_has_mode_win(account, g.modes[0]))]
    out.sort(key=lambda g: (-g.progress, g.name))
    return out


def evidence_complete(account: AccountState, entry: Mapping[str, Any]) -> str | None:
    """Why the account's own data shows catalog achievement ``entry`` is
    earned, or None. For cards the scan did not read: the catalog's
    ``evidence`` names what the account file proves -

        {"tower_xp_at_least": {tower: xp, ...}}  each tower holds that much
                                                 unspent tower XP
        {"any_tower_xp_at_least": xp}            some tower holds that much

    World League Training ("Have 150,000 Beast Handler XP at once") was
    never read, even by the 2026-12-05 scan that reached the end of the
    list, while the account held 188,405 Beast Handler XP after its two
    games; it stayed "unknown" and would have been planned for again.
    Unspent XP held is at least XP earned, so Life Experience ("Earn
    5,368,709 experience for any tower") is proven the same way."""
    ev = entry.get("evidence")
    if not isinstance(ev, Mapping):
        return None
    xp = getattr(account, "tower_xp", None) or {}
    need = ev.get("tower_xp_at_least")
    if isinstance(need, Mapping) and need and all(xp.get(t, 0.0) >= float(v) for t, v in need.items()):
        return ", ".join(f"{t} XP {xp[t]:,.0f} >= {float(v):,.0f}" for t, v in need.items())
    least = ev.get("any_tower_xp_at_least")
    if least is not None and xp:
        tower, best = max(xp.items(), key=lambda kv: kv[1])
        if best >= float(least):
            return f"{tower} XP {best:,.0f} >= {float(least):,.0f}"
    return None


def _account_has_mode_win(account: AccountState, mode: str) -> bool:
    return any(d.get(mode) for d in account.medals.values())


def _strategy_achievement_ok(s: StrategySpec, goals: Mapping[str, AchievementGoal]) -> bool:
    """An achievement strategy is planned only for a wanted (single-player,
    incomplete) achievement and only when its plan is marked bot_ready."""
    if not s.achievement:
        return True
    return s.bot_ready is True and s.achievement in goals


# A last-resort pick (tier "LAST") is skipped once its build has lost the
# same map and mode this many times without ever winning it. Owner rules:
# never idle while medals are open (2026-11-03), and every loss must lead to
# a change (2026-11-07); on 2026-11-08/09 the same general builds kept
# losing the same maps (Apopalypse on Firing Range four times, Dark Path,
# Castle Revenge, Sunken Columns three times each; sniper-sun on Pat's Pond
# ABR three times) and each was excluded by hand afterwards. This does it
# for every build: the medal stays open for another build or a map build.
LAST_RESORT_STRIKES = 3


def build_map_record(account: AccountState, strategy_id: str, map_name: str,
                     mode: str) -> tuple[int, int]:
    """(wins, losses) of ``strategy_id`` on ``map_name`` / ``mode``.

    From AccountState.strategy_stats, which is never trimmed: the game
    history keeps only the last HISTORY_LIMIT (500) games, and on 2026-11-10
    00:38 Ravine Magic Only was played a fourth time because only two of
    its three earlier losses were still in the history. The history is the
    fallback for an account without stats."""
    m = canonical_map(map_name)
    stats = getattr(account, "strategy_stats", None) or {}
    if stats:
        for sm, smode, sid, st in account.iter_strategy_stats():
            if sid == strategy_id and smode == mode and canonical_map(sm) == m:
                return int(st.get("wins") or 0), int(st.get("losses") or 0)
        return 0, 0
    wins = losses = 0
    for h in account.history:
        if h.get("strategy") != strategy_id or h.get("mode") != mode:
            continue
        if canonical_map(str(h.get("map") or "")) != m:
            continue
        if h.get("won"):
            wins += 1
        else:
            losses += 1
    return wins, losses


# A last-resort map/mode is skipped while other open medals remain when no
# build the research found holds it (model ceiling under HOPELESS_CEILING)
# and builds have lost it HOPELESS_LOSSES times between them: a ceiling
# only caps p, and last resorts are played whatever their p, so on
# 2026-11-10 Dark Dungeons Military Only (ceiling 0.37, six losses with five
# builds), Last Resort Primary Only (0.09, three builds) and Flooded Valley
# Magic Only (0.51) kept being played and lost within minutes. A new map
# build lifts the ceiling (Workshop Medium 0.15 -> 2.54 with its build).
HOPELESS_CEILING = 0.2
HOPELESS_LOSSES = 3


def first_trial(account: AccountState, s: StrategySpec, map_name: str, mode: str) -> bool:
    """May build ``s`` be played once as a last resort on a hopeless
    map/mode? Only a map's own build (is_own_map_build) with no game of its
    own there yet: one game is its record, after which hopeless() decides
    again.

    Why: the losses that make a map/mode hopeless were the general builds'.
    On 2026-11-11 chimps_ninja_sun reached rounds 93-98 on Quad, Covered
    Garden, Sunken Columns and Bloonarius Prime Impoppable with most of its
    cash in off-plan buys and its plan steps given up on refused spots;
    their own builds (strategies/maps/*_impoppable.yaml: exact spots,
    plan_first) are a different game, and without a first game nothing
    would ever tell how they do."""
    if not is_own_map_build(s, map_name):
        return False
    wins, losses = build_map_record(account, s.id, map_name, mode)
    return wins + losses == 0


def hopeless(account: AccountState, map_name: str, mode: str) -> bool:
    """Is ``map_name`` / ``mode`` hopeless for a last resort (see
    HOPELESS_CEILING)? Never once it has been won."""
    ceiling = model_ceiling(map_name, mode)
    if ceiling is None or ceiling >= HOPELESS_CEILING:
        return False
    if account.has_medal(canonical_map(map_name), mode):
        return False
    return map_mode_losses(account).get((canonical_map(map_name), mode), 0) >= HOPELESS_LOSSES


def struck_out(account: AccountState, strategy_id: str, map_name: str, mode: str) -> bool:
    """Has ``strategy_id`` lost ``map_name`` / ``mode`` LAST_RESORT_STRIKES
    times without a win? Then it is not played there as a last resort."""
    wins, losses = build_map_record(account, strategy_id, map_name, mode)
    return wins == 0 and losses >= LAST_RESORT_STRIKES


# A map/mode that every build keeps losing goes to the back of the last-resort
# queue. struck_out above is per build, so a map/mode that four builds lost
# once or twice each never struck out: Dark Dungeons Military Only lost five
# games with four builds (military_heli_sniper twice, solo_sniper, solo_ace,
# solo_heli, 2026-11-04..09) and was still picked. It is demoted, not
# dropped, so the bot still plays it when nothing else is open (owner rule:
# never idle while medals are open).
MAP_STRIKES = 4


def map_mode_record(account: AccountState, map_name: str, mode: str) -> tuple[int, int]:
    """(wins, losses) of every build together on ``map_name`` / ``mode``."""
    m = canonical_map(map_name)
    wins = losses = 0
    for h in account.history:
        if h.get("mode") != mode or canonical_map(str(h.get("map") or "")) != m:
            continue
        if h.get("won"):
            wins += 1
        else:
            losses += 1
    return wins, losses


def map_struck_out(account: AccountState, map_name: str, mode: str) -> bool:
    """Have MAP_STRIKES or more games on ``map_name`` / ``mode`` been lost,
    by any builds, without a single win? Then it is played last of all."""
    wins, losses = map_mode_record(account, map_name, mode)
    return wins == 0 and losses >= MAP_STRIKES


def _wins_since(account: AccountState, strategy_id: str, since: str | None) -> int:
    """Wins of ``strategy_id`` in the account's history after ``since`` (the
    scan's "YYYY-MM-DD HH:MM:SS"; history uses "YYYY-MM-DDTHH:MM:SS", so
    both are compared with the T replaced by a space)."""
    stamp = (since or "").replace("T", " ")
    return sum(1 for h in account.history
               if h.get("won") and h.get("strategy") == strategy_id
               and str(h.get("t") or "").replace("T", " ") > stamp)


SCAN_REACHED_END = "the end of the list"    # Achievements.scan()'s "ended" for a whole walk


def _replay_allowed(s: StrategySpec, goals: Mapping[str, AchievementGoal],
                    account: AccountState, scanned_at: str | None,
                    full_scan: bool = False) -> bool:
    """May achievement plan ``s`` replay a beaten map/mode?

    Only while the scan read its achievement's card as in progress (a card
    the scan did not read stays "unknown": most of those are finished cards
    the scan stopped before, and replaying for them could go on forever),
    and only until the plan's wins since that scan cover what was left:
    ceil(wins_needed * (100 - progress) / 100), where wins_needed is the
    plan's own (``constraints.wins_needed``: games of this plan that finish
    the achievement from 0 %, e.g. 4 for a 100-ability-use counter) or else
    the catalog's. The next scan (daily, or the reward claim that marks the
    card complete) settles it.

    One exception: a card the scan did not read whose catalog entry says
    ``assume_open`` (hidden achievements, which the list shows as "???"
    cards until they are earned, so the scan never reads their progress).
    Such a plan replays until its wins *ever* reach wins_needed - no scan
    resets that count, so a card that was finished after all costs at most
    wins_needed games. A scan that reads the card (complete or in
    progress) takes over from then on.

    A hidden card shows its name once earned, so a ``full_scan`` (one that
    walked to the end of the list, SCAN_REACHED_END) that still does not
    read it means it is not earned yet: then wins_needed more wins after
    that scan are allowed, up to the catalog's ``assume_open_max_wins`` in
    all. Not Lacking Critical Information (25,000 crits, hidden) had its 3
    games on 2026-12-03 (6 wins ever) and was still unread on 12-05; how
    many crits a game gives is not modelled, so the bet stays bounded."""
    g = goals.get(s.achievement) if s.achievement else None
    if g is None:
        return False
    need = s.wins_needed or g.wins_needed
    if g.status == "unknown" and g.assume_open:
        ever = _wins_since(account, s.id, None)
        if ever < max(1, need):
            return True
        return (full_scan and ever < g.assume_open_max_wins
                and _wins_since(account, s.id, scanned_at) < max(1, need))
    if g.status != "progress":
        return False
    left = math.ceil(need * max(0.0, 100.0 - g.progress) / 100.0 - 1e-9)
    return _wins_since(account, s.id, scanned_at) < max(1, left)


# ---------------------------------------------------------------------------
# Paragon focus
# ---------------------------------------------------------------------------
#
# A paragon needs every regular upgrade of its tower (all three tier 5s) and
# then its own tower-XP price. Tower XP only comes from games that spend cash
# on that tower type. Which towers have a paragon and what each upgrade costs
# is game data (data/tower_xp.json); what the account owns comes from the
# Monkeys-menu sync (unlocked_upgrades, tower_xp = unspent XP, paragons).
# Games that invest in towers still short of their paragon are worth more
# (the "paragon" term of the objective in the module docstring).


@dataclass(frozen=True)
class TowerXpPrices:
    """Tower-XP prices of one tower type, from data/tower_xp.json."""
    tower: str                               # tower id, as in the account and strategies
    upgrade_xp: tuple[tuple[int, ...], ...]  # [path 0..2][tier - 1] -> XP to unlock
    paragon: str | None                      # paragon name (None: the tower has none)
    paragon_xp: int                          # XP to unlock the paragon (0 without one)


def load_tower_xp_prices(path: str | None) -> dict[str, TowerXpPrices]:
    """Tower id -> XP prices. Tower names in the file are matched to ids with
    towers.find_tower; an unknown name (a tower newer than towers.py) is
    skipped. Empty when the file is missing or ``path`` is None."""
    data = _load_json_cached(path)
    if not isinstance(data, Mapping):
        return {}
    from . import towers as _towers  # pure data module, imported lazily like canon_tower
    out: dict[str, TowerXpPrices] = {}
    for name, entry in (data.get("towers") or {}).items():
        tower = _towers.find_tower(name)
        if tower is None or not isinstance(entry, Mapping):
            continue
        paths = entry.get("paths") or {}
        upgrade_xp = tuple(
            tuple(int(u.get("xp") or 0) for u in sorted(paths.get(str(p), []), key=lambda u: u["tier"]))
            for p in (1, 2, 3))
        par = entry.get("paragon") or {}
        out[tower] = TowerXpPrices(tower, upgrade_xp, par.get("name"),
                                   int(par.get("xp_to_unlock") or 0))
    return out


@dataclass(frozen=True)
class ParagonGoal:
    """A tower that still needs tower XP before its paragon can be unlocked."""
    tower: str
    paragon: str
    remaining_xp: float   # locked upgrades + paragon price - unspent tower XP
    closeness: float      # 0..1: 1.0 = at most cfg.paragon_reach_xp missing

    @property
    def label(self) -> str:
        return f"{self.tower} (needs {_fmt_xp(self.remaining_xp)} XP)"


@dataclass
class ParagonStatus:
    """Where every owned paragon tower stands (see :func:`paragon_status`)."""
    focus: list[ParagonGoal]   # still short of XP, closest to its paragon first
    banked: list[str]          # enough XP banked for every upgrade + the paragon
    unknown: list[str]         # all upgrades unlocked, XP short, paragon not read yet
    done: list[str]            # paragon unlocked (read in the Monkeys menu)

    def reason(self) -> str | None:
        """One log line, or None when there is nothing to say."""
        parts = []
        if self.focus:
            shown = 5  # the closest few are the ones that matter
            more = len(self.focus) - shown
            parts.append("paragon focus (closest first): "
                         + ", ".join(g.label for g in self.focus[:shown])
                         + (f" +{more} more" if more > 0 else ""))
        if self.banked:
            parts.append("paragon XP already banked: " + ", ".join(self.banked))
        if self.unknown:
            parts.append("paragon not read yet (next account sync): " + ", ".join(self.unknown))
        return "; ".join(parts) or None


def _fmt_xp(xp: float) -> str:
    """Short XP amount for log lines: 120000 -> '120k', 1050000 -> '1.05M'."""
    return f"{xp / 1e6:.2f}M" if xp >= 1e6 else f"{xp / 1e3:.0f}k"


# Towers the owner wants levelled up whatever their paragon (2026-11-07:
# "mermonkey and sky warden need more xp"). Neither has a paragon in
# data/tower_xp.json, so paragon_status never focused them; while either
# still has locked upgrades it counts as a focus tower at full closeness,
# like a tower one game from its paragon.
OWNER_XP_TOWERS = ("mermonkey", "skywarden")


def paragon_status(account: AccountState, cfg: PlannerConfig = DEFAULT_CONFIG) -> ParagonStatus:
    """Which owned towers still need XP for their paragon, and how much.

    For every tower that has a paragon in data/tower_xp.json:

    * paragon read as unlocked (account.paragons)          -> done
    * XP still needed = XP of the upgrades still locked + the paragon's
      price - the tower's unspent XP; nothing needed      -> banked
      (either it is unlocked already, or it can be unlocked right now)
    * every upgrade unlocked but the paragon never read    -> unknown: it
      may well be unlocked already, so no XP is steered to it until the
      account sync (xpspend.sync_all) has looked at its upgrade tree
    * otherwise                                            -> focus

    A focus tower's closeness is min(1, paragon_reach_xp / XP needed): a
    tower one Hard game (or less) from its paragon counts fully, one ten
    games away counts 10%. That makes finishing the nearest paragon worth
    more than spreading the same XP over several towers."""
    status = ParagonStatus([], [], [], [])
    for tower, prices in sorted(load_tower_xp_prices(cfg.tower_xp_path).items()):
        if prices.paragon is None or tower not in account.unlocked_towers:
            continue
        if account.paragons.get(tower):
            status.done.append(tower)
            continue
        have = account.upgrades(tower)
        locked_xp = sum(xp for path, tiers in enumerate(prices.upgrade_xp)
                        for tier, xp in enumerate(tiers, start=1) if tier > have[path])
        banked = float(account.tower_xp.get(tower) or 0.0)
        needed = max(0.0, locked_xp + prices.paragon_xp - banked)
        if needed <= 0:
            status.banked.append(tower)
        elif locked_xp == 0 and tower not in account.paragons:
            status.unknown.append(tower)
        else:
            closeness = min(1.0, cfg.paragon_reach_xp / needed)
            status.focus.append(ParagonGoal(tower, prices.paragon, needed, closeness))
    prices_all = load_tower_xp_prices(cfg.tower_xp_path)
    for tower in OWNER_XP_TOWERS:
        prices = prices_all.get(tower)
        if prices is None or prices.paragon is not None or tower not in account.unlocked_towers:
            continue          # a paragon tower is focused above already
        have = account.upgrades(tower)
        locked_xp = sum(xp for path, tiers in enumerate(prices.upgrade_xp)
                        for tier, xp in enumerate(tiers, start=1) if tier > have[path])
        needed = max(0.0, locked_xp - float(account.tower_xp.get(tower) or 0.0))
        if needed > 0:
            status.focus.append(ParagonGoal(tower, "every upgrade (owner)", needed, 1.0))
    status.focus.sort(key=lambda g: g.remaining_xp)
    return status


def paragon_share(s: StrategySpec, status: ParagonStatus) -> tuple[float, list[ParagonGoal]]:
    """(share of the strategy's tower XP that goes to focus towers, each
    weighted by its closeness - 0..1; the focus towers it feeds, most-fed
    first)."""
    share = s.share()
    fed = sorted(((share[g.tower] * g.closeness, g) for g in status.focus if share.get(g.tower)),
                 key=lambda wg: -wg[0])
    return sum(w for w, _ in fed), [g for _, g in fed]


# ---------------------------------------------------------------------------
# Progression tiers
# ---------------------------------------------------------------------------


def _all_maps() -> list[str]:
    return [m for m in MAPS if m not in EXCLUDED_MAPS]


BB_MODES = tuple(m for m in MODES if m not in EXCLUDED_MODES)  # the 14 medals


def _bb_curve(k: int, cfg: PlannerConfig) -> float:
    """Share of a map's black-border value held with ``k`` of its medals."""
    x = min(1.0, k / len(BB_MODES))
    return cfg.bb_linear_share * x + (1.0 - cfg.bb_linear_share) * x * x


def map_medal_count(account: AccountState, map_name: str) -> int:
    d = account.medals.get(map_name, {})
    return sum(1 for m in BB_MODES if d.get(m))


def black_border_value(account: AccountState, map_name: str, mode: str,
                       cfg: PlannerConfig = DEFAULT_CONFIG) -> float:
    """Points for earning the ``mode`` medal on ``map_name`` now: progress
    toward the map's black border (worth more the closer the map is to all
    medals) plus the CHIMPS medal's own value."""
    if account.has_medal(map_name, mode) or mode not in BB_MODES:
        return 0.0
    k = map_medal_count(account, map_name)
    v = cfg.w_bb * (_bb_curve(k + 1, cfg) - _bb_curve(k, cfg))
    if mode == "chimps":
        v += cfg.chimps_medal_value
    return v


# ---------------------------------------------------------------------------
# next_game
# ---------------------------------------------------------------------------


@dataclass
class _Cand:
    """One (map, mode, strategy) the bot could play next - a medal the
    account does not have yet, or (``first`` False, tier "ACH") an
    achievement plan replaying its beaten map/mode (_replay_allowed)."""
    map: str
    mode: str
    s: StrategySpec
    p: float
    n: int
    minutes: float
    xp_win: float
    mm: float
    first: bool                 # False only for an achievement replay (tier "ACH"); GamePlan.first_time
    value_win: float
    value_fail: float
    score: float
    notes: list[str]
    fail_minutes: float = 0.0   # expected minutes of a lost game
    ok: bool = True             # p clears its threshold (p_threshold)
    learned: bool = False       # map track already learned (no placement scan)
    missing: int = 0            # medals the map still lacks for its black border
    tier: str | None = None     # progression tier (TIERS); None = not winnable yet
    build: float = 0.0          # share of the game's tower XP that feeds the Hard build
    paragon: float = 0.0        # closeness-weighted share feeding unfinished paragons
    ach: float = 0.0            # XP-equivalent achievement value of a win
    achievements: tuple[str, ...] = ()  # achievements a win advances
    per_hour: float = 0.0       # objective: expected points per hour (score * 60)
    ease: int = 0               # map category: 3 beginner .. 0 expert (warm-up order)
    medal_value: float = 0.0    # what a win is worth in medals (pick_policy.medal_value)
    mph: float = 0.0            # expected medals per hour (pick_policy.medals_per_hour)


def _normalise_strategies(available: Iterable[Any] | None) -> dict[str, StrategySpec]:
    src = EXAMPLE_STRATEGIES if available is None else available
    if isinstance(src, Mapping):
        src = list(src.values())
    out: dict[str, StrategySpec] = {}
    for obj in src:
        s = StrategySpec.from_any(obj)
        out[s.id] = s
    return out


def _missing_towers(s: StrategySpec, account: AccountState) -> set[str]:
    """Unlocked towers of ``s`` that still lack upgrades its build wants."""
    return {t for t, cp in s.towers.items() if t in account.unlocked_towers
            and any(account.upgrades(t)[i] < cp[i] for i in range(3))}


def _candidates(account: AccountState, strategies: Mapping[str, StrategySpec],
                cfg: PlannerConfig, playable_maps: set[str] | None,
                paragons: ParagonStatus, replays: Iterable[str] = ()) -> list[_Cand]:
    """Every (open map, unearned mode, fitting strategy) with its win chance,
    duration, XP and Monkey Money value. Beaten (map, mode) pairs are skipped
    right here, so nothing downstream can ever pick a replay - except for
    the achievement plans named in ``replays`` (:func:`_replay_allowed`),
    whose beaten pairs come back with ``first`` False."""
    calib = _Calibration(account, strategies)
    durations = _Durations(account, cfg)
    usable = {sid: s for sid, s in strategies.items() if _strategy_available(s, account)[0]}
    replays = {sid for sid in replays if sid in usable and usable[sid].achievement}
    out: list[_Cand] = []
    # Hard-build towers: missing upgrades of a strategy that, with its full
    # build, would clear the Hard fallback bar on some open Hard-family medal.
    # Their tower XP is what turns Hard from "not yet" into "winnable".
    hard_build: set[str] = set()
    for m in _all_maps():
        if playable_maps is not None and m not in playable_maps:
            continue
        if not account.map_unlocked(m):
            continue
        cat = account.map_category(m)
        learned = durations.learned(m)
        for mode in MODES:
            if mode in EXCLUDED_MODES or not account.mode_unlocked(m, mode):
                continue
            beaten = account.has_medal(m, mode)
            if beaten and not replays:
                continue  # the owner's rule: never replay a beaten map/mode
            mm, _first, mm_src = estimate_mm(account, m, mode)
            for s in usable.values():
                if beaten and s.id not in replays:
                    continue  # ... unless an achievement plan needs it (docstring)
                if not _strategy_fits(s, m, cat, mode):
                    continue
                p, n = win_probability(account, s, m, mode, cfg, calib)
                r = strategy_readiness(s, account, mode)
                if (not beaten and mode in HARD_FAMILY and mode != "chimps" and r < 1.0
                        and p / r >= cfg.hard_fallback_p):
                    hard_build |= _missing_towers(s, account)
                game_min, _src = durations.game_minutes(s, m, mode)
                scan = durations.scan_minutes(m)
                t_full = game_min + cfg.overhead_minutes + scan
                t_fail = game_min * cfg.fail_time_frac + cfg.overhead_minutes + scan
                xp_win = game_xp(mode, cat)
                xp_fail = game_xp(mode, cat, fail_frac=cfg.fail_round_frac)
                notes = [f"p={p:.2f} (n={n})", f"{t_full:.1f} min"
                         + (f" incl. {scan:g} scan" if scan else ""),
                         f"mm {mm:.0f} ({mm_src}, {'replay' if beaten else 'first'})"]
                out.append(_Cand(m, mode, s, p, n, t_full, xp_win, mm, not beaten,
                                 value_win=0.0, value_fail=xp_fail, score=0.0, notes=notes,
                                 fail_minutes=t_fail, learned=learned,
                                 ok=p >= p_threshold(mode, cfg), ease=CATEGORY_EASE.get(cat, 0),
                                 missing=sum(not account.has_medal(m, x) for x in MODES)))
    _below_own_build_without_income(out, cfg)
    # XP + MM value. Tower XP counts extra where it unblocks the Hard roster
    # and, in games the planner is quite sure of (paragon_min_p), where it
    # brings a paragon closer (it must never make a riskier game look better).
    per_strategy: dict[str, tuple[float, float, list[ParagonGoal]]] = {}
    for c in out:
        if c.s.id not in per_strategy:
            hb = sum(sh for t, sh in c.s.share().items() if t in hard_build)
            per_strategy[c.s.id] = (hb, *paragon_share(c.s, paragons))
        hb, pf, feeds = per_strategy[c.s.id]
        if not (c.ok and c.p >= cfg.paragon_min_p):
            pf, feeds = 0.0, []
        xp_w = cfg.w_xp * (1.0 + cfg.hard_build_xp_weight * hb + cfg.paragon_xp_weight * pf)
        c.build, c.paragon = hb, pf
        c.value_win = c.xp_win * xp_w + cfg.w_mm * c.mm
        c.value_fail = c.value_fail * xp_w
        why = ([f"builds Hard roster {hb:.0%}"] if hb else []) \
            + (["paragon focus: " + ", ".join(g.label for g in feeds[:2])] if feeds else [])
        c.notes.insert(2, f"xp {c.xp_win:,.0f}x{xp_w:.2f}" + (f" ({'; '.join(why)})" if why else ""))
    return out


OWN_BUILD_MARGIN = 0.01   # how far under the map's own build a general one is kept


def _below_own_build_without_income(cands: list[_Cand], cfg: PlannerConfig) -> None:
    """In a mode with no income (Deflation), keep every general build's p
    just under that of the map's own build for the mode (is_own_map_build),
    when one is on offer: the own build was checked round by round to the
    last round in the damage model, a general one never was, and in such a
    mode nothing can be bought once the game runs.

    Tricky Tracks Deflation (2026-11-08, loss case 20261108_110044) went to
    solo_mortar at p=0.76 (NO_INCOME_GENERAL_CAP) over trickytracks_deflation
    at about 0.71: the mortar build's three snipers held rounds 31-46, the
    model rated rounds 47-54 at 0.59-1.2 from round 34 on, and round 49 took
    the 159 lives left. Up to 2026-11-02 map-specific builds had won 9 of 10
    Deflation games, general ones 29 of 38."""
    own: dict[tuple[str, str], float] = {}
    for c in cands:
        if _no_income(c.mode) and is_own_map_build(c.s, c.map):
            key = (c.map, c.mode)
            own[key] = max(own.get(key, 0.0), c.p)
    for c in cands:
        best = own.get((c.map, c.mode))
        if best is None or c.s.maps is not None or c.p < best:
            continue
        c.p = max(0.01, best - OWN_BUILD_MARGIN)
        c.ok = c.p >= p_threshold(c.mode, cfg)
        c.notes[0] = f"p={c.p:.2f} (n={c.n}, under the map's own build)"


def _own_builds_first(rest: list[_Cand]) -> list[_Cand]:
    """The last-resort list (sorted surest first) with each map/mode's own
    builds (is_own_map_build) moved ahead of the general builds for the same
    map/mode. The map/modes keep their order: each one's candidates fill the
    places its candidates had, own builds first, then the rest by p as before.

    Why: under a low model ceiling (ceiling_cap) every build of a map/mode is
    capped at about the same p, so the order among them says nothing about
    the map, and a build with one old loss sorts behind untested general
    builds. Last Resort Medium (ceiling 0.1, all builds near p=0.03) went to
    obyn_druid_poplust on 2026-11-10 19:22 and was lost at round 16 in 72 s,
    while its own build lastresort_medium (one loss, 2026-10-27, at round 40
    with 150 lives up to then) sat at p=0.024. Offline the general build is
    rated 0.06-0.5 in rounds 15-25 there and the map's own build 1.7 or more:
    the own build is the one checked round by round on that map's ground.
    The tiered candidates already put own builds first (_sort_key)."""
    slots: dict[tuple[str, str], list[int]] = {}
    for i, c in enumerate(rest):
        slots.setdefault((c.map, c.mode), []).append(i)
    out: list[_Cand] = list(rest)
    for key, idx in slots.items():
        group = [rest[i] for i in idx]
        # sorted() is stable: within own and general builds the p order stays
        group = sorted(group, key=lambda c: not is_own_map_build(c.s, c.map))
        for i, c in zip(idx, group):
            out[i] = c
    return out


def _tier(c: _Cand, cfg: PlannerConfig) -> str | None:
    """Progression tier of a first-time medal candidate (``c.ok`` already
    set), or None when its p is below every bar that applies to it: such a
    medal is not winnable yet and is never played."""
    if c.mode in HARD_FAMILY:
        if c.ok:
            return "H" if c.mode == "hard" else "HS"
        if c.mode != "chimps" and c.p >= cfg.hard_fallback_p:
            return "HF"
        return None
    # Medium/Easy: a game that mostly feeds the Hard roster's missing upgrades
    # is worth it at the Hard fallback bar; plain medals need their threshold.
    if c.build >= 0.5 and c.p >= cfg.hard_fallback_p:
        return "B"
    if c.ok:
        return "M" if c.mode in MEDIUM_FAMILY else "E"
    return None


# Within a tier, games the planner is at least this sure of go first, so a
# bonus (an achievement, more Monkey Money) never puts a shaky game ahead of
# a near-certain one: losses are never acceptable.
CONFIDENT_P = 0.85
# The most a build may be rated in a Hard-family mode it has no games in
# (win_probability): just under CONFIDENT_P.
UNTESTED_HARD_P = 0.84

# The owner's preferred plans: within a tier and confidence class they come
# first. Sniper Elite Defender + a radar village shoots the whole map from
# wherever there is room ("they can solo many maps"), the answer to maps
# with little land near the track.
PREFERRED_STRATEGIES = ("hard_sniper_elite",)


def _sort_key(c: _Cand) -> tuple:
    """Best first with reverse=True. With BLACK_BORDER_FIRST: the map's
    category (Beginner first), confident games, then the map lacking the
    fewest medals; then, as before: tier (the Hard family as one group,
    worked through HARD_MEDAL_ORDER one medal at a time), then confident
    games (p >= CONFIDENT_P), then the owner's preferred plans (PREFERRED_STRATEGIES),
    then (H/HS) learned tracks, then score - or p in HF, the
    tier that is about safety."""
    hard = c.tier in HARD_TIERS
    # the Hard family is one group, worked through medal by medal
    rank = -min(TIERS.index(t) for t in HARD_TIERS) if hard else -TIERS.index(c.tier)
    stage = -HARD_MEDAL_ORDER.index(c.mode) if hard and c.mode in HARD_MEDAL_ORDER else 0
    sure = 0 if c.tier == "HF" else 1     # HF: the fallback bar, below the mode's own
    confident = 1 if c.p >= CONFIDENT_P else 0
    # a map's own researched build (strategies/maps: one map only) and the
    # owner's preferred plans come first
    own_map = is_own_map_build(c.s, c.map)
    preferred = 1 if own_map or c.s.id in PREFERRED_STRATEGIES else 0
    learned = 1 if c.tier in ("H", "HS") and c.learned else 0
    within = c.p if c.tier == "HF" else c.score
    maps = -c.ease if HARD_MAPS_FIRST else c.ease     # expert maps first, or beginner first
    if HARD_MAPS_FIRST:
        # safer first among confident games: a map's own build, a learned
        # track - then the hardest map
        key = (rank, confident, stage, sure, preferred, learned, maps, within)
    else:
        key = (rank, confident, stage, sure, maps, preferred, learned, within)
    if BLACK_BORDER_FIRST:
        # the easiest map category first, confident games first in it, then
        # the map closest to its black border
        return (c.ease, confident, -c.missing) + key
    return key


def _open_unearned(account: AccountState, modes: Iterable[str]) -> bool:
    """Is any of ``modes`` open but not yet beaten on some unlocked map?"""
    return any(account.mode_unlocked(m, mode) and not account.has_medal(m, mode)
               for m in _all_maps() for mode in modes)


def _phase_reasons(account: AccountState, scored: list[_Cand], cands: list[_Cand],
                   cfg: PlannerConfig) -> list[str]:
    """Why the top tier is what it is (for the log). ``scored`` holds every
    first-time candidate, ``cands`` only the playable ones, best first."""
    if not cands:
        line = NOTHING_LEFT
        if scored:  # name the open medal that is closest to winnable
            b = max(scored, key=lambda c: c.p)
            line += (f" (closest: {b.map}/{b.mode} with {b.s.id} p={b.p:.2f}, "
                     f"needs {p_threshold(b.mode, cfg):.2f})")
        return [line]
    top = cands[0].tier
    # every open medal counted once, in the best tier it reaches
    count = {t: 0 for t in TIERS}
    seen: set[tuple[str, str]] = set()
    for c in cands:
        if (c.map, c.mode) not in seen:
            seen.add((c.map, c.mode))
            count[c.tier] += 1
    not_yet = len({(c.map, c.mode) for c in scored} - seen)
    reasons = [f"{top}: {PHASES[top]} (open medals by tier: "
               + ", ".join(f"{t}={count[t]}" for t in TIERS) + f"; not winnable yet: {not_yet})"]
    if TIERS is TIERS_WARM_UP and top in ("M", "E") and any(c.tier in ("H", "HS") for c in scored):
        reasons.append("warm-up order: Easy-family medals first, then Medium, then Hard "
                       "(the Hard medals already in reach wait their turn)")
    elif top in ("B", "M", "E"):
        hard = [c for c in scored if c.mode in HARD_FAMILY]
        if hard:
            b = max(hard, key=lambda c: c.p)
            reasons.append(f"no Hard-family medal clears its bar (best {b.map}/{b.mode}/{b.s.id} "
                           f"p={b.p:.2f}) - playing confident {top} medals for XP/unlocks "
                           f"until the roster is ready")
        elif _open_unearned(account, HARD_FAMILY):
            reasons.append("no strategy in the roster can play the open Hard-family medals yet")
        else:
            reasons.append("every open Hard-family medal is earned")
    if top == "HF":
        reasons.append(f"no Hard-family medal clears its threshold; best is p={cands[0].p:.2f} "
                       f">= fallback {cfg.hard_fallback_p:.2f}")
    return reasons


def _achievement_values(c: _Cand, goals: Mapping[str, AchievementGoal],
                        cfg: PlannerConfig) -> None:
    """Achievements a win of ``c`` advances, and their value."""
    names = []
    for g in goals.values():
        if c.mode in g.modes and (g.map is None or g.map == c.map):
            names.append(g.name)
    g = goals.get(c.s.achievement) if c.s.achievement else None
    # an achievement plan counts in the modes that advance its achievement (or
    # in any of its modes when the plan itself enforces the constraint)
    if g is not None and g.name not in names and (not g.modes or c.mode in g.modes):
        names.append(g.name)
    if names:
        c.achievements = tuple(names)
        c.ach = sum(goals[n].per_game_value(cfg) for n in names)
        c.notes.append("achievement: " + ", ".join(names))


def rank_games(account: AccountState, available_strategies: Iterable[Any] | None = None, *,
               config: PlannerConfig | None = None, playable_maps: Iterable[str] | None = None,
               achievements: tuple[Sequence[Mapping[str, Any]] | None, Mapping[str, Any] | None]
               | None = None, below_bar: bool = False, struck_too: bool = False,
               ) -> tuple[str, list[str], list[_Cand]]:
    """The candidates the bot may play, best first, plus the phase (top tier,
    or "NONE") and reasons for the log.

    Only first-time medals are candidates, and only those whose p clears the
    bar of a tier (see :func:`_tier`); with none left the phase is "NONE"
    and the first reason is :data:`NOTHING_LEFT`.

    ``below_bar``: also return the open medals under every bar (tier
    "LAST", surest first) after the tiered ones, so a caller that must not
    idle (the runner) still has a game when every tiered one is benched or
    used up; the phase is then "LAST" instead of "NONE".

    ``struck_too`` (with ``below_bar``): the last resorts that have struck
    out or are hopeless follow the others instead of being left out. The
    runner asks for them when every game of the shorter list is benched and
    none of those benches is one it may retry (see ``Bot.next_plan``).

    ``achievements``: (catalog, live state); default: loaded from the paths
    in the config (data/achievements.json, data/achievements_state.json)."""
    cfg = config or DEFAULT_CONFIG
    strategies = _normalise_strategies(available_strategies)
    catalog, ach_state = achievements if achievements is not None else load_achievements(cfg)
    goals = {g.name: g for g in wanted_achievements(account, ach_state, catalog)}
    # achievement plans only for wanted, bot-ready achievements
    strategies = {sid: s for sid, s in strategies.items() if _strategy_achievement_ok(s, goals)}
    pm = {canonical_map(m) for m in playable_maps} if playable_maps is not None else None
    paragons = paragon_status(account, cfg)
    scanned_at = (ach_state or {}).get("scanned_at") if isinstance(ach_state, Mapping) else None
    full_scan = isinstance(ach_state, Mapping) and ach_state.get("ended") == SCAN_REACHED_END
    replays = [sid for sid, s in strategies.items()
               if _replay_allowed(s, goals, account, scanned_at, full_scan)]
    scored = _candidates(account, strategies, cfg, pm, paragons, replays=replays)
    # achievement replays (first False) are ranked on their own below
    replayed = [c for c in scored if not c.first]
    scored = [c for c in scored if c.first]
    uniq = account.unique_map_wins()
    thresholds = sorted(v for v in CATEGORY_UNLOCK_WINS.values() if v > 0)

    for c in replayed:
        # a replay earns XP, a fifth of the Monkey Money and the achievement
        # step - no medal, black border or unlock
        _achievement_values(c, goals, cfg)
        minutes = c.p * c.minutes + (1 - c.p) * (c.fail_minutes or c.minutes * cfg.fail_time_frac)
        c.score = (c.p * (c.value_win + c.ach) + (1 - c.p) * (c.value_fail - cfg.loss_penalty)) / minutes
        c.per_hour = c.score * 60.0
        c.tier = "ACH" if c.ok else None
        c.notes.append(f"{c.per_hour:,.0f} pts/h")
        c.notes.append("achievement replay of a beaten map/mode" if c.ok
                       else f"below p threshold {p_threshold(c.mode, cfg)}: not replayed")
    # never under the bar (losses are unacceptable); surest first
    ach_replays = sorted((c for c in replayed if c.tier == "ACH"),
                         key=lambda c: (c.p >= CONFIDENT_P, c.p, c.score), reverse=True)

    for c in scored:
        # what a first win adds on top of XP and MM (all candidates are first-time)
        bb = black_border_value(account, c.map, c.mode, cfg)
        bonus = bb
        k = map_medal_count(account, c.map)
        c.notes.append(f"black border {k}->{k + 1}/{len(BB_MODES)} (+{bb:,.0f})")
        bonus += cfg.unlock_value * len(mode_unlocks(c.mode))
        if k == 0 and uniq < thresholds[-1]:  # no medal on this map yet
            u = cfg.unique_win_value
            if uniq + 1 in thresholds:
                u *= cfg.threshold_win_bonus
                c.notes.append(f"win #{uniq + 1} opens a category")
            bonus += u
            c.notes.append("new unique map")
        _achievement_values(c, goals, cfg)
        bonus += c.ach
        vw = c.value_win + bonus
        vf = c.value_fail - cfg.loss_penalty
        minutes = c.p * c.minutes + (1 - c.p) * (c.fail_minutes or c.minutes * cfg.fail_time_frac)
        score = (c.p * vw + (1 - c.p) * vf) / minutes
        score *= 1.0 + cfg.explore_bonus / math.sqrt(c.n + 1)
        c.per_hour = score * 60.0
        c.notes.append(f"{c.per_hour:,.0f} pts/h")
        c.tier = _tier(c, cfg)
        if not c.ok:
            c.notes.append(f"below p threshold {p_threshold(c.mode, cfg)}")
        if c.learned:
            c.notes.append("learned track")
        c.score = score
    # the one number games are compared by outside the tier order: expected
    # medals per hour (pick_policy.py, docs/pick_policy.md)
    from .pick_policy import annotate_candidates
    annotate_candidates(scored + replayed, account, cfg)
    # Playable: a tier, i.e. p clears the bar that applies. Achievement plans
    # never use the lower HF/B fallback bars (losses are unacceptable).
    cands = [c for c in scored if c.tier is not None and (c.ok or not c.s.achievement)]
    cands.sort(key=_sort_key, reverse=True)
    reasons = _phase_reasons(account, scored, cands, cfg)
    # Last resort, only when the caller asks (the runner does): the open
    # medals under every bar, surest first, after all the tiered games. The
    # owner's rule (2026-11-03) is never to idle while medals are open: at
    # 09:07 on 2026-11-04 every game over its bar was benched or lost and the
    # bot slept in 30-minute naps, the closest medal at p=0.74 against a 0.75
    # bar. CHIMPS and achievement plans are never played this way.
    #
    # Open medals with lives to spare come before one-life ones (Impoppable),
    # whatever their p: under the bar, a leak in a multi-life mode costs lives
    # while in a one-life mode it ends the game. The record up to 2026-11-07
    # says so plainly - last-resort multi-life games won 88 of 144 (61%), the
    # one-life ones 5 of 28 (18%) although their p was as high or higher
    # (Dark Castle, X Factor and Dark Path Impoppable lost at p=0.64-0.70;
    # Encrypted and Chutes Impoppable at round 96-98 with p=0.35). One-life
    # games are still played once no multi-life medal is left or all are
    # benched, so the bot never idles while medals are open.
    rest: list[_Cand] = []
    if below_bar:
        from .strategy import MODE_RULES
        open_rest = [c for c in scored
                     if c.tier is None and c.mode != "chimps" and not c.s.achievement]
        rest = [c for c in open_rest if not struck_out(account, c.s.id, c.map, c.mode)
                and (not hopeless(account, c.map, c.mode) or first_trial(account, c.s, c.map, c.mode))]
        if not rest:
            # Every last resort has struck out: play them anyway rather
            # than idle (owner rule, 2026-11-03).
            rest = open_rest
        # Multi-life before one-life, then map/modes some build can still
        # win before the ones every build has lost (map_struck_out), then
        # the most medals per hour (win chance x medal value / expected
        # minutes, pick_policy; it was the surest, which put a 0.66 game
        # that unlocks CHIMPS level with a 0.66 one that unlocks nothing).
        struck_maps = {(c.map, c.mode) for c in open_rest if map_struck_out(account, c.map, c.mode)}

        def surest_first(group: list[_Cand]) -> list[_Cand]:
            group.sort(key=lambda c: (not MODE_RULES.get(c.mode, {}).get("one_life"),
                                      (c.map, c.mode) not in struck_maps,
                                      c.p, c.mph, c.ease, c.score), reverse=True)
            return _own_builds_first(group)

        kept = {id(c) for c in rest}
        rest = surest_first(rest)
        if struck_too:
            # 2026-11-12 01:56: three Deflation medals were the only last
            # resorts not struck out, each benched for two days because its
            # plan was rated too low to start - and the bot napped with 61
            # medals open, the struck-out ones never offered.
            rest += surest_first([c for c in open_rest if id(c) not in kept])
        for c in rest:
            c.tier = "LAST"
            c.notes.append("last resort: under every bar, played rather than idling")
            if (c.map, c.mode) in struck_maps:
                c.notes.append(f"every build lost {c.map}/{c.mode} "
                               f"{map_mode_record(account, c.map, c.mode)[1]}x without a win: played last")
        if rest and not cands and not ach_replays:
            reasons.append(f"{PHASES['LAST']} (best {rest[0].map}/{rest[0].mode} "
                           f"with {rest[0].s.id} p={rest[0].p:.2f})")
    paragon_line = paragons.reason()
    if paragon_line:
        reasons.append(paragon_line)
    if goals:
        steer = [g.name for g in goals.values() if g.plannable]
        reasons.append(f"achievements: {len(goals)} incomplete single-player, "
                       f"{len(steer)} steerable" + (f" ({', '.join(steer[:6])}"
                                                   + (", ..." if len(steer) > 6 else "") + ")"
                                                   if steer else ""))
    if ach_replays:
        b = ach_replays[0]
        reasons.append(f"achievement replays: {len(ach_replays)} (best {b.map}/{b.mode} with "
                       f"{b.s.id} p={b.p:.2f}, for {', '.join(b.achievements) or b.s.achievement}) - "
                       f"after the first-time medals, before the last-resort games")
    phase = cands[0].tier if cands else ("ACH" if ach_replays else "LAST" if rest else "NONE")
    return phase, reasons, cands + ach_replays + rest


def next_game(account: AccountState, available_strategies: Iterable[Any] | None = None, *,
              config: PlannerConfig | None = None, playable_maps: Iterable[str] | None = None,
              achievements: tuple[Sequence[Mapping[str, Any]] | None, Mapping[str, Any] | None]
              | None = None, below_bar: bool = False,
              ) -> GamePlan | None:
    """Best next game, or None when no first-time medal is winnable (every
    open map/mode is beaten or below its p bar); the reason is logged.

    ``available_strategies``: StrategySpec / dict / objects (see StrategySpec);
    defaults to EXAMPLE_STRATEGIES. ``playable_maps`` restricts to maps the
    bot has placement data for. ``below_bar``: like the live runner
    (Runner.next_plan), fall back to the open medals under every bar
    (phase "LAST") instead of returning None - the bot never idles while
    medals are open."""
    phase, preasons, cands = rank_games(account, available_strategies, config=config,
                                        playable_maps=playable_maps, achievements=achievements,
                                        below_bar=below_bar)
    if not cands:
        log.info("%s", preasons[0])
        return None
    c = cands[0]
    mi = MODES[c.mode]
    hero = _pick_hero(c.s, account)
    reasons = list(preasons)
    chosen = (f"[{phase}] {c.map} / {c.mode} with {c.s.id}: score {c.score:,.0f}/min; "
              + ", ".join(c.notes))
    reasons.append(chosen)
    if len(cands) > 1:
        r = cands[1]
        reasons.append(f"runner-up {r.map}/{r.mode}/{r.s.id} score {r.score:,.0f}/min")
    if account.pending_tower_choices:
        reasons.append(f"pending tower choices: {account.pending_tower_choices}")
    xp_exp = c.p * c.xp_win + (1 - c.p) * game_xp(c.mode, account.map_category(c.map),
                                                    fail_frac=DEFAULT_CONFIG.fail_round_frac)
    return GamePlan(
        map=c.map, difficulty=mi.difficulty, mode=mi.ui_mode, mode_key=c.mode,
        strategy_id=c.s.id, hero=hero, reason=chosen,
        reasons=reasons, phase=phase, p_win=round(c.p, 3),
        expected_minutes=round(c.minutes, 1), expected_xp=round(xp_exp),
        expected_mm=round(c.p * c.mm), score=round(c.score, 1), first_time=c.first,
    )


def strategy_by_id(strategy_id: str, available_strategies: Iterable[Any] | None = None
                   ) -> StrategySpec | None:
    return _normalise_strategies(available_strategies).get(strategy_id)


def split_tower_xp(strategy: StrategySpec, xp: float) -> dict[str, float]:
    """Approximate per-tower XP for a game when the runner cannot OCR it
    (game XP is split by cash spent; cost_share approximates that)."""
    return {t: xp * sh for t, sh in strategy.share().items()}
