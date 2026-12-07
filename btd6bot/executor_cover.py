"""Track coverage: tower ids, range cells, lanes and what the standing towers cover."""
import numpy as np

from . import towers as T
from .strategy_tables import PRICE_FAMILY


class CoverMixin:
    def _build_ids(self):
        """The ids the build's own steps name (plan, fill and answers): the
        ids a later step can wait for. Computed once per game."""
        if not hasattr(self, "_reserved_ids"):
            steps = list(self.plan) + list(self.strat.get("fill") or []) \
                + [a for v in (self.strat.get("answers") or {}).values() for a in v]
            self._reserved_ids = {st["id"] for st in steps if st.get("id")}
        return self._reserved_ids

    def _new_tid(self, kind):
        """An id for a tower placed without one (surplus, fills, answers):
        never one the board or the build already uses - a surplus "sub1"
        made the plan's own sub1 look placed, so it was never built and its
        upgrades went to the other tower."""
        reserved = self._build_ids()
        while True:
            self.counter[kind] = self.counter.get(kind, 0) + 1
            tid = f"{kind}{self.counter[kind]}"
            if tid not in reserved and tid not in self.g.towers:
                return tid

    def _range_cells(self, kind):
        if kind == "hero":
            rng = T.HEROES.get(self.g.hero, {}).get("range") or 40
        else:
            rng = T.TOWERS[kind].get("range") or 400
        return self.m.radius_cells(rng, self.g.s.width)

    def _covered(self):
        """Grid of how well placed damage towers already cover each cell
        (0 = not at all, 1 = by the strongest tower on the board).

        A tower's cover is the cash in it (price + upgrades) against the
        most-invested damage tower's: a bare 0-0-0 dart beside two 2-0-2
        ninjas covers its lane barely at all. With plain 0/1 cover, on
        Firing Range ABR (2026-11-04) the fast-track opener dart made the
        right lane look defended, so the second ninja, the alchemist and the
        village all went to the left lane; the right lane leaked 74 lives in
        rounds 23-24. The hero counts by its own price the same way (see
        _tower_cover).

        On maps whose bloon paths split, a cell also counts as covered as
        far as its lane is (see _lane_cover): bloons passing it meet every
        tower along their own lane, so a lane already shot at elsewhere
        needs the next tower less than a lane nobody guards."""
        grid = self._tower_cover()
        lane = self._lane_cover(grid)
        return grid if lane is None else 1.0 - (1.0 - grid) * (1.0 - lane)

    # How much a lane's defence (relative to the best-defended lane) counts
    # as cover on its cells: 0.5 makes the best-guarded lane's own track
    # half as wanted; lanes defended alike all get the same factor, so
    # balanced lanes keep the plain per-cell ranking.
    LANE_COVER_WEIGHT = 0.5

    def _lane_grids(self):
        """The map's grids as the lane code reads them: with the bloon paths
        of the round being played only (mapgeom.grids_for with now_round
        leaves the idle phase paths out of path_masks, as the match's
        repaint_track leaves them out of the track).

        Without the round all six of Erosion's phase paths counted as lanes,
        five of them empty for the first 13 rounds, so open_lanes() >= 2
        held on every board and the match opened with a sniper every game
        (audit 2026-11-12)."""
        from . import mapgeom
        return mapgeom.grids_for(self.m, removed=tuple(self.removed),
                                 now_round=getattr(self, "now_round", None))

    def _lane_cover(self, cover):
        """Grid: for each track cell, how well its bloon path is defended
        against the best-defended path (mean tower cover over the path's
        cells, 0..1, times LANE_COVER_WEIGHT); a cell shared by several
        paths takes the least-defended one, since a tower there guards that
        lane too. On Firing Range both paths share the top rows and split
        into the left and right lanes. None on maps without geometry, with a
        single path, or with no cover yet (it would change nothing)."""
        try:
            grids = self._lane_grids()
        except Exception:
            return None
        masks = (grids or {}).get("path_masks") or []
        if len(masks) < 2 or any(mask.shape != cover.shape for mask in masks):
            return None
        shares = [float(cover[mask].mean()) for mask in masks]
        best = max(shares)
        if best <= 0:
            return None
        lane = np.full(cover.shape, np.inf, np.float32)
        for mask, share in zip(masks, shares):
            lane[mask] = np.minimum(lane[mask], self.LANE_COVER_WEIGHT * share / best)
        lane[np.isinf(lane)] = 0.0
        return lane

    # A bloon path counts as open while the placed damage towers cover under
    # this share of what they cover of the best-guarded path.
    OPEN_LANE_SHARE = 0.1

    def open_lanes(self):
        """How many of the map's bloon paths the placed damage towers leave
        unguarded (mean tower cover under OPEN_LANE_SHARE of the best-guarded
        path's). 0 on maps without geometry, with a single path, or with no
        tower standing yet.

        Spillway Impoppable (2026-11-11 15:41, lost in round 7): bloons come
        down four lanes, and n1 in the top-left corner covered three of the
        five paths (0.18, 0.13, 0.18) and nothing of the other two."""
        cover = self._tower_cover()
        try:
            grids = self._lane_grids()
        except Exception:
            return 0
        masks = (grids or {}).get("path_masks") or []
        if len(masks) < 2 or any(mask.shape != cover.shape for mask in masks):
            return 0
        shares = [float(cover[mask].mean()) for mask in masks]
        best = max(shares)
        if best <= 0:
            return 0
        return sum(1 for share in shares if share < self.OPEN_LANE_SHARE * best)

    def _tower_cover(self):
        """The cover grid of the towers alone (see _covered).

        The hero is valued at its placement price (towers.HEROES 'cost'),
        like a tower with no upgrades. It used to count in full, as if it
        were the strongest tower on the board: on Party Parade Medium
        (2026-11-04, fast track from round 15) Quincy stood in the left
        lane, so that lane looked as defended as the right one with its
        0-2-2 bomb, and a2, b1 and the village all went right. Bloons split
        between the two lanes, and the left one leaked 90 lives by round 31.
        A hero with no known price still counts in full.

        Towers that pop wherever they stand (_needs_no_reach: heli, sniper,
        mortar, dartling) are left out: they cover every cell alike, so they
        say nothing about where the next tower is needed. Counted as a disc
        round the spot they stand on, a heli bought early (hard_ninja_alch_sun
        in Half Cash since 2026-11-09: 3-0-0, $4.6k, right after n1) was the
        most-invested tower, so the ninjas after it counted for a fraction of
        their cost and n2 went to n1's lane: on Mesa both ninjas, the hero
        and both villages ended up on the left lane, and the replay rated
        round 78 at 0.71 against 1.43 with the same towers spread over both
        lanes (X Factor 0.52 -> 1.09, Dark Castle 0.62 -> 0.76)."""
        import cv2
        from .towerxp import invested
        family = PRICE_FAMILY.get(self.mode, "hard")
        poppers = [p for p in self.g.towers.values()
                   if p.kind not in ("village", "alchemist", "farm")   # support towers do not pop
                   and not self._needs_no_reach(p.kind)]
        cash = {p.tid: sum(invested([p], family).values()) for p in poppers}
        hero_price = T.HEROES.get(self.g.hero, {}).get("cost") if self.g.hero else None
        for p in poppers:
            if p.kind == "hero" and hero_price:
                cash[p.tid] = hero_price
        top = max((c for c in cash.values() if c > 0), default=0)
        grid = np.zeros(self.m.heat.shape, np.float32)
        for p in poppers:
            unpriced_hero = p.kind == "hero" and not cash[p.tid]
            strength = 1.0 if unpriced_hero or top <= 0 else min(1.0, cash[p.tid] / top)
            cx, cy = self.m.frac_to_cell(p.x, p.y)
            r = int(round(min(self._range_cells(p.kind), 60)))
            disc = np.zeros_like(grid)
            cv2.circle(disc, (int(cx), int(cy)), max(1, r), strength, -1)
            np.maximum(grid, disc, out=grid)
        return grid

    def _occupied(self):
        out = []
        for p in self.g.towers.values():
            cx, cy = self.m.frac_to_cell(p.x, p.y)
            out.append((cx, cy, 3))  # footprints: ~3 cells radius each
        return out
