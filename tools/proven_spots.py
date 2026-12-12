"""Spots the live game took a tower on although the map geometry calls them illegal.

Why
---
The pins of the strategies/maps builds are checked against the map geometry
(data/map_geometry, placement.valid_spots). On 2026-12-12 a sweep moved ~60
pins that the geometry called illegal, and Midnight Mansion's n4 ninja
(0.692, 0.138) was among the spots in doubt although the game had taken it
in two Impoppable games. This tool asks the question the other way round:
is every placement the game accepted (logs/journal "place" events) legal on
the geometry?

Most "illegal" placements in the journals are not errors of the geometry:

  * a tower on a removable obstacle's ground stood there after the bot
    bought the obstacle (checked both with and without the obstacles: a sale
    may also take ground away) (Executor._clear_for_place; the journal does not
    record the purchase, bot.log does: Midnight Mansion's n4 on 2026-12-10
    17:21:53, after "clearing obstacle RemovableRight").;
  * a tower under Covered Garden's cycling panes was built in its pane's
    round; a tower on ground that comes and goes (Erosion's ice) in the
    round it was bought. Checked in that round.

What is left is a handful of single spots where the map file's outline is a
few units off the game's own test (Ravine's middle spot, two spots beside
Cargo's crates, ...). They are written to data/proven_spots.json, which
placement.valid_spots reads as ground the game has shown it takes: a centre
there stands for that tower and every tower with no bigger footprint.

Usage:
    python tools/proven_spots.py            # report the rejected placements
    python tools/proven_spots.py --write    # and rewrite data/proven_spots.json
No game needed; reads the main checkout's journals (a worktree has none).
"""
from __future__ import annotations

import argparse
import collections
import json
import logging
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from btd6bot import mapgeom as G  # noqa: E402
from btd6bot import placement as PL  # noqa: E402
from btd6bot.account import canonical_map  # noqa: E402
from btd6bot.layout import LAYOUTS  # noqa: E402
from btd6bot.maplearn import MapModel  # noqa: E402

PLAYFIELD = LAYOUTS["16:10"]["playfield"]


def journal_dir() -> Path:
    """logs/journal of the main checkout (where the live bot writes them);
    this tree's own when it is the main checkout."""
    try:
        common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
        live = Path(common).parent / "logs" / "journal"
        if live.is_dir():
            return live
    except (OSError, subprocess.CalledProcessError):
        pass
    return ROOT / "logs" / "journal"


def placements(folder: Path):
    """Every tower the game accepted: (map display name, kind, hero or None,
    round, fx, fy, journal name)."""
    for path in sorted(folder.glob("*.jsonl")):
        map_name = hero = None
        for line in path.open(encoding="utf-8"):
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("ev") == "game_start":
                hero = ev.get("hero")
                try:
                    map_name = canonical_map(str(ev.get("map", "")).replace(" reverse", ""))
                except KeyError:
                    map_name = None
            elif ev.get("ev") == "place" and map_name and "x" in ev:
                kind = ev["kind"]
                yield (map_name, kind, hero if kind == "hero" else None, ev.get("rnd") or 1,
                       ev["x"], ev["y"], path.name)


class Checker:
    """Asks the geometry whether a placement is legal, the most lenient way
    the live bot could have met it: every obstacle bought, the round it was
    placed in, the pane open, moving ground allowed. Placed towers are left
    out (they come and go; only the ground is judged)."""

    def __init__(self):
        self.models, self.grids = {}, {}

    def model(self, map_name):
        if map_name not in self.models:
            geom = G.load(map_name)
            m = None
            if geom is not None:
                m = MapModel(map_name, PLAYFIELD)
                G.apply(m, geom)
            self.models[map_name] = m
        return self.models[map_name]

    def _grid(self, map_name, kind, hero, now_round, bought):
        key = (map_name, kind, hero, now_round, bought)
        if key not in self.grids:
            removed = tuple(r["id"] for r in G.removables(map_name)) if bought else ()
            rounds = {} if now_round is None else {"now_round": now_round, "last_round": now_round}
            self.grids[key] = PL.valid_spots(self.model(map_name), kind, hero, removed=removed,
                                             moving=True, **rounds)
        return self.grids[key]

    def legal(self, map_name, kind, hero, rnd, fx, fy):
        """True / False, or None when the map has no geometry."""
        m = self.model(map_name)
        if m is None:
            return None
        cx, cy = m.frac_to_cell(fx, fy)
        if not (0 <= cy < m.heat.shape[0] and 0 <= cx < m.heat.shape[1]):
            return False
        # an obstacle bought may free the spot or take it away (a sale that
        # floods the ground: Flooded Valley), so the map is asked both ways
        for bought in (False, True):
            for when in (None, rnd, self._pane_round(m, fx, fy)):
                if when is False:
                    continue
                ok = self._grid(map_name, kind, hero, when, bought)
                if ok is not None and ok[cy, cx]:
                    return True
        return False

    @staticmethod
    def _pane_round(m, fx, fy):
        """The first round a cycling pane over (fx, fy) is open (Covered
        Garden), False where no pane covers it."""
        pane, _ = G.pane_at(m, fx, fy, None)
        if pane is None:
            return False
        return next((r for r in range(1, 9) if G.pane_at(m, fx, fy, r)[1]), False)


def rejected(folder: Path | None = None):
    """[(map, kind, hero, round, fx, fy, journal)] of the accepted placements
    the geometry calls illegal, each distinct spot once (its latest game)."""
    checker = Checker()
    seen, out = {}, []
    for p in placements(folder or journal_dir()):
        key = p[:3] + p[4:6]
        if key in seen:
            continue
        seen[key] = checker.legal(*p[:6])
        if seen[key] is False:
            out.append(p)
    return out


def write(rows, path=PL.PROVEN_FILE):
    """data/proven_spots.json: {map id: [[kind, hero, fx, fy], ...]}."""
    table = collections.defaultdict(list)
    for map_name, kind, hero, _rnd, fx, fy, _journal in rows:
        entry = [kind, hero, round(fx, 4), round(fy, 4)]
        mid = G.map_id_for(map_name)
        if mid and entry not in table[mid]:
            table[mid].append(entry)
    doc = {"_about": "Spots the live game took a tower on although the map geometry calls them "
                     "illegal (tools/proven_spots.py --write; placement.journal_proven reads it).",
           "maps": {k: sorted(v, key=str) for k, v in sorted(table.items())}}
    path.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--write", action="store_true", help="rewrite data/proven_spots.json")
    args = ap.parse_args()
    logging.disable(logging.CRITICAL)
    if args.write:
        PL.PROVEN_DISABLED = True   # judge the geometry alone
    rows = rejected()
    for r in rows:
        print("%-18s %-11s %-10s r%-3s (%.4f, %.4f)  %s" % (r[0], r[1], r[2] or "", r[3], r[4], r[5], r[6]))
    print(f"{len(rows)} accepted spots the geometry calls illegal")
    if args.write:
        write(rows)
        print(f"wrote {PL.PROVEN_FILE}")


if __name__ == "__main__":
    main()
