"""Spots the game refused: learning them, the layers they are kept in, blocking a spot."""
import numpy as np

from . import towers as T
from .strategy_tables import log


class RefusalsMixin:
    # -- helpers ------------------------------------------------------------
    def _learn_blocked(self, kind, cx, cy, reason="probe"):
        """The game refused this spot although the map model said it was fine:
        record it in the model's refused layer (MapModel.refuse), so later
        games (any mode) never try it again. `reason` ("probe" or "click",
        Game.click_refused_spots), the tower kind, the round and the time go
        with it (MapModel.refusal_log): a lone click refusal waits for a
        second one to agree, and a cell a tower has stood on is never
        covered (MapModel.refuse).

        Root cause of the refused-spot loop: refusals used to be written into
        model.scan, which mapgeom.apply() rebuilds from the game files; and
        after 10 refusals the scan was dropped "to rescan next visit", which
        on a map with game geometry only re-applied the same geometry (the
        bad spots came back) and, for the rest of that game, left spot
        picking with no placement data at all. The refused layer is never
        touched by the geometry, so neither happens any more."""
        if kind == "hero":
            cls = T.HEROES.get(self.g.hero, {}).get("placement") or "land"
        else:
            cls = T.TOWERS.get(kind, {}).get("placement") or "land"
        refuse = getattr(self.m, "refuse", None)
        if refuse is None:
            return
        # Ground under a cycling pane (Covered Garden) is only open one round
        # in four: a refusal there most likely means the round turned over
        # between reading it and clicking, not that the ground is bad.
        try:
            from . import mapgeom
            if mapgeom.pane_at(self.m, *self.m.cell_to_frac(cx, cy), None)[0] is not None:
                log.info("spot (%d,%d) under a pane refused - not learned (the pane may have just closed)",
                         cx, cy)
                return
            # Ground a moving platform covers (Sanctuary) is there only in
            # some rounds: a refusal says where the platform was not then.
            # Learned, 944 such cells took half of Sanctuary's ground.
            ground = mapgeom.platform_ground(self.m)
            if ground is not None and 0 <= cy < ground.shape[0] and 0 <= cx < ground.shape[1] \
                    and ground[cy, cx]:
                log.info("spot (%d,%d) on platform ground refused - not learned (the platform "
                         "stands elsewhere this round)", cx, cy)
                return
            # Ground a gear turns over (Geared) changes with each turn: a
            # refusal there, learned, would bar the cell in every pose for
            # every later game (audit 2026-11-12: gear ground eroded).
            ground = mapgeom.rotor_ground(self.m)
            if ground is not None and 0 <= cy < ground.shape[0] and 0 <= cx < ground.shape[1]                     and ground[cy, cx]:
                log.info("spot (%d,%d) on a gear refused - not learned (the gear turns)", cx, cy)
                return
        except Exception:
            pass
        near = self._tower_in_the_way(kind, cx, cy)
        if near is not None:
            log.info("spot (%d,%d) refused beside %s - not learned (the game keeps towers apart; "
                     "the ground may be fine on an empty map)", cx, cy, near)
            return
        layers = self._refusal_layers(kind)
        rnd = getattr(self, "now_round", None)
        marked = 0
        for layer in layers:
            try:
                marked += refuse(layer, cx, cy, reason=reason, kind=kind, rnd=rnd) or 0
            except TypeError:           # a model without provenance (tests' stand-ins)
                refuse(layer, cx, cy)
                marked += 1
        if not marked:
            log.info("%s spot (%d,%d) refused (%s) - logged, not blocked (a tower stood there, "
                     "or a lone click refusal)", "/".join(layers), cx, cy, reason)
            return
        log.info("learned: %s spot (%d,%d) is not placeable on this map (%s)",
                 "/".join(layers), cx, cy, reason)
        self.learned_blocks += 1
        if (self.learned_blocks > 10 and cls in self.m.scan
                and getattr(self.m, "geometry_bundle", None) is None):
            # only a map without game geometry has a scan of its own that can
            # be wrong as a whole: redo that scan next visit
            log.warning("map scan disagrees with the game too often - rescanning next visit")
            self.m.scan.pop(cls, None)

    # Extra room, in world units, on top of the two footprints: the probe's
    # spot and the tower's centre are read off the screen and can be a few
    # units out.
    TOWER_GAP_SLACK = 3.0

    def _tower_in_the_way(self, kind, cx, cy):
        """The id of a standing tower whose footprint may be why the game
        refused `kind` at cell (cx, cy), else None.

        The game keeps towers' footprints apart, so a spot beside one of the
        bot's own towers is refused although the ground is fine. Such a
        refusal used to be learned for the map, for every later game, where
        that tower does not stand: the 2026-11-12 pin audit found 673
        refused cells in the 4x4 blocks where a tower later stood, 39% of
        Sunset Gulch's land refused, and the Impoppable map builds' pinned
        spots refused one after another during the day."""
        from . import placement as PL
        try:
            hero = self.g.hero
            upc = PL.units_per_cell(self.m)
            own = PL.footprint_radius(kind, hero if kind == "hero" else None)
            for p in self.g.towers.values():
                theirs = PL.footprint_radius(p.kind, hero if p.kind == "hero" else None)
                px, py = self.m.frac_to_cell(p.x, p.y)
                dist = ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5 * upc
                if dist <= own + theirs + self.TOWER_GAP_SLACK:
                    return p.tid
        except Exception:
            return None
        return None

    def _refusal_layers(self, kind):
        """The MapModel.refused layers a refusal of `kind` is learned in: an
        amphibious tower refused somewhere stands neither on land nor on
        water; a big tower's refusal is kept for its kind only
        (placement.refusal_layer, "land@quincy"), a small one's in the
        surface's shared layer ("land")."""
        from .placement import refusal_layer
        if kind == "hero":
            cls = T.HEROES.get(self.g.hero, {}).get("placement") or "land"
        else:
            cls = T.TOWERS.get(kind, {}).get("placement") or "land"
        hero = self.g.hero if kind == "hero" else None
        return [refusal_layer(surface, kind, hero)
                for surface in (("land", "water") if cls == "land_or_water" else (cls,))]

    def _block(self, cx, cy, r, layer=None):
        """Mark the cells within r of (cx, cy) as no-go for this game: for
        every tower (layer None), or only for the towers whose refusals are
        learned in `layer` (a big tower's own layer, _block_refused)."""
        if layer is None:
            grid = self.blocked
        else:
            layers = self.__dict__.setdefault("layer_blocked", {})
            grid = layers.setdefault(layer, np.zeros(self.blocked.shape, bool))
        h, w = grid.shape
        grid[max(0, cy - r):min(h, cy + r + 1), max(0, cx - r):min(w, cx + r + 1)] = True

    def _block_refused(self, kind, cx, cy, r=2):
        """A `kind` tower was refused at (cx, cy): keep the cells round it
        from being offered again this game - to every tower when the refusal
        says the ground is bad (a small tower's, the shared layer), to this
        tower's own kind only when it says its footprint did not fit (a big
        tower's own layer, as the map learns it: _learn_blocked).

        Glacial Trail Medium (2026-11-09 19:12): Quincy was refused twice on
        Floor2, one of the map's two patches of ground beside the track. The
        map learned it for Quincy alone ("land@quincy"), but the game's block
        took the whole patch from every tower: the tack, the dart, the glue
        and later the camo answers found no spot that reached the track, 7
        plan steps and 12 answers were given up, and round 40 was lost with a
        lone boomerang and a sniper standing."""
        layers = self._refusal_layers(kind)
        own = [layer for layer in layers if "@" in layer]
        if not own:
            self._block(cx, cy, r)
            return
        for layer in own:
            self._block(cx, cy, r, layer=layer)

    def _blocked_for(self, kind):
        """This game's no-go cells for a new `kind` tower: the shared ones
        plus those blocked for its own refusal layer (_block_refused)."""
        blocked = getattr(self, "layer_blocked", None) or {}
        own = [blocked[layer] for layer in self._refusal_layers(kind) if layer in blocked]
        if not own:
            return self.blocked
        return self.blocked | np.logical_or.reduce(own)
