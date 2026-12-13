"""What the build may use: allowed kinds and steps, tower caps, income rules."""
from . import towers as T
from .strategy_tables import INCOME_TOWERS
from .strategy_tables import INCOME_UPGRADES
from .strategy_tables import MODE_TOWER_FILTER
from .strategy_tables import _hero_fits
from .strategy_tables import _more_kinds
from .strategy_tables import parse_cross



def tower_before_hero(strat, plan):
    """Move the plan's first tower ahead of a leading hero step, for a
    build that writes `starter: none` and not `hero_opens: true`.

    defended() does not count a lone hero unless the build says
    hero_opens, and `starter: none` leaves nothing else to put down. A
    hero-first CHIMPS plan spends $585-650 of its $650 on the hero, so
    its first tower never fits: the round was refused (Another Brick,
    2026-12-13 04:27-04:30), and while ce10c990 counted the hero anyway
    Another Brick, Cargo and Enchanted Glade started round 6 with the
    hero alone and lost it (04:55-05:12). With the tower first the round
    opens defended and the hero follows on the next cash.

    The death-round replay (retry.rate_round) rates the plan in this order
    too. It used to rate the hero-first order, so Cargo, Cornfield and
    Enchanted Glade CHIMPS rated round 6 at 1.35, 0.88 and 1.26 while the
    bot played one tower and could not afford the hero; all three lost
    round 6 on 2026-12-13 12:33-12:37. The played order rates 0.81, 0.43
    and 0.79."""
    if strat.get("starter") != "none" or strat.get("hero_opens"):
        return plan
    places = [i for i, st in enumerate(plan) if st.get("do") == "place"]
    if not places or plan[places[0]].get("kind") != "hero":
        return plan
    tower = next((i for i in places[1:] if plan[i].get("kind") != "hero"), None)
    if tower is None:
        return plan
    # the tower step moves up, so steps that act on the hero stay behind it
    hero = places[0]
    return plan[:hero] + [plan[tower]] + plan[hero:tower] + plan[tower + 1:]


class PermissionsMixin:
    # -- constraints --------------------------------------------------------------
    def _hero_placeable(self):
        c = self.c
        if c.get("place_hero") is False or c.get("hero_allowed") is False:
            return False
        if not (c.get("required_hero") or c.get("allowed_heroes") is not None
                or c.get("forbidden_heroes") or c.get("land_only")):
            return True
        return _hero_fits(getattr(self.g, "hero", None), c)

    # Towers that hold rounds 1-5 cheaply: a plan that opens with one gets no
    # dart prepended (_with_opener), and a one-life game tries them in this
    # order for its starter (Match._starter_steps). The hand six come first,
    # then every other tower that pops on its own and costs no more than the
    # dearest of them, cheapest first: Desperado, Mermonkey, Skywarden,
    # Beast Handler and Engineer got hotkeys and were never added
    # (docs/tower_exclusions_audit.md item 12).
    HAND_OPENERS = ("dart", "tack", "boomerang", "sniper", "sub", "wizard")
    CHEAP_OPENERS = HAND_OPENERS + tuple(_more_kinds(HAND_OPENERS, max(T.tower_cost(k) for k in HAND_OPENERS)))

    def _with_opener(self, plan):
        """Rounds 1-5 leak when a plan opens with one slow/expensive tower (seen:
        lone base Ninja on Medium). Prepend a $200 Dart near the entrance unless
        the plan already opens cheap or the mode/constraints forbid darts.

        A plan that opens with its hero under `starter: none` first has the
        first tower moved ahead of the hero (_tower_before_hero)."""
        plan = self._tower_before_hero(plan)
        if self.rules.get("start_round", 1) > 5 or self.rules.get("buy_all_upfront"):
            return plan  # no early rounds to hold (Deflation starts at 31 on fixed cash)
        first = next((st for st in plan if st.get("do") == "place"), None)
        if first is None or first.get("kind") in self.CHEAP_OPENERS + ("hero",):
            return plan  # a hero (or cheap tower) already holds the early rounds
        cons = self.strat.get("constraints") or {}
        if self.strat.get("achievement") or cons:
            return plan  # constrained plans are exact; never add towers to them
        if not self.kind_allowed("dart"):
            return plan
        return [{"do": "place", "id": "opener", "kind": "dart", "role": "dps",
                 "segment": [0.05, 0.45]}] + plan

    def _tower_before_hero(self, plan):
        """The plan in the order it is played: tower_before_hero()."""
        return tower_before_hero(getattr(self, "strat", None) or {}, plan)

    def kind_allowed(self, kind):
        """May a tower of this kind be placed at all in this game?"""
        if kind == "hero":
            return self.hero_ok
        if kind not in T.TOWERS:
            return False
        if not T.TOWERS[kind].get("hotkey"):
            # it cannot be picked up (Game.hold): a threat answer chose a
            # Mermonkey, which has no hotkey bound, on every tick of a game
            return False
        if self.allowed is not None and kind not in self.allowed:
            return False
        if kind in self.forbidden:
            return False
        cap = (getattr(self, "paragon_kinds", None) or {}).get(kind)
        if cap is not None and sum(1 for p in self.g.towers.values() if p.kind == kind) >= cap:
            # every other tower of a Paragon's kind is sacrificed into it, and
            # its cash shares the slider's cap (paragon.slider_max_bounds):
            # nothing but the plan's own towers of that kind is bought
            return False
        if self.land_only and T.TOWERS[kind].get("placement") == "water":
            return False
        if self.no_income and kind in INCOME_TOWERS:
            return False
        only = MODE_TOWER_FILTER.get(self.mode)
        if only and T.TOWERS[kind]["category"] != only:
            return False
        return True

    def _is_income(self, kind, target):
        """True when target (tiers per path) ends on an income tier on some
        path (INCOME_UPGRADES), or the kind is an income tower. A target past
        the income tiers (an 0-0-5 alchemist) is judged by its own tier."""
        if kind in INCOME_TOWERS:
            return True
        return any((kind, path, target[path - 1]) in INCOME_UPGRADES for path in (1, 2, 3))

    def _income_pays_nothing(self):
        """True where an income tier earns nothing: CHIMPS and `no_income_towers`
        (no income allowed) and Deflation (no cash comes in at all). Only the
        executor's own choices (upgrade_choices: surplus and reinforcing)
        skip income tiers in Deflation; its plan steps stay as written."""
        rules_ = getattr(self, "rules", None) or {}
        return bool(getattr(self, "no_income", False) or rules_.get("income") is False)

    def _step_allowed(self, step):
        """Is this plan/fill/panic step played in this game? A step with
        `modes: [...]` is played only in those modes: hard_ninja_alch_sun's
        round-63 Druids and Bomb Shooter are a Half Cash fix (2026-11-09) and
        in Hard and Double HP, where the Dartships already stand by round 63,
        they only delayed the rest of the plan.

        A step with `not_maps: [...]` is skipped on those maps: a tower kind
        that has no ground there. Covered Garden Apopalypse (2026-11-09, lost
        round 45 with apopalypse_ninja_sniper) spent 15 s of round 45 on seven
        refused clicks for the exit spike - the panes leave a spike nowhere
        that reaches the track (data/map_fit.json: spike 0.17 early, 0.0
        late) - while the MOABs came; apopalypse_apache_spikes skips its
        spikes there and its fill buys helis instead."""
        only = step.get("modes")
        if only and self.mode not in only:
            return False
        if step.get("not_maps") and self._on_map(step["not_maps"]):
            return False
        do = step.get("do")
        if do == "place":
            return self.kind_allowed(step.get("kind"))
        if do == "upgrade" and self.no_income:
            kind = step.get("kind") or self._id_kind.get(step.get("id"))
            try:
                return not (kind and self._is_income(kind, parse_cross(step["to"])))
            except (KeyError, ValueError):
                return False
        if do == "sell":
            return not self.no_sell
        return True

    def _on_map(self, maps):
        """Is this game's map one of `maps` (names compared canonically)?"""
        from .account import canonical_map
        here = getattr(self.m, "name", None)
        if not here:
            return False
        here = canonical_map(here)
        return any(canonical_map(m) == here for m in maps)

    def _cap_kept_for_plan(self, step):
        """In a game that may buy only so many towers (max_towers_purchased,
        2TC), a placement the plan does not name - fill, panic, an answer
        or surplus tower, a starter - may only take a purchase the plan's
        own towers still to come leave free. Otherwise a panic tack bought
        in round 6 is one of 2TC's two towers and its Dartling never comes."""
        cap = getattr(self, "max_purchased", None)
        if cap is None:
            return False
        ids = [st.get("id") for st in getattr(self, "plan", None) or () if st.get("do") == "place" and st.get("id")]
        if step.get("id") in ids:
            return False
        to_come = sum(1 for tid in dict.fromkeys(ids) if tid not in self.g.towers)
        return self.purchased + to_come >= cap

    def at_tower_cap(self):
        if self.max_on_screen is not None and len(self.g.towers) >= self.max_on_screen:
            return True
        if self.max_purchased is not None and self.purchased >= self.max_purchased:
            return True
        return False

    def _main_kind(self):
        """The kind the plan places most: surplus buys another copy of it.
        Not a kind the plan aims at a point (`do: target` with `point`):
        a copy gets no target step and would fire wherever its default
        aim is (the Cave Monkey build's four Mortars outnumber its other
        kinds, and surplus bought unaimed Mortars offline)."""
        aimed = {(getattr(self, "_id_kind", None) or {}).get(st.get("id")) or st.get("kind")
                 for st in getattr(self, "plan", None) or ()
                 if st.get("do") == "target" and st.get("point") is not None}
        counts = {}
        for st in self.plan:
            k = st.get("kind")
            if st.get("do") == "place" and k and k != "hero" and k not in aimed and self._allowed(k):
                counts[k] = counts.get(k, 0) + 1
        return max(counts, key=counts.get) if counts else None

    def _allowed(self, kind):
        f = getattr(self, "kind_allowed", None)
        try:
            return f(kind) if f else True
        except TypeError:
            return True

    def defended(self):
        """At least one real tower (not just the hero) is on the map. A lone
        hero leaked 20 lives on Logs when the first tower's spot was refused;
        the rule is never to start a round without a real defence.

        Only verified towers count (Placed.verified: placed with proof, and
        not doubtful after a failed selection): a tower the game never placed
        must not let a round start.

        A build whose opening is its hero (`hero_opens: true` in the file)
        counts the placed hero: the Cracked CHIMPS strategy opens with Quincy
        alone on $650 (2026-11-07), and the bot refused round 6 with the hero
        standing as the plan wanted."""
        strat = getattr(self, "strat", None)
        hero_opens = isinstance(strat, dict) and bool(strat.get("hero_opens"))
        return any((p.kind != "hero" or hero_opens) and getattr(p, "verified", True)
                   for p in self.g.towers.values())
