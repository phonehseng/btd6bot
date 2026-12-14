"""Threat answers: which bloon signatures the board can pop, which are due, and the purchases
that answer them."""
from . import threats as TH
from . import towers as T
from .strategy_tables import ANSWERS
from .strategy_tables import INCOME_TOWERS
from .strategy_tables import NEEDS_CAMO
from .strategy_tables import PRICE_FAMILY
from .strategy_tables import STRONG_CAMO
from .strategy_tables import THREATS
from .strategy_tables import _all_steps
from .strategy_tables import buyable_answers
from .strategy_tables import log
from .strategy_tables import parse_cross
from .strategy_tables import reachable_tier
from .strategy_tables import strong_camo


class AnswersMixin:
    def _init_threats(self):
        """Set up the threat checks (on first use, so that every Executor gets
        them however it was built)."""
        self.round_set = TH.set_for_mode(self.mode)
        self.window = (self.rules.get("start_round", 1), self.rules.get("end_round", 80))
        self.calendar = TH.calendar(self.round_set, *self.window) if TH.available() else {}
        self.__dict__.pop("_first_blimp", None)   # _first_blimp_round() works it out again
        self.latched = {}     # threat -> round it is being answered for (stays due until covered)
        self.noted = set()     # what was already logged, so that each line appears once
        self.opt_cache = {}    # answer options per (threat, towers on the map)
        self.hold_since = {}   # round -> when Play was first held for it
        self.cash_seen = 0
        self.targets, self.kind_targets = self._upgrade_targets(self.strat)
        self.track_len = None
        # income the threat calendar plans with (the board's own income -
        # Benjamin, farms - is added by round_income)
        self.income_mult = self._pop_income_mult()

    def _pop_income_mult(self):
        """How many times the round set's own cash the game pays for pops in
        this game: 0 with no income, 0.5 in Half Cash, and twice that when
        the account's Double Cash pays in this mode (boosts.double_cash_applies:
        not in CHIMPS or Deflation). An executor without an account, or an
        account whose boosts were never read, counts 1x as before.

        Double Cash was left out until 2026-12-14. Dark Dungeons Impoppable
        (loss case 20261214_070648, round 40): at round 36 the blimp ramp
        judged nm's $6,000 Sticky Bomb "cannot be paid before round 40"
        from $5,836 (cash $565 + rounds 36-39 at 1x). The game then paid
        about $9,070 over rounds 37-39 - 2.07 times the round set's $4,375 -
        and that money went to an ace and the plan's later steps "meanwhile",
        so round 40's MOAB met no Sticky Bomb and crossed the middle lane."""
        if self.rules.get("income") is False:
            return 0.0
        mult = 0.5 if self.rules.get("half_cash") else 1.0
        boosts = getattr(getattr(self, "account", None), "boosts", None) or {}
        try:
            from .boosts import double_cash_applies
            if double_cash_applies(boosts, self.mode):
                mult *= 2.0
        except Exception:      # a projection must never cost a game
            log.exception("could not tell whether Double Cash pays - counting 1x")
        return mult

    @staticmethod
    def _upgrade_targets(strat):
        """({tower id: tiers}, {kind: tiers}) every upgrade step of the strategy
        aims at (plan, answers, fill, panic), so that an answer never takes a
        tower off the path its plan still needs."""
        by_id, by_kind = {}, {}
        for _, st in _all_steps(strat):
            if st.get("do") != "upgrade" or not st.get("to"):
                continue
            try:
                want = parse_cross(st["to"])
            except ValueError:
                continue
            key, table = (st["id"], by_id) if st.get("id") else (st.get("kind"), by_kind)
            if key is not None:
                table[key] = [max(a, b) for a, b in zip(table.get(key, [0, 0, 0]), want)]
        return by_id, by_kind

    def _towers(self):
        """The real towers on the map (a hero is never counted as an answer:
        what it can pop changes with its level)."""
        return [p for p in self.g.towers.values() if p.kind != "hero"]

    def _near_ids(self):
        """The (up to) three biggest damage towers: where a new village goes."""
        main = sorted((p for p in self._towers() if p.kind not in ("village", "farm")),
                      key=lambda p: -getattr(p, "spent", 0))
        return [p.tid for p in main[:3]]

    def _radar_near_ids(self):
        """Where a Radar Scanner village goes: beside the (up to) three
        biggest towers that do not see camo on their own
        (dps_model.detects_camo) - the towers its sight is for. When every
        tower sees camo already, the biggest towers as for any village.

        The biggest towers alone can be the wrong place: in the Logs ABR
        replay of double_hp_sniper_sun the camo-lead answer came at round 27
        with a ninja, a map-wide Night Vision sniper and a second ninja as
        the three biggest - all three see camo - and the village went
        between them, a third of the map from the dart and the alchemist it
        was bought for. The dart (later a 5-2-0 Juggernaut under that
        village's Primary Mentoring) stood outside it and round 63 was rated
        0.63 instead of 2.5 (tests/test_abr_double_hp_sniper_sun_offline.py)."""
        from . import dps_model as D
        blind = sorted((p for p in self._towers()
                        if p.kind in T.TOWERS and p.kind not in ("village", "farm")
                        and not D.detects_camo(p.kind, tuple(p.tiers))),
                       key=lambda p: -getattr(p, "spent", 0))
        return [p.tid for p in blind[:3]] or self._near_ids()

    def _range_fn(self):
        """in_range(aura_tid, tid) for threats.covers: is tower `tid` inside the
        range of support tower `aura_tid`? Positions are read once per call
        of this method (the option search asks this question many times).

        '__new__' is a tower not bought yet: a new village is placed next to
        the biggest towers (_near_ids); a new damage tower is placed by track
        coverage, so it is not assumed to stand in any village's range.

        A tower is in range when its centre is inside the support tower's
        buff radius at its current crosspath, the damage model's rule
        (dps_model.buff_covers). This used to add about a footprint (two
        cells) to the base range: on Frozen Over CHIMPS (2026-11-05, lost at
        round 56) a Radar Scanner 49.3 units from an Aircraft Carrier
        (radius 48) counted as giving it camo, and it did not."""
        towers = self._towers()
        near = set(self._near_ids())
        pos = {p.tid: self.m.frac_to_cell(p.x, p.y) for p in towers}
        reach = {p.tid: self._buff_cells(p) for p in towers}

        def in_range(aura_tid, tid):
            if aura_tid == "__new__":
                return tid in near
            if tid == "__new__" or aura_tid not in pos or tid not in pos:
                return False
            (ax, ay), (bx, by) = pos[aura_tid], pos[tid]
            return (ax - bx) ** 2 + (ay - by) ** 2 <= reach[aura_tid] ** 2
        return in_range

    def _buff_cells(self, p):
        """Grid cells a placed tower's support buffs reach: the largest buff
        radius of its crosspath in the damage model (a buff without a radius
        of its own reaches the tower's range, as dps_model.station_for reads
        it), or its base range when the model has no buffs for it."""
        from . import dps_model as D
        prof = D.profile(p.kind, tuple(p.tiers)) if p.kind != "hero" else None
        radii = [b.get("radius") or prof.range for b in prof.buffs if not b.get("global")] if prof else []
        if not radii:
            return self._range_cells(p.kind)
        return self.m.radius_cells(max(radii), self.g.s.width)

    def _in_range(self, aura_tid, tid):
        """See _range_fn (one-off question)."""
        return self._range_fn()(aura_tid, tid)

    def _covers(self, sig, poppers=None):
        """threats.covers for the towers on the map: (ok, how / what is missing).

        Only towers that reach the track count as poppers (_track_poppers);
        support towers still lend their buffs to those in their range."""
        reaching = self._track_poppers()
        if reaching is not None:
            poppers = reaching if poppers is None else set(poppers) & reaching
        return TH.covers(self._towers(), sig, self._range_fn(), poppers)

    def _track_poppers(self):
        """Ids of the towers whose own attacks reach the track, or None when
        that cannot be told (no learned map, offline fixtures).

        A tower that can pop a bloon but stands where no bloon passes is no
        answer to it. Peninsula Impoppable (2026-11-12 00:18, loss case
        20261112_001915): the only lead popper was an alchemist placed "where
        it buffs the most towers", out of reach of the track; the threat check
        still said "lead (round 28): covered by a1 (alchemist 0-0-0: acid)",
        so no lead answer was bought, the damage model rated round 28 at 0.06
        for five rounds, and its six leads took the life. Global and income
        towers, spikes and towers on moving ground count as reaching."""
        try:
            towers = self._towers()
            out = set()
            for p in towers:
                if p.kind in ("farm", "spike", "hero") or T.TOWERS.get(p.kind, {}).get("range") is None \
                        or self._map_wide_now(p) or self._on_platform(p):
                    out.add(p.tid)
                    continue
                reach = self._reach(p.kind)
                if reach is None:
                    return None
                cx, cy = (int(round(v)) for v in self.m.frac_to_cell(p.x, p.y))
                if 0 <= cy < reach.shape[0] and 0 <= cx < reach.shape[1] and reach[cy, cx] > 0:
                    out.add(p.tid)
            return out
        except Exception:
            return None

    def has_answer(self, threat):
        """Does the defence on the map answer this threat?"""
        sig = TH.sig_from_name(threat) if TH.available() else None
        if sig is not None:
            if not self._covers(sig)[0]:
                return False          # nothing on the map can pop it at all
            if threat == "ddt":
                return self._strong_ddt()
            if threat not in STRONG_CAMO:
                return True           # the exact property check beats the tier tables
        if threat in STRONG_CAMO:
            return strong_camo((p.kind, p.tiers) for p in self._towers())
        if threat in NEEDS_CAMO and not self.has_answer("camo"):
            return False  # DDTs are camo: the blimp popper must be able to see them
        for p in self._towers():
            for kind, path, tier in ANSWERS.get(threat, []):
                if p.kind == kind and (path == 0 or p.tiers[path - 1] >= tier):
                    return True
        return False

    def _strong_ddt(self):
        """A DDT-tier tower (ANSWERS['ddt']) that can itself hurt DDTs: it gets at
        camo (own detection, a radar village, a decamo) AND one of its attacks
        gets past lead and black at once. A MOAB Assassin cannot (explosions),
        nor can a Maim MOAB sniper without Night Vision Goggles."""
        sig = TH.sig_from_name("ddt")
        for p in self._towers():
            strong = any(p.kind == k and (path == 0 or p.tiers[path - 1] >= tier)
                         for k, path, tier in ANSWERS["ddt"])
            if strong and self._covers(sig, poppers={p.tid})[0]:
                return True
        return False

    def due_threats(self, rnd, lookahead=4):
        """Threats to act on now, most urgent first: property threats (see
        _property_due), then strength threats from the older calendar that
        have no answer on the map yet."""
        if rnd is None or self.no_answers:
            return []
        if not hasattr(self, "calendar"):
            self._init_threats()
        due = [need for _, need in self._property_due(rnd)]
        start = self.rules.get("start_round", 1)
        if self.rules.get("one_life"):
            lookahead = max(lookahead, 6)  # one leak = defeat: build answers early
        shift = self.rules.get("threat_shift", {})
        for r, threat in sorted((shift.get(t, r), t) for r, t in THREATS):
            if threat in due or threat in self.unanswerable:
                continue
            if self.calendar and threat != "ddt" and threat not in STRONG_CAMO \
                    and TH.sig_from_name(threat) is not None:
                continue  # camo, lead, purple: property threats, timed from the round set above
            if r > self.rules.get("end_round", 80):
                continue  # arrives after the game's last round (rush 63 in a 60-round Medium game)
            # threats that began before our first round are present from the start
            r = max(r, start)
            # past r+1 it is no longer "early"; stop holding the plan hostage
            if r - lookahead <= rnd <= r + 1 and not self.has_answer(threat):
                due.append(threat)
        return due

    def due_threat(self, rnd, lookahead=4):
        """First upcoming threat with no answer built yet (None if there is none)."""
        due = self.due_threats(rnd, lookahead)
        return due[0] if due else None

    def _property_due(self, rnd):
        """[(round, threat)] property threats to act on now: the next round that
        brings the signature is within its lead time and nothing on the map
        pops it. A threat that became due stays due until it is covered, so
        the cash saved for it is not spent elsewhere. Logs (once) when a
        threat in range is covered, and when it gets answered."""
        out = []
        for need, rounds in self.calendar.items():
            if need in self.unanswerable:
                continue
            nxt = next((r for r in rounds if r >= rnd), None)
            held = self.latched.get(need)
            if held is not None:
                nxt = held if held >= rnd else nxt
            if nxt is None or nxt - rnd > self.MAX_LEAD:
                continue
            sig = TH.sig_from_name(need)
            ok, how = self._covers(sig)
            if ok:
                self._note(need, nxt, f"covered by {how}", answered=held is not None)
                self.latched.pop(need, None)
                continue
            if held is None and rnd < nxt - self._lead_rounds(need, sig, nxt, rnd):
                continue
            if held is None:
                self.latched[need] = nxt
                opts = self._options(need, sig)
                plan = (f"cheapest answer {opts[0]['desc']} (${opts[0]['cost']})" if opts
                        else "NO allowed tower can answer it")
                log.warning("threat %s arrives round %d and the defence cannot pop it (%s) - %s",
                            need, nxt, how, plan)
            out.append((nxt, need))
        return sorted(out)

    def _note(self, need, rnd, text, answered=False):
        """Log a threat's coverage: once per game, and again when it was answered."""
        if answered:
            log.warning("threat %s (round %d): answered - %s", need, rnd, text)
        elif need not in self.noted:
            log.info("threat %s (round %d): %s", need, rnd, text)
        self.noted.add(need)

    def _lead_rounds(self, need, sig, due_round, rnd):
        """Rounds before due_round to start answering: enough for the income of
        the rounds in between (with LEAD_MARGIN) to pay for the cheapest answer
        on top of the cash in hand; never fewer than MIN_LEAD."""
        least = self.MIN_LEAD_ONE_LIFE if self.rules.get("one_life") else self.MIN_LEAD
        opts = self._options(need, sig)
        short = (opts[0]["cost"] - self.cash_seen) if opts else 0
        if short <= 0:
            return least
        income, k = 0.0, 0
        for r in range(due_round - 1, max(rnd, self.window[0]) - 1, -1):
            income += self.round_income(r)
            k += 1
            if income >= short * self.LEAD_MARGIN:
                break
        else:
            k = due_round - rnd      # not affordable in time even so: start now
        return min(self.MAX_LEAD, max(least, k))

    def _caps(self, kind, p=None):
        """Highest tier per path an answer may use: what the account has (or can
        unlock before the game), and for a placed tower no further on a path
        that turned out locked this game."""
        caps = [reachable_tier(self.account, kind, i) if self.account is not None else 5
                for i in range(3)]
        if p is not None:
            caps = [p.tiers[i] if (p.tid, i + 1) in self.capped else max(c, p.tiers[i])
                    for i, c in enumerate(caps)]
        return caps

    def _map_has_water(self):
        f = getattr(self.m, "has_water", None)
        try:
            return bool(f()) if f else False
        except Exception:      # a half-built model must not stop the game
            return False

    def _answer_kind_ok(self, kind):
        """May a NEW tower of this kind be bought as an answer?"""
        if kind in INCOME_TOWERS or not self.kind_allowed(kind):
            return False
        if self.account is not None and kind not in self.account.unlocked_towers:
            return False
        if self.hold_fails.get(kind, 0) >= self.HOLD_BAN:
            return False          # the hotkey would not pick it up this game
        if TH.tower_facts(kind).get("needs_aim"):
            return False          # Mortar/Dartling must be aimed; the bot does not aim
        if (T.TOWERS[kind].get("placement") or "land") == "water" and not self._map_has_water():
            return False
        if self._reaches_nothing(kind):
            return False          # no legal cell in reach of the track: a kind that fits answers instead
        return True

    # threat names (threats.py's older strength threats and the blimp ramp's
    # "blimps") that mean MOAB-class bloons; signatures say it with "blimp"
    BLIMP_THREATS = ("blimps", "moab", "bfb", "zomg", "ddt", "bad")

    @classmethod
    def _is_blimp_need(cls, need):
        """True when the answer for `need` is there to pop MOAB-class bloons."""
        if need in cls.BLIMP_THREATS:
            return True
        sig = TH.sig_from_name(need)
        return sig is not None and "blimp" in sig

    def _round_lane(self, rnd):
        """Bool grid of the track round `rnd`'s bloons ride on a map whose
        rounds take turns on its paths (mapgeom.round_lane), or None when
        the round may use every path or the map has no geometry."""
        from . import mapgeom
        try:
            return mapgeom.round_lane(self.m, rnd)
        except Exception:                      # geometry is a help, never a must
            log.debug("round lane: no geometry", exc_info=True)
            return None

    def _blimp_lane(self):
        """Bool grid of the track blimps ride on this map (mapgeom.blimp_track),
        or None when they ride all of it or the map has no geometry."""
        from . import mapgeom
        try:
            grids = mapgeom.grids_for(self.m, removed=tuple(self.removed))
        except Exception:                      # geometry is a help, never a must
            log.debug("blimp lane: no geometry grids", exc_info=True)
            return None
        return (grids or {}).get("blimp_track")

    ANSWER_COPIES = 3        # new towers of one kind an answer need may place (_new_tower_option)
    # The least a blimp-ramp purchase that does not close the shortfall must
    # add, as a share of the blimp HP still missing (_answer_ramp)
    RAMP_MIN_GAIN_SHARE = 0.1
    # A finished copy must deal at least this share of what a new copy is
    # credited with before the blimp check places another (_copy_speaks_against)
    COPY_MIN_SHARE = 0.25

    def _answer_copy_ids(self, need, kind):
        """The ids of the towers of one kind placed for one answer need, in
        the order _new_tower_option hands them out."""
        base = f"ans_{need.replace('+', '_')}_{kind}"
        return [base] + [f"{base}{n}" for n in range(2, self.ANSWER_COPIES + 1)]

    def _copy_speaks_against(self, kind, tiers, credited, load, track, rng, reach):
        """Do the towers the blimp check already placed say that another
        `kind` at `tiers` is not worth buying? `credited` is the blimp damage
        _dps_options gives a new one - on about 2.5 x its range of track,
        since nobody knows its spot yet.

        Yes when a copy standing has not reached those tiers (finishing it
        is the same purchase without a second base price, and _dps_options
        offers that upgrade whenever it adds damage in reach), or when a
        copy that has them deals under COPY_MIN_SHARE of the credit from
        where it stands: this map's spots do not give that kind the reach
        the credit assumes.

        Workshop Impoppable (2026-11-11 08:23, chimps_ninja_sun): the check
        read round 40's MOAB at 0.0x from round 35. It placed three bombs
        within seven seconds, each "toward new bomb 0-3-0", and upgraded
        none - a bomb standing was rated by the track in its reach (next to
        none on Workshop's belts), a new one by the usual credit, so the new
        one always won. Two bare supers followed: $6,750 on five towers
        without an upgrade, more than the Sticky Bomb the plan was $6,000
        short of, and the MOAB took the one life."""
        for tid in self._answer_copy_ids("blimps", kind):
            p = self.g.towers.get(tid)
            if p is None or p.kind != kind:
                continue
            if any(have < want for have, want in zip(p.tiers, tiers)):
                return True
            dealt = TH.blimp_capacity([(tid, kind, list(p.tiers))], load, track, rng, reach)
            if dealt < self.COPY_MIN_SHARE * credited:
                return True
        return False

    def _new_tower_option(self, need, kind, cost, tiers):
        """An answer option that places a new tower and upgrades it.

        Its id is ans_<need>_<kind>, numbered from 2 when a tower of that
        id already stands. A taken id made the placement answer "done"
        without a click (_try_place), so a second tower of a kind was never
        bought for a need: Water Park Impoppable (2026-11-11, round 84)
        held $33,782 while the blimp check read round 84 at 0.7x of 2.5x,
        and its pick, "new ace 4-0-0", was ans_blimps_ace - the ace placed
        for an earlier blimp round. The ramp bought nothing that round.

        At most ANSWER_COPIES towers of a kind are placed for one need;
        past that there is no option (None). Numbered without a limit, the
        same round-84 board took nine fresh 3-0-0 aces in a row offline
        (the blimp check's best damage per dollar, each counted in full)
        until no legal ace spot was left on the map; past the limit the
        upgrades of the towers standing come next instead."""
        towers = getattr(getattr(self, "g", None), "towers", None) or {}
        tid = next((t for t in self._answer_copy_ids(need, kind) if t not in towers), None)
        if tid is None:
            return None
        place = {"do": "place", "id": tid, "kind": kind}
        if kind == "village":
            place.update(role="support", near=self._near_ids(), near_radius=8)
        else:
            place.update(role="dps", segment=[0.0, 0.7])
            if self._is_blimp_need(need):
                place["lane"] = "blimp"     # stand where the blimps pass (pick_spots)
        cross = "-".join(map(str, tiers))
        steps = [place] + ([{"do": "upgrade", "id": tid, "to": cross}] if any(tiers) else [])
        return {"cost": cost, "desc": f"new {kind} {cross}", "steps": steps}

    def _options(self, need, sig):
        """Ways to cover a signature, cheapest first: [{cost, desc, steps}].

        1. upgrade a tower already on the map - never off its plan path, never
           past what the account has unlocked or what turned out locked;
        2. place a new tower the mode, the strategy's constraints, the tower
           caps and the account allow, at its cheapest covering crosspath.
        Towers that must be aimed (Mortar, Dartling) and water towers on a map
        without water are never bought as answers."""
        towers = self._towers()
        key = (need, tuple((p.tid, p.kind, tuple(p.tiers)) for p in towers), frozenset(self.capped))
        if key in self.opt_cache:
            return self.opt_cache[key]
        fam = PRICE_FAMILY.get(self.mode, "hard")
        in_range = self._range_fn()
        opts = []
        for p in towers:
            plan_t = self.targets.get(p.tid) or self.kind_targets.get(p.kind)
            others = [q for q in towers if q is not p]
            for t in TH.covering_crosspaths(p.kind, sig, others, self._caps(p.kind, p), p.tiers,
                                            in_range, tid=p.tid):
                if plan_t is not None and not TH.legal([max(a, b) for a, b in zip(t, plan_t)]):
                    continue      # the plan could not finish this tower any more
                if self.no_income and self._is_income(p.kind, list(t)):
                    continue
                cost = sum(T.upgrade_cost(p.kind, i + 1, k, fam)
                           for i in range(3) for k in range(p.tiers[i] + 1, t[i] + 1))
                cross = "-".join(map(str, t))
                opts.append({"cost": cost, "desc": f"upgrade {p.tid} to {cross}",
                             "steps": [{"do": "upgrade", "id": p.tid, "to": cross}]})
        if not self.at_tower_cap():
            for kind in T.TOWERS:
                if not self._answer_kind_ok(kind):
                    continue
                best = None
                for t in TH.covering_crosspaths(kind, sig, towers, self._caps(kind),
                                                in_range=in_range):
                    if self.no_income and self._is_income(kind, list(t)):
                        continue
                    cost = T.total_cost(kind, tuple(t), fam)
                    if best is None or cost < best[0]:
                        best = (cost, t)
                opt = self._new_tower_option(need, kind, *best) if best is not None else None
                if opt is not None:
                    opts.append(opt)
        opts.sort(key=lambda o: o["cost"])
        if len(self.opt_cache) > 64:
            self.opt_cache.clear()
        self.opt_cache[key] = opts
        return opts

    def _plan_cost_to_cover(self, sig, due_round, budget, steps=None):
        """What the plan's own next steps (or the given steps, e.g. a strategy
        answer) cost up to the one after which the defence covers sig - or
        None if that is more than `budget` or comes after a `round:` gate at or
        past due_round. Towers the steps place are taken to stand where the
        steps put them (villages near what they serve)."""
        sim = {p.tid: (p.kind, list(p.tiers)) for p in self._towers()}
        cost = 0
        for n, st in enumerate(self.plan[self.idx:] if steps is None else steps):
            if st.get("round") and st["round"] >= due_round:
                break                       # the plan waits past the threat
            add = self._sim_step(st, sim, n)
            if add is None:
                continue
            cost += add
            if cost > budget:
                return None
            if TH.covers([(t, k, tuple(v)) for t, (k, v) in sim.items()], sig)[0]:
                return cost
        return None

    def _sim_step(self, st, sim, n):
        """What step st costs on the simulated board sim ({tid: (kind,
        tiers)}), which it updates; None for a step that buys nothing (a
        sale, a hero, a kind the mode forbids, a malformed target). n numbers
        placements without an id."""
        fam = PRICE_FAMILY.get(self.mode, "hard")
        do, kind = st.get("do"), st.get("kind")
        if do == "clear":
            r = self._named_obstacle(st.get("obstacle"))
            if r is None:
                return None
            return 0 if r["id"] in self.removed else r["cost"]
        if do == "place" and kind not in (None, "hero") and self.kind_allowed(kind):
            tid = st.get("id") or f"__plan{n}"
            if tid in sim:
                return 0
            sim[tid] = (kind, [0, 0, 0])
            return T.tower_cost(kind, fam)
        if do == "upgrade" and st.get("to"):
            try:
                want = parse_cross(st["to"])
            except ValueError:
                return None
            cost = 0
            pending = getattr(self, "redirected", {}).get(st.get("id"))
            if pending and st["id"] not in sim:
                # a dead tower's upgrade (_redirect_dead_upgrade): the fresh
                # tower it goes to is paid for first
                sim[st["id"]] = (pending["kind"], [0, 0, 0])
                cost += T.tower_cost(pending["kind"], fam)
            ids = [st["id"]] if st.get("id") in sim else \
                [t for t, (k, _) in sim.items() if k == kind and not st.get("id")]
            for tid in ids:
                k, have = sim[tid]
                new = [max(h, min(w, c)) for h, w, c in zip(have, want, self._caps(k))]
                cost += sum(T.upgrade_cost(k, i + 1, t, fam)
                            for i in range(3) for t in range(have[i] + 1, new[i] + 1))
                sim[tid] = (k, new)
            return cost
        return None

    def _steps_cost(self, steps, what="the answer"):
        """What the answer steps cost in all, from the board as it stands
        (the whole answer, not only its next tier: _hold_for keeps the part
        of it income cannot rebuild in time).

        A step that cannot be priced (a sale, a hero, a kind the mode
        forbids, a malformed target - _sim_step) is left out and said so
        once; the rest is priced. None when no step could be priced: the
        caller holds for its next tier instead (_wait_total), never for an
        unknown amount."""
        sim = {p.tid: (p.kind, list(p.tiers)) for p in self._towers()}
        priced, unpriced = [], []
        for n, st in enumerate(steps):
            cost = self._sim_step(st, sim, n)
            (unpriced if cost is None else priced).append(st if cost is None else cost)
        if unpriced:
            note = ("unpriced-steps", what, len(unpriced))
            if note not in self._notes():
                self.noted.add(note)
                log.info("%s: %d of %d steps cannot be priced (%s) - holding for the %d priced "
                         "ones ($%d)", what, len(unpriced), len(steps), unpriced, len(priced), sum(priced))
        return sum(priced) if priced else None

    def _wait_total(self, total):
        """Set self.wait_total after a step answered 'wait': the whole answer
        when it could be priced, else its next tier (self.wait_cost) - never
        None, which _hold_for would have to hold all the cash for."""
        self.wait_total = total if total is not None else getattr(self, "wait_cost", None)
        return "wait"

    def answer_threat(self, threat, cash, rnd):
        """Buy toward the answer of one due threat. Returns 'bought', 'wait'
        (saving for it), 'plan' (the plan's own next steps cover it in time:
        carry on with the plan), 'defer' (the only answer left cannot be paid
        by the threat's round: carry on, try again next tick) or 'none'
        (nothing applicable).

        A property gap (nothing on the map can pop it) goes to _answer_gap.
        A strength threat runs the strategy's own `answers:` for it, or
        _generic_answer when the strategy has none."""
        if not hasattr(self, "calendar"):
            self._init_threats()
        sig = TH.sig_from_name(threat) if TH.available() else None
        if sig is not None and not self._covers(sig)[0]:
            return self._answer_gap(threat, sig, cash, rnd)
        steps = (self.strat.get("answers") or {}).get(threat)
        if steps is None:
            steps = self._generic_answer(threat)
        return self._run_answer(threat, steps, cash, rnd)

    def _run_answer(self, threat, steps, cash, rnd):
        """Try answer steps in order: 'bought', 'wait' or 'none'. On 'wait',
        self.wait_total is what this step and the ones after it cost."""
        steps = [st for st in steps or () if self._step_allowed(st)]
        for i, st in enumerate(steps):
            with self.why("threat", f"answer {threat}", step=dict(st)):
                r = self.try_step(dict(st), cash, rnd)
            if r in ("bought", "progress"):
                log.warning("threat %s: bought toward answer %s", threat, st)
                return "bought"
            if r == "wait":
                return self._wait_total(self._steps_cost(steps[i:], f"the {threat} answer"))
        return "none"

    def _answer_gap(self, threat, sig, cash, rnd):
        """Nothing on the map pops this signature. In this order:

        1. the plan's next steps, 2. the strategy's own `answers:` for it -
           each only if it covers the gap for little more than the cheapest
           option (PLAN_FIRST_FACTOR / _SLACK) while there is still a round to
           spare, or with the cash in hand right now;
        3. the cheapest option from _options.
        (A Flash Bomb ninja at $2,430 is a fine lead answer at R20 but not
        when R28's leads come in three rounds: then a $405 Bomb Shooter is.)"""
        due_round = self.latched.get(threat, rnd)
        opts = self._options(threat, sig)
        if not opts:
            log.error("threat %s (round %d): no tower this mode, the strategy's constraints and "
                      "the account allow can pop it", threat, due_round)
            return "none"
        cheapest = opts[0]["cost"]
        budget = max(cheapest * self.PLAN_FIRST_FACTOR, cheapest + self.PLAN_FIRST_SLACK)
        own = (self.strat.get("answers") or {}).get(threat)
        for source, steps in (("plan", None), ("answers", own)):
            if source == "answers" and not own:
                continue
            cost = self._plan_cost_to_cover(sig, due_round, max(budget, self.cash_seen), steps)
            if cost is None or not (cost <= self.cash_seen or (rnd < due_round - 1 and cost <= budget)):
                continue
            if (source, threat) not in self.noted:
                self.noted.add((source, threat))
                log.info("threat %s (round %d): the strategy's %s cover it ($%d; cheapest other "
                         "answer $%d)", threat, due_round,
                         "next plan steps" if source == "plan" else "own answer", cost, cheapest)
            if source == "plan":
                return "plan"
            r = self._run_answer(threat, own, cash, rnd)
            if r != "none":
                return r
        for opt in opts:
            st = opt["steps"][0]
            with self.why("threat_gap", opt["desc"], threat=threat):
                r = self.try_step(dict(st), cash, rnd)
            if r in ("bought", "progress"):
                log.warning("threat %s (round %d): bought %s %s - cheapest answer: %s ($%d in all)",
                            threat, due_round, st["do"], st.get("kind") or st.get("id"),
                            opt["desc"], opt["cost"])
                return "bought"
            if r == "wait":
                if opt["cost"] > self._cash_by(max(due_round, rnd + self.MIN_LEAD), rnd):
                    # Midnight Mansion Primary Only (case 20261104_195037):
                    # the cheap camo answers had no legal spot, so the next
                    # option was a $27,625 Boomerang tier 5 and the bot held
                    # $4,248 for it from round 24 while camo leaked. An answer
                    # the income cannot pay by its round (or within MIN_LEAD
                    # rounds when it is due already) does not hold the cash;
                    # it is tried again on the next tick.
                    if ("defer", threat) not in self.noted:
                        self.noted.add(("defer", threat))
                        log.warning("threat %s (round %d): the only answer left, %s ($%d), cannot "
                                    "be paid by then - not holding cash for it", threat, due_round,
                                    opt["desc"], opt["cost"])
                    return "defer"
                self.wait_note = f"saving ${opt['cost']} for the {threat} answer ({opt['desc']})"
                return self._wait_total(opt["cost"])
        return "none"

    def _generic_answer(self, threat):
        """Upgrade an existing tower (from its current tiers) toward a listed answer."""
        steps = []
        if threat in STRONG_CAMO:
            # a Radar Scanner village beside the main towers lets all of them see camo
            if self.kind_allowed("village"):
                village = next((p for p in self.g.towers.values() if p.kind == "village"), None)
                if village is None:
                    steps.append({"do": "place", "kind": "village", "role": "support",
                                  "near": self._radar_near_ids(), "near_radius": 8})
                else:
                    to = list(village.tiers)
                    to[1] = max(to[1], 2)
                    if sum(t > 0 for t in to) <= 2 and sum(t > 2 for t in to) <= 1:
                        steps.append({"do": "upgrade", "id": village.tid, "to": "-".join(map(str, to))})
            threat = "camo"  # and/or upgrade camo towers to tier 3+
        for p in self.g.towers.values():
            for kind, path, tier in buyable_answers(threat):
                if p.kind != kind or not path:
                    continue
                to = list(p.tiers)
                to[path - 1] = max(to[path - 1], tier)
                if self.no_income and self._is_income(kind, to):
                    continue
                if threat == "ddt" and TH.available() and not TH.covers(
                        [q for q in self._towers() if q is not p] + [(p.tid, p.kind, tuple(to))],
                        TH.sig_from_name("ddt"), self._range_fn(), poppers={p.tid})[0]:
                    continue  # e.g. a MOAB Assassin: explosions cannot hurt DDTs
                if sum(t > 0 for t in to) <= 2 and sum(t > 2 for t in to) <= 1:
                    steps.append({"do": "upgrade", "id": p.tid, "to": "-".join(map(str, to))})
        return steps[:3]
