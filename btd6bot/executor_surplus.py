"""Surplus: what spare cash buys when nothing above it spent it (the third and last way
the bot buys, after Executor.tick and reinforce.buy_best), and the crosspath rules it follows."""
import time

from . import reinforce as RF
from . import towers as T
from .strategy_tables import PRICE_FAMILY
from .strategy_tables import log
from .strategy_tables import parse_cross


class SurplusMixin:
    def given_up_plan_cost(self):
        """What the build's own plan steps before the current one would have
        cost, had their tower not been given up: each `place` step of the
        plan given up for this game (dead_steps, no spot accepted) and the
        plan's upgrades of that id, priced like an answer (_sim_step from an
        empty board). An id that stands on the board after all (placed later,
        or a stand-in from _redirect_dead_upgrade) is not counted.

        This is cash the plan meant to have spent by now. Its timing - when
        the next big step comes, and what defends the rounds before it - was
        written with those towers in it; without them the bank piles up
        toward the big step while the rounds they were meant to carry come
        unguarded (backlog 70, Sanctuary Half Cash)."""
        dead = getattr(self, "dead_steps", None)
        plan = getattr(self, "plan", None) or []
        if not dead or not plan:
            return 0
        towers = getattr(self.g, "towers", {}) or {}
        pending = getattr(self, "redirected", {}) or {}
        ids = {key[3] for key in dead
               if key[0] == "place" and key[3] and key[3] not in towers and key[3] not in pending}
        sim, cost = {}, 0
        for n, st in enumerate(plan[:getattr(self, "idx", 0)]):
            if st.get("id") in ids and st.get("do") in ("place", "upgrade"):
                cost += self._sim_step(st, sim, n) or 0
        return cost

    def given_up_credit(self):
        """given_up_plan_cost less what reinforce has bought for a plan_first
        build since (yield_spent, counted in reinforce.buy_best): how much of
        the given-up steps' cash plan_first_yields may still let reinforce
        spend while the bloons are shallow.

        Sanctuary Half Cash (2026-11-09 22:23, hard_ninja_alch_sun, won but
        lost 69 lives at rounds 63-64): the platforms left no spot for v1, v2
        (Radar Scanner), d2 (druid 0-3-2) and h3 (heli 3-2-0), so the plan
        went straight on to h1 4-2-0 ($21,600) and idled with $2-21k from
        round 52 to 63 while every round was rated 0.15-0.52. The bloons
        stayed at 82-86% of the route, under PLAN_YIELD_DEPTH, and no round
        was rated at YIELD_FLOOR, so the cash never moved until round 63 cost
        65 lives. The given-up towers' share of the bank was never the
        Dartship's to wait for. Capped by what they would have cost, so the
        big step is late by no more than the plan itself had planned to
        spend before it."""
        return self.given_up_plan_cost() - (getattr(self, "yield_spent", 0) or 0)

    def surplus(self, cash, rnd, deadline=None):
        """Cash is piling up while the plan waits: buy damage anyway.

        1. next tier on an existing tower's own path (biggest investment first),
           respecting crosspaths, tower XP locks and the mode's tower filter
        2. another copy of the strategy's main tower
        Never violates constraints (kind_allowed) and never sells. Never
        spends cash that the last tick() held back for a threat's answer:
        that money is being saved for a bloon the defence cannot pop yet.
        Nor the cash a plan step is waiting for (plan_claim): what is left
        above its claim is spare, and in a crisis of the round being played
        only a purchase that lifts that round may have it.

        Rating what lifts the round (_lifts_now) stops at `deadline` (a
        time.monotonic(); default reinforce.LOOK_BUDGET_S from now), and
        nothing is bought then. Each rating is up to six damage-model
        margins: on X Factor Impoppable (2026-11-10, one life, round 85, 37
        towers, 20 affordable upgrades none of which lifted the round) one
        call asked 126 margins and took 105 s offline, and the live game
        logged 24 loop stalls of 11-61 s "in surplus" from 17:13, the first
        game after one-life surplus began asking _lifts_now (06317a3). The
        forecast remembers its ratings (forecast._memo), so the next call
        on the same board goes on where this one stopped and buys what it
        would have bought."""
        self.now_round = rnd
        if cash is None or getattr(self, "saving_for_threat", False) or self.plan_first():
            return False
        if getattr(self, "held_cash", 0):
            # part of the cash kept for a far threat while this round is weak (_hold_for)
            cash = max(0, cash - self.held_cash)
        claim = self.plan_claim(cash, rnd)
        rated = False     # only purchases that lift the round being played
        if claim:
            cash = max(0, cash - claim[0])
            rated = claim[4]
        if not rated and (getattr(self, "rules", None) or {}).get("one_life"):
            # With one life, while the look-ahead is weak, spare cash buys
            # only what lifts it. Infernal Impoppable (2026-11-10): with rounds 71-78 rated
            # 0.26-0.83, surplus put $19,200 and $28,600 into ace1 2-4-0 and
            # 2-5-0, which the model rated as no lift at all, while mermonkey1
            # 5-2-0 ($27,600) would have taken round 76 from 0.36 to 1.28;
            # round 78 took the one life with $11k left.
            worst = self.lookahead_worst(rnd)
            rated = bool(worst and worst[0] is not None and worst[0] < RF.WEAK_MARGIN)
        # An XP build (strategies/generated: `xp_target`) puts surplus into the
        # tower it levels up first - tower XP follows invested cash - and only
        # then into helpers, side paths or the opener.
        target = self.strat.get("xp_target") if isinstance(getattr(self, "strat", None), dict) else None
        if deadline is None:
            deadline = RF.look_deadline()
        if not isinstance(deadline, RF.LookBudget):
            # a LookBudget also stops when the next lift rating (_lifts_now,
            # up to six margins) would end past the deadline, not only once
            # it has passed: X Factor Impoppable's round-85 board took
            # 8.5-9.2 s a call on a 6 s budget (test_reinforce_budget_offline)
            deadline = RF.LookBudget(deadline, getattr(self, "forecast", None))
        # with no income the plan's crosspath caps would strand cash: the
        # leading path may go further (as reinforce.py does)
        for p, t, cost in self.upgrade_choices(first=target, past_plan=bool(self.rules.get("buy_all_upfront"))):
            if cost > cash:
                continue
            to = "-".join(map(str, t))
            step = {"do": "upgrade", "id": p.tid, "to": to}
            if rated and RF._past(deadline):
                self._surplus_out_of_time()
                return False
            if rated and not self._lifts_now(step, cost, rnd):
                continue
            with self.why("surplus", f"spare cash: {p.tid} -> {to}"):
                r = self.try_step(step, cash, rnd)
            if r in ("bought", "progress"):
                log.info("surplus: upgraded %s -> %s", p.tid, p.crosspath)
                return True
        main = target if target and self._allowed(target) else self._main_kind()
        if main and not rated and self.clear_obstacle(cash, main):
            return True       # (an obstacle cleared lifts no round by itself)
        if main and cash >= self.g.price(main):
            step = {"do": "place", "kind": main, "role": "dps", "segment": [0.2, 1.0]}
            if rated and RF._past(deadline):
                self._surplus_out_of_time()
                return False
            if rated and not self._lifts_now(step, self.g.price(main), rnd):
                return False
            with self.why("surplus", f"spare cash: another {main}"):
                r = self.try_step(step, cash, rnd)
            if r == "bought":
                log.info("surplus: placed another %s", main)
                return True
        return False

    def _surplus_out_of_time(self):
        """Say, once a round, that surplus stopped rating at its deadline."""
        note = ("surplus_budget", getattr(self, "now_round", None))
        if note in self.noted:
            return
        self.noted.add(note)
        log.info("surplus: the %.0f s budget ran out while rating what lifts round %s - "
                 "going on at the next look", RF.LOOK_BUDGET_S, getattr(self, "now_round", None))

    # -- towers that aim at the mouse --------------------------------------
    # The Heli Pilot ("Follow Touch") and the Dartling Gunner aim at the mouse
    # by default - and the bot's mouse is all over the screen, placing and
    # upgrading. A heli is set to Lock in Place where it was placed (spot
    # picking chose that spot for its coverage), and to Pursuit, which chases
    # the bloons, once it has 2xx (the upgrade that unlocks Pursuit). A
    # strategy that sets a tower's targeting itself keeps it. Dartlings keep
    # Follow Touch: the match parks the cursor on the busiest stretch of track
    # while the bot is idle (Match._park_cursor).
    HELI_PURSUIT_TIER = 2

    # Fixed aim points for the towers that shoot at a spot rather than at
    # bloons (docs/model_fix_plan.md item 14): a Mortar's reticle, and a
    # Dartling set to Locked. Both go to the densest track point, the one
    # the cursor is parked on (match.densest_track_point), so the model can
    # credit them at one known point. OFF until checked in game, because
    # neither flow has been seen live:
    #   MORTAR_AIM: that a placed Mortar's panel shows "Set Target" in the
    #     targeting row, and that clicking it and then the map moves the
    #     reticle there (Game.set_target_point; frames in logs/aim_*.png);
    #     also whether a new Mortar has a default reticle at all.
    #   DARTLING_LOCK: that a Dartling's targeting cycles to "Locked" with
    #     the targeting arrows, and whether Locked then takes its point from
    #     a Set Target button (as the Mortar's) or from where the cursor was.
    #     The default after placement (Follow Touch per this code, Locked at
    #     the map centre per a Fandom version note) is also unconfirmed.
    MORTAR_AIM = False
    DARTLING_LOCK = False

    def upgrade_choices(self, first=None, past_plan=False):
        """Every next tier the towers standing may take, as (tower, tiers
        after it, price): crosspath rules (two paths at most, one past tier
        2), tower XP locks, paths the panel showed closed (capped), and the
        crosspath the plan wants for the tower (_planned_cap). Biggest
        investment first, `first` (an XP target kind) before the rest, and
        each tower's furthest path first - the order surplus() buys in.

        past_plan: a tower's leading path (its highest tier) may go past
        the plan's crosspath - the cap is there to keep a tower from being
        turned onto another path, and more of the same path does not
        (reinforce.py: Water Park Hard reached round 63 with every tower at
        its planned crosspath and $24k unspent). A tower whose leading path
        is past tier 2 may also take its side path up to tier 2 (_side_path_ok):
        that cannot turn it onto another path. Income tiers are left out
        where income pays nothing (_income_pays_nothing).

        A tower that pops nothing (_dead) is offered no tier at all. When the
        defence is short, sell_useless keeps such a tower standing
        (_sale_blocked), and until 2026-11-09 surplus and reinforce went on
        buying tiers for it: the bot logs of 2026-11-05 to 11-09 show about
        170 tiers ($388k) bought for towers already logged as "keeping ...
        although not a single pop" - e.g. Water Park ABR's boomerang1, 58
        rounds at a spot no bloon passed. That cash belongs on towers that
        pop (plan upgrades for a dead tower move to a fresh one, see
        _redirect_dead_upgrade)."""
        towers = sorted((p for p in self.g.towers.values() if p.kind != "hero" and not self._dead(p)),
                        key=lambda p: (p.kind != first, -p.spent))
        family = PRICE_FAMILY.get(self.mode, "hard")
        no_pay = self._income_pays_nothing()
        for p in towers:
            if not self._reachable(p):
                continue          # under a closed pane this round
            for path in sorted(range(3), key=lambda i: -p.tiers[i]):
                if p.tiers[path] >= 5 or self.path_blocked(p, path + 1):
                    continue
                t = list(p.tiers)
                t[path] += 1
                if sum(x > 0 for x in t) > 2 or sum(x > 2 for x in t) > 1:
                    continue
                cap = self._planned_cap(p)
                leading = p.tiers[path] > 0 and p.tiers[path] == max(p.tiers)
                if leading and cap is not None and t[path] > 2 and any(
                        cap[i] > 2 for i in range(3) if i != path):
                    # the plan's main path is another one: tier 3 here would
                    # shut it out for good. Dark Dungeons Military (2026-11-04):
                    # s1 stood at 1-2-0 on its way to 4-2-0, reinforce bought
                    # 1-3-0, and the planned Maim MOAB could never be bought.
                    leading = False
                if (cap is not None and t[path] > cap[path]
                        and not (past_plan and (leading or self._side_path_ok(p, path, cap)))):
                    continue  # past the crosspath the plan wants for this tower
                if self.account and t[path] > self.account.upgrades(p.kind)[path] and t[path] > 2:
                    continue  # known XP-locked beyond tier 2
                if no_pay and self._is_income(p.kind, t):
                    continue  # an income tier where income pays nothing (INCOME_UPGRADES)
                yield p, t, T.upgrade_cost(p.kind, path + 1, t[path], family)

    def path_blocked(self, p, path):
        """Would asking for the next tier of `path` (1-3) on tower p buy
        nothing right now? Yes when the path is capped for the game (an XP
        lock, a panel that showed it closed or maxed, four clicks without
        effect), its price was just unreadable (unread_until), another
        tower holds its tier 5 (_tier5_taken), or Game.upgrade still holds
        a retry back for it (Game._retry_at: a click with no effect is tried
        again after 30 s, then 60, 120 ... and until then the game answers
        without clicking).

        The one gate for every list of upgrades on offer: upgrade_choices
        (surplus and reinforce) and the grown ladder reinforce rates a
        standing tower at (reinforce.grown_from). The ladder used to walk
        the price table alone, so on High Finance Magic Monkeys Only
        (2026-11-05) it asked for wizard2's capped paths thirty times over
        rounds 49-54 - "did not go through (skip)" every two seconds, with
        no other purchase tried - while $3k grew to $24k and round 58 was
        rated 0.13."""
        if (p.tid, path) in self.capped:
            return True
        if time.time() < getattr(self, "unread_until", {}).get((p.tid, path), 0):
            return True
        if p.tiers[path - 1] + 1 == 5 and self._tier5_taken(p, path):
            return True
        held = (getattr(self.g, "_retry_at", None) or {}).get((p.tid, path))
        return bool(held) and time.time() < held[0]

    @staticmethod
    def _side_path_ok(p, path, cap):
        """May reinforcing (past_plan) buy the next tier of `path`, a path
        other than the tower's leading one, beyond the plan's crosspath?

        Yes when the leading path is past tier 2 - the crosspath rule then
        keeps every other path at 2 or below, so the tower's main attack
        cannot change - and `path` is the only side path the tower uses or
        the plan wants (taking a different one would shut out the plan's
        own side path: only two paths may be bought).

        Cornfield Medium (2026-11-03, solo_ace): one ace fitted on the map,
        the plan saved for its $42,500 5-2-0, and the opener sniper stood at
        its planned 4-1-0. Reinforcing found nothing it was allowed to buy
        while $4k-25k sat idle, although 4-2-0 ($450) lifted the weakest
        round of the look-ahead from 0.71 to 0.87 in the damage model."""
        lead = max(range(3), key=lambda i: p.tiers[i])
        if path == lead or p.tiers[lead] <= 2 or p.tiers[path] >= 2:
            return False
        others = [i for i in range(3) if i not in (lead, path)]
        return all(p.tiers[i] == 0 and cap[i] == 0 for i in others)

    def _planned_cap(self, p):
        """The crosspath the plan wants this tower to end at (its upgrade steps
        by id, else by kind, over plan, fill and answers; the highest tier
        per path), or None when the plan never upgrades it. Surplus cash must
        not push a tower past it: on Enchanted Glade, Party Parade and Last
        Resort, 4-0-2 ninjas became 0-0-4 and 3-0-2 Super Monkeys 0-2-3,
        losing the attack the plan was built around."""
        if not hasattr(self, "_plan_caps"):
            by_id, by_kind = {}, {}
            steps = list(self.plan) + list(self.strat.get("fill") or [])                 + [a for v in (self.strat.get("answers") or {}).values() for a in v]
            for st in steps:
                if st.get("do") != "upgrade" or not st.get("to"):
                    continue
                try:
                    tiers = parse_cross(st["to"])
                except Exception:
                    continue
                key, table = (st["id"], by_id) if st.get("id") else (st.get("kind"), by_kind)
                if key is None:
                    continue
                old = table.get(key, (0, 0, 0))
                table[key] = tuple(max(a, b) for a, b in zip(old, tiers))
            self._plan_caps = (by_id, by_kind)
        by_id, by_kind = self._plan_caps
        return by_id.get(p.tid) or by_kind.get(p.kind)
