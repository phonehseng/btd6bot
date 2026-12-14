"""Where a tower may and should stand: reach, legal cells, buff spots, probes, scarce ground."""
import math

import numpy as np

from . import threats as TH
from . import towers as T
from .strategy_tables import RESERVED_CELLS
from .strategy_tables import THREATS
from .strategy_tables import log


class SpotRulesMixin:
    def _damage_towers(self):
        return [p for p in self.g.towers.values()
                if p.kind != "hero" and p.kind not in self.BUFFERS and p.kind != "farm"]

    def _damage_towers_ids(self):
        return [tid for tid, p in self.g.towers.items()
                if p.kind != "hero" and p.kind not in self.BUFFERS and p.kind != "farm"]

    def _buffed(self, kind, cx, cy, towers=None):
        """How many damage towers (or of `towers`) a `kind` buffer at cell
        (cx, cy) has in range."""
        r2 = self._range_cells(kind) ** 2
        carriers = self._carriers()
        n = 0
        for p in self._damage_towers() if towers is None else towers:
            tx, ty = self.m.frac_to_cell(p.x, p.y)
            if carriers is not None and carriers[ty, tx] != carriers[cy, cx]:
                continue    # one of the two is carried away from the other
            n += (tx - cx) ** 2 + (ty - cy) ** 2 <= r2
        return n

    def _carriers(self):
        """mapgeom.carrier_of for this map and round: which moving ground
        (Geared's gears, Sanctuary's platforms) each cell rides on, 0 for
        ground that stays put. None on maps without moving ground."""
        from . import mapgeom
        pose = self._pose_round()
        cached = self.__dict__.get("_carrier_grid")
        if cached is None or cached[0] != pose:
            try:
                grid = mapgeom.carrier_of(self.m, pose)
            except Exception:    # a map-file problem must never stop placement
                grid = None
            cached = self._carrier_grid = (pose, grid)
        return cached[1]

    def _beside_riders(self, kind, grid, carriers):
        """`grid` (a buffer's legal cells with moving ground allowed) without
        the carriers no damage tower rides on.

        A village or an alchemist is worth the towers in its radius, and on
        a gear it turns with the towers of that gear: it needs no track in
        reach, which is what moving ground is otherwise judged by
        (mapgeom.steady_spots). Geared ABR (2026-11-13, loss case
        20261113_093857_Geared_abr): all of Geared's land is gear ground, so
        a village had 0 legal cells; the Radar Scanner village meant to show
        the Heli Pilot camo bloons was "given up after 0 refused spots", and
        round 27's 250 camo bloons met three snipers and a 3-0-2 heli that
        could not see them - all 100 lives in ten seconds."""
        if grid is None or carriers is None or carriers.shape != grid.shape:
            return grid
        ridden = {int(carriers[ty, tx]) for tx, ty in
                  (self.m.frac_to_cell(p.x, p.y) for p in self._damage_towers())}
        return grid & np.isin(carriers, sorted(ridden | {0}))

    def _buff_spots(self, kind, step=None):
        """Legal cells where a buffer reaches the most damage towers (at least
        one), best first; [] when no damage tower stands yet.

        A step with a researched spot (`at`, from a map's own build) keeps
        that spot first as long as a buffer there reaches a damage tower:
        Castle Revenge Hard's alchemists and Dark Castle's village have
        exact spots but no `near`, and were moved to wherever the most
        towers happened to stand.

        The ground is _legal_cells', so a buffer stands where the damage
        towers may stand this round, down to the current path phase's ice
        (ground_horizon). Erosion (audit 2026-11-12): asked for ground that
        lasts the whole game (80 rounds), a village had 85 cells, against
        3,114 for the round-1 phase; the damage
        towers stand on the phase's ice, far out of a buffer's reach from
        those few cells."""
        if not self._damage_towers():
            return []
        valid = self._legal_cells(kind)
        if valid is None:
            return []
        # the researched spot and its neighbours first, where they buff something
        out = [c for c in (self._at_spots(step, valid, self.SPOTS_PER_HOLD) if step else [])
               if self._buffed(kind, c[0], c[1]) >= 1]
        if len(out) >= self.SPOTS_PER_HOLD:
            return out
        # The damage towers the step names (`near`) come first: a cell that
        # buffs one of them beats one that buffs more of the others. #Ouch
        # Apopalypse (2026-11-09 12:17): a1 "near n1" found no spot within
        # its near radius, went where it buffed the most towers - n2 and the
        # opener on the right - and the left lane, held by n1 alone without
        # the alchemist's lead and damage, leaked 119 lives in a second.
        damage = set(self._damage_towers_ids())
        named = [self.g.towers[i] for i in (step or {}).get("near") or () if i in damage]
        ys, xs = np.nonzero(valid & ~self._blocked_for(kind))
        scored = sorted(((self._buffed(kind, x, y, named) if named else 0, self._buffed(kind, x, y), x, y)
                         for x, y in zip(xs.tolist(), ys.tolist())
                         if (kind, x, y) not in self.failed_spots), reverse=True)
        if named and scored and scored[0][0] < 1:
            log.info("%s: no spot buffs %s - placed where it buffs the most towers",
                     kind, step.get("near"))
        # A buffer chosen by where it buffs must leave the build's later exact
        # spots free, like any tower placed by role (_reserved_cells, used by
        # _pick_spots_ranked). Midnight Mansion Impoppable (2026-12-12, loss
        # case 20261212_195417): at round 33 reinforce bought "another
        # alchemist" with no `near`; it came straight here, to cell (112, 14)
        # beside the starter sniper - 2 cells from sn5's pin [0.59, 0.164],
        # inside the 6.2 cells the two footprints need. sn5 (the Supply Drop /
        # Elite Sniper of the late plan) was refused at round 70 and given up,
        # and round 81's 17 BFBs leaked with the blimp check at 1.1x.
        # As in _pick_spots_ranked, the whole footprint gap first, then the
        # flat RESERVED_CELLS distance; a reserved spot is never taken.
        reserved = self._reserved_cells(step or {}, kind)
        flat = ([(rx, ry, RESERVED_CELLS) for rx, ry, _ in reserved]
                if self._may_crowd_later_pins(step) else reserved)
        researched = list(out)
        for spots in (reserved, flat):
            out = list(researched)
            for _, n, x, y in scored:
                if n < 1:
                    break
                if any((x - rx) ** 2 + (y - ry) ** 2 < gap ** 2 for rx, ry, gap in spots):
                    continue    # a later step of the build places a tower right here
                if any((x - ox) ** 2 + (y - oy) ** 2 < 9 for ox, oy, _ in out):
                    continue
                out.append((x, y, float(n)))
                if len(out) >= self.SPOTS_PER_HOLD:
                    break
            if len(out) > len(researched) or not reserved:
                break
        return out

    PROBE_GAIN = 1.2       # probe a blocked spot only if it reaches this much more track
    POP_GRACE_ROUNDS = 6   # rounds a damage tower may stand without a single pop
    ZERO_POP_READS = 2     # pop reads of 0, rounds apart, before it counts as dead (one misread is not proof)
    BUFFER_RETRY_S = 20.0  # a village/alchemist with nothing to buff yet waits this long

    def _probe_spot(self, kind, valid):
        """One cell the map file marks blocked but whose range would reach
        PROBE_GAIN times more track than any legal spot (Water Park's
        top-left pink circle, inside the slide's loop): tried first while
        the tower is held. A refusal is learned like any refused spot (never
        probed again), an acceptance too (_learn_probe). None when nothing
        is worth it."""
        if kind == "hero" or valid is None or not valid.any():
            return None
        if self._pose_round() is not None:
            # Sanctuary: off the platforms there is nothing to stand on, and
            # the platforms' ground is followed round by round - the six
            # probes of 2026-11-09 were all refused (water)
            return None
        reach = self._reach(kind)
        if reach is None:
            return None
        probed = self.__dict__.setdefault("_probed", set())
        if any(k == kind for k, _, _ in probed):
            return None            # one probe per tower kind and game
        cnt = getattr(self.m, "t_cnt", None)
        on_track = (cnt > 0) if isinstance(cnt, np.ndarray) else np.zeros(valid.shape, bool)
        surface = "water" if T.TOWERS.get(kind, {}).get("placement") == "water" else "land"
        refused_mask = getattr(self.m, "refused_mask", None)
        refused = refused_mask(surface) if refused_mask else np.zeros(valid.shape, bool)
        offered = self._offerable(valid)
        if not offered.any():
            return None
        best_legal = float(reach[offered].max())    # a cell under the HUD is no spot to beat
        cand = ~valid & ~on_track & ~refused & ~self._blocked_for(kind) & (reach > self.PROBE_GAIN * best_legal)
        solid = self._solid_blockers(valid.shape)
        if solid is not None:
            cand &= ~solid
        under = self._pane_ground_for(kind, cand.shape)
        if under is not None:
            cand &= ~under          # not onto the glass either (_off_panes)
        ys, xs = np.nonzero(cand)
        for i in np.argsort(-reach[ys, xs])[:50]:
            cx, cy = int(xs[i]), int(ys[i])
            if (kind, cx, cy) in self.failed_spots:
                continue
            if getattr(self, "_peeking", False):
                return (cx, cy, 2e9)    # only rated (peek_spots): the probe stays unspent
            probed.add((kind, cx, cy))
            log.info("%s: probing a spot the map file marks blocked (reaches %.0f track cells, "
                     "the best legal one %.0f)", kind, reach[cy, cx], best_legal)
            return (cx, cy, 2e9)
        return None

    def _solid_blockers(self, shape):
        """Bool grid of the cells an unplaceable sight blocker of the map's
        geometry decides (mapgeom.placement_grids "solid_blockers": walls,
        icicles, rocks), which are never probed; None without geometry.

        Every probe the game accepted on 11 maps (data/maps accepted layers,
        2026-11-09: Water Park's circle, Bazaar, Cargo, Ravine ...) lay on
        land or on an unplaceable area that does not block sight. On Glacial
        Trail Medium (2026-11-09 19:12) all ten probes were refused, most of
        them inside the icicle and wall blockers round the loops: ~1.5 s
        each, and the only spot some of the steps were offered."""
        try:
            from . import mapgeom
            grids = mapgeom.grids_for(self.m)
        except Exception:
            return None
        solid = grids.get("solid_blockers") if grids else None
        return solid if solid is not None and solid.shape == shape else None

    def _learn_accepted(self, kind, p):
        """The tower stands: the ground under it is placeable, so any refusal
        learned there in an earlier game was wrong and is forgotten
        (MapModel.unrefuse). Without this a wrong refusal lived forever."""
        cx, cy = (int(round(v)) for v in self.m.frac_to_cell(p.x, p.y))
        learn = getattr(self.m, "learn_placed", None)
        if learn is not None:
            # every refusal layer of the tower, heroes and land-or-water
            # towers included (both used to be left out, so their wrong
            # refusals never cleared), and the cell is proven from now on
            n = learn(kind, self.g.hero if kind == "hero" else None, cx, cy)
        else:
            unrefuse = getattr(self.m, "unrefuse", None)
            if unrefuse is None or kind == "hero":
                return
            surface = "water" if T.TOWERS.get(kind, {}).get("placement") == "water" else "land"
            n = unrefuse(surface, cx, cy)
            from .placement import refusal_layer
            own = refusal_layer(surface, kind)
            if own != surface:
                n += unrefuse(own, cx, cy)
        if n:
            log.info("learned: %s stands at (%d,%d) - forgot %d refused cells there", kind, cx, cy, n)

    def _learn_probe(self, kind, p):
        """The tower stands where a probe was tried: the game accepts that
        spot, so it is legal on this map from now on (MapModel.accept)."""
        cx, cy = (int(round(v)) for v in self.m.frac_to_cell(p.x, p.y))
        probed = self.__dict__.get("_probed", set())
        hit = any(k == kind and abs(x - cx) <= 1 and abs(y - cy) <= 1 for k, x, y in probed)
        if hit and hasattr(self.m, "accept"):
            surface = "water" if T.TOWERS.get(kind, {}).get("placement") == "water" else "land"
            self.m.accept(surface, cx, cy)
            log.warning("learned: the game accepts %s at a spot the map file marks blocked (%d,%d)",
                        kind, cx, cy)

    def track_changed(self):
        """The model's track was repainted mid-game (mapgeom.repaint_track:
        a new path phase): forget what was worked out from the old one."""
        self.__dict__.pop("_reach_cache", None)
        self._mask_cache = None

    def _reach(self, kind):
        """Grid: how many track cells a `kind` tower centred on each cell has
        in range (computed once per kind and game).

        On a map whose routes take turns round by round a cell counts as the
        share of the rounds that pass it (MapModel.round_share), the weight
        the spots are scored with (MapModel.track_weight). Counted alike,
        the reach floor threw the best spot away: on Last Resort a ninja
        beside the big loop has 282 track cells in range, all of them used
        one round in four, and the one legal patch left beside the top
        straight that every route runs along has 126 - under the floor of
        126.9 (MIN_REACH_SHARE), "its range only grazes the track", although
        it is the best-scored spot on the map. So no general
        build stood a short-range tower there, and every game lost on that
        map ended on a small-loop or straight round (2026-11-12 11:13 and
        11:17, cases 20261112_111354_LastResort_primary_only and
        20261112_111733_LastResort_abr: rounds 32 and 27-28)."""
        cache = self.__dict__.setdefault("_reach_cache", {})
        if kind not in cache:
            import cv2
            cnt = getattr(self.m, "t_cnt", None)
            track = (cnt > 0).astype(np.float32) if isinstance(cnt, np.ndarray) else None
            share = self._round_share_grid(track)
            if share is not None:
                track = track * share
            if track is None:
                cache[kind] = None
            else:
                r = max(1, int(round(min(self._range_cells(kind), 60))))
                disc = np.zeros((2 * r + 1, 2 * r + 1), np.float32)
                cv2.circle(disc, (r, r), r, 1.0, -1)
                cache[kind] = cv2.filter2D(track, -1, disc, borderType=cv2.BORDER_CONSTANT)
        return cache[kind]

    def _round_share_grid(self, track):
        """The map's round shares (MapModel.round_share: for each cell the
        share of the rounds whose bloons pass it) when they fit the `track`
        grid, else None - every route carries every round, the model has no
        geometry (test models), or there is no track grid to weight."""
        if track is None:
            return None
        share_of = getattr(self.m, "round_share", None)
        try:
            share = share_of() if share_of else None
        except Exception:      # a map-file problem must never stop placement
            return None
        if not isinstance(share, np.ndarray) or share.shape != track.shape:
            return None
        return share

    def _best_legal_reach(self, kind, valid):
        """Track cells the best legal cell for a `kind` tower reaches, or
        None when the question does not apply (global range, no track or no
        legal ground known)."""
        if kind == "hero" or T.TOWERS.get(kind, {}).get("range") is None:
            return None
        reach = self._reach(kind)
        if reach is None or valid is None:
            return None
        offered = self._offerable(valid)
        if not offered.any():
            return None
        return float(reach[offered].max())

    def _offerable(self, valid):
        """`valid` without the screen margin and button areas that
        score_spots never offers (MapModel.screen_margin_mask): the cells a
        spot can really be picked from. A model without that mask (test
        fakes) keeps `valid` as it is."""
        margin_of = getattr(self.m, "screen_margin_mask", None)
        if margin_of is None:
            return valid
        return valid & ~margin_of(valid.shape)

    def _reach_floor(self, kind, valid, share=None):
        """The least track a `kind` tower must reach here (`share` of the best
        legal spot's reach, MIN_REACH_SHARE by default), or None when it does
        not apply (global range, no track or no legal ground known)."""
        best = self._best_legal_reach(kind, valid)
        if best is None:
            return None
        share = self.MIN_REACH_SHARE if share is None else share
        return share * best if best > 0 else None

    def _legal_cells(self, kind):
        """Bool grid of the cells where a `kind` tower's centre may go now,
        from the game's own map geometry: its footprint on allowed ground,
        clear of track, obstacles and the towers already placed. None on
        maps without geometry (the old grid checks then apply).

        The game's last round is passed on: ground that only changes later
        (Erosion's ice melts after round 54) is usable in a shorter game.
        On maps with path phases the ground only has to last until the
        current phase ends (ground_horizon): each phase's track is in reach
        only from ice that melts with it, and the towers lost then are put
        back beside the next path (ground_lost). The hero still asks for
        ground that lasts the whole game: it is placed once.

        So does a tower that pops bloons wherever it stands
        (_needs_no_reach: sniper, heli, mortar ...), while such ground is
        left: it needs no ice beside the live path. Erosion Impoppable
        (2026-11-11, case 20261111_163453): four snipers and the blimp
        answer's sniper stood on the phase's ice and went with it after
        round 52, with ten more towers; round 53 began with $409 and the
        game was lost in round 54. Only with no lasting cell free does such
        a tower take the phase's ground like the others."""
        from . import placement as PL
        placed = [(*self.m.frac_to_cell(p.x, p.y), p.kind, self.g.hero if p.kind == "hero" else None)
                  for p in self.g.towers.values()]
        whole_game = self.rules.get("end_round")
        horizons = [whole_game]
        if self.ground_horizon is not None and kind != "hero":
            phase = self.ground_horizon if whole_game is None else min(whole_game, self.ground_horizon)
            horizons = [whole_game, phase] if self._needs_no_reach(kind) else [phase]
        # a buffer may ride on moving ground beside the towers it buffs
        # (_beside_riders); every other tower keeps placement's own rule
        carriers = self._carriers() if kind in self.BUFFERS else None
        grid = None
        for last in horizons:
            grid = PL.valid_spots(self.m, kind, self.g.hero if kind == "hero" else None, placed,
                                  where={"land"} if self.land_only else None,
                                  last_round=last, now_round=self._ground_round(),
                                  pose_round=self._pose_round(), removed=tuple(self.removed),
                                  moving=True if carriers is not None else None)
            if carriers is not None:
                grid = self._beside_riders(kind, grid, carriers)
            if grid is None or grid.any():
                break
        return self._off_panes(kind, grid)

    def _off_panes(self, kind, grid):
        """On a map with cycling panes (Covered Garden), keep a tower that
        pops bloons wherever it stands (_needs_no_reach: heli, sniper) off
        the ground under the panes while open ground is left for it.

        A tower under a pane can be upgraded only in its pane's rounds, one
        in four (_reachable). Covered Garden Apopalypse (2026-11-09, lost
        round 45): s1 stood on the open pane and its 2-2-0 step was "blocked
        (pane)" and set aside, and in the offline replay of
        apopalypse_apache_spikes all three helis went onto garden ground,
        the Apache tier ($8,500) waited for a round with both the pane open
        and the cash in hand, and the rounds 41-50 board had none. A heli
        flies to the bloons and a sniper shoots map-wide, so the ground
        under the glass is worth nothing more to them; short-range towers
        keep it (the garden is where their track is)."""
        if grid is None:
            return grid
        under = self._pane_ground_for(kind, grid.shape)
        if under is None:
            return grid
        off = grid & ~under
        return off if off.any() else grid

    def _pane_ground_for(self, kind, shape):
        """The ground under the panes (mapgeom.pane_ground) when `kind` is
        to be kept off it (_off_panes), else None."""
        if not self._needs_no_reach(kind) or self._pane_round() is None:
            return None
        from . import mapgeom
        try:
            under = mapgeom.pane_ground(self.m)
        except Exception:
            return None
        return under if under is not None and under.shape == shape else None

    # Global-range kinds whose attack still stays round the spot they stand
    # on: the Monkey Ace flies its figure-eight about its own spot, so it is
    # not sent away from the track by the scarce-ground rule.
    GLOBAL_BUT_LOCAL = frozenset({"ace"})
    # Short-range towers the scarce-ground rule keeps room for beyond the
    # plan's own place steps: threat answers and reinforce placements.
    SCARCE_ROOM_SPARE = 4

    def _needs_no_reach(self, kind):
        """True for a tower that pops bloons wherever it stands (global
        range, GLOBAL_BUT_LOCAL excepted): it can give its spot near the
        track to a tower that cannot."""
        return (kind != "hero" and kind in T.TOWERS and T.TOWERS[kind].get("range") is None
                and kind not in self.GLOBAL_BUT_LOCAL)

    def _short_range_kinds(self):
        """The kinds of the towers still to come that need the track in
        reach: one entry per remaining plan place step of a land damage
        kind with a range (the count is what the ground must hold). With no
        such step left, every such kind the game allows, once each, so the
        ground is still kept for answers and reinforce buys."""
        def ranged(kind):
            spec = T.TOWERS.get(kind) or {}
            return (spec.get("range") is not None and kind not in self.BUFFERS
                    and (spec.get("placement") or "land") != "water" and self.kind_allowed(kind))
        plan = getattr(self, "plan", None) or []
        idx = getattr(self, "idx", 0) or 0
        steps = [st.get("kind") for st in plan[idx:]
                 if st.get("do") == "place" and st.get("role", "dps") != "support"
                 and ranged(st.get("kind"))]
        return steps or [k for k in T.TOWERS if k != "farm" and ranged(k)]

    def _scarce_ground(self):
        """Bool grid of the cells where the shortest-range tower still to
        come reaches the track (at least _reach_floor of it), when that
        ground is scarce; else None.

        Scarce means fewer such towers still fit on it - its legal cells
        over the cells one tower's footprint takes in a tight (hexagonal)
        packing - than there are short-range towers still to come
        (_short_range_kinds), plus SCARCE_ROOM_SPARE.

        Cargo Impoppable (2026-11-05, case 20261105_075327): the main deck
        lies about 23 units below the rail, so only a walkway and a pier
        corner reach the track for a short-range tower. The hero, a super,
        a desperado and a bomb filled the walkway by round 6, and at round
        56 a sniper - which needs no track in reach - took the pier corner,
        the last cell a dart could use. From then on every land kind logged
        "no legal spot reaches the track", and round 94 was lost with $15k
        idle."""
        from . import placement as PL
        kinds = self._short_range_kinds()
        if not kinds:
            return None
        short = min(set(kinds), key=lambda k: T.TOWERS[k]["range"])
        reach = self._reach(short)
        valid = self._legal_cells(short)
        floor = self._reach_floor(short, valid)
        if reach is None or valid is None or floor is None:
            return None
        ground = reach >= floor
        across = 2 * PL.footprint_radius(short) / PL.units_per_cell(self.m)   # cells between two centres
        room = int((valid & ground).sum()) / max(1.0, across * across * math.sqrt(3) / 2)
        if room >= len(kinds) + self.SCARCE_ROOM_SPARE:
            return None
        return ground

    def _keep_off_scarce(self, kind, valid, block):
        """`block` with the scarce ground (_scarce_ground) added for a tower
        that needs no track in reach, as long as that still leaves the tower
        a legal cell; `block` itself otherwise."""
        if valid is None or not self._needs_no_reach(kind):
            return block
        scarce = self._scarce_ground()
        if scarce is None or not (valid & ~scarce & ~block).any():
            return block
        logged = self.__dict__.setdefault("_scarce_logged", set())
        if kind not in logged:
            logged.add(kind)
            log.info("%s: needs no track in reach - kept off the %d legal cells near the track that "
                     "short-range towers still need", kind, int((valid & scarce).sum()))
        return block | scarce

    # A Dartling Gunner fires along the line to the cursor, which rests on the
    # densest track point (match.densest_track_point), and its darts fly only
    # so far (their reach in the damage model's profile, 162 units). A
    # Dartling stands within this share of that reach of the point, so its
    # fan still covers the track there. Last Resort Deflation (2026-11-12,
    # case 20261112_164934): x2 stood 174 units from the point, popped
    # nothing in 13 rounds, and its $2,860 went with the game.
    DARTLING_AIM_SHARE = 0.75

    def _dart_reach(self, kind):
        """How far a `kind` tower's shots fly (world units, the longest
        source reach of its base tiers in the damage model), or None."""
        from . import dps_model as D
        try:
            prof = D.profile(kind, (0, 0, 0))
        except Exception:  # the model's data missing must not stop placement
            return None
        reaches = [s.reach for s in (prof.sources if prof is not None else ()) if s.reach]
        return max(reaches) if reaches else None

    def _keep_in_aim_reach(self, kind, valid, block):
        """`block` with the cells farther from the cursor's resting point
        than DARTLING_AIM_SHARE of the darts' reach added, for a Dartling
        that aims at the cursor (as long as that leaves a legal cell);
        `block` itself for every other tower."""
        if kind != "dartling" or valid is None:
            return block
        from . import placement as PL
        from .match import densest_track_point
        reach = self._dart_reach(kind)
        point = densest_track_point(self.m)
        if not reach or point is None:
            return block
        px, py = self.m.frac_to_cell(*point)
        ys, xs = np.mgrid[0:block.shape[0], 0:block.shape[1]]
        limit = reach * self.DARTLING_AIM_SHARE / PL.units_per_cell(self.m)    # in cells
        far = (xs - px) ** 2 + (ys - py) ** 2 > limit * limit
        if not (valid & ~block & ~far).any():
            return block
        logged = self.__dict__.setdefault("_aim_logged", set())
        if kind not in logged:
            logged.add(kind)
            log.info("%s: kept within %.0f units of the aim point %.3f,%.3f (its darts fly %.0f)",
                     kind, reach * self.DARTLING_AIM_SHARE, point[0], point[1], reach)
        return block | far

    def _reaches_nothing(self, kind):
        """True when no legal cell for a new `kind` tower has the track in
        range now: an answer is then better bought as a kind that fits (a
        sub or a buccaneer on water) than as a tower that is never placed.
        False when it cannot be told (global range, no map geometry)."""
        if getattr(self, "m", None) is None or getattr(self, "g", None) is None:
            return False
        best = self._best_legal_reach(kind, self._legal_cells(kind))
        return best is not None and best < 1.0

    def _sole_answer(self, p):
        """The name of a bloon property (lead, camo, purple ...) that only
        tower p pops on this board, or None. Such a tower is never sold for
        reading no pops: on Flooded Valley Military Only (2026-11-04) the
        3-2-0 sniper - the only lead popper - read 0 pops twice and was sold
        one round before the round-28 leads, which then cost 113 lives. The
        threat check bought a bare 1-0-0 sniper back too late to stop them."""
        if not TH.available():
            return None
        # support auras count as reaching every tower here (in_range None):
        # the question is only who can pop the property at all
        towers = self._towers()
        others = {q.tid for q in towers if q.tid != p.tid}
        for name in dict.fromkeys(t for _, t in THREATS):
            sig = TH.sig_from_name(name)
            if sig is None:
                continue          # a strength threat, not a property one
            if TH.covers(towers, sig)[0] and not TH.covers(towers, sig, poppers=others)[0]:
                return name
        return None
