"""Aiming: the targeting modes a tower is set to, aim points, and discount rules."""
from . import towers as T
from .strategy_tables import PRICE_FAMILY
from .strategy_tables import _gives_discount
from .strategy_tables import log


class AimMixin:
    def _aim_point(self):
        """The fixed aim point for a Mortar or a locked Dartling: the
        densest track point (match.densest_track_point), or None."""
        from .match import densest_track_point
        try:
            return densest_track_point(self.m)
        except Exception:
            log.exception("aim point failed")
            return None

    def _aim_fixed(self, p):
        """Give a Mortar its reticle, or lock a Dartling on the aim point,
        once per tower (MORTAR_AIM / DARTLING_LOCK). p.aim becomes "point",
        or "failed point" so it is not tried on every upgrade."""
        if getattr(p, "aim", None) in ("point", "failed point"):
            return
        point = self._aim_point()
        if point is None:
            return
        try:
            ok = True
            if p.kind == "dartling":
                ok = self.g.target(p, "lock")
            ok = ok and self.g.set_target_point(p, *point)
        except Exception:          # aiming is a nicety: never cost a game over it
            log.exception("setting %s's aim point failed", p.tid)
            ok = False
        p.aim = "point" if ok else "failed point"
        (log.info if ok else log.warning)("%s aim point %s: %s", p.tid, point, "set" if ok else "not set")

    def _discount_forbidden(self, p, target):
        """True when buying p toward `target` would give a village a
        discount tier in a game whose build keeps a tower at full price
        (`keep_out_of_discount`, Josh's Constant). The plan has no such
        step (_spend_problems); this stops the executor's own extra
        upgrades (surplus, reinforce) from adding one. Logged once a tower."""
        if not self.c.get("keep_out_of_discount") or not _gives_discount(p.kind, target):
            return False
        said = self.__dict__.setdefault("_discount_said", set())
        if p.tid not in said:
            said.add(p.tid)
            log.info("%s: no %s for this village - a discount would take %s under full price "
                     "(keep_out_of_discount)", p.tid, "-".join(map(str, target)),
                     self.c["keep_out_of_discount"].get("id"))
        return True

    def _note_spend(self, p, target):
        """`min_spend_one_tower`: after each tier of the named tower, log
        what the executor paid for it (Placed.spent: the cash drop of its
        placement plus each tier's panel price), and once it stands at its
        plan's final tiers say whether that reaches the amount. The game's
        own count is what the achievement reads; this is the bot's proof
        (and the warning when a price came in under the table)."""
        goal = self.c.get("min_spend_one_tower")
        if not isinstance(goal, dict) or goal.get("id") != p.tid:
            return
        amount = int(goal.get("amount") or 0)
        family = PRICE_FAMILY.get(self.mode, "hard")
        table = T.total_cost(p.kind, tuple(p.tiers), family)
        spent = int(getattr(p, "spent", 0) or 0)
        log.info("%s spend: $%s paid for %s (table price $%s; the goal is $%s)",
                 p.tid, f"{spent:,}", "-".join(map(str, p.tiers)), f"{table:,}", f"{amount:,}")
        if spent < table:
            log.warning("%s: paid $%s, under the table price $%s - a discount or a misread price",
                        p.tid, f"{spent:,}", f"{table:,}")
        if list(p.tiers) == list(target) or spent >= amount:
            ok = spent >= amount
            (log.info if ok else log.warning)("%s spend goal %s: $%s of $%s", p.tid,
                                              "reached" if ok else "NOT reached", f"{spent:,}", f"{amount:,}")

    def _target_point(self, p, step):
        """A `do: target` step with a `point`: aim tower p there
        (targetpoint.set_point; capture-first until the flow is confirmed).
        p.aim becomes "point" when it is set, so the match stops parking
        the cursor for a locked Dartling; never costs the game anything."""
        from . import targetpoint as TP
        try:
            point = TP.resolve_point(step["point"], getattr(self.m, "name", None), self.m)
            if point is None:
                log.warning("%s: target point %r could not be placed on this map", p.tid, step["point"])
                return
            mode = step.get("mode")
            want = TP.POINT_KINDS.get(p.kind) if mode is not None else None
            outcome = TP.set_point(self.g, p, point, mode=want)
        except Exception:          # aiming must never cost a game
            log.exception("setting %s's target point failed", p.tid)
            outcome = "failed"
        p.aim = "point" if outcome == "set" else "tried point"
        p.point_outcome = outcome

    def _explicit_target(self, p):
        """Does the plan set this tower's targeting itself?"""
        return any(st.get("do") == "target" and st.get("id") == p.tid for st in self.plan + self.fill)

    def _aim(self, p):
        """Set a heli's targeting so it stops following the mouse; give a
        Mortar or a Dartling its fixed aim point when MORTAR_AIM /
        DARTLING_LOCK are on."""
        if self._explicit_target(p):
            return
        if (p.kind == "mortar" and self.MORTAR_AIM) or (p.kind == "dartling" and self.DARTLING_LOCK):
            self._aim_fixed(p)
            return
        if p.kind != "heli":
            return
        want = "pursuit" if p.tiers[0] >= self.HELI_PURSUIT_TIER else "lock"
        if getattr(p, "aim", None) in (want, "failed " + want):
            return
        try:
            ok = self.g.target(p, want)
        except Exception:          # targeting is a nicety: never cost a game over it
            log.exception("setting %s's targeting failed", p.tid)
            ok = False
        p.aim = want if ok else "failed " + want
        if ok:
            log.info("%s targeting: %s (no longer follows the mouse)", p.tid, "Pursuit" if want == "pursuit" else "Lock in Place")
        else:
            log.warning("%s: could not find the %s targeting - left as it was", p.tid, want)

    # -- removable obstacles ----------------------------------------------
    # Obstacles a player pays to remove with the round's cash (Peninsula's
    # kelp, Dark Castle's trees, Quad's trusses...): the ground under them
    # becomes land or water for more towers. The map file lists them, their
    # price and where to click (mapgeom.removables); placement counts the
    # freed ground once one is bought (valid_spots(removed=...)).
    REMOVAL_MIN_CELLS = 4       # it must free at least this much legal ground for the tower
    REMOVAL_TRIES = 2           # attempts per obstacle before it is left alone for the game
