"""Doing one plan step: placing, upgrading tier by tier, abilities, the paragon, set-aside spots."""
import time
from contextlib import contextmanager
from types import SimpleNamespace

from . import clicktime as CT
from . import towers as T
from .strategy_tables import PRICE_FAMILY
from .strategy_tables import TARGETED_ABILITIES
from .strategy_tables import log
from .strategy_tables import parse_cross
from .strategy_tables import refusals_are_trusted


class StepsMixin:
    @contextmanager
    def why(self, source, reason=None, **detail):
        """Say why the purchases and sales made inside this block are made.

        Game.place, Game.upgrade and Game.sell write g.why to the game journal
        with each event (journal.py), so a lost game shows which part of the
        bot spent the money - the plan, a threat's answer, panic buying,
        reinforcing - and for what. Blocks nest: the innermost reason is the
        one written, and the outer one comes back when the block ends.

            with self.why("answer", "threat camo due"):
                self.try_step(step, cash, rnd)

        Test fakes may have no game, or refuse new attributes: then nothing
        is recorded and the block just runs.
        """
        game = getattr(self, "g", None)
        before = getattr(game, "why", None)
        try:
            setattr(game, "why", {"source": source, "reason": reason, **detail})
        except (AttributeError, TypeError):
            pass
        try:
            yield
        finally:
            try:
                setattr(game, "why", before)
            except (AttributeError, TypeError):
                pass

    def try_step(self, step, cash, rnd):
        """Returns 'done', 'wait', 'skip', 'bought' or 'progress'.

        g.fail_reason is cleared first: many "wait" answers below (a round
        gate, too little cash) never call the game, and a reason left over
        from the step before would be read as this step's. On Dark Dungeons
        Military Only (2026-11-04) the heli placement failed with "spot", the
        next step - `s1 -> 2-2-0, round: 18`, only waiting for its round - was
        set aside as "blocked (spot)", and s1 never became the planned 4-2-0."""
        self.g.fail_reason = None
        if rnd is not None and step.get("round") and rnd < step["round"]:
            return "wait"
        do = step["do"]
        if do == "place":
            r = self._try_place(step, cash)
            if r == "bought" and step.get("kind") == "hero" and getattr(self, "hero_round", None) is None:
                self.hero_round = rnd      # the hero's level estimate counts from here
            return r
        if do == "ability":
            return self._try_ability(step, rnd)
        if do == "paragon":
            return self._try_paragon(step, cash)
        if do == "clear":
            return self._try_clear(step, cash)
        if do == "upgrade":
            r = self._redirect_dead_upgrade(step, cash, rnd)
            if r is not None:
                return r          # the tower pops nothing: a fresh one is placed for the step
            target = parse_cross(step["to"])
            targets = self._resolve_targets(step)
            if self.no_income:
                targets = [p for p in targets if not self._is_income(p.kind, target)]
            for p in targets:
                nxt = self._next_path(p, target)
                if nxt is None:
                    continue
                if self._discount_forbidden(p, target):
                    continue
                if self._ground_doomed(p, rnd):
                    continue          # the map destroys it within a few rounds: cash kept
                if not self._reachable(p):
                    self.g.fail_reason = "pane"
                    return "wait"     # under a closed pane: set aside until its round
                path, cost = nxt
                # a panel that asked more than the price table is believed
                cost = max(cost, self.panel_price.get((p.tid, path, p.tiers[path - 1] + 1), 0))
                if cash is None or cash < cost:
                    self.wait_cost = cost
                    return "wait"
                # under a click budget the panel stays open for the next tiers
                # toward the target (_chain_tiers), when the cash covers one more
                chain = CT.time_limited(self) and self._more_tiers_after(p, path, target, cash - cost)
                if chain:
                    self.g.hold_panel = p.tid
                try:
                    t0 = time.monotonic()
                    if self.g.upgrade(p, path):
                        CT.note(self, "upgrade", time.monotonic() - t0)
                        if self.account and p.kind != "hero":
                            self.account.note_bought(p.kind, path, p.tiers[path - 1])
                        self._note_spend(p, target)
                        self._aim(p)       # a heli reaching 2xx can now pursue
                        if chain:
                            self._chain_tiers(p, target, cash - cost)
                        return "progress" if self._next_path(p, target) else "bought"
                    self._upgrade_failed(p, path, cash)
                    return "wait"
                finally:
                    if chain:
                        self._release_panel()
            reached = [p for p in targets if all(c >= t for c, t in zip(p.tiers, target))]
            if reached:
                return "done"
            if any(self._unread_pause(p, target) for p in targets):
                return "wait"     # only a short read pause stands in the way: not given up
            self._log_upgrade_skip(step, target, targets, rnd)
            return "skip"
        if do == "target":
            for p in self._resolve_targets(step):
                if step.get("point") is not None:
                    self._target_point(p, step)
                else:
                    self.g.target(p, step["mode"])
            return "done"
        if do == "sell":
            if self.no_sell:
                return "skip"
            targets = self._resolve_targets(step)
            if any(not self._reachable(p) for p in targets):
                self.g.fail_reason = "pane"
                return "wait"         # under a closed pane: set aside until its round
            with self.why("plan_sell", f"the plan sells {step.get('id') or step.get('kind')}"):
                for p in targets:
                    self.g.sell(p)
            return "bought"
        return "skip"

    def _upgrade_skip_reasons(self, step, target, targets):
        """Why an upgrade step found nothing to buy, one phrase per tower
        (or for the step when no tower answers to it). Read only: it asks
        the same questions try_step asked, in the same order.

        Midnight Mansion Impoppable (2026-12-14, loss case
        20261214_065426): eleven plan upgrades - bonus_dart's Crossbow
        Master path, n4's Bloon Sabotage, sn6's second Maim MOAB - came
        back "skip" at rounds 48-78 without a word in the log, the plan
        counted them as passed, and $42k sat idle until the round-91 loss.
        The journal kept only "skip"; this says which rule it was."""
        if not targets:
            if step.get("id") and step["id"] not in self.g.towers:
                return [f"no tower {step['id']} stands"]
            return ["no tower answers to the step"]
        out = []
        for p in targets:
            widened = self._widened(p, target)
            if any(c > t for c, t in zip(p.tiers, widened)):
                out.append(f"{p.tid} {p.crosspath} has gone another way")
                continue
            why = []
            for i in range(3):
                if p.tiers[i] >= widened[i]:
                    continue
                tier = p.tiers[i] + 1
                if (p.tid, i + 1) in self.capped:
                    why.append(f"path {i + 1} closed this game (capped)")
                elif time.time() < getattr(self, "unread_until", {}).get((p.tid, i + 1), 0):
                    why.append(f"path {i + 1} price unread")
                elif tier == 5 and self._tier5_taken(p, i + 1):
                    why.append(f"path {i + 1} tier 5 held by another {p.kind}")
            if self._discount_forbidden(p, target):
                why.append("keep_out_of_discount")
            out.append(f"{p.tid} {p.crosspath}: " + (", ".join(why) or "no rule found (doomed ground?)"))
        return out

    def _log_upgrade_skip(self, step, target, targets, rnd):
        """Log, once per step and round, why an upgrade step is skipped
        (_upgrade_skip_reasons): a skipped plan step is passed for good."""
        said = self.__dict__.setdefault("_skip_said", set())
        key = (step.get("id"), step.get("kind"), step.get("to"), rnd)
        if key in said:
            return
        said.add(key)
        try:
            reasons = self._upgrade_skip_reasons(step, target, targets)
        except Exception as e:           # a diagnostic must never stop the step
            reasons = [f"reason unknown ({e!r})"]
        log.warning("upgrade step %s skipped: %s", step, "; ".join(reasons))

    def _more_tiers_after(self, p, path, target, cash_left):
        """Would a tier on `path` leave p short of `target` with a next tier
        that `cash_left` covers? Then its panel is worth keeping open."""
        after = list(p.tiers)
        after[path - 1] += 1
        nxt = self._next_path(SimpleNamespace(tid=p.tid, kind=p.kind, tiers=after), target)
        return nxt is not None and nxt[1] <= cash_left

    def _chain_tiers(self, p, target, cash_left):
        """Under a click budget (clicktime.time_limited), after a tier of p
        went through: buy the next tiers toward `target` from the panel still
        open (Game.hold_panel), up to clicktime.CHAIN_MAX_TIERS in all, while
        `cash_left` covers them.

        Mesa Apopalypse (2026-11-09): n3 went 0-0-0 -> 4-0-2 one tier per
        tick, each re-selecting the tower and passing through the whole match
        loop - about 3.5 s a tier, a tier a round - while $14k waited. From
        the open panel a tier takes about 1.1 s. Each tier is still checked
        as any other (Game._upgrade: the panel's owner, its prices, the
        verdict); the first that does not go through ends the run."""
        for _ in range(CT.CHAIN_MAX_TIERS - 1):
            nxt = self._next_path(p, target)
            if nxt is None:
                return
            path, cost = nxt
            cost = max(cost, self.panel_price.get((p.tid, path, p.tiers[path - 1] + 1), 0))
            if cash_left < cost:
                return
            t0 = time.monotonic()
            if not self.g.upgrade(p, path):
                self._upgrade_failed(p, path, cash_left)
                return
            CT.note(self, "chained", time.monotonic() - t0)
            if self.account and p.kind != "hero":
                self.account.note_bought(p.kind, path, p.tiers[path - 1])
            self._note_spend(p, target)
            self._aim(p)
            cash_left -= cost

    # `do: ability` (Blood Sacrifice): seconds between presses when a key
    # armed nothing (the next try takes the next candidate key), seconds
    # before the hero's level is looked at again when it is too low, and
    # presses before the step is given up for the game.
    ABILITY_RETRY_S = 5.0
    ABILITY_LEVEL_RECHECK_S = 10.0
    ABILITY_MAX_TRIES = 12

    def _try_ability(self, step, rnd):
        """One attempt at a `do: ability` step, e.g.
            {do: ability, name: Blood Sacrifice, target: d1, min_value: 72795,
             when: {round: 76, hero_level_min: 7, hero_level_max: 10}}
        Presses the hero's ability and gives it the target tower
        (Game.targeted_ability). Returns try_step's results: "done" once
        the target is gone, "wait" while its round, the hero's level, the
        round being played or a retry pause stands in the way, "skip" when
        it can never go right this game (no target, the target worth less
        than min_value, the hero past hero_level_max, the tries used up, or
        a press whose outcome the screen did not show)."""
        name = step.get("name")
        spec = TARGETED_ABILITIES.get(name)
        if spec is None:
            log.warning("ability step %s: unknown ability", step)
            return "skip"
        when = step.get("when") or {}
        if when.get("round") and (rnd is None or rnd < when["round"]):
            return "wait"
        p = self.g.towers.get(step.get("target"))
        if p is None or p.kind == "hero":
            log.warning("ability step %s: target %s is not standing - given up", name, step.get("target"))
            return "skip"
        if getattr(self.g, "hero", None) != spec["hero"]:
            log.warning("ability step %s: the hero is %s, not %s - given up", name,
                        getattr(self.g, "hero", None), spec["hero"])
            return "skip"
        hero = next((h for h in self.g.towers.values() if h.kind == "hero"), None)
        if hero is None:
            self.g.fail_reason = "hero"
            return "wait"
        value = T.total_cost(p.kind, p.tiers, PRICE_FAMILY.get(self.mode, "hard"))
        if step.get("min_value") and value < step["min_value"]:
            log.warning("ability step %s: %s (%s %s) is worth $%s, under the $%s it needs - given up",
                        name, p.tid, p.kind, p.crosspath, value, step["min_value"])
            return "skip"
        if getattr(self, "play_running", None) is False:
            return "wait"          # only while a round plays: the achievement counts a round's levels
        key = self._step_key(step)
        if time.time() < self.retry_at.get(key, 0):
            return "wait"
        tries = self.ability_tries.get(key, 0)
        if tries >= self.ABILITY_MAX_TRIES:
            log.warning("ability step %s: %d presses armed nothing - given up", name, tries)
            return "skip"
        if when.get("calm_rounds") and self.lives_fell_lately(rnd, when["calm_rounds"]):
            self._log_ability_wait(name, rnd, f"lives fell within the last {when['calm_rounds']} round(s)")
            self.g.fail_reason = "calm"
            return "wait"
        window = when.get("max_seconds_into_round")
        ready = self._ability_ready.get(key)
        age = self._round_age()
        in_window = window is not None and age is not None and age <= window
        if ready is not None and (ready[0] == rnd or (in_window and ready[0] == (rnd or 0) - 1)):
            # checked this round (or, inside the window, the round before):
            # the board only grew and the rounds left are fewer, so the
            # margin still holds; the hero's panel is not opened on every
            # tick while the step waits, nor in the few seconds the window lasts
            level, how = ready[1], ready[2] + ", read before the round"
        else:
            if when.get("min_margin"):
                worst = self._sacrifice_margin(p, rnd)
                if worst is None or worst[0] < when["min_margin"]:
                    self._log_ability_wait(name, rnd, f"without {p.tid} the damage model rates " + (
                        "nothing" if worst is None else f"round {worst[1]} at {worst[0]:.2f}")
                        + f", under {when['min_margin']}")
                    self.g.fail_reason = "margin"
                    return "wait"
            level, how = self._hero_level_now(hero, rnd)
        lo = max(spec["level"], when.get("hero_level_min") or 0)
        hi = when.get("hero_level_max")
        if level is None or level < lo:
            self.retry_at[key] = time.time() + self.ABILITY_LEVEL_RECHECK_S
            self.g.fail_reason = "hero_level"
            return "wait"
        if hi and level > hi:
            log.warning("ability step %s: the hero is level %s (%s), over %s - given up", name, level, how, hi)
            return "skip"
        if window is not None and not in_window:
            # everything else holds: wait for the first seconds of a round
            self._ability_ready[key] = (rnd, level, how)
            self._log_ability_wait(name, rnd, f"ready (hero level {level}, {how}) - waits for the first "
                                              f"{window:g} s of the next round")
            self.g.fail_reason = "round_start"
            return "wait"
        keys = self._ability_keys(name, rnd)
        if not keys:
            log.warning("ability step %s: no hotkey may be pressed for it - given up", name)
            return "skip"
        k = keys[tries % len(keys)]
        self.ability_tries[key] = tries + 1
        with self.why("plan_ability", f"{name} on {p.tid} ({p.kind} {p.crosspath}, ${value}): "
                                      f"hero level {level} ({how}), key {k}"):
            r = self.g.targeted_ability(k, p)
        if r == "done":
            after, how_after = self._hero_level_now(hero, rnd)
            log.info("%s: %s given up, hero level %s (%s) -> %s (%s)", name, p.tid, level, how,
                     after, how_after)
            return "done"
        if r == "unclear":
            log.error("ability step %s: the screen did not show what key %s did with %s - given up "
                      "(see logs/ability_%s_*.png)", name, k, p.tid, p.tid)
            return "skip"
        self.retry_at[key] = time.time() + self.ABILITY_RETRY_S
        return "wait"

    _margin_wait_logged = None      # (round, reason) of the last logged ability wait (_try_ability)

    @property
    def _ability_ready(self):
        """{step key: (round, hero level, how read)} of `do: ability` steps
        whose every check passed outside their round-start window
        (max_seconds_into_round), so the window itself is spent firing."""
        d = self.__dict__.get("_ability_ready_d")
        if d is None:
            d = self.__dict__["_ability_ready_d"] = {}
        return d

    def _log_ability_wait(self, name, rnd, why):
        """Log why an ability step waits, once per round and reason."""
        if self._margin_wait_logged != (rnd, why):
            self._margin_wait_logged = (rnd, why)
            log.info("ability step %s: waits - %s", name, why)

    def _round_age(self):
        """Seconds since the round being played started, or None between
        rounds or when unknown. The match sets round_live_at
        (Match._note_round_live): the later of Play going live and the
        round counter turning, which covers both Auto Start (rounds chain
        and only the counter turns) and a pressed Play."""
        at = getattr(self, "round_live_at", None)
        if at is None or getattr(self, "play_running", None) is False:
            return None
        return max(0.0, time.time() - at)

    # `do: paragon`: tries a game (a panel with no Paragon button, a failed
    # selection) and the pause between them.
    PARAGON_MAX_TRIES = 3
    PARAGON_RETRY_S = 20.0

    def _try_paragon(self, step, cash):
        """One attempt at a `do: paragon` step, e.g. {do: paragon, kind: ice}
        (Heavy Investment: the Paragon with >= $401,626 on its cash slider).

        Needs the three tier-5 towers of the kind standing (one per path).
        How far it goes is the calibration's stage (paragon.stage): before
        "slider" it only saves the screens (no cash needed - the panel is
        captured as soon as the trio stands); from "slider" on it waits for
        the Paragon's price plus the slider amount. Returns "done" when
        bought, "skip" once captured or given up (the game goes on as
        usual), "wait" for cash or a retry."""
        from . import paragon as PG
        kind = step.get("kind")
        family = PRICE_FAMILY.get(self.mode, "hard")
        price = PG.paragon_price(kind, family)
        extra = step.get("extra") or PG.extra_target()
        trio = [next((p for p in self.g.towers.values()
                      if p.kind == kind and p.tiers[path] >= 5), None) for path in range(3)]
        if price is None or any(p is None for p in trio):
            log.warning("paragon step: %s tier 5s standing on paths %s - given up", kind,
                        [i + 1 for i, p in enumerate(trio) if p is not None])
            return "skip"
        calib = PG.load_calibration()
        stage = PG.stage(calib)
        if stage in ("slider", "buy") and (cash is None or cash < price + extra):
            self.wait_cost = price + extra
            self.g.fail_reason = "cash"
            return "wait"
        key = self._step_key(step)
        if time.time() < self.retry_at.get(key, 0):
            return "wait"
        tries = self.paragon_tries = getattr(self, "paragon_tries", 0) + 1
        with self.why("plan_paragon", f"{PG.paragon_name(kind)}: price ${price}, slider ${extra}, "
                                      f"stage {stage}, cash {cash}"):
            r = PG.ParagonBuyer(self.g, calib).run(trio[0], price, extra, cash)
        log.info("paragon step (%s, stage %s, try %d): %s", kind, stage, tries, r)
        if r == "bought":
            PG.sacrifice_others(self.g, trio[0])
            return "done"
        if r == "captured":
            log.warning("paragon step: stage %s captured (logs/achievement_captures/paragon_*) - nothing "
                        "bought; calibrate data/paragon_ui.json for the next stage", stage)
            return "skip"
        if r in ("wait", "refused", "no_button") and tries < self.PARAGON_MAX_TRIES:
            self.retry_at[key] = time.time() + self.PARAGON_RETRY_S
            return "wait"
        log.warning("paragon step: %s after %d tries - given up for this game", r, tries)
        return "skip"

    def _sacrifice_margin(self, p, rnd):
        """(lowest margin, its round) the damage model gives the board
        without tower p over every round left - the one being played to the
        mode's last - or None when it cannot rate them. A sacrifice may only
        take a tower the rest of the game does without: on Logs Hard
        (2026-11-09) Blood Sacrifice took the M.A.D. 8 s into round 76,
        rated 0.81 with it, and the ceramics it was shooting at the exit
        leaked 0.3 s later - 100 lives."""
        if rnd is None:
            return None
        end = (getattr(self, "rules", None) or {}).get("end_round", 80)
        rounds = list(range(rnd, end + 1))
        return self._rated(f"without:{p.tid}", rnd, lambda fc, towers: fc.worst(
            [t for t in towers if t.tid != p.tid], rounds))

    def _hero_level_now(self, hero, rnd):
        """(level, "panel" | "estimate") for the placed hero: read off its
        panel when the game can (Game.hero_level), else estimated from the
        rounds since it was placed (abilities.estimate_hero_level, with the
        map's difficulty and the account's Monkey Knowledge XP bonuses:
        abilities.hero_xp_multiplier). (None, ...) when neither."""
        read = getattr(self.g, "hero_level", None)
        if callable(read):
            lvl = read(hero)
            if lvl is not None:
                return lvl, "panel"
        from .abilities import estimate_hero_level, hero_xp_multiplier
        from .match import xp_knowledge
        placed = getattr(self.abil, "hero_round", None) or getattr(self, "hero_round", None)
        if placed is None or rnd is None:
            return None, "unknown"
        factor = hero_xp_multiplier(getattr(getattr(self, "m", None), "name", None),
                                    xp_knowledge(getattr(self, "account", None), getattr(self, "rules", None)))
        return estimate_hero_level(getattr(self.g, "hero", None), placed, rnd, factor), "estimate"

    def _ability_keys(self, name, rnd):
        """Hotkeys to try for hero ability `name`, best guess first
        (AbilityPlanner.key_candidates); [1] without a planner (offline)."""
        if self.abil is None:
            return [1]
        return self.abil.key_candidates(name, rnd)

    def _release_panel(self):
        """Close the panel kept open for a run of tiers (Game.release_panel);
        a game without one (offline fakes) just stops holding it."""
        release = getattr(self.g, "release_panel", None)
        if callable(release):
            release()
        else:
            self.g.hold_panel = None

    def _awake_share(self, placed_round):
        """The smallest share of the standing defence's cash that is awake in
        a round a tower placed in `placed_round` would first be frozen in
        (the hero is left out, as in the forecast's phases). 1.0 on a map
        without a freeze or with no tower standing."""
        from . import dps_model as D
        name = getattr(self.m, "name", "")
        off, cycle = D._freeze_cycle(name)
        built = [p for p in self.g.towers.values()
                 if p.kind != "hero" and getattr(p, "placed_round", None) is not None]
        total = sum(max(getattr(p, "spent", 0) or 0, 1) for p in built)
        if not off or not total:
            return 1.0
        first = placed_round + D.FREEZE_FIRST_OFFSET
        return min(sum(max(getattr(p, "spent", 0) or 0, 1) for p in built
                       if not D.frozen_in(name, p.placed_round, r)) / total
                   for r in range(first, first + off))

    def _freeze_clash(self, step, kind, price):
        """True while placing this tower should wait a round or two, because
        bought now it would sit in ice together with most of the defence.

        On a freezing map (dps_model.TOWER_FREEZE) every tower is frozen for
        two rounds in ten, counted from the round it was bought in. Glacial
        Trail Reverse (2026-11-11, loss case 20261111_172115): the Spike
        Factory and the first druid were bought in round 15 (frozen 44-45),
        the second druid in 17 (frozen 46-47). The heli's turn came in round
        36, which froze it in 45-46: round 45 was left to one Druid of the
        Jungle, was rated 0.06 from round 36 on, and lost all 142 lives. The
        Medium game won with the same build the day before (2026-11-10 19:43)
        happened to reach the heli in round 37 - frozen 46-47, round 45 rated
        1.41.

        So the tower waits when
          * less than FREEZE_AWAKE_SHARE of the cash in the standing towers
            would be awake in one of its frozen rounds,
          * one of the next rounds (as many as the freeze lasts) does better,
          * and it is a small part of the defence (FREEZE_HOLD_PRICE_SHARE):
            a Fast Track opening is still bought together, as its build
            planned it.
        A step is held for as many rounds as the freeze lasts at most."""
        rnd = getattr(self, "now_round", None)
        if rnd is None or kind == "hero":
            return False
        from . import dps_model as D
        off, _ = D._freeze_cycle(getattr(self.m, "name", ""))
        if not off:
            return False
        standing = sum(getattr(p, "spent", 0) or 0 for p in self.g.towers.values() if p.kind != "hero")
        if price >= self.FREEZE_HOLD_PRICE_SHARE * standing:
            return False
        held = self.__dict__.setdefault("_freeze_held", {})   # step -> the round its hold began
        key = step.get("id") or kind
        waited = rnd - held.get(key, rnd)
        if waited >= off:
            return False          # it has waited as long as a freeze lasts
        now = self._awake_share(rnd)
        if now >= self.FREEZE_AWAKE_SHARE:
            return False
        better = max(self._awake_share(rnd + k) for k in range(1, off - waited + 1))
        if better <= now:
            return False
        held.setdefault(key, rnd)
        if self.__dict__.get("_freeze_said") != (key, rnd):
            self._freeze_said = (key, rnd)
            log.info("%s: bought in round %d it would be frozen while only %.0f%% of the defence's cash "
                     "is awake - held for a later round (%.0f%% then)", key, rnd, 100 * now, 100 * better)
        return True

    def _try_place(self, step, cash):
        """One attempt at a `place` step (see try_step for the results)."""
        kind = step["kind"]
        if self.account and kind != "hero" and kind not in self.account.unlocked_towers:
            return "skip"
        if kind == "hero" and any(p.kind == "hero" for p in self.g.towers.values()):
            return "done"
        if step.get("id") and step["id"] in self.g.towers:
            return "done"
        # the one gate every placement passes (plan, fill, panic, answers)
        if not self.kind_allowed(kind):
            return "skip"
        if self.at_tower_cap() or self._cap_kept_for_plan(step):
            return "skip"
        if "max" in step and sum(p.kind == kind for p in self.g.towers.values()) >= step["max"]:
            return "skip"
        key = self._step_key(step)
        if self.place_held_back(step):
            return "skip"
        if self._pane_shut(step):
            # its researched spot is under a closed pane: the step is set aside
            # (_set_aside_blocked) until that pane's round, its later steps
            # wait behind it, and the rest of the plan goes on
            self.g.fail_reason = "pane"
            return "wait"
        price = self.g.price(kind)
        if cash is None or cash < price:
            self.wait_cost = price
            return "wait"
        if self._freeze_clash(step, kind, price):
            return "wait"         # a round or two later it freezes apart from the others
        if kind in self.BUFFERS and not self._damage_towers():
            return self._defer(step, key, self.BUFFER_RETRY_S)   # nothing to buff yet
        if self._pane_already_empty(key):
            return self._defer(step, key, self.PANE_RETRY_S)   # same pane, same answer
        waiting = self._wait_for_pinned_ground(step, key, kind)
        if waiting is not None:
            return waiting
        spots = self._spots_widening(kind, step)
        if not spots:
            # a plan tower with no ground is first given the ground under a
            # removable obstacle, when the map sells one that helps; on a map
            # with cycling panes it waits for the next pane's ground
            r = self._clear_for_place(step, key, kind, cash)
            if r is None:
                r = self._wait_for_next_pane(step, key, kind)
            return self._out_of_spots(step, key) if r is None else r
        fracs = [self.m.cell_to_frac(cx, cy) for cx, cy, _ in spots]
        tid = step.get("id") or self._new_tid(kind)
        t0 = time.monotonic()
        placed = self.g.place(tid, kind, *fracs[0], more_spots=fracs[1:])
        if placed:
            CT.note(self, "place", time.monotonic() - t0)
        self._note_refused(kind, key, spots, fracs, placed=bool(placed))
        if placed:
            p = self.g.towers[tid]
            if getattr(self, "now_round", None) is not None:
                # the round it was bought in: its freeze phase on Glacial
                # Trail (forecast._phases) and its pop grace (sell_useless)
                p.placed_round = self.now_round
            self._learn_probe(kind, p)
            self._learn_accepted(kind, p)
            self.purchased += 1
            self.hold_fails.pop(kind, None)
            # refusals count in a row: a fill or panic step that keeps finding
            # spots between refusals must not be given up
            self.step_spot_fails.pop(key, None)
            getattr(self, "pane_empty", {}).pop(key, None)
            self._block(*self.m.frac_to_cell(p.x, p.y), 3)
            if step.get("target"):
                self.g.target(p, step["target"])
            else:
                self._aim(p)
            return "bought"
        reason = self.g.fail_reason
        if reason == "hold":
            self._note_hold_failure(kind)
        elif reason in ("spot", "click") and self.step_spot_fails.get(key, 0) >= self.SPOT_LIMIT:
            return self._out_of_spots(step, key)
        elif reason == "unverified":
            self._avoid_unverified(kind)
        return "wait"

    # A plan placement with no spot under the open pane looks again this often
    # (s): a pane stays open for a whole round, and the look is one screen read.
    PANE_RETRY_S = 5.0

    def _open_pane(self):
        """(index of the pane open now, number of panes) on a map whose panes
        open in turn (Covered Garden), judged as _pane_now judges it - by the
        screen first. None on every other map."""
        rnd = self._pane_round()
        if rnd is None:
            return None
        from . import mapgeom
        try:
            cycle = mapgeom.grids_for(self.m)["panes"][0][0]
            return mapgeom.pane_open(cycle, rnd), len(cycle["areas"])
        except Exception:
            return None

    def _pane_already_empty(self, key):
        """True when this step's spot search already came back empty under
        the pane that is open now (_wait_for_next_pane): nothing is searched
        again until another pane opens."""
        tried = getattr(self, "pane_empty", {}).get(key)
        if not tried:
            return False
        pane = self._open_pane()
        return pane is not None and pane[0] in tried and len(tried) < pane[1]

    # How many rounds ahead an upgrade looks for the map destroying the
    # tower's ground (_ground_doomed): Erosion's melts come up to two rounds
    # before their trigger round (match_follow.MELT_LEAD), and a tier bought
    # should serve at least two rounds after that. In the loss case the
    # trigger round was 55, the melt came at 53, wiz507's tiers were bought
    # at 51 and 52.
    DOOMED_WITHIN = 4

    def _ground_doomed(self, p, rnd):
        """Does the map destroy the ground under tower p within DOOMED_WITHIN
        rounds of round `rnd`? Such a tower is not upgraded: the game removes
        it with the ground, and the tiers would serve a round or two.

        Melts that already happened are not counted. On a map with path
        phases the ice goes ground_lead rounds before its trigger round
        (the match's _ground_lead, 2 on Erosion), so the window starts at
        the map's round, rnd + ground_lead, and still ends DOOMED_WITHIN
        HUD rounds ahead. Erosion Impoppable (2026-12-13 18:39, loss case
        20261213_185134): the round-37 melt came at HUD round 35, and at
        HUD 36 the new phase's boats buc32 and buc33 - on the water that
        melt had just made - were "destroyed within 4 rounds" and never
        upgraded past 0-0-0; round 39's bloons got 81 % along the route and
        one leaked at the start of round 40.

        Erosion Impoppable (2026-12-12 06:44, loss case
        20261212_070129_Erosion_impoppable): wiz507 went 1-2-0 -> 3-2-0
        ($2,280) in rounds 51-52 and the melt of round 53 took it, with
        bom508, dar501 and spi35 - the cash at round 53 shows no refund.
        The new phase's subs could only go down from round 55, and round 55
        leaked with a gutted board. False whenever the map has no vanishing
        ground, the round is unknown, or the geometry cannot be read."""
        if rnd is None or p.kind == "hero":
            return False
        try:
            from . import mapgeom as G
            # melts up to the map's round have already taken their towers
            now = rnd + max(0, getattr(self, "ground_lead", 0) or 0)
            key = (getattr(self.m, "name", None), now, rnd)
            cache = self.__dict__.setdefault("_doomed_cache", {})
            if key not in cache:
                geom = G.load(self.m.name)
                cache.clear()          # one round's grid is all that is needed
                cache[key] = G.lost_ground(self.m, geom, now, rnd + self.DOOMED_WITHIN) if geom else None
            lost = cache[key]
            if lost is None:
                return False
            cx, cy = self.m.frac_to_cell(p.x, p.y)
            h, w = lost.shape
            doomed = bool(0 <= cy < h and 0 <= cx < w and lost[cy, cx])
        except Exception:
            return False
        if doomed:
            said = self.__dict__.setdefault("_doomed_said", set())
            if (p.tid, rnd) not in said:
                said.add((p.tid, rnd))
                log.info("%s: the map destroys its ground within %d rounds - not upgraded",
                         p.tid, self.DOOMED_WITHIN)
        return doomed

    # How far ahead a plan tower waits for its pinned ground to appear
    # (_wait_for_pinned_ground): a phase and a bit on Erosion.
    PIN_GROUND_LOOKAHEAD = 20

    def _wait_for_pinned_ground(self, step, key, kind):
        """On a map whose ground changes with long path phases (Erosion: the
        ice melts into water at each phase's end), a plan tower whose exact
        spot (`at`) is not ground yet but becomes ground within
        PIN_GROUND_LOOKAHEAD rounds is set aside until it is (self.deferred,
        the plan goes on), instead of being placed by role elsewhere.
        Returns None when this is not such a case.

        Erosion Impoppable (threat simulation, 2026-11-12): the executor's
        cash ran ahead of the optimizer's plan, and buc20 - pinned on water
        that the melt of round 18 makes - was bought in round 15 and stood
        across the map ("nothing legal within 15 cells of its spot"); so
        did the subs bought before the melt of round 72. Placed there, they
        reached none of the path they were bought for."""
        at = step.get("at")
        # in the map's trigger rounds, as the ground is judged (_ground_round:
        # the HUD round plus the melt lead)
        now = self._ground_round()
        lead = getattr(self, "ground_lead", 0)
        if not at or kind == "hero" or now is None or step.get("id") not in self._plan_place_ids():
            return None
        try:
            from . import mapgeom as G
            from . import placement as PL
            geom = G.load(self.m.name)
            if not geom or G.phase_end(geom, now) is None:
                return None
            cx, cy = self.m.frac_to_cell(*at)
            hero = None
            last = self.rules.get("end_round")

            def ground(rnd):
                horizon = G.phase_end(geom, rnd) or last
                grid = PL.valid_spots(self.m, kind, hero, (), last_round=horizon if last is None else min(horizon, last),
                                      now_round=rnd)
                return grid is not None and bool(grid[cy, cx])

            if ground(now):
                return self._wait_for_pinned_track(step, key, kind, geom, now, lead, cx, cy)
            coming = next((r for r in range(now + 1, now + self.PIN_GROUND_LOOKAHEAD + 1)
                           if (last is None or r <= last) and ground(r)), None)
        except Exception:
            return None
        if coming is None:
            return None
        log.info("%s: its spot %s is ground from round %d (the map changes by phase) - set aside until then",
                 step.get("id"), list(at), coming - lead)
        return self._defer(step, key, self.PANE_RETRY_S)

    def _wait_for_pinned_track(self, step, key, kind, geom, now, lead, cx, cy):
        """The pinned ground is there, but the pin reaches under the floor of
        the track painted now (_pin_floor), and a new path phase begins
        within PIN_GROUND_LOOKAHEAD rounds: the step is set aside until then,
        when the track is repainted (track_changed) and the pin is judged on
        the track it was bought for. None when this is not such a case.

        Erosion Impoppable (2026-12-14 02:43, round 63 lost a fourth time):
        wiz507 and bom508 are pinned beside Path4, bought for
        the phase that starts with the melt of HUD round 53, and came up 18 s
        before round 50's repaint added Path4. Their spots were ground
        already, but only Path3 was painted, so they "reach 0
        track cells" and were placed by role in the far corner - on ice the
        melt of round 53 destroyed. About $3,900 went with them,
        and the replay's Path4 wizard and bomb (3-2-0, 2-0-3) never stood.

        A tower with global range (sniper, the _needs_no_reach kinds) is
        never held here: it shoots the next phase's path from wherever it
        stands. _reach still gives such a kind a finite disc (its range is
        capped at 60 cells for the grid), so before this check the
        Erosion Impoppable sniper sni503, pinned in the top-right corner,
        "reached 0 cells of this phase's track" at round 43 and waited for
        round 53. By then the ground round it was gone, it was given up (or
        placed on ice the next melt destroyed), and its Deadly Precision
        (4-2-0, camo by Night Vision) never stood: round 90's three camo
        DDTs leaked (loss cases 20261214_073955 and 20261214_084804)."""
        from . import mapgeom as G
        if self._needs_no_reach(kind):
            return None             # global range: any phase's track is in reach
        end = G.phase_end(geom, now)
        if end is None or end + 1 > now + self.PIN_GROUND_LOOKAHEAD:
            return None
        valid = self._legal_cells(kind)
        reach = self._reach(kind)
        if reach is None:
            return None             # no track known
        # at least one track cell (filter2D leaves float noise where there is none)
        floor = max(self._pin_floor(kind, valid) or 0.0, 1.0) if valid is not None else 1.0
        if reach[cy, cx] >= floor:
            return None
        said = self.__dict__.setdefault("_pin_track_said", set())
        if step.get("id") not in said:
            said.add(step.get("id"))
            log.info("%s: its spot %s reaches %.0f cells of this phase's track, and the next phase "
                     "begins in round %d - set aside until then", step.get("id"), list(step.get("at")),
                     float(reach[cy, cx]), end + 1 - lead)
        return self._defer(step, key, self.PANE_RETRY_S)

    def _wait_for_next_pane(self, step, key, kind):
        """A plan placement found no spot at all on a map with cycling panes:
        the step is set aside (self.deferred, the plan goes on) and tried
        again under each of the other panes, one round apart. Returns None
        when this is not a case for it, or when every pane has been tried -
        the step is then given up as before.

        Covered Garden Impoppable (2026-11-11 12:52, chimps_ninja_sun): only
        a quarter of the garden takes towers in any one round. n1, the build's first ninja, had one click refused before
        round 6 and was looked at again four seconds into the round, under
        the next pane: "no spot found (677 legal cells ...)" and it was given
        up for the game - under the pane of two rounds later the same search
        has its best spots. The alchemist, named `near: [n1]`, then went to
        the far side of the map beside a reinforce dart, the discount village
        v1 (`near: [n1, a1]`) was given up the same way at round 26 - every
        later tier, the $24,000 Sun Avatar among them, was paid without its
        15% discount - and from round 66 on the model rated the board
        0.3-0.6 with purchases that moved it by 0.01; round 93 was lost.

        Only the build's own towers wait: fills, answers and panic steps are
        offered again every tick by whoever runs them, and the hero has its
        own retry (_out_of_spots)."""
        if kind == "hero" or step.get("id") not in self._plan_place_ids():
            return None
        pane = self._open_pane()
        if pane is None:
            return None
        index, count = pane
        tried = self.__dict__.setdefault("pane_empty", {}).setdefault(key, set())
        tried.add(index)
        if len(tried) >= count:
            return None             # no pane has ground for it: given up
        log.info("%s: no spot under pane %d - set aside until another pane opens (%d of %d panes tried)",
                 step.get("id"), index, len(tried), count)
        return self._defer(step, key, self.PANE_RETRY_S)

    def place_held_back(self, step):
        """True when a `place` step would be skipped without a single click:
        it was given up for this game (no spot accepted), it is pausing
        before its next try (the hero), or its tower cannot be picked up
        at all (6 failed pick-ups: locked, mode-restricted or unbound).

        Callers that offer purchases (reinforce.options) ask this first.
        Water Park ABR (2026-11-04) offered "another sniper" after that
        step had been given up: every try returned 'skip' at once, the
        model kept rating it the best purchase, and for three minutes
        (rounds 35-47, defence rated 0.06-0.15) nothing else was bought."""
        key = self._step_key(step)
        if key in self.dead_steps or time.time() < self.retry_at.get(key, 0):
            return True
        return self.hold_fails.get(step.get("kind"), 0) >= self.HOLD_BAN

    # Failed pick-ups of a kind after which it is not asked for again this
    # game: its hotkey does not pick it up (the mode or the save restricts it).
    HOLD_BAN = 6

    def _note_hold_failure(self, kind):
        """A pick-up of `kind` failed (Game.hold). It counts against the kind
        only once some tower has been placed this game, when the hotkeys are
        known to work; before that the failures are the game's, not the
        kind's. Cargo Impoppable (2026-11-05): the mode's intro box
        ("Impoppable will test your Bloon popping skills ... OK") covered the
        match for 45 s, the ninja failed six pick-ups behind it and was
        banned for the game - the build's core, its alchemist and its village
        (placed "near" it) were never bought, and round 94 was lost with
        $15,655 idle."""
        if self.purchased:
            self.hold_fails[kind] = self.hold_fails.get(kind, 0) + 1
            if self.hold_fails[kind] == self.HOLD_BAN:
                log.warning("%s: its hotkey would not pick it up %d times while other towers "
                            "were placed - not asked for again this game", kind, self.HOLD_BAN)
            return
        self.blind_hold_fails += 1
        if self.blind_hold_fails == self.HOLD_BAN:
            log.warning("%d pick-ups failed before any tower stood - the hotkeys are not "
                        "answering (a box over the match?); no kind is blamed", self.HOLD_BAN)

    def _note_refused(self, kind, key, spots, fracs, placed=False):
        """Learn every spot the last Game.place call found refused: never
        again in this game (failed_spots, blocked) nor on this map (refused
        layer), and count it against the step. A run of refused clicks that
        placed nothing is kept for this game only (see refusals_are_trusted)."""
        persist = refusals_are_trusted(getattr(self.g, "click_refusals", 0), placed)
        if not persist:
            log.warning("%s: %d clicks in a row refused and nothing placed - more likely the "
                        "game than the ground; not learned for this map", kind, self.g.click_refusals)
        clicks = getattr(self.g, "click_refused_spots", None) or ()
        for spot in getattr(self.g, "refused_spots", None) or ():
            if spot not in fracs:
                continue
            cx, cy, _ = spots[fracs.index(spot)]
            self.failed_spots.add((kind, cx, cy))
            self._block_refused(kind, cx, cy)
            if persist:
                self._learn_blocked(kind, cx, cy, reason="click" if spot in clicks else "probe")
            self.step_spot_fails[key] = self.step_spot_fails.get(key, 0) + 1

    # A support tower placed "near" others (an alchemist next to the ninja it
    # buffs) may find no free cell inside near_radius; then the radius grows
    # by these factors, and finally the step is placed by its role alone.
    # (Lost Crevasse Hard: the alchemist and the village were given up at
    # once - "after 0 refused spots" - and the game was played without them.)
    NEAR_WIDENING = (1.5, 2.2)

    AT_SEARCH_CELLS = 6   # an `at` spot taken (or refused) moves to the nearest legal cell this close
    # Past AT_SEARCH_CELLS a step with an `at` is still placed by role, but
    # only within this many cells of its spot (_far_from_at); only when
    # nothing that close is legal does _spots_widening drop the spot.
    AT_FALLBACK_CELLS = 15
    # Cells between the spots offered round an `at` in one pick-up: the
    # neighbours of a refused cell are usually refused too (pick_spots keeps
    # its own candidates this far apart for the same reason).
    AT_SPOT_GAP_CELLS = 3
    # When the cells within AT_SEARCH_CELLS of an `at` spot are all refused
    # or taken, the next ring out (this far) is offered before any spot
    # chosen by role alone, as long as it still reaches the track: a build's
    # towers are laid out as a group (a village's reach, a shared lane), and
    # the best spot by role is often across the map. Alpine Run CHIMPS
    # (2026-11-07): r3's spot and its one legal neighbour were refused and r3
    # was built at the far side of the map, away from the village it needed.
    AT_WIDE_CELLS = 18

    # A damage tower must reach at least this share of the track that the
    # best legal spot for it on this map reaches - its range (the grey circle
    # while placing) has to cover the route, not graze it. The owner, of
    # Water Park: "some of these tack shooters barely even touch the route".
    MIN_REACH_SHARE = 0.45
    # Placed damage towers reaching less than this share are sold (outside
    # no-sell modes, never while lives fall): their cash goes into towers
    # that pop bloons.
    SELL_REACH_SHARE = 0.25
    # ... but only when the kind has somewhere better to stand: when its
    # best legal spot reaches fewer track cells than this, the track the
    # bot paints right now is simply out of the kind's reach, and a sale
    # buys nothing back. Erosion Reverse (2026-11-08): bloons take one lane
    # at a time and the track is painted for the current lane only; with it
    # far from the bottom-left water the subs "reached -0 of best 0 track
    # cells", and sb1, sb2 and sb3 ($2,505, $3,240 and $5,990 of upgrades)
    # were sold at rounds 26, 39 and 42 - the build's whole lead and
    # ceramic answer for its lane. The game was lost at round 47.
    SELL_MIN_BEST_CELLS = 10.0

    BUFFERS = ("village", "alchemist")   # towers whose value is the towers around them
