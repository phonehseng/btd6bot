"""Offline checks for bloonwatch.BloonWatch on synthetic frames: a bloon-sized
disc moving along a route is seen at its depth; scenery that animates, a
tower placed later, a one-frame flicker and an open upgrade panel are not.
Run: python tests/test_bloonwatch_offline.py"""
import sys
from pathlib import Path
from types import SimpleNamespace as N

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btd6bot import bloonwatch as B  # noqa: E402
from btd6bot.maplearn import GRID  # noqa: E402

PF = (0.0, 0.04, 0.855, 0.96)
W, H = 1920, 1200
SH, SW = GRID[1] * B.WORK_SCALE, GRID[0] * B.WORK_SCALE
PANEL = (0.625, 0.03, 0.85, 0.90)     # the right upgrade panel's box (layout.py)
ROUND = (0.705, 0.06, 0.815, 0.11)     # the round counter (layout.py)

# a horizontal route across the middle of the play field: progress = x
PROGRESS = np.full((SH, SW), np.nan, np.float32)
PROGRESS[SH // 2 - 20:SH // 2 + 20, :] = np.linspace(0, 1, SW, dtype=np.float32)[None, :]
ROUTE_Y = PF[1] + 0.5 * (PF[3] - PF[1])


def background(t=0):
    """Sandy map with a strip of 'water' near the top that changes shade."""
    f = np.full((H, W, 3), (150, 190, 210), np.uint8)
    f[200:260, :] = (200, 160 + 30 * (t % 2), 40)       # animated scenery
    return f


def with_bloon(f, fx, r=18, colour=(40, 40, 230)):
    f = f.copy()
    cv2.circle(f, (int(fx * W), int(ROUTE_Y * H)), r, colour, -1)
    return f


def watch():
    w = B.BloonWatch("synthetic", PF, [PANEL], [ROUND], progress=PROGRESS.copy())
    for i in range(B.EMPTY_FRAMES):
        w.learn_empty(background(i))
    assert w.ready()
    return w


def test_a_moving_bloon_is_seen_at_its_depth():
    w = watch()
    depths = [w.look(with_bloon(background(i), fx), now=i * 0.2)
              for i, fx in enumerate(np.linspace(0.1, 0.7, 21))]
    assert depths[0] == 0.0                          # first sighting: not confirmed yet
    assert all(d > 0 for d in depths[1:])
    # the front edge of the disc, 18 px past its centre
    assert abs(depths[-1] - (0.7 * W + 18) / (PF[2] - PF[0]) / W) < 0.03
    s = w.end_round(5)
    assert s["round"] == 5 and abs(s["deepest"] - depths[-1]) < 0.01


def test_the_trail_keeps_where_the_deepest_bloon_was_seen():
    """trace.py places a leak from it: the screen position (fractions of the
    window) of the deepest confirmed blob, newest last, a bounded number."""
    w = watch()
    for i, fx in enumerate(np.linspace(0.1, 0.8, 30)):
        w.look(with_bloon(background(i), fx), now=100 + i * 0.2)
    assert 20 <= len(w.trail) <= 29       # every confirmed look after the first
    t, depth, fx, fy = w.trail[-1]
    assert abs(t - (100 + 29 * 0.2)) < 1e-6 and abs(fx - 0.8) < 0.02 and abs(fy - ROUTE_Y) < 0.02
    assert depth > w.trail[0][1]
    w2 = watch()
    w2.look(with_bloon(background(0), 0.5), now=0.0)       # a first sighting is not confirmed: no trail
    assert not w2.trail


def test_animated_scenery_and_empty_rounds_read_zero():
    w = watch()
    assert all(w.look(background(i), now=i * 0.2) == 0.0 for i in range(10))


def test_a_one_frame_flicker_is_not_a_bloon():
    w = watch()
    assert w.look(with_bloon(background(0), 0.6), now=0.0) == 0.0
    assert w.look(background(1), now=0.2) == 0.0


def test_something_that_stays_put_becomes_scenery():
    w = watch()
    tower = lambda i: with_bloon(background(i), 0.5, r=22, colour=(30, 120, 30))
    early = [w.look(tower(i), now=i * 0.5) for i in range(4)]
    assert max(early) > 0                            # seen while new ...
    late = [w.look(tower(i), now=10 + i * 0.5) for i in range(4)]
    assert max(late) == 0.0                          # ... then part of the map


def test_known_towers_are_masked():
    w = watch()
    tower = N(x=0.5, y=ROUTE_Y)
    depths = [w.look(with_bloon(background(i), 0.5, r=22), now=i * 0.2, towers=[tower]) for i in range(4)]
    assert max(depths) == 0.0


def test_an_open_panel_does_not_count():
    w = watch()
    f = background(0)
    cv2.rectangle(f, (int(PANEL[0] * W), int(PANEL[1] * H)), (int(PANEL[2] * W), int(PANEL[3] * H)),
                  (20, 60, 120), -1)
    assert w.look(f, now=0.0) is None


def test_hud_numbers_changing_are_not_bloons_or_a_panel():
    # Chutes: the round counter changing every round read as an open panel
    w = B.BloonWatch("synthetic", PF, [PANEL], [ROUND], progress=np.full((SH, SW), 0.9, np.float32))
    for i in range(B.EMPTY_FRAMES):
        w.learn_empty(background(i))
    for i in range(6):
        f = background(i)
        cv2.putText(f, f"{11 + i}/40", (int(ROUND[0] * W), int(ROUND[3] * H)), cv2.FONT_HERSHEY_SIMPLEX, 2.0,
                    (255, 255, 255), 6)
        assert w.look(f, now=i * 0.2) == 0.0


def marker_frame(t, base=None):
    """The game's lane-marker chevrons: a stream of arrows flowing along the
    route's last stretch (x 0.80-0.96), a new one every 0.6 s, repeating."""
    f = (background(0) if base is None else base).copy()
    for k in range(4):
        fx = 0.80 + 0.04 * ((t / 0.6 + k) % 4)
        cv2.circle(f, (int(fx * W), int(ROUTE_Y * H)), 16, (40, 200, 60), -1)
    return f


def idle_looks(w, frames, t0=0.0, step=0.2):
    return [w.look(f, now=t0 + i * step, idle=True) for i, f in enumerate(frames)]


def test_lane_markers_are_learned_while_play_waits():
    """Play lit: the chevrons read deep at first, are learned within
    MARKER_MIN_S, and stay ignored in the next wait at once."""
    w = B.BloonWatch("synthetic", PF, [PANEL], [ROUND], progress=PROGRESS.copy(), static_mask=True)
    for i in range(B.EMPTY_FRAMES):
        w.learn_empty(background(i))
    first = idle_looks(w, [marker_frame(i * 0.2) for i in range(60)])
    assert max(first[:10]) > 0.8                       # taken for bloons at the route's end
    assert max(first[int((B.MARKER_MIN_S + 3) / 0.2):]) == 0.0
    again = idle_looks(w, [marker_frame(i * 0.2) for i in range(15)], t0=100.0)
    assert max(again) == 0.0
    # a round that runs is judged as before: the learned mask is not used
    assert max(w.look(marker_frame(i * 0.2), now=200 + i * 0.2) for i in range(10)) > 0.8


def test_markers_off_by_default_keep_the_old_reading():
    w = B.BloonWatch("synthetic", PF, [PANEL], [ROUND], progress=PROGRESS.copy(), static_mask=False)
    for i in range(B.EMPTY_FRAMES):
        w.learn_empty(background(i))
    looks = idle_looks(w, [marker_frame(i * 0.2) for i in range(60)])
    assert min(looks[-10:]) > 0.8


def test_a_real_bloon_is_still_seen_while_play_waits():
    """A stream of bloons passing for ten seconds is not a marker: a spot is
    lit by each bloon once, not again and again."""
    w = B.BloonWatch("synthetic", PF, [PANEL], [ROUND], progress=PROGRESS.copy(), static_mask=True)
    for i in range(B.EMPTY_FRAMES):
        w.learn_empty(background(i))
    xs = np.linspace(0.05, 0.8, 60)                   # 10 s at 0.2 s a look
    depths = idle_looks(w, [with_bloon(background(i), fx) for i, fx in enumerate(xs)])
    assert all(d > 0.0 for d in depths[1:])
    assert depths[-1] > 0.85


def test_off_without_a_map():
    w = B.BloonWatch(None, PF)
    w.learn_empty(background())
    assert not w.ready() and w.look(background(), now=0.0) is None


class _Proj:
    """Track projection stand-in: path points are already grid cells."""
    @staticmethod
    def to_cells(xyz):
        return [(x, y) for x, y, _ in xyz]


def test_progress_ends_at_the_last_visible_point():
    """A path whose last 30% runs underground reads 1 at its last visible
    cell, not 0.7 (Quad Half Cash, 2026-11-10: leaks read as 70% deep)."""
    n = 100
    xyz = [(10 + i, 50, 0) for i in range(n)]
    dist = np.arange(n, dtype=np.float32)
    track = N(proj=_Proj(), paths=[{"xyz": xyz, "dist": dist, "length": float(n - 1),
                                    "hittable": [i < 70 for i in range(n)]}])
    g = B.route_progress(track, (GRID[1], GRID[0]))
    assert abs(np.nanmax(g) - 1.0) < 1e-6
    # halfway along what can be seen (the 2-cell band takes the lowest
    # progress of its neighbours, so a cell reads up to 2 steps early)
    assert abs(g[50, 10 + 35] - 35 / 69) < 3 / 69
    assert np.isnan(g[50, 10 + 90])                   # the hidden stretch is no route


def test_real_maps_with_hidden_exits_can_read_deep():
    """Quad and Dark Castle (exits hidden for ~30% of each path) can now
    reach DEEP and match.PLAN_YIELD_DEPTH; skipped without map geometry."""
    try:
        from btd6bot.dps_model import Track
        tracks = [Track(name) for name in ("Quad", "Dark Castle")]
    except Exception as e:
        print("skip (no map geometry):", e)
        return
    from btd6bot.match import PLAN_YIELD_DEPTH
    for t in tracks:
        assert np.nanmax(B.route_progress(t, (SH, SW))) > max(B.DEEP, PLAN_YIELD_DEPTH)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
