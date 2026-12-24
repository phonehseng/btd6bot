"""The blimp check: how much blimp damage the board has against a blimp round, the bar it must
reach, and the purchases (the ramp) that close the gap."""
import math
import time

import numpy as np

from . import threats as TH
from . import towers as T
from .strategy_tables import PRICE_FAMILY
from .strategy_tables import log
from .strategy_tables import parse_cross


class BlimpMixin:
    def ramp_bar(self, load):
        """The blimp-check bar for a round: RAMP_OK_ONE_LIFE in a one-life
        mode, else RAMP_OK_LETHAL when the lives its
        blimps would cost if they got through (load["leak"], from
        threats.round_blimp_load) are at least the mode's lives (MODE_RULES),
        else RAMP_OK.

        The blimp check is a rough estimate of damage in reach against HP, and
        at 1.0x it has no slack. Mushroom Grotto Double HP (2026-11-05) passed
        round 40's MOAB at 1.1x, so surplus spent the cash the plan's Maim MOAB
        sniper needed on other tiers, and the MOAB took all 100 lives at once.
        A MOAB with its children is 616 lives - more than any mode starts
        with - so for such a round the check wants a margin, and the plan's
        blimp step keeps its cash (plan_hold) until the margin is there."""
        lives = (self.rules or {}).get("lives")
        leak = (load or {}).get("leak")
        if (self.rules or {}).get("one_life") and leak:
            # Bloonarius Prime Impoppable (2026-11-10 17:04): round 75's seven
            # BFBs were checked at 2.0x, over the 1.4x bar, so nothing was
            # bought for them, and one got through. With one life the check's
            # roughness has no lives to absorb it; the damage model can still
            # overrule the check when it is sure (_model_holds).
            return max(self.RAMP_OK_LETHAL, self.RAMP_OK_ONE_LIFE)
        if lives and leak and leak >= lives:
            return self.RAMP_OK_LETHAL
        return self.RAMP_OK

    # -- blimp damage ramp ---------------------------------------------------------
    def _track_length(self):
        """Visible track length of this map in world units (from the game's map
        geometry; DEFAULT_TRACK when it is unknown)."""
        if self.track_len is None:
            length = None
            try:
                from . import mapgeom
                length = TH.track_length(mapgeom.load(self.m.name))
            except Exception as e:   # geometry is optional: never let it stop a game
                log.debug("no track length for %s: %s", getattr(self.m, "name", "?"), e)
            self.track_len = length or self.DEFAULT_TRACK
        return self.track_len

    @staticmethod
    def _range_units(kind):
        return float(T.TOWERS.get(kind, {}).get("range") or 40.0)

    TRACK_MASK_TTL_S = 30.0   # how long a computed track mask is reused

    def _reach_fn(self):
        """reach(tid, kind) -> world units of track inside a placed tower's range,
        from the map model's track cells; None for a tower not placed yet, or
        when the model has no usable track (then threats uses 2.5 x range)."""
        now = time.time()
        rnd = getattr(self, "now_round", None)
        cached = getattr(self, "_mask_cache", None)
        if cached is None or now - cached[0] > self.TRACK_MASK_TTL_S or cached[2] != rnd:
            mask = None
            try:
                f = getattr(self.m, "track_mask", None)
                mask = f() if f else None
            except Exception:      # a half-learned model must not stop the game
                mask = None
            if mask is not None and int(mask.sum()) < 30:
                mask = None
            live = self._live_track_cells(mask) if mask is not None else None
            cached = self._mask_cache = (now, mask, rnd, live)
        mask, total = cached[1], cached[3]
        if mask is None:
            return None
        ys, xs = np.nonzero(mask)
        per_cell = self._track_length() / total      # world units of track per cell

        def reach(tid, kind):
            p = self.g.towers.get(tid)
            if p is None or p.kind != kind:
                return None
            cx, cy = self.m.frac_to_cell(p.x, p.y)
            r = self._range_cells(kind)
            return float(((xs - cx) ** 2 + (ys - cy) ** 2 <= r * r).sum()) * per_cell
        return reach

    def _live_track_cells(self, mask):
        """How many cells of the track mask stand for the paths bloons take
        in the round being played: the cells _reach_fn spreads one path's
        length (_track_length) over.

        During a path phase's lead-in (mapgeom.PHASE_LEAD) the track is
        painted for the next phase's path as well. Spread over both, a cell
        counted half its length, and every tower's blimp reach was halved
        in Erosion rounds 14-18, 32-36, 50-54 and 68-72, so blimp damage
        the defence had was bought again (audit 2026-11-12). The mask is
        scaled by the share of the painted paths' cells (mapgeom.path_masks,
        drawn alike for both) that the round's own paths take. Outside a
        lead-in, or without geometry, every cell of the mask counts."""
        total = int(mask.sum())
        rnd = getattr(self, "now_round", None)
        if rnd is None:
            return total
        from . import mapgeom
        try:
            geom = mapgeom.load(self.m.name)
            if not geom:
                return total
            painted = mapgeom.idle_phase_paths(geom, rnd)
            now = mapgeom.idle_phase_paths(geom, rnd, lead=0)
            if now == painted:
                return total
            proj = mapgeom.Projection(self.m.playfield)
            live = mapgeom.path_masks(geom, proj, now)
            drawn = mapgeom.path_masks(geom, proj, painted)
        except Exception:      # geometry is optional: never let it stop a game
            return total
        if not live or not drawn:
            return total
        share = np.logical_or.reduce(live).sum() / max(1, np.logical_or.reduce(drawn).sum())
        return max(30, int(round(total * min(1.0, float(share)))))

    def blimp_ratio(self, load, towers=None):
        """Blimp damage the defence deals in reach / blimp HP the round brings."""
        cap = TH.blimp_capacity(self._towers() if towers is None else towers, load,
                                self._track_length(), self._range_units, self._reach_fn())
        return cap / max(load["hp"], 1.0)

    def _ramp_lead(self):
        """How many rounds ahead the blimp check looks: MIN_LEAD
        (MIN_LEAD_ONE_LIFE with one life), stretched by how much slower the
        mode's income saves up for blimp damage (income_mult: Half Cash pays
        half, so twice the rounds), never past MAX_LEAD.

        Another Brick, X Factor and Pat's Pond Half Cash (2026-11-06, all
        Fast Track starts at round 22) were each lost to round 40's first
        MOAB. The check first looked at round 40 from round 37, read the
        defence at 0.1-0.3x of the 1.4x wanted, and three rounds of half
        income could not pay for the strategy's MOAB answer ($2,430) on
        top of the rounds in between; the cash had gone to nearer rounds the
        damage model called weak, which all passed without a leak."""
        lead = self.MIN_LEAD_ONE_LIFE if self.rules.get("one_life") else self.MIN_LEAD
        mult = getattr(self, "income_mult", 1.0)
        if 0.0 < mult < 1.0:
            lead = math.ceil(lead / mult)
        return min(self.MAX_LEAD, lead)

    def _first_blimp_round(self):
        """The first round of this game's window that brings blimps, or None.
        Worked out once from the round set (blimp_load) and kept."""
        if not hasattr(self, "_first_blimp"):
            self._first_blimp = next((R for R in range(self.window[0], self.window[1] + 1)
                                      if self.blimp_load(R)), None)
        return self._first_blimp

    def _ramp_lead_for(self, R):
        """How many rounds ahead the blimp check looks at blimp round R:
        _ramp_lead(), but FIRST_BLIMP_LEAD_FACTOR times that for the game's
        first blimp round (never past MAX_LEAD).

        Ravine Magic Only and Pat's Pond ABR (2026-11-10, both Fast Track
        starts at round 22) were lost to round 40's first MOAB. Nothing on
        the map had ever had to pop a blimp, so the defence read 0.1x of the
        1.4x wanted - but the check first looked from round 37. On Ravine the
        damage model had rated round 40 at 0.06 since round 31 while surplus
        cash went to more ninjas and wizards; on Pat's Pond the Ace for the
        MOAB came at round 38-39 and $2,675 was still in hand when it leaked.
        The first blimp round needs a whole MOAB answer bought from nothing,
        so it is looked at as early as Half Cash looks at every blimp round -
        but only after a short start (Fast Track, FIRST_BLIMP_SHORT_START):
        from round 3 the build has 37 rounds to grow into blimp damage, and
        looking early there cost the bomb solo build its round-40 margin in
        the build simulation (0.97 of the 1.0 blimp damage wanted)."""
        lead = self._ramp_lead()
        if R == self._first_blimp_round() and R - self.window[0] < self.FIRST_BLIMP_SHORT_START:
            lead = min(self.MAX_LEAD, lead * self.FIRST_BLIMP_LEAD_FACTOR)
        return lead

    def _far_blimp_round_hopeless(self, R, rnd):
        """True when the damage model rates blimp round R under
        FIRST_BLIMP_HOPELESS on the board as it stands - the condition for the
        blimp check to look at the first blimp round earlier than usual.

        Looking early unconditionally held cash from round 34 in the Ship
        Capture Half Cash simulation and left round 34 itself rated 0.38. The
        two lost games had the model rating round 40 at 0.06 (Ravine) and 0.15
        (Pat's Pond) for six rounds or more: only a defence that the model
        already calls hopeless against the first blimps holds cash early."""
        rated = self._rated(f"blimp{R}", rnd, lambda fc, towers: fc.worst(towers, [R]))
        return bool(rated) and rated[0] is not None and rated[0] < self.FIRST_BLIMP_HOPELESS

    def blimp_load(self, R):
        """The blimp load round R asks the defence to pop: the round's own
        (threats.round_blimp_load), or under continuous sends (Apopalypse)
        the summed load of the rounds whose blimps share the track with
        R's (threats.continuous_blimp_load). None when R has no blimps."""
        double_hp = bool(self.rules.get("tough_moabs"))
        if self.rules.get("continuous"):
            return TH.continuous_blimp_load(self.round_set, R, self._track_length(),
                                            end_round=self.window[1], double_hp=double_hp)
        return TH.round_blimp_load(self.round_set, R, double_hp=double_hp)

    def _ramp_due(self, rnd):
        """(round, load, ratio) for the first blimp round within _ramp_lead()
        rounds that the defence is short for, else the first blimp round
        there (ratio at the bar or above), or None. Logs the estimate once
        per blimp round.

        A round the defence holds no longer hides the ones behind it.
        Spillway Impoppable (2026-11-10 15:43): on round 79 the check looked
        at round 79's blimps (2.2x, fine) and stopped there; round 80's ZOMG
        (1.1x of 1.4x) was first seen when round 80 began, the cash was held
        for the plan's $24,000 Sun Avatar, and the ZOMG took the one life
        with $18,870 in hand."""
        if rnd is None or self.no_answers or not TH.available():
            return None
        # the widest lead any round may get bounds the scan; each blimp round
        # is then checked only if it is within its own lead (_ramp_lead_for)
        widest = min(self.MAX_LEAD, self._ramp_lead() * self.FIRST_BLIMP_LEAD_FACTOR)
        first = None
        for R in range(max(rnd, self.window[0]), min(rnd + widest, self.window[1]) + 1):
            load = self.blimp_load(R)
            if not load or R - rnd > self._ramp_lead_for(R):
                continue
            if R - rnd > self._ramp_lead() and not self._far_blimp_round_hopeless(R, rnd):
                continue      # early look: only when the damage model agrees it is lost
            ratio = self.blimp_ratio(load)
            bar = self.ramp_bar(load)
            if ("ramp", R) not in self.noted:
                self.noted.add(("ramp", R))
                shared = load.get("rounds") or [R]
                with_others = (f" (with the blimps of rounds {shared[1]}-{shared[-1]} on the track"
                               " at the same time)" if len(shared) > 1 else "")
                log.info("blimp check round %d: %.0f blimp HP%s, %.0f units of track; the defence "
                         "deals about %.1fx that in reach%s", R, load["hp"], with_others,
                         self._track_length(), ratio,
                         "" if ratio >= bar else f" - short of the {bar:.1f}x wanted")
            if ratio < bar and self._model_holds(R, rnd, ratio, bar):
                continue
            if ratio < bar:
                return R, load, ratio
            if first is None:
                first = (R, load, ratio)      # held: reported only if no later round is short
                if self._held_round_weak(R, rnd):
                    return first              # it does not really hold: no looking past it
        return first

    def _held_round_weak(self, R, rnd):
        """True when blimp round R passes the blimp check but the damage model
        rates it under 1 on the board as it stands - the round is weak for
        reasons the blimp sum does not see (its non-blimp bloons, reach).

        _ramp_due then reports R and does not look past it: a later short
        round would draw the cash forward and leave R weaker still. Bazaar
        Half Cash (build replay, 2026-11-10): from 358c86c the check skipped
        held round 78 for the short rounds 79-80 and the ace bought for round
        78 stayed at 3-0-0; round 78 fell from 0.53 to 0.39 in the model.
        With no rating (no forecast) the round counts as holding, as before."""
        rated = self._rated(f"blimp{R}", rnd, lambda fc, towers: fc.worst(towers, [R]))
        return bool(rated) and rated[0] is not None and rated[0] < 1.0

    def _ramp_yields_to_lost_round(self, R, rnd, ratio=None):
        """Must the blimp check leave the cash alone for blimp round R,
        because the damage model sees the game end in another round?

        True in a one-life game when the model rates R itself as held (1 or
        more on the board as it stands) and rates another round of the
        look-ahead under LIKELY_LOST. The two estimates disagree about R;
        about the other round the model is not in doubt, and one leak there
        ends the game. The blimp check then neither buys nor holds
        (_threat_tick): the cash goes to the plan and to reinforcing, which
        judges purchases on the round that ends the game and saves for one
        that holds it (reinforce.best, save_target).

        A blimp round the model rates under 1 keeps the blimp check: both
        estimates call it short. With lives to spare a low round costs
        lives, not the game, and nothing changes either.

        Pat's Pond Impoppable (2026-11-12 23:33, chimps_sub_druid_water,
        loss case 20261113_000355_PatsPond_impoppable): from round 81 the
        model rated round 90's fortified camo DDTs 0.06-0.07. The blimp
        check read rounds 84, 87 and 88 at 0.6-1.2x of its 2.5x bar (the
        model: 1.2-1.6), bought MOAB Assassins and held the bank for a MOAB
        Eliminator, bought at round 88 for $31,200 - bombs, which a DDT is
        immune to. Round 88 went 1.35 -> 1.85 in the model, round 90 stayed
        at 0.07 and its DDT took the life. Reinforcing had no look in rounds
        81-89; about $98k came in over them, and on that board a MOAB
        Domination ($65,790) rated round 90 at 1.63.

        Not when the blimp check reads R under RAMP_PANIC (`ratio`): that far
        short, a rating of 1-ish is no reason to give the round away. Pat's
        Pond Impoppable again (2026-11-13 08:58, patspond_impoppable, loss
        case 20261113_093144): rounds 89-91 were read at 0.2x and rated
        1.13-2.04 while rounds 98 and 100 were rated 0.46 and 0.27; the
        check yielded, the plan kept the cash for its Super Mines, and round
        91's twenty BFBs took the life with $101,163 in hand. Round 88 of the
        case above read 0.7x and still yields.

        Nor when a plan_first build's plan has given its ramp turn away for
        R (_plan_first_gives_up_ramp): yielding hands the cash to the plan
        and to reinforcing, and there the plan's step cannot be paid before
        R and reinforcing has no turn, so the cash would go to nobody. The
        same build two games later (2026-11-13 12:30, loss case
        20261113_130204): rounds 89-91 read 0.5x, over RAMP_PANIC, and
        yielded to rounds 98 and 100; round 91's BFBs took the life again,
        with $57,329 in hand and the Super Mines $90,000 away."""
        if not self.rules.get("one_life"):
            return False
        if ratio is not None and ratio < self.RAMP_PANIC:
            return False
        if (ratio is not None and self.plan_first()
                and self._plan_first_gives_up_ramp(R, ratio, self._money_before(R, rnd))):
            return False
        rated = self._rated(f"blimp{R}", rnd, lambda fc, towers: fc.worst(towers, [R]))
        if not rated or rated[0] is None or rated[0] < 1.0:
            return False
        worst = self.lookahead_worst(rnd)
        if worst is None or worst[0] is None or worst[1] in (None, R) or worst[0] >= self.LIKELY_LOST:
            return False
        note = ("ramp-yields", R, worst[1])
        if note not in self._notes():
            self.noted.add(note)
            log.warning("blimp check round %d: the damage model rates it %.2f (held) and round %d "
                        "%.2f (likely lost, one life) - nothing is bought or held for round %d's "
                        "blimps; the cash goes to the round that ends the game",
                        R, rated[0], worst[1], worst[0], R)
        return True

    def model_bar(self, ratio, bar):
        """The damage-model rating needed to overrule a blimp check that reads
        `ratio` against its bar `bar`.

        RAMP_MODEL_SAFE when the check is only just short, growing with the
        square root of how far short it is (bar / ratio). The model and the
        check fail in different ways, so the further they disagree the more
        sure the model must be. Calibrated on the cases the two were seen to
        disagree:
          - CHIMPS map builds (2026-11-05): check 0.17x of 1.4x, model 16 -
            the model was right; sqrt(8.2) * 2.0 = 5.7, so it still gives way.
          - Dark Castle Impoppable (2026-11-06): check 0.2x of 1.4x, model
            2.18 - the MOAB leaked; the bar is 5.3, so the check now stands.
          - Mushroom Grotto Reverse (2026-11-06): check 0.6x, model 2.28 -
            the MOAB leaked; the bar is about 3.1, so the check stands."""
        shortfall = bar / max(ratio, 0.01)
        return self.RAMP_MODEL_SAFE * max(1.0, shortfall) ** 0.5

    def _model_holds(self, R, rnd, ratio=None, bar=None):
        """True when the damage model rates blimp round R at model_bar(ratio,
        bar) or more (RAMP_MODEL_SAFE when no reading is given) on the board
        as it stands: the blimp check then gives way.

        The blimp check is a rough sum (counters.json blimp_dps) that gives
        villages and alchemists no credit, rates a 4-2-0 buccaneer like a
        4-0-0, has no tier-5 entry for it and treats Carrier planes as short
        range. On the CHIMPS map builds of 2026-11-05 it rated rounds 75-99
        at 0.17-1.0x of its 1.4x one-life bar where the damage model gave 16,
        so it bought loose aces, snipers and helis every round and the plan's
        last big step (a $28k Carrier Flagship, a $21.6k Sun Avatar on End Of
        The Road, lost at round 76) was never afforded. Where the model is
        unsure (under RAMP_MODEL_SAFE, or no rating) the blimp check stands:
        on Cargo Impoppable it rightly called round 94 short while the model
        gave 0.66."""
        rated = self._rated(f"blimp{R}", rnd, lambda fc, towers: fc.worst(towers, [R]))
        need = self.RAMP_MODEL_SAFE if ratio is None or bar is None else self.model_bar(ratio, bar)
        if not rated or rated[0] is None or rated[0] < need:
            if rated and rated[0] is not None and rated[0] >= self.RAMP_MODEL_SAFE \
                    and ("ramp_stands", R) not in self.noted:
                self.noted.add(("ramp_stands", R))
                log.info("blimp check round %d: the damage model rates it %.2f, under the %.1f "
                         "needed to overrule a %.1fx reading - the blimp check stands",
                         R, rated[0], need, ratio)
            return False
        if ("ramp_model", R) not in self.noted:
            self.noted.add(("ramp_model", R))
            log.info("blimp check round %d: the damage model rates it %.2f - the blimp check gives way",
                     R, rated[0])
        return True

    def _dps_options(self, load):
        """Blimp damage to buy, most damage per dollar first: a placed tower
        upgraded to a crosspath listed in TH.blimp_rows (on its plan
        path), or a new tower at such a crosspath - unless the towers this
        check placed before speak against another one (_copy_speaks_against)."""
        fam = PRICE_FAMILY.get(self.mode, "hard")
        track, rng, reach = self._track_length(), self._range_units, self._reach_fn()
        opts = []
        for p in self._towers():
            plan_t = self.targets.get(p.tid) or self.kind_targets.get(p.kind)
            caps = self._caps(p.kind, p)
            before = TH.blimp_capacity([p], load, track, rng, reach)
            for cross, _ in TH.blimp_rows(p.kind):
                t = [max(a, b) for a, b in zip(p.tiers, TH._tiers(cross))]
                if t == list(p.tiers) or any(a > c for a, c in zip(t, caps)) or not TH.legal(t) or \
                        (plan_t is not None and not TH.legal([max(a, b) for a, b in zip(t, plan_t)])):
                    continue
                if self.no_income and self._is_income(p.kind, t):
                    continue
                if self._tier5_held_elsewhere(p.kind, t, p.tid):
                    continue
                gain = TH.blimp_capacity([(p.tid, p.kind, t)], load, track, rng, reach) - before
                if gain > 0:
                    cross = "-".join(map(str, t))
                    cost = sum(T.upgrade_cost(p.kind, i + 1, k, fam)
                               for i in range(3) for k in range(p.tiers[i] + 1, t[i] + 1))
                    opts.append({"gain": gain, "cost": cost, "desc": f"upgrade {p.tid} to {cross}",
                                 "steps": [{"do": "upgrade", "id": p.tid, "to": cross}]})
        if not self.at_tower_cap():
            for kind in (TH.counters().get("blimp_dps") or {}):
                if kind not in T.TOWERS or not self._answer_kind_ok(kind):
                    continue
                caps = self._caps(kind)
                for cross, _ in TH.blimp_rows(kind):
                    t = TH._tiers(cross)
                    if any(a > c for a, c in zip(t, caps)) or (self.no_income and self._is_income(kind, list(t))):
                        continue
                    if self._tier5_held_elsewhere(kind, t):
                        continue
                    gain = TH.blimp_capacity([("__new__", kind, t)], load, track, rng)
                    if gain > 0 and self._copy_speaks_against(kind, t, gain, load, track, rng, reach):
                        continue
                    opt =self._new_tower_option("blimps", kind, T.total_cost(kind, t, fam), t) \
                        if gain > 0 else None
                    if opt is not None and self._placement_held_back(opt):
                        continue      # its placement is skipped without a click
                    if opt is not None:
                        opt["gain"] = gain
                        opts.append(opt)
        opts.sort(key=lambda o: -o["gain"] / max(o["cost"], 1))
        return opts[:8]

    def _placement_held_back(self, opt):
        """Would a new-tower option's placement be skipped without a click
        (place_held_back: given up this game for want of a spot, pausing
        before its next try, or a kind that cannot be picked up)? Such an
        option can never be bought, so the ramp does not offer it.

        Dark Dungeons Impoppable (2026-12-14 11:30, loss case
        20261214_120242): ans_blimps_ace had been given up around round 55
        (no ace spot on the blimp lane), yet from round 80 "new ace" stayed
        the ramp's pick. Every try came back "skip", the ramp returned with
        nothing bought, and the bank grew from $7k to $34k over rounds
        80-86 while the blimp check read 0.5-0.8x of the 2.5x wanted. The
        buys of rounds 86-87 came too late and round 91's BFBs took the one
        life. Reinforce already asks the same question (reinforce.options,
        Water Park ABR 2026-11-04)."""
        steps = opt.get("steps") or ()
        if not steps or steps[0].get("do") != "place":
            return False
        held = getattr(self, "place_held_back", None)
        return bool(held and held(steps[0]))

    def _tier5_held_elsewhere(self, kind, tiers, tid=None):
        """Does crosspath `tiers` for a `kind` tower (tower `tid`, or a new
        one when None) need a tier 5 that another tower of that kind already
        holds? The game allows one of each tier-5 upgrade on the map, so such
        an option can never be bought (_tier5_taken).

        Party Parade Impoppable (2026-12-12 05:21, loss case 20261212_055259):
        bl_blimps_bomb stood at 0-5-2 (Bomb Blitz) since round 83, yet from
        round 89 the ramp's best option was ans_blimps_bomb to 0-5-0. Every
        try came back "skip", the ramp returned without buying anything else,
        and round 92 took the one life with $42,556 in hand."""
        return any(t >= 5 and any(q.kind == kind and q.tid != tid and q.tiers[i] >= 5
                                  for q in self.g.towers.values())
                   for i, t in enumerate(tiers))

    def _money_before(self, R, rnd):
        """What can be paid before round R, seen from round rnd: the cash in
        hand plus the income of the rounds in between."""
        return self.cash_seen + sum(self.round_income(r) for r in range(rnd, R))

    def _answer_ramp(self, R, load, ratio, cash, rnd):
        """More blimp damage for round R. The strategy's own answer for that
        round's biggest blimp class comes first; otherwise the plan carries on
        (it is the strategy's own ramp) - unless it is used up, or the round is
        next (two rounds ahead with one life, where it is not waited for even
        when the plan is not stuck; then, unless the plan's next step is itself blimp damage, the
        most blimp damage per dollar is bought; when the defence is far short,
        RAMP_PANIC, even that step waits; with one life the plan also loses its
        turn at once when its next step cannot be paid before round R,
        _plan_step_out_of_reach). When the plan's next step is itself blimp
        damage that can be paid before round R, "plan_hold": the plan goes on
        and its cash is kept for it."""
        cls = max((g["bloon"] for g in TH.round_groups(self.round_set, R)
                   if TH.bloons().get(g["bloon"], {}).get("class") == "blimp"),
                  key=TH.blimp_hp, default=None)
        why = f"blimp ramp round {R} ratio {ratio:.1f}"
        own = [st for st in (self.strat.get("answers") or {}).get(cls) or () if self._step_allowed(st)]
        money = self._money_before(R, rnd)
        total = self._steps_cost(own, f"the {cls} answer") if own else None
        if total is not None and total > money:
            # The strategy's own answer cannot be finished before the blimps:
            # buying it tier by tier only spends what a cheaper purchase that
            # does stand by round R needs. Sunset Gulch Impoppable (2026-11-10
            # 15:13): the MOAB answer was "n2 -> 2-0-4", n2 had just been found
            # to pop nothing (_redirect_dead_upgrade), so the answer became a
            # fresh ninja to 2-0-4 (~$10.8k); the ramp bought it to 2-0-3 for
            # $4,830 at round 39 while the ace it had placed for round 40 stood
            # at 0-0-0, and the MOAB took the one life with $4,321 in hand.
            note = ("ramp-own-unaffordable", cls, R)
            if note not in self._notes():
                self.noted.add(note)
                log.warning("blimp ramp round %d: the %s answer ($%d) cannot be paid before it "
                            "($%d) - buying blimp damage that can", R, cls, total, money)
            own = []
        for i, st in enumerate(own):
            with self.why("ramp", why, step=dict(st)):
                r = self.try_step(dict(st), cash, rnd)
            if r in ("bought", "progress"):
                log.warning("blimp ramp round %d: bought toward answer %s", R, st)
                return "bought"
            if r == "wait":
                return self._wait_total(self._steps_cost(own[i:], f"the {cls} answer"))
        # The last rounds in which the plan may still take its turn. With one
        # life (Impoppable, CHIMPS) any blimp that gets through loses the game,
        # so the plan gets its last turn two rounds before the blimps and is
        # never trusted to "come good" in the round before. Spring Spring
        # Impoppable (2026-11-04): round 40's MOAB was rated 0.5x from round
        # 37; the plan's next step was a ninja 2-0-4 (Sticky Bomb, MOAB damage
        # in towers.py - Bloon Sabotage is 0-4-0) and it saved $5,672 for it
        # through rounds 38-40 while the MOAB walked out - the plan was not
        # "stuck", so it kept its turn.
        one_life = bool(self.rules.get("one_life"))
        last_call = R - 2 if one_life else R - 1
        # What is missing to reach the bar, in blimp HP the defence should
        # be able to deal in reach (also used to pick a purchase below).
        short = (self.ramp_bar(load) - ratio) * load["hp"]
        if self.idx < len(self.plan) and not (rnd >= last_call and ratio < self.RAMP_PANIC) \
                and not self._plan_step_too_weak(self.plan[self.idx], load, ratio, short):
            cost = self._plan_ramp_cost(self.plan[self.idx], load)
            if cost is not None and cost <= money:
                # the plan's next step is itself blimp damage it can pay for in
                # time: keep the cash for it (Match's idle spending must not eat it)
                return "plan_hold"
            if (rnd < last_call or not (one_life or self._plan_stuck(self.plan[self.idx]))) \
                    and not (self._blimps_end_the_game(R)
                             and self._plan_step_out_of_reach(self.plan[self.idx], money, R)):
                return "plan"
            # The round before the blimps, still short, and the plan is stuck
            # (steps set aside, or its next placement already refused this
            # game): it gets no more turns. Spillway Medium (2026-11-04) was
            # rated 0.8x for round 40's MOAB from round 37; the plan's next
            # steps were helis whose spots the game refused 30 times over
            # rounds 37-39, and the MOAB leaked all 150 lives with $7,519 in
            # the bank.
        if self.plan_first() and not self._plan_first_gives_up_ramp(R, ratio, money):
            return "plan"     # the build's plan is its blimp ramp (plan_first)
        # Only buys that matter: the cheapest one closing the whole shortfall,
        # else the most damage per dollar among those adding at least a tenth of
        # it (RAMP_MIN_GAIN_SHARE). If nothing fits, save for the cheapest that
        # closes it, else buy the cheapest option that is worth its price
        # (_worth_ramping) - and when none is, buy nothing here.
        #
        # Workshop Impoppable (2026-11-11 17:30, chimps_ninja_sun, loss case
        # 20261111_173206): round 40's MOAB needed 496 more blimp HP in reach
        # and no option gave over 51 of it (the MOAB's own stretch of track is
        # 21 units long, and a tower standing reaches about 3 of them). The
        # fallback then was "the cheapest option of all": a bomb, a $2,946
        # Super Monkey, a dart, an alchemist, a boomerang, an ace and an
        # engineer were placed in rounds 37-39, each of another kind (so
        # _copy_speaks_against had nothing to say), none upgraded - $5,724
        # that left the reading at 0.1x, while the damage model had its own
        # purchases for round 40 waiting. That cash now stays with the plan
        # and with reinforce.
        #
        # Only options the cash before round R can pay are saved for: since the
        # tier-5 blimp figures (data/counters.json blimp_dps_tier5) a $167,040
        # Super Mines "closed" Workshop round 40's shortfall with $6,036 to come
        # (tests/test_blimp_answer_copies_offline), and saving for it would
        # have bought nothing at all before the MOAB.
        opts = self._dps_options(load)
        holding = self._plan_holds_cash()
        fits, rest = self._ramp_choices(opts, short, money, holding)
        if holding and not fits:
            self._ramp_hold_note(R, ratio)
        if not fits and not rest and opts:
            best = max(opts, key=lambda o: o["gain"] / max(o["cost"], 1))
            if not holding and self._idle_cash_buys(best, cash, rnd, R):
                # The cash has piled up for this one buy and nothing else
                # uses it: the most blimp damage per dollar beats nothing.
                # Sunken Columns Impoppable (2026-11-11 21:30, loss case
                # 20261111_213224): round 96 and 98 were rated 0.4x and 0.2x,
                # the best purchase was a bomb to 0-5-0 ($31,200) with $34-36k
                # in hand, and "nothing matters" left it unbought while the
                # hold dribbled the cash into sub tiers; round 98 took the life
                # with $35,730 in the bank.
                fits = [best]
            elif not holding or ratio < self.RAMP_PANIC:
                # a held step gives way to the last-round buy only when the
                # defence is far short (RAMP_PANIC), not at the Spillway
                # 0.6-0.8x readings that were held without the buys
                last = self._last_round_buy(opts, cash, rnd, R, short)
                if last is not None:
                    fits = [last]
        if not fits and not rest and opts and ("ramp-nothing-matters", R) not in self.noted:
            self.noted.add(("ramp-nothing-matters", R))
            best = max(opts, key=lambda o: o["gain"] / max(o["cost"], 1))
            log.warning("blimp ramp round %d (%.1fx): %.0f blimp HP are missing and the best purchase "
                        "per dollar (%s, $%d) adds %.0f - all the cash before that round would not "
                        "add a tenth at that rate, so nothing is bought for it here",
                        R, ratio, short, best["desc"], best["cost"], best["gain"])
        for opt in fits or rest[:1]:
            with self.why("ramp", why, option=opt["desc"]):
                r = self.try_step(dict(opt["steps"][0]), cash, rnd)
            if r in ("bought", "progress"):
                log.warning("blimp ramp round %d (%.1fx): bought toward %s ($%d)", R, ratio,
                            opt["desc"], opt["cost"])
                return "bought"
            if r == "wait":
                return self._wait_total(opt.get("cost"))
        return "none"

    def _ramp_choices(self, opts, short, money, holding=False):
        """(fits, rest): the ramp's purchases for one blimp round, from the
        options of _dps_options. `short` is the blimp HP missing in reach and
        `money` the cash before the round (_money_before).

        fits are bought first: the cheapest options that close the whole
        shortfall, else every affordable one adding RAMP_MIN_GAIN_SHARE of
        it. rest is the fallback: the closing options again, else the ones
        worth starting at their rate (_worth_ramping), cheapest first.

        When `holding` (the plan's current step is marked hold_behind,
        _plan_holds_cash), only an option that closes the whole shortfall may
        take that step's cash: a part payment toward the round neither saves
        it nor leaves the cash for the step the build saves for.

        Spillway Impoppable (2026-12-14 12:02, loss case 20261214_123819):
        the plan held its cash for ac1's $19,200 Ground Zero from round 89,
        but the ramp spent about $10k on three 3-0-0 answer aces over rounds
        91-93 (read at 0.6-0.8x, none closing the gap). Rounds 91-93 were
        held without them, round 95 began with the Ground Zero unbought, and
        its fortified ZOMGs and BFBs took the one life."""
        closing = sorted((o for o in opts if o["gain"] >= short and o["cost"] <= money),
                         key=lambda o: o["cost"])
        if holding:
            return closing, closing
        fits = closing or [o for o in opts
                           if o["cost"] <= money and o["gain"] >= self.RAMP_MIN_GAIN_SHARE * short]
        rest = closing or sorted((o for o in opts if self._worth_ramping(o, money, short)),
                                 key=lambda o: o["cost"])
        return fits, rest

    def _plan_holds_cash(self):
        """Is the plan's current step marked `hold_behind: true`? Such a
        step keeps its cash from the steps behind it (buy_plan_step_behind)
        and, here, from the ramp's part payments (_ramp_choices)."""
        plan = getattr(self, "plan", None) or ()
        idx = getattr(self, "idx", len(plan))
        return idx < len(plan) and bool(plan[idx].get("hold_behind"))

    def _ramp_hold_note(self, R, ratio):
        """Log once per blimp round that the ramp leaves the cash to a
        hold_behind plan step."""
        note = ("ramp-hold-behind", R)
        if note in self._notes():
            return
        self.noted.add(note)
        log.warning("blimp ramp round %d (%.1fx): plan step %d %s holds the cash (hold_behind) - "
                    "only a purchase that closes the whole shortfall is bought", R, ratio,
                    self.idx, self.plan[self.idx])

    # A buy is "what the cash piled up for" when it takes at least this share
    # of the cash in hand: one decisive purchase, not a drip of small ones
    # (the Workshop case in _answer_ramp: six new kinds, $5,724, no effect).
    IDLE_BUY_CASH_SHARE = 0.5

    def _idle_cash_buys(self, opt, cash, rnd, R):
        """Should the ramp buy `opt` (its most blimp damage per dollar) although
        it adds under a tenth of what is missing? Yes when the blimp round is
        at most two rounds off (nothing left to save for), the cash in hand
        pays for it now, and it takes at least IDLE_BUY_CASH_SHARE of that
        cash - a single big upgrade the bank was built for."""
        cost = opt.get("cost") or 0
        return R - rnd <= 2 and 0 < cost <= cash and cost >= self.IDLE_BUY_CASH_SHARE * cash

    def _last_round_buy(self, opts, cash, rnd, R, short):
        """With one life and the blimps due this round or the next, the
        affordable option with the most blimp damage per dollar - or None.

        _idle_cash_buys looks only at the best option overall; when that one
        costs a little more than the bank, nothing was bought at all, though
        the bank could still buy a good share of the damage that is missing.
        Party Parade Impoppable (2026-12-12 00:06, partyparade_impoppable,
        loss case 20261212_000658): round 87's four ZOMGs were rated 0.5x,
        the best buy was an ace to 5-0-0 at $54,960 with $50,971 in hand,
        and the ramp logged that "all the cash ... would not add a tenth"
        and bought nothing; the ZOMGs took the one life with $51k banked.

        Here that sentence is tested for real: when spending the whole bank
        at the best affordable rate adds at least RAMP_MIN_GAIN_SHARE of
        the shortfall, the best affordable option is bought (one per tick,
        so the next tick can buy again). In a mode with lives, or with the
        blimps further off, the cash keeps waiting as before."""
        if not bool((getattr(self, "rules", None) or {}).get("one_life")) or R - rnd > 1 or not cash:
            return None
        affordable = [o for o in opts if 0 < (o.get("cost") or 0) <= cash and o.get("gain", 0) > 0]
        if not affordable:
            return None
        best = max(affordable, key=lambda o: o["gain"] / o["cost"])
        if best["gain"] / best["cost"] * cash < self.RAMP_MIN_GAIN_SHARE * short:
            return None    # even the whole bank would barely move the reading
        return best

    def _worth_ramping(self, opt, money, short):
        """Is a blimp-damage option that neither closes the shortfall nor
        adds a tenth of it by itself still worth starting? Yes when all the
        cash that comes before the blimp round (`money`), spent at this
        option's damage per dollar, would add RAMP_MIN_GAIN_SHARE of the
        blimp HP missing (`short`).

        Water Park Impoppable round 84 (tests/test_idle_blimp_damage_offline):
        47,263 HP missing, $33,782 in hand; a 3-0-0 ace adds 3,502 for $3,360
        - 7% by itself, but ten of its kind of purchase are affordable: worth
        it. Workshop Impoppable round 40 (2026-11-11 17:30): 496 HP missing,
        about $5,500 before the round; a 0-3-0 bomb adds 16 for $2,430 - the
        whole cash at that rate adds 36, under the 50 that would be a tenth:
        not worth it. An option dearer than `money` is never worth starting:
        it cannot stand before the blimp round, and its damage per dollar
        (a tier 5's above all) is not had a part at a time."""
        if opt["cost"] > money:
            return False
        return opt["gain"] / max(opt["cost"], 1) * money >= self.RAMP_MIN_GAIN_SHARE * short

    def _plan_step_out_of_reach(self, st, money, R):
        """Can plan step st not be bought before blimp round R? True when
        its next purchase (_first_step_cost: the placement, or the next tier
        of the upgrade) costs more than `money`, the cash in hand plus the
        whole income of the rounds before R. With one life such a step loses
        its turn to the blimp check at once (_answer_ramp), not only two
        rounds before the blimps: waiting for it buys nothing before round R
        whatever happens.

        Party Parade Impoppable (2026-11-10 21:29, chimps_ninja_sun, case
        20261110_214932): from round 70 the blimp check read round 75's
        seven BFBs at 1.3x of the 2.5x wanted. The plan's next step was the
        Sun Avatar (s1 -> 3-0-2, $24,000) with $5,157 in hand, out of reach
        before round 79 by reinforce's own count, yet the ramp answered
        "plan" through rounds 70-72. Reinforce spent those rounds' $17k on
        Super Monkey tiers the damage model rated "0.63 -> 0.63" for rounds
        76-79, and from round 73 two rounds of cash could add about 2,700 of
        the 11,900 blimp HP still missing. Round 75 took the one life.

        A step the executor cannot price (its tower is gone) is not counted
        out of reach: the plan keeps its turn as before."""
        try:
            cost = self._first_step_cost(st)
        except Exception:
            return False
        if cost is None or cost == float("inf"):
            return False
        if cost > money and ("ramp-plan-unreachable", R) not in self.noted:
            self.noted.add(("ramp-plan-unreachable", R))
            log.warning("blimp ramp round %d: plan step %s ($%d) cannot be paid before it ($%d) - "
                        "the plan gives its turn to blimp damage", R, st, cost, money)
        return cost > money

    def _blimps_end_the_game(self, R):
        """Would round R's blimps end the game if they got through? Always
        with one life; in a mode with lives when the lives they cost
        (blimp_load's "leak") are at least the mode's lives (MODE_RULES) -
        the same test ramp_bar uses for its RAMP_OK_LETHAL bar."""
        if self.rules.get("one_life"):
            return True
        lives = (self.rules or {}).get("lives")
        leak = (self.blimp_load(R) or {}).get("leak")
        return bool(lives and leak and leak >= lives)

    def _plan_first_gives_up_ramp(self, R, ratio, money):
        """Does a plan_first build's plan lose its turn as the blimp ramp
        for blimp round R? True in a one-life game when the blimp check
        reads R under RAMP_OK - the defence deals less in reach than the
        round's blimps have HP - (and the damage model did not overrule it,
        _model_holds) while the plan's next step cannot be paid before R
        from `money`, the cash in hand plus the income until then
        (_plan_step_out_of_reach). Waiting then buys nothing before the
        blimps, and the blimp damage options are bought as for any build.

        plan_first makes the plan the build's blimp ramp (Cracked CHIMPS,
        2026-11-07: off-plan buys put its Flagship off by ten rounds). That
        holds while the plan can deliver; a step that cannot be paid in
        time is not a ramp. Pat's Pond Impoppable (2026-11-13 08:58,
        patspond_impoppable, loss case 20261113_093144): from round 77 the
        plan waited for the Super Mines (spi_carry1 -> 5-0-2), out of reach
        before round 91; the blimp check read rounds 85, 87 and 88 at
        0.1-0.3x of its 2.5x bar and logged "buying blimp damage that can",
        but this rule answered "plan" and nothing was bought. The bank grew
        from $24k to $101k, and round 91's twenty BFBs (read 0.2x, the model
        1.13) took the one life. Over RAMP_OK the plan keeps its turn as
        before: Sulfur Springs CHIMPS read round 60 at 2.1x of 2.5x with its
        Archmage out of reach, and the plan's cash stays with the plan.

        The bar was RAMP_PANIC (0.4x) at first, and the next game on the
        same build (2026-11-13 12:30, loss case 20261113_130204) showed it
        too low: the ramp bought at rounds 81, 82 and 84 (read 0.4x: a bomb,
        a super monkey, Cripple MOAB), which lifted rounds 87-91 to 0.4-0.5x
        - just over the bar. The plan took its turn back with the Super
        Mines as far off as before, nothing was bought from round 85 on, the
        bloons got 88-94% along the route in rounds 87-89, and round 91's
        BFBs took the life with $57,329 idle. A reading under 1x says the
        blimps outlast the defence's reach whatever the 2.5x bar; rounds 83,
        85 and 86 of that game read 1.0-1.6x and held.

        Not in CHIMPS. There the blimp check reads the guide builds' late
        boards far short as a rule (Carrier Flagships and Glaive Lords it
        does not count: on 2026-11-05 0.17-1.0x where the model gave 16), and
        with this rule the offline threat simulation left Rake, Spring Spring
        and Sulfur Springs one plan step short and Lost Crevasse two
        (tests/test_chimps_intermediate_guides_offline): the cash went to
        loose blimp damage, as at Cracked. Impoppable has the opposite record
        (Dark Castle 2026-11-06: check 0.2x, model 2.18, the MOAB leaked).

        Not only with one life: also when round R's blimps getting through
        would cost the mode's lives (_blimps_end_the_game), as a MOAB (616
        lives) does in every mode with lives. Ravine and #Ouch Half Cash
        (2026-12-10..12, about 45 games, every one lost on rounds 36-40):
        #Ouch read round 40's MOAB at 0.88x with the plan waiting for Monkey
        Pirates ($4,210, out of reach before round 40), and the MOAB took
        all 52 lives with $2,353 in hand (case 20261212_004915); the plan
        kept its turn because the game had lives."""
        if not self._blimps_end_the_game(R) or ratio >= self.RAMP_OK or self.idx >= len(self.plan):
            return False
        if self.mode == "chimps":
            return False
        return self._plan_step_out_of_reach(self.plan[self.idx], money, R)

    def _plan_stuck(self, st):
        """Is the plan unlikely to deliver its next step soon? True when
        steps were set aside this game (their spot or click failed), or when
        st places a tower kind whose spots the game already refused."""
        if self.deferred:
            return True
        return st.get("do") == "place" and any(k == st.get("kind") for k, _x, _y in self.failed_spots)

    # A plan step must close at least this share of the blimp shortfall to
    # keep its turn while the defence is far short (under RAMP_PANIC).
    RAMP_PLAN_SHARE = 0.5

    def _plan_step_too_weak(self, st, load, ratio, short):
        """Should the plan lose its turn to the blimp check? True when the
        defence is far short of the blimp round (ratio under RAMP_PANIC)
        and the plan's next step st adds some blimp damage, but less than
        RAMP_PLAN_SHARE of the shortfall `short` (blimp HP). The most blimp
        damage per dollar is then bought (or saved for) at once, instead of
        holding the cash for that step.

        A step that adds no blimp damage at all is left to the rules before
        (it gets no plan_hold, and the plan loses its turn the round before
        if it is stuck): taking every such turn away under RAMP_PANIC made
        the Ascent Easy build end its game two plan steps short in the
        threat simulation (tests/test_map_hints_offline.py).

        #Ouch Double HP (2026-11-07, case 20261107_015342): from round 37 the
        blimp check rated round 40's 400-HP MOAB at 0.2x of the 1.4x wanted.
        The plan's next step, n1 -> 4-0-2 (Bloonjitsu, $2,970), adds a little
        MOAB damage, so it counted as "the plan's blimp step" and the firm
        blimp hold kept all the cash for it through rounds 37-38; then the
        next step (a ninja 2-0-4) was held for the same way. The real answer
        (a sniper and an ace) only started at round 39 and the MOAB took all
        100 lives at round 40. Cargo and Pat's Pond Half Cash (2026-11-06)
        lost round 40 the same way at 0.1x. A step that adds a fraction of
        what is missing is not the answer, however long it is waited for."""
        if ratio >= self.RAMP_PANIC or short <= 0:
            return False
        gain = self._plan_ramp_gain(st, load)
        return 0 < gain < self.RAMP_PLAN_SHARE * short

    def _plan_ramp_gain(self, st, load):
        """The blimp damage in reach (threats.blimp_capacity, in blimp HP)
        that plan step st adds: 0 for anything but an upgrade of a standing
        tower that raises it (a placement is not counted - where it lands is
        not known before it is placed)."""
        if st.get("do") != "upgrade" or not st.get("to"):
            return 0.0
        p = self.g.towers.get(st.get("id"))
        if p is None:
            return 0.0
        target = [max(a, b) for a, b in zip(p.tiers, parse_cross(st["to"]))]
        if target == list(p.tiers):
            return 0.0
        track, rng, reach = self._track_length(), self._range_units, self._reach_fn()
        return max(0.0, TH.blimp_capacity([(p.tid, p.kind, target)], load, track, rng, reach) -
                   TH.blimp_capacity([p], load, track, rng, reach))

    def _plan_ramp_cost(self, st, load):
        """What plan step st costs when it upgrades a standing tower to more
        blimp damage (threats.blimp_capacity); None for any other step.

        Spillway ABR (2026-11-04): from round 37 the blimp check called round
        40's MOAB short (0.3x) and the plan's next steps led to a Maim MOAB
        sniper (s1 -> 4-2-0, $6,805 on Hard). The ramp was left to the plan,
        but nothing held the cash for it and nothing checked it could be paid
        in time: idle spending bought a ninja and two snipers while the plan
        waited, $3,616 was all there was when round 40 came, and the MOAB
        leaked. A placement is not counted: where it lands, and so what it
        reaches, is not known before it is placed."""
        if self._plan_ramp_gain(st, load) <= 0:
            return None
        p = self.g.towers[st["id"]]       # _plan_ramp_gain found it standing
        target = [max(a, b) for a, b in zip(p.tiers, parse_cross(st["to"]))]
        fam = PRICE_FAMILY.get(self.mode, "hard")
        return sum(T.upgrade_cost(p.kind, i + 1, k, fam)
                   for i in range(3) for k in range(p.tiers[i] + 1, target[i] + 1))
