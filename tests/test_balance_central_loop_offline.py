"""Balance's bloons circle the central island, so the loop's middle is the
best spot on the map - no game needed.

Why: every Balance CHIMPS guide (BTD6 BluePrint's Lazy Inferno Ring + Super
Brittle, https://www.youtube.com/watch?v=apOdpf5OR7M, among them) puts its
key tower in the middle of the central loop. Each of the eight sub-paths is
a CurvedLineNodes spline with one node ("Circles") that groups 23-28 nodes
of its own, two to three laps round the island. The extractor read that
group as a single node at its own position, the island's centre, so the
spline cut a hairpin through the island instead of circling it: about 200
units of every route were missing, the hairpin's lanes made the island's
plot (LandMedium) refuse towers, and a tack there was rated below one at
the entrances. gamefiles._flatten_nodes now reads a group as its nodes
(GEOMETRY_VERSION 9). X Factor had the same shape: a group at (0, 0) that
holds the two nodes of its crossing made every route detour to the map's
centre.

The extraction is checked on the cached game bundle; the checks on
data/map_geometry skip until gamefiles.refresh() has re-extracted it.

Run: python tests/test_balance_central_loop_offline.py"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btd6bot import dps_model as D  # noqa: E402
from btd6bot import gamefiles, mapgeom  # noqa: E402
from btd6bot.layout import LAYOUTS  # noqa: E402
from btd6bot.maplearn import MapModel  # noqa: E402

PF = LAYOUTS["16:10"]["playfield"]
TACK = "tack"
ENTRANCES = [(0.067, 0.47), (0.79, 0.47)]   # beside the left and right entrance straights


def _area(geom, name):
    return next(a for a in geom["areas"] if a["name"] == name)


def _island(geom):
    """(centre x, centre z, half size) of the central plot, from its outline."""
    poly = np.asarray(_area(geom, "LandMedium")["polygons"][0], float)
    return poly[:, 0].mean(), poly[:, 1].mean(), np.ptp(poly[:, 0]) / 2


def _current(name):
    """The map's geometry file when it was extracted with the circles read
    (GEOMETRY_VERSION 9 on), else None. The geometry files are rewritten by
    gamefiles.refresh() at the bot's start (a newer version re-extracts every
    map from the game), so a checkout may still hold older ones."""
    geom = mapgeom.load(name)
    if geom is None or geom.get("version", 0) < 9:
        print(f"skip: {name} geometry older than version 9 (gamefiles.refresh re-extracts it)")
        return None
    return geom


def _check_circles(geom):
    """Each sub-path stays off the island and runs at least one lap (2 pi r)
    of track in the ring round it."""
    cx, cz, half = _island(geom)
    for path in geom["paths"]:
        if "Split" not in path["name"]:
            continue
        pts = np.asarray(path["points"], float)[:, :2]
        r = np.hypot(pts[:, 0] - cx, pts[:, 1] - cz)
        assert r.min() > half, f"{path['name']} crosses the island ({r.min():.1f} from its centre)"
        ring = (r < 2.5 * half)
        seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
        in_ring = float(seg[ring[:-1] & ring[1:]].sum())
        lap = 2 * np.pi * float(np.median(r[ring]))
        assert in_ring > lap, f"{path['name']}: {in_ring:.0f} units round the island, one lap is {lap:.0f}"


def test_extraction_circles_the_island():
    """Balance extracted afresh from the cached game bundle (no game needed,
    only gamefiles' copy of the bundle) circles the island."""
    geom = mapgeom.load("Balance")
    bundle = gamefiles.CACHE / geom["bundle"] if geom else None
    mono = sorted(gamefiles.CACHE.glob("*monoscripts*"), key=lambda p: p.stat().st_mtime) \
        if gamefiles.CACHE.is_dir() else []
    if bundle is None or not bundle.is_file() or not mono:
        print("skip: Balance's game bundle is not cached")
        return
    _check_circles(gamefiles.extract_map(bundle, mono[-1]))


def test_every_sub_path_circles_the_island():
    geom = _current("Balance")
    if geom is not None:
        _check_circles(geom)


def test_the_island_plot_is_legal():
    geom = _current("Balance")
    if geom is None:
        return
    m =mapgeom.apply(MapModel("Balance", PF), geom)
    plot = mapgeom._poly_mask(_area(geom, "LandMedium")["polygons"], mapgeom.Projection(PF))
    legal = plot & (m.scan["land"] == 1)
    assert legal.sum() >= 0.75 * plot.sum(), f"only {int(legal.sum())} of {int(plot.sum())} island cells legal"


def test_the_loop_middle_beats_the_entrances_on_every_route():
    """A tack's base range in the middle covers more of each route than it
    does at either entrance (the guides' reading of the map)."""
    geom = _current("Balance")
    if geom is None:
        return
    track = D.Track("Balance")
    radius = D.profile(TACK, (0, 0, 0)).range
    cx, cz, _ = _island(geom)
    fx, fy = track.world_to_frac(cx, cz, 1.0)

    def per_route(fx, fy):
        x, z, _ = track.frac_to_world(fx, fy)
        return np.array([0.0 if q is None else q.length for q in track.zones(x, z, radius)])

    middle = per_route(fx, fy)
    for spot in ENTRANCES:
        edge = per_route(*spot)
        assert (middle > edge).all(), f"middle {middle.round()} vs entrance {spot} {edge.round()}"


def test_x_factor_no_detour_to_the_centre():
    """X Factor's routes keep to the crossing's two nodes, not the empty
    group's position at (0, 0)."""
    geom = _current("X Factor")
    if geom is None:
        return
    for path in geom["paths"]:
        pts = np.asarray(path["points"], float)[:, :2]
        assert np.hypot(pts[:, 0], pts[:, 1]).min() > 20, f"{path['name']} runs to the map's centre"


def test_flatten_nodes_reads_groups_in_order():
    """A group's nodes replace it in place, with the group's flags or-ed in."""
    tree = {1: [], 2: [21, 22], 21: [], 22: [], 3: []}

    class Scene:
        transforms = {k: {"m_Children": [{"m_PathID": c} for c in v]} for k, v in tree.items()}

    flags = {1: False, 2: True, 21: False, 22: False, 3: False}
    nodes, out = gamefiles._flatten_nodes(Scene, [1, 2, 3], lambda c: {"invulnerable": flags[c]})
    assert nodes == [1, 21, 22, 3]
    assert [f["invulnerable"] for f in out] == [False, True, True, False]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
