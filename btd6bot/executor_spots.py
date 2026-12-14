"""Choosing the spot for a placement: scoring, widening, reserved cells, the spots beside a given tower."""
import time

import numpy as np

from . import towers as T
from .strategy_tables import EXIT_KINDS
from .strategy_tables import PRICE_FAMILY
from .strategy_tables import RESERVED_CELLS
from .strategy_tables import legal_cross
from .strategy_tables import log


class SpotsMixin:
    def pick_spot(self, kind, step):
        """The best spot (cx, cy, score) for this step, or None."""
        spots = self.pick_spots(kind, step, n=1)
        return spots[0] if spots else None

    def peek_spots(self, kind, step, n=1):
        """pick_spots for a placement that is only being rated, not bought:
        the same spots, but the one probe per kind and game (_probe_spot) is
        not spent and not logged - it stays for the pick-up that clicks it.

        Infernal Impoppable (2026-11-10, chimps_ninja_sun, lost round 78):
        one look of reinforce.new_kind_options at 16:13:05 rated a placement
        of 13 tower kinds and so "probed" all 13 without a single click, and
        from round 63 every look offered only "another mermonkey" (the last
        free legal cell): the sniper and the sub had no free legal cell left
        but a probe each, which their first rating had used up. That day's
        log shows 40 of 81 probes offered with no placement attempt of the
        kind following them. Reinforce rates every placement it offers, at
        every look (options, radar_option, plan_option, save_target), and
        the match's bundle ordering rates the plan's next placement, so any
        game with blocked cells worth probing lost its probes this way."""
        self._peeking = True
        try:
            return self.pick_spots(kind, step, n)
        finally:
            self._peeking = False

    # Score of a spot a build researched (`at`): it ranks above any by role.
    RESEARCHED_SCORE = 1e9
    # Geared: spots on turning gears the game may refuse in one pose, tried at
    # most this many per pick-up (each refused click costs ~1.6 s).
    GEAR_SPOTS_PER_HOLD = 3

    def pick_spots(self, kind, step, n=1):
        """Up to n spots (cx, cy, score), best first, at least 3 cells apart:
        the alternatives Game.place tries while still holding the tower.
        (Neighbouring cells of a refused spot are usually refused too.)

        On a map with turning gears (Geared) the spots on a gear come after
        those on fixed ground, and at most GEAR_SPOTS_PER_HOLD of them are
        offered (_gear_spots_last)."""
        if self._rotor_ground() is None:
            return self._pick_spots_ranked(kind, step, n)
        ranked = self._pick_spots_ranked(kind, step, n)
        # the same ranking over fixed ground alone: when the best cells all
        # lie on gears, the n offered would otherwise be gears only
        peeking, self._peeking, self._gears_blocked = getattr(self, "_peeking", False), True, True
        try:
            fixed = self._pick_spots_ranked(kind, step, n)
        finally:
            self._peeking, self._gears_blocked = peeking, False
        merged = ranked[:1] if ranked and ranked[0][2] >= self.RESEARCHED_SCORE else []
        for cx, cy, score in merged + fixed + ranked:
            if all((cx, cy) != (x, y) for x, y, _ in merged):
                merged.append((cx, cy, score))
        return self._gear_spots_last(merged, n)

    def _rotor_ground(self):
        """Bool grid of the cells a gear turns over (mapgeom.rotor_ground), or
        None on a map without gears or when the map has no geometry."""
        try:
            from . import mapgeom
            return mapgeom.rotor_ground(self.m)
        except Exception:
            return None

    def _gear_spots_last(self, spots, n):
        """`spots` cut to n with the gear spots behind the fixed ones: a click
        on a gear is refused when the gear has turned away from the spot, and
        a pick-up that tried ten of them stalled the plan for 16 s
        (Geared Impoppable, 2026-12-09 23:55: s3's sniper, ten refused clicks
        in a row). The researched spot itself (the first of a list that starts
        with RESEARCHED_SCORE) keeps its place even on a gear: the build pinned
        it there; the cells round it are ordinary gear spots. Only
        GEAR_SPOTS_PER_HOLD of the gear spots are kept, behind the fixed ones."""
        rotor = self._rotor_ground()
        if rotor is None:
            return spots[:n]
        exact = spots[0] if spots and spots[0][2] >= self.RESEARCHED_SCORE else None

        def on_gear(spot):
            cx, cy, _ = spot
            return (spot is not exact and 0 <= cy < rotor.shape[0]
                    and 0 <= cx < rotor.shape[1] and bool(rotor[cy, cx]))

        fixed = [s for s in spots if not on_gear(s)]
        gears = [s for s in spots if on_gear(s)][:self.GEAR_SPOTS_PER_HOLD]
        return (fixed + gears)[:n]

    def _pick_spots_ranked(self, kind, step, n=1):
        """pick_spots without the gear ordering: up to n spots, best first."""
        role = step.get("role", "dps")
        if kind == "hero":
            placement = T.HEROES.get(self.g.hero, {}).get("placement") or "land"
        else:
            placement = T.TOWERS[kind].get("placement") or "land"
        if self.land_only and placement == "land_or_water":
            placement = "land"
        rc = min(self._range_cells(kind), 60)
        seg = tuple(step.get("segment", (0.0, 1.0)))
        near, near_r = None, None
        if role == "exit" and kind not in EXIT_KINDS:
            # Only leak-catchers belong at the exit. A lead/camo answer or a
            # panic tower placed there pops a lead whose children then escape;
            # it covers the most still-uncovered track instead.
            role = "dps"
        if role == "exit":
            seg = (0.65, 1.0)
        only = self._blimp_lane() if step.get("lane") == "blimp" and role != "support" else None
        if only is None and step.get("for_round") is not None and role != "support":
            # a purchase for one weak round on a map whose rounds take turns
            # on the paths: only the track that round's bloons ride counts
            # (reinforce.options, Muddy Puddles loss case 20261112_121231)
            only = self._round_lane(step["for_round"])
        if only is not None:
            # the blimps' own route is already a part of the track: the
            # progress window would cut it further (Workshop's chute route
            # starts at 55% of the belt), so the whole route counts
            seg = (0.0, 1.0)
        if role == "support" and step.get("near"):
            ids = [i for i in step["near"] if i in self.g.towers]
            if ids:
                xs = [self.g.towers[i].x for i in ids]
                ys = [self.g.towers[i].y for i in ids]
                near = self.m.frac_to_cell(sum(xs) / len(xs), sum(ys) / len(ys))
                near_r = step.get("near_radius", 9)
        # Where this tower fits (_legal_cells); a tower that needs no track
        # in reach also leaves the scarce ground near it to those that do
        from . import placement as PL
        hero = self.g.hero if kind == "hero" else None
        valid = self._legal_cells(kind)
        block = self._keep_in_aim_reach(kind, valid, self._keep_off_scarce(kind, valid, self._blocked_for(kind)))
        if getattr(self, "_gears_blocked", False):
            block = block | self._rotor_ground()      # pick_spots' second pass: fixed ground only
        far = self._far_from_at(step, block.shape)
        if far is not None:
            # a step with a researched spot falls back to cells round that
            # spot, never to the best spot by role anywhere on the map
            block = block | far
        room = self._no_buffer_room(step, valid)
        if room is not None:
            block = block | room
        covered = None if role == "support" else self._covered()
        if role == "dps" and only is None and not step.get("at"):
            seg = self._segment_in_reach(kind, seg, rc, placement, block, covered, valid)
        if role == "far":
            cover = -self.m.score_spots(rc, seg, self._occupied(), placement=placement,
                                        extra_block=block, valid=valid)
            cover[cover >= 1] = -1  # still exclude blocked/occupied
        else:
            cover = self.m.score_spots(rc, seg, self._occupied(), near=near, near_radius=near_r,
                                       placement=placement, extra_block=block,
                                       covered=covered, valid=valid,
                                       **({"only": only} if only is not None else {}))
        cands = self.m.best_spots(cover, n=30 if valid is not None else 12)
        if only is not None and not cands:
            # no legal cell reaches the blimps' route: the whole track is
            # still better than setting the answer aside
            log.info("%s: no legal spot reaches the %s - scoring the whole track", kind,
                     "blimp route" if step.get("lane") == "blimp" else f"track of round {step.get('for_round')}")
            return self._pick_spots_ranked(kind, {k: v for k, v in step.items() if k not in ("lane", "for_round")}, n)
        if valid is not None and role not in ("support", "far") and PL.needs_sight(kind, hero):
            # count only the track this spot can actually see past walls/blockers
            weight = (self.m.spot_weight(seg, covered) if only is None
                      else self.m.spot_weight(seg, covered, only))
            sight = self._round_sight()
            cands = [(cx, cy, PL.visible_cover(self.m, cx, cy, rc, weight, sight)) for cx, cy, _ in cands]
        edge = self._edge_band()
        lane = None if covered is None else self._lane_cover(self._tower_cover())
        ranked = sorted(((cx, cy, sc * self._experience_factor(kind, cx, cy, rc, lane)
                          * (self.EDGE_PENALTY if edge is not None and edge[cy, cx] else 1.0))
                         for cx, cy, sc in cands), key=lambda t: -t[2])
        # the build's researched spot comes first, then its neighbours
        out = self._not_on_later_pins(step, kind, self._at_spots(step, valid, n))
        if out and kind not in self.BUFFERS and kind not in ("farm", "spike", "hero"):
            out = self._at_in_reach(kind, step, valid, out)
        exact = out[0] if out else None
        if role in ("dps", "exit"):
            floor = self._reach_floor(kind, valid)
            best = self._best_legal_reach(kind, valid)
            if best is not None and best < 1.0 and exact is None:
                # No legal cell reaches the track at all: offering the best-
                # scored cell anyway puts a tower where it never pops a bloon.
                # Glacial Trail Medium (2026-11-05, loss case
                # 20261105_021907): the map's learned refusals had eaten the
                # few land cells near the track, so every ninja and the
                # alchemist went to a ledge 35-47 cells from it, and round 15
                # leaked 100 lives. Without a spot the step is set aside and
                # the cash can go to global-range towers (_any_legal_spot
                # logs the dead end). A blocked cell worth probing is still
                # tried: the game may accept it.
                probe = self._probe_spot(kind, valid)
                log.info("%s: no legal spot reaches the track (%d legal cells) - none offered%s",
                         kind, int(valid.sum()), " beyond one probe" if probe else "")
                return [probe] if probe is not None else []
        elif role == "support" and kind not in self.BUFFERS and kind not in ("farm", "spike"):
            # a damage tower placed beside the towers it supports must still
            # reach the track sell_useless asks of it: on Cargo Double HP a
            # Super Monkey "near v1" reached 0 track cells and was sold and
            # bought again every round from 69 to 75 ($16k-$30k idle each time)
            floor = self._reach_floor(kind, valid, self.SELL_REACH_SHARE)
            best = self._best_legal_reach(kind, valid)
            if best is not None and best < 1.0 and exact is None:
                # No legal cell reaches the track, so there is no floor to
                # hold a spot against (_reach_floor answers None) and any
                # cell would pass. Covered Garden Impoppable (2026-11-11,
                # loss case 20261111_194816): with one pane open the Super
                # Monkey "near v1" had 32 legal cells, none in reach of the
                # track; "placing by role only" put it in the corner at
                # (9,11), where it reached 0 track cells, and the plan then
                # spent $10,440 on its upgrades while rounds 55-63 were
                # rated 0.25-0.52. Like a dps step, it gets no spot: the
                # step waits for ground that reaches (another pane) or is
                # given up, and the cash goes to towers that pop.
                log.info("%s: no legal spot reaches the track (%d legal cells) - none offered "
                         "for a support step either", kind, int(valid.sum()))
                return []
        else:
            floor = None
        if step.get("at") and len(out) < n:
            # the close neighbourhood is nearly used up: the next ring out
            # keeps the tower with its group (see AT_WIDE_CELLS)
            reach = self._reach(kind) if floor is not None else None
            gap = self.AT_SPOT_GAP_CELLS ** 2
            wide = self._at_spots(step, valid, n * 3, radius=self.AT_WIDE_CELLS)
            for x, y, sc in self._not_on_later_pins(step, kind, wide):
                if len(out) >= n:
                    break
                if any((x - ox) ** 2 + (y - oy) ** 2 < gap for ox, oy, _ in out):
                    continue
                if reach is not None and reach[y, x] < floor:
                    continue    # it would only graze the track
                out.append((x, y, sc))
        if len(out) >= n:
            return out      # the researched spot's neighbourhood fills the pick-up
        # (a probe goes wherever the most track is: not for a step with a researched spot)
        # (nor for a blimp answer: the probe looks at all of the track)
        probe = (self._probe_spot(kind, valid) if role in ("dps", "exit") and far is None
                 and only is None else None)
        reserved = self._reserved_cells(step, kind)

        def kept_free(cx, cy, spots):
            """Is (cx, cy) inside the gap of a spot a later step needs?"""
            return any((cx - rx) ** 2 + (cy - ry) ** 2 < gap ** 2 for rx, ry, gap in spots)

        if probe is not None and not kept_free(probe[0], probe[1], reserved):
            out.append(probe)       # tried first; a refusal costs ~0.1 s and is learned
        # The later steps' spots are kept free by a whole footprint; only on
        # a board where that leaves this tower no spot at all does the flat
        # RESERVED_CELLS distance of old apply (a one-life opener that is
        # not placed loses the game at once) - but never for an answer tower
        # (_may_crowd_later_pins).
        flat = ([(rx, ry, RESERVED_CELLS) for rx, ry, _ in reserved]
                if self._may_crowd_later_pins(step) else reserved)
        for spots in (reserved, flat):
            for cx, cy, score in ranked:
                if (kind, cx, cy) in self.failed_spots:
                    continue
                if floor is not None and self._reach(kind)[cy, cx] < floor:
                    continue  # its range only grazes the track (see MIN_REACH_SHARE)
                if kept_free(cx, cy, spots):
                    continue  # a later step of the build places a tower right here
                if any((cx - ox) ** 2 + (cy - oy) ** 2 < 9 for ox, oy, _ in out):
                    continue
                out.append((cx, cy, score))
                if len(out) >= n:
                    break
            if out or not reserved:
                break
        return out

    # A step's progress window (`segment`) is kept only while some legal spot
    # covers at least this share of what the best legal spot covers of the
    # whole track; under it the window is out of the tower's reach.
    SEGMENT_REACH_SHARE = 0.1

    def _segment_in_reach(self, kind, seg, rc, placement, block, covered, valid):
        """The step's progress window, or the whole track (0.0, 1.0) when no
        legal spot reaches the window.

        Firing Range Impoppable (2026-11-11, lost in round 6 at 03:18 and
        again at 15:14): the track's first half is the three lanes along the
        top, and the only ground - the field under the barbed wire - lies
        more than a ninja's range below them. Every legal spot scored 0.0 for
        n1's window [0.0, 0.5] and for the starter dart's [0.05, 0.45], and
        with all scores alike the ranking said nothing: both towers went to
        the left exit lane, and the bloons of the other path walked down the
        right lane untouched. Scored on the whole track, the same starter
        goes to the right lane, because the lane n1 guards counts as covered
        (_lane_cover). (Backlog 22, first seen in case 20261104_035430.)"""
        whole = (0.0, 1.0)
        if tuple(seg) == whole:
            return seg
        occupied = self._occupied()

        def best(segment):
            cover = self.m.score_spots(rc, segment, occupied, placement=placement,
                                       extra_block=block, covered=covered, valid=valid)
            return float(cover.max())

        best_whole = best(whole)
        if best_whole <= 0 or best(seg) >= self.SEGMENT_REACH_SHARE * best_whole:
            return seg
        if not getattr(self, "_peeking", False):
            log.info("%s: no legal spot reaches the track's %.0f-%.0f%% part - "
                     "scoring the whole track", kind, 100 * seg[0], 100 * seg[1])
        return whole

    def _experience_factor(self, kind, cx, cy, rc, lane):
        """The learned score multiplier of a spot (maplearn.spot_factor),
        with its bonus shrunk as far as the spot's lane is already guarded.

        A spot earns its bonus (x1.25) by popping well above the median in
        past games - which a spot in the only defended lane always does,
        since every bloon passes it. On Firing Range ABR that bonus on the
        left lane (where n1 and the hero stand) outweighed the lane rule:
        the two lanes scored 207 and 211 before it, 263 and 215 after, and
        n2 went left again while the right lane had only a bare dart - the
        board that leaked 74 lives on 2026-11-04 (tests/test_lane_cover_
        offline.py). So the bonus counts in full on a lane nobody guards
        and not at all on the best-guarded lane (lane cover LANE_COVER_
        WEIGHT). A penalty (a spot where this tower barely pops) always
        counts in full: that is about the spot, not the lane."""
        from .maplearn import spot_factor
        f = spot_factor(self.m, kind, cx, cy)
        if f <= 1.0 or lane is None:
            return f
        # the spot's lane: mean lane cover over the bloon-path cells in its
        # range (the path masks _lane_cover used; the learned track heat is
        # wider and would count lane-less cells as unguarded)
        masks = self._lane_grids()["path_masks"]
        on_path = np.logical_or.reduce(masks)
        H, W = lane.shape
        y0, y1 = max(0, int(cy - rc)), min(H, int(cy + rc) + 1)
        x0, x1 = max(0, int(cx - rc)), min(W, int(cx + rc) + 1)
        yy, xx = np.mgrid[y0:y1, x0:x1]
        near = (xx - cx) ** 2 + (yy - cy) ** 2 <= rc * rc
        cells = lane[y0:y1, x0:x1][near & on_path[y0:y1, x0:x1]]
        if not cells.size:
            return f
        guarded = min(1.0, float(cells.mean()) / self.LANE_COVER_WEIGHT)
        return 1.0 + (f - 1.0) * (1.0 - guarded)

    def _reserved_cells(self, step, kind=None):
        """(cx, cy, gap) for each exact spot (`at`) the build's later place
        steps still need: the spot's cell and how many cells a `kind` tower
        placed now must keep from it. A tower placed by role must leave
        them free: on Ravine Easy the hero, placed by role, sat beside two
        planned bomb spots, and those bombs went to the far side of the map.

        The gap is the two footprints side by side (the game's own radii,
        placement.footprint_radius), and never under RESERVED_CELLS. With
        RESERVED_CELLS alone a big tower's spot was not kept: on Sunset
        Gulch Impoppable (2026-11-12, case 20261112_050436) the one-life
        opener's tack and the free dart stood 4.1 and 4.5 cells from s1's
        spot - outside the 4 reserved cells, inside a Super Monkey's
        footprint. s1 found "nothing legal within 15 cells of its spot",
        went by role to the exit, where it did not pop one bloon in 53
        rounds ($13,440), and the game was lost to round 88's blimps."""
        from . import placement as PL
        out = []
        strat = getattr(self, "strat", None) or {}
        try:
            upc = PL.units_per_cell(self.m)
            own = PL.footprint_radius(kind, self.g.hero if kind == "hero" else None) if kind else 0.0
        except Exception:    # a map model without a playfield (test fakes): the plain distance
            upc, own = None, 0.0
        for st in list(getattr(self, "plan", None) or []) + list(strat.get("fill") or []):
            at = st.get("at")
            if st.get("do") != "place" or not at or st is step or st.get("id") == step.get("id"):
                continue
            if st.get("id") in self.g.towers:
                continue    # placed already
            gap = RESERVED_CELLS
            if upc and st.get("kind"):
                theirs = PL.footprint_radius(st["kind"], self.g.hero if st["kind"] == "hero" else None)
                gap = max(gap, (own + theirs) / upc)
            out.append((*self.m.frac_to_cell(*self._at_now(at)), gap))
        return out

    # Id prefix of the towers the blimp check and the threat answers place
    # (ExecutorAnswers._answer_copy_ids, the answer place steps).
    ANSWER_ID_PREFIX = "ans_"

    def _may_crowd_later_pins(self, step):
        """May this placement fall back to the flat RESERVED_CELLS distance
        (or onto a later step's pin) when keeping the later steps' whole
        footprints free leaves it no spot?

        Plan, fill and opener steps may: a one-life opener that is not
        placed loses the game at once. An answer tower (id "ans_...") may
        not - it is an extra the build did not ask for, and the plan's own
        towers come first. Dark Dungeons Impoppable (2026-12-14, loss case
        20261214_080742): at round 54 the blimp ramp's ace found no spot
        outside the heli pins' footprints and went to (0.542, 0.564), 10 and
        7 cells from h1's and h2's pins where 13.4 were needed. The 169
        cells a heli fits on the empty map were down to 0, both helis (the
        build's Apache MOAB damage) were "given up after 0 refused spots",
        and round 77's MOABs and BFBs took the life with $21,968 unspent.
        Without a spot the ramp buys an upgrade instead."""
        return not str((step or {}).get("id") or "").startswith(self.ANSWER_ID_PREFIX)

    @staticmethod
    def _widened(p, target):
        """The target crosspath with the tiers p already has on other paths
        kept, when the game allows both together (legal_cross); else the
        target as written.

        A plan step "b1 to 0-5-0" whose bomb had been given a $300 top tier
        by reinforce (1-4-0) used to read as "the tower went another way":
        the step was skipped for good. Firing Range Impoppable (2026-11-11
        20:27, loss case 20261111_202920): that skip lost the $31,200 MOAB
        Eliminator, the build's DDT answer, and round 95's DDTs took the
        life. 1-4-0 can still become 1-5-0, so the step now aims there."""
        merged = tuple(max(c, t) for c, t in zip(p.tiers, target))
        return merged if legal_cross(merged) else tuple(target)

    def _next_path(self, p, target):
        """Cheapest next tier that moves p toward target crosspath."""
        target = self._widened(p, target)
        if any(c > t for c, t in zip(p.tiers, target)):
            return None  # tower already went another way; target unreachable
        best = None
        for i in range(3):
            if p.tiers[i] >= target[i] or (p.tid, i + 1) in self.capped:
                continue
            if time.time() < getattr(self, "unread_until", {}).get((p.tid, i + 1), 0):
                continue      # its price was just unreadable (Game._path_closed): later
            tier = p.tiers[i] + 1
            if tier == 5 and self._tier5_taken(p, i + 1):
                continue      # another tower of this kind holds that tier 5
            cost = (T.upgrade_cost(p.kind, i + 1, tier, PRICE_FAMILY.get(self.mode, "hard"))
                    if p.kind != "hero" else 0)
            if best is None or cost < best[1]:
                best = (i + 1, cost)
        return best

    def _unread_pause(self, p, target):
        """Is a path p still needs for `target` held back only for now
        (unread_until: its price was just unreadable, Game._path_closed)?

        _next_path leaves such a path out for a few seconds, and when it was
        the only path left the upgrade step came back "skip" - the plan
        moved past it for good. Alpine Run CHIMPS (2026-11-07 10:30-10:33):
        r1 -> 5-0-2 (Glaive Lord, $35,100), r2 -> 0-2-5 and s1 -> 5-2-0 were
        each passed over that way at the start of a round, the plan then
        counted as done, plan_first let go, and reinforce spent $37k on
        snipers with the Glaive Lord nearly paid for. Such a step waits."""
        target = self._widened(p, target)
        if any(c > t for c, t in zip(p.tiers, target)):
            return False
        now = time.time()
        pauses = getattr(self, "unread_until", {})
        return any(p.tiers[i] < target[i] and (p.tid, i + 1) not in self.capped
                   and now < pauses.get((p.tid, i + 1), 0)
                   for i in range(3))

    def _tier5_taken(self, p, path):
        """Does another tower of p's kind already hold tier 5 of `path`
        (1-3)? The game allows one of each tier-5 upgrade on the map at a
        time: the button then shows "MAX UPGRADES" instead of a price, which
        reads as a blank panel, and a click there buys nothing.

        Spice Islands Impoppable (2026-11-05): sb1 bought Pre-emptive Strike
        (2-0-5) at round 88, and from then to round 98 the plan's sb2 and
        reinforce's sub2 asked for the same tier - every try a blank panel
        and a "noeffect" back-off - while $37k-119k sat idle on a one-life
        game. A step that asks for a taken tier 5 cannot complete: _next_path
        and upgrade_choices leave that path out."""
        return any(q.kind == p.kind and q.tid != p.tid and q.tiers[path - 1] >= 5
                   for q in self.g.towers.values())

    # -- step execution ---------------------------------------------------------
    def _resolve_targets(self, step):
        if "id" in step and step["id"] in self.g.towers:
            return [self.g.towers[step["id"]]]
        if "kind" in step:
            return [p for p in self.g.towers.values() if p.kind == step["kind"]]
        return []

    # Placing: spots probed per pick-up of a tower, refused spots in a row
    # after which a step is given up for the rest of the game, and the pause
    # before the hero (never given up) is tried again at the next-best spots.
    # A probe while holding costs ~0.1 s; cancelling and picking the tower up
    # again (the "pick a monkey, then X" the owner saw mid-round) costs ~1.4 s,
    # so a pick-up tries many spots: 22 games logged 166 refused spots.
    SPOTS_PER_HOLD = 10
    SPOT_LIMIT = 20
    # Refused spots cluster at the track's edge (3 cells from the path line:
    # 59% refused, against 26% from 7 cells out), so the edge band ranks lower.
    EDGE_CELLS = 3
    EDGE_PENALTY = 0.75
    HERO_RETRY_S = 8.0        # first pause; it doubles after every further miss ...
    HERO_RETRY_MAX_S = 120.0  # ... up to this
    # Failed selections in a row after which a tower is taken to be absent.
    MAX_SELECT_FAILS = 2
    PLATFORM_SELECT_SPARE = 2   # ... more for a tower riding a moving platform
    GEAR_SELECT_ROUNDS = 3      # ... on a turning gear: failures in this many different rounds
    # Freezing maps (_freeze_clash): a new tower is held back while less than
    # this share of the defence's cash would be awake in a round it is frozen ...
    FREEZE_AWAKE_SHARE = 0.5
    # ... but only a tower that costs less than this share of the cash already
    # standing: an opening cannot wait for its second tower, a built defence can.
    FREEZE_HOLD_PRICE_SHARE = 0.25

    # The least track (cells) a pinned spot must reach in a no-sell mode:
    # any at all. A pin that reaches nothing is still a mistake to pass over.
    PIN_MIN_REACH_NO_SELL = 1.0

    def _pin_floor(self, kind, valid):
        """The least track a researched pin (`at`) of a `kind` tower must
        reach before it is used, or None when no floor applies.

        Where towers can be sold it is the sale floor (SELL_REACH_SHARE of
        the best legal spot's reach): a pin under it would be sold as soon as
        it stands. In no-sell modes (CHIMPS) sell_useless never sells, so
        that reason is gone and the pin only has to reach some track.

        Water Park CHIMPS (2026-12-12, loss case 20261212_180500): d2 was
        pinned on the pool lane's exit stretch, where every round-6/7 loss
        had leaked. Its spot reaches 49 track cells against a sale floor of
        52 (it was chosen for the exit, not for the most route), so it was
        passed over; the next cell was refused by the game, the step was set
        aside and round 6 was lost on the druid alone."""
        sale_floor = self._reach_floor(kind, valid, self.SELL_REACH_SHARE)
        if sale_floor is None or not getattr(self, "no_sell", False):
            return sale_floor    # None: global range, no track or no legal ground known
        return self.PIN_MIN_REACH_NO_SELL

    def _at_in_reach(self, kind, step, valid, spots):
        """The cells round a step's researched spot (`at`, from _at_spots)
        whose range reaches the track sell_useless asks of a standing tower
        (SELL_REACH_SHARE of the best legal spot's reach): one under it is
        sold as soon as it stands. All of them when no floor applies
        (global range, no track or ground known).

        Enchanted Glade Impoppable (2026-11-12, loss case 20261112_210026):
        b1, the plan's MOAB Eliminator "near v2", was pinned at (0.099,
        0.112), where a bomb reaches 0 of the best 276 track cells. It was
        placed there, grown to 0-4-0 ($6,570) and sold at round 68, and the
        plan's DDT and BAD answer was gone for the rest of the game (round
        98's fortified BFBs and ZOMGs leaked). A spot under the floor is
        passed over; the search goes on round it, then relaxes as usual.

        The floor comes from _pin_floor: in no-sell modes (CHIMPS) nothing is
        ever sold, so a researched pin only has to reach the track at all."""
        floor = self._pin_floor(kind, valid)
        if floor is None:
            return spots
        reach = self._reach(kind)
        kept = [c for c in spots if reach[c[1], c[0]] >= floor]
        note = ("at_under_floor", kind, step.get("id"))
        noted = self.__dict__.setdefault("noted", set())
        if (not kept or kept[0] != spots[0]) and note not in noted and not getattr(self, "_peeking", False):
            noted.add(note)
            log.info("%s: its spot %s reaches %.0f track cells, under the %.0f a standing %s must "
                     "reach - passed over", step.get("id", kind), list(step.get("at")),
                     float(reach[spots[0][1], spots[0][0]]), floor, kind)
        return kept

    def _at_spots(self, step, valid, n, radius=None):
        """Up to n cells round a step's exact spot (`at`), nearest first and
        at least AT_SPOT_GAP_CELLS apart, all within AT_SEARCH_CELLS of it;
        [] when the step has no `at` or nothing close is legal. Each scores
        1e9 so a ranking keeps them ahead of spots chosen by role.

        The cells after the first are what Game.place tries next while it
        still holds the tower. Lotus Island CHIMPS (2026-11-05, loss case
        20261105_171203): the game refused the click on b3's spot by the
        bay, the next spot offered was the best by role alone, and the
        carrier was built at the far north end of the map, outside the MIB
        village and the brew; round 95 (camo lead DDTs) was lost. A refused
        researched spot now moves a few cells, not across the map.

        `radius` (cells) widens the search; pick_spots uses AT_WIDE_CELLS
        when the close neighbourhood is used up."""
        at = step.get("at")
        if not at or len(at) != 2:
            return []
        cx, cy = (int(round(v)) for v in self.m.frac_to_cell(*self._at_now(at)))
        blocked = self._blocked_for(step.get("kind")) if step.get("kind") else self.blocked
        h, w = blocked.shape
        r = radius or self.AT_SEARCH_CELLS
        near = []
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                x, y = cx + dx, cy + dy
                if dx * dx + dy * dy > r * r:
                    continue    # a circle, not the square's corners
                if not (0 <= x < w and 0 <= y < h) or blocked[y, x]:
                    continue
                if valid is not None and not valid[y, x]:
                    continue
                if (step.get("kind"), x, y) in self.failed_spots:
                    continue
                near.append((dx * dx + dy * dy, x, y))
        out = []
        gap = self.AT_SPOT_GAP_CELLS ** 2
        for _, x, y in sorted(near):
            if any((x - ox) ** 2 + (y - oy) ** 2 < gap for ox, oy, _ in out):
                continue
            out.append((x, y, self.RESEARCHED_SCORE))
            if len(out) >= n:
                break
        return out

    def _not_on_later_pins(self, step, kind, spots):
        """`spots` (from _at_spots) without the cells round the step's own
        spot that lie on a later place step's exact spot (_reserved_cells).
        The step's own pinned cell is kept: two pins that close are the
        build's to fix.

        Dark Dungeons Impoppable (2026-12-13, loss case
        20261213_135439): the game refused d5's dart pin (0.308, 0.486), and
        the nearest legal cell 15 cells round it was rgM's pin (0.302,
        0.626), the MOAB Press boomerang for round 40's middle MOAB lane.
        The dart took it, rgM went "by role anywhere" to the far left, and
        the MOAB came down the middle lane and took the one life."""
        if not spots or not step.get("at"):
            return spots
        reserved = self._reserved_cells(step, kind)
        if not reserved:
            return spots
        own = tuple(int(round(v)) for v in self.m.frac_to_cell(*self._at_now(step["at"])))
        return [(x, y, sc) for x, y, sc in spots
                if (x, y) == own
                or all((x - rx) ** 2 + (y - ry) ** 2 >= gap ** 2 for rx, ry, gap in reserved)]

    def _far_from_at(self, step, shape):
        """bool grid of the cells farther than AT_FALLBACK_CELLS from the
        step's researched spot (`at`), for pick_spots to block; None when
        the step has no `at`.

        Alpine Run CHIMPS (2026-11-07 07:46): r3's spot (0.302, 0.785) and
        the one neighbour _at_spots found legal were both refused, and the
        third spot of the same pick-up was the best by role on the whole map:
        the boomerang stood at (0.639, 0.351), across the map from the
        cluster round the village. The village, placed near r1-r3, then
        followed it to (0.505, 0.521) and buffed nothing well; round 40's
        first MOAB leaked. The role ranking now only looks round the spot."""
        at = step.get("at") if step else None
        if not at or len(at) != 2:
            return None
        cx, cy = self.m.frac_to_cell(*self._at_now(at))
        yy, xx = np.ogrid[0:shape[0], 0:shape[1]]
        return (xx - cx) ** 2 + (yy - cy) ** 2 > self.AT_FALLBACK_CELLS ** 2

    # A tower a later buffer step stands "near" goes where that buffer can
    # stand within this share of its range: the rest of the radius is left
    # for the towers that gather round the buffer afterwards.
    BUFFER_ROOM_SHARE = 0.75

    def _no_buffer_room(self, step, valid):
        """Bool grid of the cells where this step's tower would leave no
        legal ground for a buffer (village, alchemist) the plan places
        `near` it later, within BUFFER_ROOM_SHARE of the buffer's range;
        None when no such buffer step waits, the step has a researched spot
        (`at`), there is no geometry, or every legal cell would be blocked.

        Mesa ABR (2026-11-09, loss case 20261109_120238): s1, a sniper,
        stood on the central mesa top where the nearest legal village cell
        was 21.6 cells away (village range 21.05). v1 "near s1" found no
        spot and was given up, the camo answer put the Radar village by the
        ninjas instead, and round 27's 250 camo bloons walked past four
        snipers that could not see them."""
        tid = step.get("id")
        if not tid or step.get("at") or valid is None:
            return None
        buffers = {st.get("kind") for st in list(getattr(self, "plan", None) or ())
                   if st.get("do") == "place" and st.get("kind") in self.BUFFERS
                   and tid in (st.get("near") or ()) and st.get("id") not in self.g.towers}
        if not buffers:
            return None
        import cv2
        from . import placement as PL
        upc = PL.units_per_cell(self.m)
        own = PL.footprint_radius(step.get("kind")) / upc if upc else 0.0
        block = np.zeros(valid.shape, bool)
        for kind in sorted(buffers):
            ground = self._legal_cells(kind)
            if ground is None or not ground.any():
                continue
            # the buffer's ground must lie in a ring round the cell: beyond
            # both footprints (the tower itself takes the ground under it -
            # on Mesa that was all the village ground near s1) and within
            # the share of the buffer's range
            inner = own + (PL.footprint_radius(kind) / upc if upc else 0.0)
            outer = max(inner + 1.0, self.BUFFER_ROOM_SHARE * self._range_cells(kind))
            r = int(np.ceil(outer))
            yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
            d2 = xx * xx + yy * yy
            ring = ((d2 >= inner * inner) & (d2 <= outer * outer)).astype(np.float32)
            room = cv2.filter2D(ground.astype(np.float32), -1, ring, borderType=cv2.BORDER_CONSTANT)
            block |= room < 0.5
        if not (valid & ~block).any():
            return None      # no cell keeps room: placing the tower comes first
        return block

    def _edge_band(self):
        """Cells within EDGE_CELLS of the bloon path's line (computed once per
        game), or None when the track is not known."""
        if not hasattr(self, "_edge"):
            import cv2
            cnt = getattr(self.m, "t_cnt", None)   # test models may have no track grids
            track = (cnt > 0).astype(np.uint8) if isinstance(cnt, np.ndarray) else None
            if track is None or not track.any():
                self._edge = None
            else:
                dist = cv2.distanceTransform(1 - track, cv2.DIST_L2, 3)
                self._edge = (dist > 0) & (dist <= self.EDGE_CELLS)
        return self._edge

    def _spots_widening(self, kind, step):
        """Candidate spots for a place step. A step that finds none is
        relaxed in stages before it may be given up, because a damage tower
        not placed is cash left idle while bloons leak (Covered Garden Hard:
        $49,876 unspent at round 75, steps "given up after 0 refused spots"):
          1. a `near` search widens (x1.5, x2.2), then drops `near`;
          2. the progress `segment` is dropped (any part of the track);
          3. a support/far step is tried as a damage tower would be;
          4. a researched spot (`at`) is dropped: until then the search stays
             within AT_FALLBACK_CELLS of it (_far_from_at);
          5. a global-range tower (sniper, mortar, ...) takes any legal spot.
        A buffer (village, alchemist) never relaxes into a spot chosen by
        role alone: it goes next to the most damage towers (_buff_spots).
        Each relaxation that finds spots is logged; a real dead end logs how
        much legal ground there was, so the cause shows in the log."""
        if kind in self.BUFFERS and not any(i in self.g.towers for i in step.get("near") or ()):
            if step.get("at") and self._near_to_come(step):
                # The build placed it before the towers it buffs, on purpose,
                # at its researched spot: they come next and stand round it.
                # Enchanted Glade Impoppable (2026-11-12, loss case
                # 20261112_210026): v2, the MIB village pinned on the top-left
                # island "near ac1", was bought two steps before ac1; with no
                # ace standing yet it went where it buffed the most towers -
                # the bottom of the map by the opening ninja - and the aces,
                # the bomb and the sniper meant to stand in its range stood
                # across the map from it.
                spots = self._at_spots(step, self._legal_cells(kind), self.SPOTS_PER_HOLD)
                if spots:
                    return spots
            # none of the towers it was meant to buff stands (Water Park: a
            # lone village buffing nothing)
            return self._buff_spots(kind, step)
        spots = self.pick_spots(kind, step, n=self.SPOTS_PER_HOLD)
        if spots:
            return spots
        label = step.get("id", kind)
        pinned = step      # the step as written, its `at` kept for the hero's last resort
        if kind in self.BUFFERS:
            # A buffer whose own spot failed goes where it buffs the most
            # damage towers, before its `near` circle is widened: that circle
            # is centred on the average position of the towers it names, and
            # when one of them was pushed elsewhere the average lies between
            # the groups. Alpine Run CHIMPS (2026-11-07, loss case
            # 20261107_075148): r3 was refused by the village's spot and stood
            # across the map, the widened circle put the village midway, it
            # buffed no boomerang, and $5k of its upgrades bought nothing
            # before round 40's MOAB leaked.
            spots = self._buff_spots(kind, step)
            if spots:
                log.info("%s: no spot near %s - placed where it buffs the most towers",
                         label, step.get("near") or "its towers")
                return spots
        tries = []
        if step.get("near"):
            radius = step.get("near_radius", 9)   # pick_spots' default
            for factor in self.NEAR_WIDENING:
                tries.append((dict(step, near_radius=radius * factor),
                              f"no spot within {radius:g} of {step['near']} - using radius {radius * factor:g}"))
            step = {k: v for k, v in step.items() if k not in ("near", "near_radius")}
            if kind not in self.BUFFERS:
                tries.append((step, f"no spot near the towers it supports - placing by role only"))
        if "segment" in step:
            step = {k: v for k, v in step.items() if k != "segment"}
            tries.append((step, "no spot covering its part of the track - any part of the track"))
        buffer = kind in self.BUFFERS
        if step.get("role") in ("support", "far") and kind != "hero" and not buffer:
            step = dict(step, role="dps")
            tries.append((step, "no support spot - placing it where it covers track"))
        if step.get("at") and not buffer:
            at = step["at"]
            step = {k: v for k, v in step.items() if k != "at"}
            tries.append((step, f"nothing legal within {self.AT_FALLBACK_CELLS} cells of its spot "
                                f"{list(at)} - placing it by role anywhere"))
        for relaxed, why in tries:
            spots = self.pick_spots(kind, relaxed, n=self.SPOTS_PER_HOLD)
            if spots:
                log.info("%s: %s", label, why)
                return spots
        if buffer:
            # a village/alchemist buffs the towers in its radius: next to the
            # most damage towers, never on its own (a lone village buffed
            # nothing on Water Park)
            spots = self._buff_spots(kind)
            if spots:
                log.info("%s: placed where it buffs the most towers", label)
            return spots
        if kind == "hero":
            # nearest its pin (the relaxed step above has lost `at`)
            return self._any_legal_spot(kind, pinned)
        spots = self._any_legal_spot(kind, step)
        if spots:
            log.info("%s: no spot reaches the track - global range, any legal spot", label)
        return spots

    def _near_to_come(self, step):
        """Will a tower this step stands `near` still be placed by a later
        step of the plan or the fill (a place step with that id, not given
        up)? Used for a buffer bought before the towers it buffs."""
        names = set(step.get("near") or ())
        return any(st.get("do") == "place" and st.get("id") in names and st["id"] not in self.g.towers
                   and self._step_key(st) not in self.dead_steps
                   for st in list(self.plan) + list(self.fill))

    def _any_legal_spot(self, kind, step=None):
        """For a tower with global range (range None: sniper, mortar, heli,
        ace, dartling), any legal cell will do. [] for other towers, and logs
        how much legal ground there was (the diagnosis of a dead end).

        With the plan `step` given, the cells a later place step has pinned
        (_reserved_cells) are kept free, as pick_spots keeps them; they are
        used only when no other legal cell is left. Erosion Impoppable
        (2026-12-13, loss case 20261213_143920): sni23's ice melted, it was
        placed again here, and the walk from the top row took the first
        legal cell - sni503's pin (0.804, 0.112). sni503 went by role to
        (0.831, 0.308), the column of sniper pins at x 0.83 filled up, and
        sni506, sni514 and sni515 (the later Cripple MOAB) were given up
        with "no legal spot left"; round 56 leaked with $21,745 unspent."""
        valid = self._legal_cells(kind)
        if valid is None:
            return []
        legal = int(valid.sum())
        if kind == "hero" and legal:
            return self._hero_anywhere(valid, step, legal)
        if T.TOWERS.get(kind, {}).get("range", 0) is not None:
            # pick_spots ranks the best-covering legal cells and then drops the
            # ones in failed_spots (refused, or around a sold or dead tower),
            # under the reach floor (MIN_REACH_SHARE of the best legal reach)
            # or reserved for a later step: on a crowded board those filters,
            # not the track's distance, are usually what is left
            log.info("%s: no spot found (%d legal cells; none reaches enough track outside the "
                     "refused, avoided and reserved cells - %d avoided for this kind)",
                     kind, legal, sum(1 for k in self.failed_spots if k[0] == kind))
            return []
        # cells are walked top row first, so without this a sniper takes the
        # scarce ground near the top of the map (Cargo's pier corner)
        block = self._keep_in_aim_reach(kind, valid, self._keep_off_scarce(kind, valid, self._blocked_for(kind)))
        ys, xs = np.nonzero(valid)
        reserved = self._reserved_cells(step, kind) if step else []

        def walk(keep_reserved):
            """The first SPOTS_PER_HOLD usable cells, top row first, 3 cells
            apart; off the later steps' pins when keep_reserved."""
            out = []
            for cx, cy in zip(xs.tolist(), ys.tolist()):
                if (kind, cx, cy) in self.failed_spots or block[cy, cx]:
                    continue
                if any((cx - ox) ** 2 + (cy - oy) ** 2 < 9 for ox, oy, _ in out):
                    continue
                if keep_reserved and any((cx - rx) ** 2 + (cy - ry) ** 2 < gap ** 2
                                         for rx, ry, gap in reserved):
                    continue
                out.append((cx, cy, 1.0))
                if len(out) >= self.SPOTS_PER_HOLD:
                    break
            return out

        out = walk(keep_reserved=True)
        if not out and reserved and self._may_crowd_later_pins(step):
            out = walk(keep_reserved=False)
            if out:
                log.info("%s: only later steps' pins are legal - using one", kind)
        if not out:
            log.info("%s: no legal spot left (%d legal cells, all tried)", kind, legal)
        return out

    def _hero_anywhere(self, valid, step, legal):
        """The last resort for the hero: legal cells nearest its pinned spot
        (or top row first without one), even out of reach of the track.

        A hero is worth having wherever it stands: it levels every round,
        its abilities and Benjamin's Cyber Cash income work map-wide, and
        the build's replay counts it. Erosion Impoppable (2026-12-13/14,
        five games, last loss case 20261214_030541): the hero's lasting
        ground is a thin strip at the right edge; sni23, re-placed by role
        after its ice melted, took the cells round the hero's pin
        (0.836, 0.300), the rest of the strip does not reach Path3's or
        Path4's track, and the reach floor then refused every cell. Benjamin
        was never placed in any of those games (eight "no spot accepted for
        the hero" lines each), so the income the plan was paced on never
        came, and all five ended at rounds 56-63 with the cash spent.

        The cells the build's later steps have pinned stay free when any
        other cell is left (as in _any_legal_spot's walk)."""
        ys, xs = np.nonzero(valid)
        at = step.get("at") if step else None
        if at and len(at) == 2:
            px, py = self.m.frac_to_cell(*self._at_now(at))
            order = np.argsort((xs - px) ** 2 + (ys - py) ** 2, kind="stable")
            xs, ys = xs[order], ys[order]
        reserved = self._reserved_cells(step, "hero") if step else []
        for keep_reserved in (True, False):
            out = []
            for cx, cy in zip(xs.tolist(), ys.tolist()):
                if ("hero", cx, cy) in self.failed_spots:
                    continue
                if any((cx - ox) ** 2 + (cy - oy) ** 2 < 9 for ox, oy, _ in out):
                    continue
                if keep_reserved and any((cx - rx) ** 2 + (cy - ry) ** 2 < gap ** 2
                                         for rx, ry, gap in reserved):
                    continue
                out.append((cx, cy, 1.0))
                if len(out) >= self.SPOTS_PER_HOLD:
                    break
            if out:
                log.info("hero: no spot reaches enough track (%d legal cells) - placing it on the "
                         "legal cell nearest its spot: it levels and its income and abilities work "
                         "wherever it stands", legal)
                return out
        log.info("hero: no spot found (%d legal cells, all refused before)", legal)
        return []

    def _out_of_spots(self, step, key):
        """No spot was accepted for this step: SPOT_LIMIT refusals in a row,
        or no candidate left at all. Returns 'skip'.

        The hero is never given up (it was skipped for whole games after 4
        refusals on Tree Stump): it goes to the deferred list that tick()
        works through and is tried again at the next-best spots after a
        pause. Each later try is a single pick-up (SPOTS_PER_HOLD spots) and
        the pause doubles, so a hero the map keeps refusing costs little.
        Any other step is given up for the rest of this game, once: a fill or
        panic step is re-run every tick and used to re-probe forever (516
        refused-spot probes of ~1.45 s in one log, 8 of them per panic while
        lives fell to 12 on Luminous Cove)."""
        if step.get("kind") == "hero":
            self.hero_misses += 1
            pause = min(self.HERO_RETRY_MAX_S, self.HERO_RETRY_S * 2 ** (self.hero_misses - 1))
            self.step_spot_fails[key] = self.SPOT_LIMIT - self.SPOTS_PER_HOLD
            self.retry_at[key] = time.time() + pause
            if all(self._step_key(s) != key for s in self.deferred):
                self.deferred.append(step)
            log.warning("no spot accepted for the hero yet - trying again in %.0f s", pause)
            return "skip"
        if key not in self.dead_steps:
            self.dead_steps.add(key)
            if self.step_spot_fails.get(key, 0) > 0:
                self.refused_dead_steps.add(key)
            log.warning("giving up on step %s for this game after %d refused spots",
                        step, self.step_spot_fails.get(key, 0))
        return "skip"

    def given_up_counts(self):
        """{"plan": place steps of the build itself given up this game,
        "other": the rest - threat answers (each threat tries a new tower of
        every allowed kind, ans_<threat>_<kind>, and gives up each kind
        that finds no spot without a click), panic and reinforce fills}.
        Counted together, one Sanctuary game reported 145 "plan steps given
        up" of which 12 were the build's own (2026-11-09)."""
        plan_ids = {s.get("id") for s in getattr(self, "plan", None) or () if s.get("id")}
        plan = sum(1 for key in self.dead_steps if key[3] is not None and key[3] in plan_ids)
        return {"plan": plan, "other": len(self.dead_steps) - plan}

    def _defer(self, step, key, pause):
        """Put a place step aside for `pause` seconds; tick() tries it again
        from the deferred list. Returns 'skip' so the plan moves on."""
        self.retry_at[key] = time.time() + pause
        if all(self._step_key(s) != key for s in self.deferred):
            self.deferred.append(step)
        return "skip"

    def _avoid_unverified(self, kind):
        """Game.place released the hold but no tower showed up ('unverified'):
        the spot may be bad, or the purchase silently failed. Avoid that spot
        for this game only; it is not learned for the map."""
        spot = getattr(self.g, "last_spot", None)
        if spot:
            cx, cy = self.m.frac_to_cell(*spot)
            self.failed_spots.add((kind, cx, cy))
            self._block(cx, cy, 2)
