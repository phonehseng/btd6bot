"""The tables and small helpers the strategy executor reads: mode rules, threat answers,
income towers, camo backups, crosspath parsing.

Moved out of strategy.py unchanged (docs/consolidation_plan.md): the executor's modules
import them from here instead of from strategy.py, which imports them back so that
`from btd6bot.strategy import ANSWERS` keeps working.
"""
import logging
import re

from . import threats as TH
from . import towers as T

log = logging.getLogger("strategy")


# Executor.waiting once a tick found nothing left to buy in the plan or fill
# (Match.setup lets surplus() spend a no-income bank only after this).
PLAN_EXHAUSTED = "plan and fill exhausted"


MODE_FAMILY = {
    "easy": "easy", "primary_only": "easy", "deflation": "easy",
    "medium": "medium", "military_only": "medium", "apopalypse": "medium", "reverse": "medium",
    "hard": "hard", "magic_only": "hard", "double_hp": "hard", "half_cash": "hard", "abr": "hard",
    "impoppable": "impoppable", "chimps": "impoppable",
}
DIFFICULTY_ORDER = ["easy", "medium", "hard", "impoppable"]
MODE_TOWER_FILTER = {
    "primary_only": "primary", "military_only": "military", "magic_only": "magic",
}


# Round where each kind of threat first shows up, from data/rounds.json (built
# from the game's round data, standard and Alternate Bloons Rounds). The
# executor builds the answer a few rounds BEFORE it: DDTs, MOABs and the
# round-63 ceramic rush are too fast to answer after they appear.
_FIRST_KEYS = {"camo": "camo", "purple": "purple", "lead": "lead", "ceramic": "ceramic",
               "moab": "moab", "bfb": "bfb", "zomg": "zomg", "ddt": "ddt", "bad": "bad"}


def _first_appearance():
    import json
    from pathlib import Path
    try:
        d = json.loads((Path(__file__).resolve().parents[1] / "data" / "rounds.json")
                       .read_text(encoding="utf-8"))["first_appearance"]
        std = {k: d["standard"][v] for k, v in _FIRST_KEYS.items()}
        abr = {k: d["abr"][v] for k, v in _FIRST_KEYS.items()}
        return std, abr
    except (OSError, ValueError, KeyError):
        std = {"camo": 24, "purple": 25, "lead": 28, "ceramic": 38, "moab": 40,
               "bfb": 60, "zomg": 80, "ddt": 90, "bad": 100}
        abr = {"camo": 5, "purple": 15, "lead": 10, "ceramic": 32, "moab": 40,
               "bfb": 54, "zomg": 79, "ddt": 88, "bad": 99}
        return std, abr


_STD, _ABR = _first_appearance()
_STD["rush"] = _ABR["rush"] = 63   # 122 ceramics + 75 leads (14,413 RBE)
# camo in bulk: one camo-capable tower handles round 24's lone camo green, not
# camo ceramics (51) or camo leads (59; ABR 30) - those need "strong camo"
CAMO_LEAD_BULK = 5      # camo leads in one round that make it a strong-camo round


def _first_bulk_camo_lead(rounds):
    """The first round (data/rounds.json's per-round groups) that sends at
    least CAMO_LEAD_BULK camo leads, or None.

    ABR's first camo lead comes alone on round 24, and dating the
    strong-camo threat by first appearance made every ABR opening (a Fast
    Track start at round 22) buy a Radar Scanner village for it, though a
    ninja with acid pops one camo lead: Pat's Pond and Bloody Puddles ABR
    (2026-11-10) spent $3.7-4.3k of a $5k opening on it and lost rounds
    30 and 23. The bulk comes on ABR round 30 (9) and 59 (50); standard
    rounds start at 59 (50) either way."""
    found = []
    for r, v in rounds.items():
        n = sum(g.get("count", 0) for g in v.get("groups", [])
                if g.get("camo") and str(g.get("bloon", "")).lower().startswith("lead"))
        if n >= CAMO_LEAD_BULK:
            found.append(int(r))
    return min(found) if found else None


try:
    import json as _json
    from pathlib import Path as _Path
    _rounds = _json.loads((_Path(__file__).resolve().parents[1] / "data" / "rounds.json")
                          .read_text(encoding="utf-8"))
    _fa = _rounds["first_appearance"]
    _STD["camo_ceramic"], _ABR["camo_ceramic"] = _fa["standard"]["camo_ceramic"], _fa["abr"]["camo_ceramic"]
    _STD["camo_lead"], _ABR["camo_lead"] = (_first_bulk_camo_lead(_rounds[k]) or _fa[k]["camo_lead"]
                                            for k in ("standard", "abr"))
except (OSError, ValueError, KeyError):
    _STD.update(camo_ceramic=51, camo_lead=59)
    _ABR.update(camo_ceramic=51, camo_lead=30)
THREATS = sorted((r, t) for t, r in _STD.items())
ABR_SHIFT = {t: r for t, r in _ABR.items() if r != _STD.get(t)}


# What counts as an answer: (tower, path, min tier) - any one is enough.
ANSWERS = {
    # purple bloons are immune to fire, energy and plasma (Inferno Ring, wizard
    # bolts, plasma darts): needs plain sharp/explosive/cold damage too
    "purple": [("dart", 0, 0), ("boomerang", 0, 0), ("bomb", 0, 0), ("sniper", 0, 0),
               ("sub", 0, 0), ("buccaneer", 0, 0), ("ninja", 0, 0), ("ice", 0, 0),
               ("heli", 0, 0), ("ace", 0, 0), ("mortar", 0, 0), ("spike", 0, 0),
               ("druid", 0, 0), ("engineer", 0, 0), ("super", 0, 0)],
    # towers/tiers that detect camo (corrected from the game model: Night Vision
    # is 0-1-0, the Sub's own camo attack comes at 4-x-x, 3-x-x only strips
    # camo); spikes hit camo on the track without detection. Replaced below
    # by gamemodel.answers("camo") when the game model is available.
    "camo": [("dart", 3, 2), ("sniper", 2, 1), ("ninja", 0, 0), ("wizard", 3, 2),
             ("sub", 1, 4), ("village", 2, 2), ("spike", 0, 0), ("ice", 1, 2), ("ace", 2, 2),
             ("heli", 2, 2), ("mortar", 3, 1), ("dartling", 2, 1), ("buccaneer", 3, 2),
             ("super", 3, 2), ("mermonkey", 3, 1)],
    # the Alchemist's acid pops lead from tier 0 (game model)
    "lead": [("tack", 1, 3), ("bomb", 0, 0), ("boomerang", 3, 2), ("sniper", 1, 1), ("alchemist", 0, 0),
             ("wizard", 2, 1), ("mortar", 0, 0), ("dart", 1, 4), ("ninja", 3, 3), ("spike", 1, 2),
             ("super", 1, 2)],
    "ceramic": [("tack", 1, 3), ("boomerang", 1, 3), ("bomb", 2, 2), ("sniper", 1, 2), ("dart", 3, 3),
                ("heli", 1, 2), ("ninja", 1, 3), ("super", 0, 0), ("spike", 0, 0), ("druid", 1, 3)],
    # spike 2-3: MOAB SHREDR (x-3-x, extra MOAB-class damage; towers.py); without
    # it the Unsung Monkeys build (2-3-0 spikes) never passed coverage
    "moab": [("bomb", 2, 3), ("boomerang", 1, 4), ("tack", 1, 4), ("sniper", 1, 3), ("heli", 1, 3),
             ("dart", 3, 4), ("ninja", 3, 3), ("super", 0, 0), ("spike", 3, 3), ("spike", 2, 3),
             ("druid", 2, 4),
             ("wizard", 2, 4), ("ace", 0, 0), ("sub", 3, 3), ("buccaneer", 2, 4)],
    "bfb": [("tack", 1, 5), ("bomb", 2, 4), ("sniper", 1, 4), ("heli", 1, 4), ("boomerang", 1, 4), ("dart", 3, 4),
            ("super", 1, 3), ("ninja", 3, 4), ("spike", 3, 4), ("druid", 2, 4), ("tack", 1, 4),
            ("druid", 3, 5)],   # Avatar of Wrath 0-x-5 (the Dark Castle guide's druid line)
    # druid 2-3: Druid of the Jungle - its vines take whole non-MOAB bloons
    # anywhere on the map (bazaar_half_cash's round-63 answer, 2026-11-09)
    "rush": [("tack", 1, 4), ("bomb", 3, 3), ("ninja", 1, 4), ("super", 0, 0), ("wizard", 2, 3),
             ("dartling", 0, 0), ("boomerang", 1, 3), ("ice", 3, 3), ("druid", 2, 3)],
    "zomg": [("tack", 1, 5), ("bomb", 2, 4), ("sniper", 1, 4), ("super", 1, 3), ("heli", 1, 4), ("spike", 3, 4),
             ("boomerang", 1, 5), ("druid", 2, 4), ("ninja", 3, 4)],
    "ddt": [("sniper", 1, 4), ("bomb", 2, 4), ("heli", 1, 4), ("super", 1, 3), ("spike", 3, 4),
            ("ninja", 3, 4), ("boomerang", 1, 4), ("dart", 3, 4), ("druid", 3, 5)],
    # spike 5-x-x Super Mines and ace x-x-5 Flying Fortress: the damage model
    # (phase 2, 2026-11-12) rates one Super Mines alone at 2-9 on Impoppable
    # rounds 95-100 on Sunset Gulch, Sunken Columns and Bloonarius Prime, and
    # a Flying Fortress (with Etienne's camo) at 2.4-10 on Firing Range; the
    # late-game Impoppable map builds carry one of them (an answer to the
    # BAD answers the ZOMGs inside it too).
    "bad": [("super", 1, 4), ("bomb", 2, 5), ("sniper", 1, 5), ("ninja", 3, 5), ("spike", 3, 5), ("spike", 1, 5),
            ("ace", 3, 5), ("druid", 3, 5)],
}
ANSWERS["zomg"] += [a for a in ANSWERS["bad"] if a not in ANSWERS["zomg"]]


def _answers_from_game_model():
    """Camo and lead answers straight from the game's own model
    (gamemodel.answers: the lowest tier of each path that has it), so these
    two lists follow game updates. Spikes are kept as a camo answer: they hit
    camo on the track without detecting it. Hand lists stay when the model
    is missing."""
    try:
        from . import gamemodel
        if not gamemodel.available():
            return
        camo, lead = gamemodel.answers("camo"), gamemodel.answers("lead")
    except Exception as e:     # a broken model file must not stop the bot
        log.warning("game model answers unavailable: %r", e)
        return
    if camo:
        # + spikes (camo on the track) and the Radar Scanner village (lends camo)
        ANSWERS["camo"] = list(camo) + [a for a in ANSWERS["camo"] if a[0] in ("spike", "village")
                                        and a not in camo]
    if lead:
        ANSWERS["lead"] = list(lead)


# The hand-written table as written above, before the game model and the
# damage model add to it (tools/build_bloon_kb.py measures its new answers
# against these).
HAND_ANSWERS = {t: list(v) for t, v in ANSWERS.items()}


def _answers_from_damage_model():
    """Add the strength-threat answers the damage model found
    (counters.json "model_answers", derived by tools/build_bloon_kb.py):
    (tower, path, tier) where one tower is at least as strong against the
    threat's bloon as the median hand-listed answer. The hand table never
    accepted Glue, Desperado, Alchemist, Mermonkey, Skywarden, Engineer or
    Beast Handler for any strength threat, nor Ice and Dartling beyond the
    rush, so coverage() dropped every mode a build carried by them played
    without another listed tower (docs/tower_exclusions_audit.md item 3).
    Entries are only ever added, after the hand ones; the hand table stays
    whole when the data is missing."""
    try:
        found = (TH.counters().get("model_answers") or {}).get("answers") or {}
    except Exception as e:     # a broken data file must not stop the bot
        log.warning("damage-model answers unavailable: %r", e)
        return
    for threat, entries in found.items():
        if threat not in ANSWERS:
            continue
        have = set(ANSWERS[threat])
        for kind, path, tier in entries:
            entry = (kind, int(path), int(tier))
            if kind in T.TOWERS and entry not in have:
                ANSWERS[threat].append(entry)
                have.add(entry)


_answers_from_game_model()
_answers_from_damage_model()


def buyable_answers(threat):
    """The (tower, path, tier) answers the executor upgrades a standing tower
    toward by itself (Executor._generic_answer): for a strength threat only
    the hand-listed ones. The damage model's answers count wherever a build
    already has them (coverage, has_answer, the generators' and optimizer's
    answer steps), but the executor does not start buying toward one on
    its own: on Ascent Easy that took the plan's cash for a 4-0-0 Skywarden
    before the plan's own MOAB answer, and the plan ended three steps short.
    Camo and lead (from the game model) and purple are bought as before."""
    hand = HAND_ANSWERS.get(threat)
    if hand is None or threat in ("camo", "lead"):
        return ANSWERS.get(threat, [])
    return [a for a in ANSWERS.get(threat, []) if a in hand]


# Prices: CHIMPS is a Hard mode in the game (x1.08), not Impoppable (x1.2);
# MODE_FAMILY keeps it with Impoppable for difficulty order (min_difficulty).
PRICE_FAMILY = dict(MODE_FAMILY, chimps="hard")
UNREAD_RETRY_S = 10.0   # seconds before a path whose price was not read is tried again
RESERVED_CELLS = 4      # a tower placed by role keeps this far from a later step's exact spot


# Towers that belong at the end of the track: spike factories throw their
# spikes onto the last stretch and catch what leaks past everything else.
EXIT_KINDS = {"spike"}


# camo-requiring threats also need camo on the answering tower (or village MIB)
NEEDS_CAMO = {"ddt"}
STRONG_CAMO = {"camo_ceramic", "camo_lead"}
RADAR = ("village", 2, 2)   # Radar Scanner: every tower in range sees camo


def strong_camo(builds):
    """builds: iterable of (kind, tiers). Village Radar Scanner, or at least two
    camo-capable towers upgraded to tier 3+ on some path."""
    n = 0
    for kind, tiers in builds:
        if kind == RADAR[0] and tiers[RADAR[1] - 1] >= RADAR[2]:
            return True
        for k, path, tier in ANSWERS["camo"]:
            if k == kind and (path == 0 or tiers[path - 1] >= tier) and max(tiers) >= 3:
                n += 1
                break
    return n >= 2


# What each mode changes. Used by the executor (spending), match loop
# (starting rounds) and runner (map model key).
MODE_RULES = {
    "easy":          {"start_round": 1, "end_round": 40, "lives": 200},
    "primary_only":  {"start_round": 1, "end_round": 40, "lives": 200},
    "deflation":     {"start_round": 31, "end_round": 60, "lives": 200, "income": False,
                      "buy_all_upfront": True},
    "medium":        {"start_round": 1, "end_round": 60, "lives": 150},
    "military_only": {"start_round": 1, "end_round": 60, "lives": 150},
    # Apopalypse is won at round 60 (the Apopalypse Mod's EndRound,
    # data/game_model/difficulties.json; btd6bot/apopalypse.py), not 100 -
    # that is the Survivor achievement, in freeplay. With 100 here a Fast
    # Track game was planned from round 25 (optimize_builds.fast_track_start:
    # a quarter of the rounds); the game starts it at round 15.
    "apopalypse":    {"start_round": 1, "end_round": 60, "lives": 150, "continuous": True},
    "reverse":       {"start_round": 1, "end_round": 60, "lives": 150, "reversed": True},
    "hard":          {"start_round": 3, "end_round": 80, "lives": 100},
    "magic_only":    {"start_round": 3, "end_round": 80, "lives": 100},
    "double_hp":     {"start_round": 3, "end_round": 80, "lives": 100, "tough_moabs": True},
    "half_cash":     {"start_round": 3, "end_round": 80, "lives": 100, "half_cash": True},
    "abr":           {"start_round": 3, "end_round": 80, "lives": 100,
                      "threat_shift": ABR_SHIFT},
    "impoppable":    {"start_round": 6, "end_round": 100, "lives": 1, "one_life": True},
    "chimps":        {"start_round": 6, "end_round": 100, "lives": 1, "one_life": True,
                      "no_sell": True, "no_income_towers": True, "no_mk": True, "no_powers": True},
}
INCOME_TOWERS = {"farm"}  # banana farms


def _income_upgrades():
    """{(tower, path, tier)}: every upgrade tier whose own note in towers.py
    is about cash (it names "income" or "cash"; a note ending in "?" is
    unconfirmed and left out). Executor._is_income asks whether a target's
    top tier on a path is one of them.

    A tier-5 capstone whose note leads with another effect is not income:
    Spirit of the Forest ("vines, income") is bought for its vines, and its
    cash is only a side effect. Tiers above an income tier are judged by
    their own notes too: Elite Sniper, Special Poperations, Bloon Master
    Alchemist and Monkeyopolis do damage or other work in CHIMPS, where the
    income tiers below them pay nothing (the path is bought through them).

    It used to be only Merchantman and Bloon Trap, so CHIMPS (no income) and
    Deflation (no cash at all) could still buy Supply Drop snipers, Support
    Chinooks, Lead to Gold alchemists, Jungle's Bounty druids and Monkey
    Town villages - tiers that pay nothing there - with cash the defence
    needed. Then, for a while, every tier from the first income tier up
    counted, and CHIMPS refused Elite Sniper, Special Poperations, Bloon
    Master Alchemist and Spirit of the Forest (the druid's MOAB answer in
    ANSWERS is "path 2 tier 4 or more"; a 0-4-x druid stays income, its
    tier-5 is bought through it)."""
    word = re.compile(r"\b(income|cash)\b", re.IGNORECASE)
    found = set()
    for kind, facts in T.TOWERS.items():
        for path, ups in enumerate(facts["upgrades"], start=1):
            for up in ups:
                note = (up.get("notes") or "").strip()
                if note.endswith("?") or not word.search(note):
                    continue
                lead = note.split(",")[0]
                if up["tier"] == 5 and not word.search(lead):
                    continue  # a capstone bought for its first effect
                found.add((kind, path, up["tier"]))
    return found


# income tiers (tower, path, tier): Merchantman to Trade Empire buccaneers,
# Bloon Trap engineers, Supply Drop snipers, Support Chinooks, Lead/Rubber
# to Gold alchemists, Jungle's Bounty druids, Monkey Town/City villages,
# farm upgrades
INCOME_UPGRADES = _income_upgrades()


def _village_keystones():
    """{(path, tier): name} of the village tiers a one-life plan never sets
    aside (Executor._keep_waiting), from towers.py: the discount tiers (their
    note says "discount": Monkey Business, Monkey Commerce) and the Monkey
    Intelligence Bureau, which lets every tower near it pop every bloon."""
    out = {}
    for path, ups in enumerate(T.TOWERS["village"]["upgrades"], start=1):
        for up in ups:
            discount = (up.get("notes") or "").strip().lower() == "discount"
            if discount or up["name"] == "Monkey Intelligence Bureau":
                out[(path, up["tier"])] = up["name"]
    return out


VILLAGE_KEYSTONES = _village_keystones()


# Towers tried, in order, for the implicit panic step (when a strategy lists none).
# The hand list comes first; every other tower that pops bloons on its own
# from 0-0-0 follows, cheapest first (_more_kinds, added below once the
# threat data is loaded). A game whose rules or constraints allowed none of
# the eight had no panic tower but the dart (docs/tower_exclusions_audit.md
# item 12).
PANIC_KINDS = ["tack", "dart", "sniper", "ninja", "wizard", "boomerang", "engineer", "spike"]


def _targeted_abilities():
    """{ability name: {"hero", "level"}} for the abilities a `do: ability`
    step may press: a hero ability that is pressed and then given a tower
    with a click (Executor._try_ability, Game.targeted_ability). The hero
    and the unlock level come from towers.HEROES."""
    out = {}
    for hero, h in T.HEROES.items():
        for ab in h.get("abilities", []):
            if ab["name"] in ("Blood Sacrifice",):
                out[ab["name"]] = {"hero": hero, "level": ab["level"]}
    return out


TARGETED_ABILITIES = _targeted_abilities()


def final_build(strat, account=None):
    """{kind: [p1, p2, p3]} the plan ends with (plan + answers), each path capped
    at what the account has unlocked (unknown upgrades count as locked above
    tier 2: tiers 1-2 are cheap and usually unlockable in-game)."""
    answer_steps = [a for v in (strat.get("answers") or {}).values() for a in v]
    places = [st for st in strat.get("plan", []) + answer_steps if st.get("do") == "place"]
    ids = {st["id"]: st["kind"] for st in places if st.get("id") and st.get("kind")}
    build = {}
    for st in places:
        if st.get("kind") not in (None, "hero"):
            build.setdefault(st["kind"], [0, 0, 0])
    steps = strat.get("plan", []) + [a for v in (strat.get("answers") or {}).values() for a in v]         + strat.get("fill", [])
    for st in steps:
        if st.get("do") != "upgrade":
            continue
        kind = st.get("kind") or ids.get(st.get("id"))
        if kind not in T.TOWERS:
            continue
        have = build.setdefault(kind, [0, 0, 0])
        tgt = parse_cross(st["to"])
        for i in range(3):
            have[i] = max(have[i], tgt[i])
    if account is not None:
        for kind, tiers in build.items():
            build[kind] = [min(t, reachable_tier(account, kind, i)) for i, t in enumerate(tiers)]
    return build


def invested_cash(strat):
    """{kind: dollars} the strategy's `plan` steps put into each tower type
    (Medium prices from towers.py), or None when the plan places no towers.

    Tower XP is split between tower types by the cash invested in them at
    each round end (docs/tower_xp.md), so this is what the planner uses to
    estimate which towers a game levels up. Only the `plan` section counts:
    `fill`, `panic` and `answers` depend on how the game goes. Heroes are
    left out, as the game leaves them out of the split."""
    kinds = {}    # placed tower id -> kind
    tiers = {}    # placed tower id -> [p1, p2, p3] it ends the plan with
    for st in strat.get("plan") or []:
        kind = st.get("kind")
        if st.get("do") == "place" and kind in T.TOWERS:
            tid = st.get("id") or f"#{len(kinds)}"   # unnamed towers stay separate
            kinds.setdefault(tid, kind)
            tiers.setdefault(tid, [0, 0, 0])
        elif st.get("do") == "upgrade" and st.get("to"):
            # by id: that tower; by kind only: every placed tower of the kind
            targets = [st["id"]] if st.get("id") in tiers else \
                [tid for tid, k in kinds.items() if k == kind and not st.get("id")]
            want = parse_cross(st["to"])
            for tid in targets:
                tiers[tid] = [max(a, b) for a, b in zip(tiers[tid], want)]
    cash = {}
    for tid, kind in kinds.items():
        cash[kind] = cash.get(kind, 0) + T.total_cost(kind, tuple(tiers[tid]))
    return cash or None


def reachable_tier(account, kind, path0):
    """Highest tier on path (0-based) this account has, or can unlock before the
    game: unlocked tiers, plus tiers 1-2 when the tower has banked XP for them."""
    unl = account.upgrades(kind)[path0]
    xp = float((account.tower_xp or {}).get(kind, 0) or 0)
    if unl < 2 and xp >= 1200:
        return 2
    if unl < 1 and xp >= 300:
        return 1
    return unl


# Camo backups, best first: (kind, crosspath) giving strong camo help.
# The hand list comes first; then, for every other tower, its cheapest
# crosspath that strong_camo counts (a camo answer at tier 3 or more),
# cheapest first (_camo_backups_from_data). The six were the only ones
# tried, so a mode or constraint that allowed none of them had no backup
# (docs/tower_exclusions_audit.md item 12).
CAMO_BACKUPS = [("village", "0-2-0"), ("dart", "0-2-3"), ("sniper", "3-2-0"),
                ("ninja", "3-0-0"), ("wizard", "0-0-3"), ("sub", "3-0-0")]


def pops_on_its_own(kind):
    """Does a bare tower of this kind (0-0-0) pop bloons by itself? The game
    model's verdict (threats.gm_can: it pops some property), else the hand
    facts' attacks. A Glue Gunner, a village or a farm do not."""
    if kind not in T.TOWERS or kind in INCOME_TOWERS or TH.tower_facts(kind).get("needs_aim"):
        return False
    verdicts = [TH.gm_can(kind, (0, 0, 0), prop) for prop in ("black", "white", "purple", "lead")]
    if any(v is not None for v in verdicts):
        return any(verdicts)
    return bool(TH.attacks(kind, (0, 0, 0)))


def _more_kinds(hand, max_price=None):
    """The towers that pop on their own and stand on land (not on water
    only), not in `hand`, cheapest first; with max_price, only those whose
    Medium price is at most that."""
    out = [k for k in T.TOWERS if k not in hand and pops_on_its_own(k)
           and (T.TOWERS[k].get("placement") or "land") != "water"
           and (max_price is None or T.tower_cost(k) <= max_price)]
    return sorted(out, key=lambda k: (T.tower_cost(k), k))


def _camo_backups_from_data():
    """(kind, crosspath) for every tower not in CAMO_BACKUPS: its cheapest
    legal crosspath with a tier of 3 or more at which ANSWERS["camo"] (the
    game model's camo detection) counts it - what strong_camo needs from a
    tower - cheapest first. Not for towers that must be aimed, income
    towers or water-only towers (the map is unknown)."""
    listed = {k for k, _ in CAMO_BACKUPS}
    out = []
    for kind in T.TOWERS:
        if kind in listed or kind in INCOME_TOWERS or TH.tower_facts(kind).get("needs_aim") \
                or (T.TOWERS[kind].get("placement") or "land") == "water":
            continue
        best = None
        for tiers in TH.all_crosspaths():
            if max(tiers) < 3:
                continue
            if any(k == kind and (path == 0 or tiers[path - 1] >= tier) for k, path, tier in ANSWERS["camo"]):
                cost = T.total_cost(kind, tiers)
                if best is None or cost < best[0]:
                    best = (cost, tiers)
        if best is not None:
            out.append((best[0], kind, "-".join(map(str, best[1]))))
    return [(kind, cross) for _, kind, cross in sorted(out)]


PANIC_KINDS += _more_kinds(PANIC_KINDS)
CAMO_BACKUPS += _camo_backups_from_data()


def camo_backup(strat, account=None, mode=None):
    """Steps adding strong camo when the strategy's own build lacks it: the best
    backup this account has unlocked and the mode allows. [] if not needed."""
    if strong_camo(final_build(strat, account).items()):
        return []
    cons = strat.get("constraints") or {}
    allowed = cons.get("allowed_towers")
    only = MODE_TOWER_FILTER.get(mode)
    for kind, cross in CAMO_BACKUPS:
        if allowed is not None and kind not in allowed:
            continue
        if kind in (cons.get("forbidden_towers") or ()):
            continue
        if only and T.TOWERS[kind]["category"] != only:
            continue
        if account is not None:
            if kind not in account.unlocked_towers:
                continue
            need = parse_cross(cross)
            if any(n > reachable_tier(account, kind, i) for i, n in enumerate(need)):
                continue
        sid = f"camo_{kind}"
        place = {"do": "place", "id": sid, "kind": kind}
        place.update({"role": "support", "near": [st["id"] for st in strat.get("plan", [])
                                                 if st.get("do") == "place" and st.get("id")][:4],
                      "near_radius": 8} if kind == "village" else {"role": "dps", "segment": [0.0, 0.7]})
        return [place, {"do": "upgrade", "id": sid, "to": cross}]
    return []


def coverage(strat, mode, account=None):
    """(ok, missing): does the strategy's final build answer every threat that
    appears in this mode's rounds, given the account's unlocked upgrades?"""
    backup = camo_backup(strat, account, mode)
    if backup:
        strat = dict(strat, answers=dict(strat.get("answers") or {}, camo_ceramic=backup))
    build = final_build(strat, account)
    r = rules(mode)
    start, end = r.get("start_round", 1), r.get("end_round", 80)
    shift = r.get("threat_shift", {})

    # tower instances per kind (the build is per kind; strong camo counts towers)
    answer_steps = [a for v in (strat.get("answers") or {}).values() for a in v]
    copies = {}
    for st in strat.get("plan", []) + answer_steps:
        if st.get("do") == "place" and st.get("kind") in build:
            copies[st["kind"]] = copies.get(st["kind"], 0) + 1

    # the final build as towers for threats.covers (copies of a kind share its tiers)
    towers = [(f"{k}{i}", k, tuple(t)) for k, t in build.items() for i in range(copies.get(k, 1))]
    use_sigs = TH.available()

    def answered(threat):
        if threat in STRONG_CAMO:
            return strong_camo([(k, t) for k, t in build.items() for _ in range(copies.get(k, 1))])
        if threat == "ddt" and use_sigs:
            # the DDT-tier tower itself must hurt DDTs (camo + lead + black at once)
            sig = TH.sig_from_name("ddt")
            for kind, path, tier in ANSWERS["ddt"]:
                tiers = build.get(kind)
                if tiers is not None and (path == 0 or tiers[path - 1] >= tier) and \
                        TH.covers(towers, sig, poppers={t[0] for t in towers if t[1] == kind})[0]:
                    return True
            return False
        if threat in NEEDS_CAMO and not answered("camo"):
            return False
        for kind, path, tier in ANSWERS.get(threat, []):
            tiers = build.get(kind)
            if tiers is not None and (path == 0 or tiers[path - 1] >= tier):
                return True
        return False

    missing = [t for rnd, t in THREATS if shift.get(t, rnd) <= end and not answered(t)]
    if use_sigs:
        # Bloons the build cannot pop at all (threats.py), from this mode's own
        # rounds. Fine if the final build pops them, or if the Executor can buy
        # a tower that does in-game (allowed by the mode, the strategy's
        # constraints and the account; land towers only, as the map is unknown).
        kinds = _answer_kinds(strat, mode, account)
        for need in TH.calendar(TH.set_for_mode(mode), start, end):
            sig = TH.sig_from_name(need)
            if need in missing or TH.covers(towers, sig)[0]:
                continue
            if not constraints(strat).get("no_answers") and any(
                    TH.covering_crosspaths(k, sig, towers, caps) for k, caps in kinds):
                continue
            missing.append(need)
    return (not missing), missing


def _water_fits(strat, kind):
    """Does this water tower reach the track on every map the strategy is
    for? Only for a strategy pinned to maps (planner.maps, or its `map`),
    each with a data/map_fit.json fit for the tower of at least the
    planner's FULL_FIT on its early or late side. Unknown maps: no."""
    maps = (strat.get("planner") or {}).get("maps") or ([strat["map"]] if strat.get("map") else None)
    if not maps:
        return False
    try:
        from . import mapfit
        from .planner import FULL_FIT
        fits = mapfit.load()
    except Exception:          # no fit data: the map is as good as unknown
        return False
    for m in maps:
        fit = ((fits.get(m) or {}).get("towers") or {}).get(kind)
        if not fit or max(fit.get("early", 0), fit.get("late", 0)) < FULL_FIT:
            return False
    return True


def _answer_kinds(strat, mode, account=None):
    """[(kind, caps)] towers the Executor could buy as an answer in this mode:
    the mode's category, the strategy's constraints, the account's unlocks;
    no income towers, no towers that must be aimed. Water towers only for a
    strategy pinned to maps where they reach the track (_water_fits): all
    water towers were left out "as the map is unknown", which held against
    subs and buccaneers on the very maps built for them
    (docs/tower_exclusions_audit.md item 12)."""
    c = constraints(strat)
    only = MODE_TOWER_FILTER.get(mode)
    out = []
    for kind, facts in T.TOWERS.items():
        if kind in INCOME_TOWERS or (only and facts["category"] != only):
            continue
        if (c.get("allowed_towers") is not None and kind not in c["allowed_towers"]) \
                or kind in (c.get("forbidden_towers") or ()):
            continue
        if TH.tower_facts(kind).get("needs_aim"):
            continue
        if (facts.get("placement") or "land") == "water" and not _water_fits(strat, kind):
            continue
        if account is not None and kind not in account.unlocked_towers:
            continue
        caps = [reachable_tier(account, kind, i) if account is not None else 5 for i in range(3)]
        out.append((kind, caps))
    return out


def rules(mode):
    return MODE_RULES.get(mode, MODE_RULES["hard"])


def constraints(strat):
    return dict(strat.get("constraints") or {})


def _norm(s):
    return "".join(c for c in str(s).lower() if c.isalnum())


# Refused spots are learned onto the map for every later game (MapModel.refuse,
# a 3x3 square each). A long run of refused CLICKS (spots the probe passed)
# that places nothing points at the game, not the ground: on Sunset Gulch
# Medium (2026-11-02) the hero was "refused" at 10 spots in 8 s, then a sniper
# was accepted beside them. Learned refusals had grown from 765 to 2,444 of the
# map's 4,326 legal cells; the bot found 4 usable cells, placed one sniper and
# lost at round 53 with $54,839 it could not spend.
SUSPECT_CLICK_STREAK = 4


def refusals_are_trusted(click_refusals, placed):
    """False when the refusals of one Game.place call should not be learned
    for the map: SUSPECT_CLICK_STREAK or more refused clicks and no tower
    placed. They are still avoided for the rest of the game."""
    return placed or click_refusals < SUSPECT_CLICK_STREAK


def parse_cross(s):
    return [int(c) for c in str(s).split("-")]


def legal_cross(t):
    """3 tiers 0..5, at most two paths used, at most one above tier 2."""
    return (len(t) == 3 and all(0 <= x <= 5 for x in t)
            and sum(x > 0 for x in t) <= 2 and sum(x > 2 for x in t) <= 1)


def _all_steps(strat):
    out = []
    for key in ("plan", "fill", "panic"):
        out += [(key, s) for s in (strat.get(key) or [])]
    for threat, steps in (strat.get("answers") or {}).items():
        out += [(f"answers.{threat}", s) for s in (steps or [])]
    return out


def _gives_discount(kind, tiers):
    """Does a tower of `kind` with these tiers take money off prices near it
    (a Monkey Village's Monkey Business / Commerce, economy.village_discount)?"""
    if kind != "village":
        return False
    from .economy import village_discount
    # the discount is the bottom path's (Monkey Business, Commerce): read on
    # that path alone, so a target of any crosspath is judged
    return village_discount((0, 0, tuple(tiers)[2])) > 0


def _paragon_kinds(plan):
    """{tower kind: towers of it the plan places} for every kind a
    `do: paragon` step of the plan names (Executor.kind_allowed)."""
    kinds = {st.get("kind") for st in plan if st.get("do") == "paragon"}
    return {k: sum(1 for st in plan if st.get("do") == "place" and st.get("kind") == k) for k in kinds}


def _hero_fits(h, c):
    """Does hero h satisfy the constraints c (required/allowed/forbidden/land_only)?"""
    if h is None:
        return False
    if c.get("required_hero") and h != c["required_hero"]:
        return False
    if c.get("allowed_heroes") is not None and h not in c["allowed_heroes"]:
        return False
    if h in (c.get("forbidden_heroes") or ()):
        return False
    if c.get("land_only") and T.HEROES.get(h, {}).get("placement") == "water":
        return False
    return True
