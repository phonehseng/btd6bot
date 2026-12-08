"""Replay a loss case's recording through the bloon watch, offline.

Why
---
The watch (btd6bot/bloonwatch.py) reports how far along the route the
bloons got. On 2026-12-07 the Water Park, Encrypted and Another Brick CHIMPS
losses all read "97-100% along the route" in rounds that the recordings show
popped near the entrance, and the Encrypted Impoppable win read the same. A
replay of the Water Park recording (case 20261206_184015_WaterPark_chimps)
shows why: from the second the round's last bloon is gone the watch reads
0.85-0.97 for twenty seconds on an EMPTY track, because the game draws pulsing
lane-marker chevrons at the lanes' entrances (green) and exits (red/orange)
and the watch takes them for bloons at the route's ends (and a tower's
animated sprite for a bloon at 0.6). Match._hold_for_clear then waits for the
track to clear (22 s on Water Park, the 26 s cap on Encrypted) and the loss
reports quote a depth that is not there.

This tool reproduces that from the case folder, so a fix to the watch can be
checked against real frames instead of guessed at: it learns the empty map
from a stretch of the recording (the setup, before round 1 starts), then
prints the depth the watch reads once a second and, with --save, writes the
frames with every blob boxed and labelled with its depth.

replay_looks() is the same replay the way the bot makes its looks (Play-lit
looks idle=True, the Play button read from the frame); tools/bloonwatch_eval.py
scores it against hand labels (tests/fixtures/bloonwatch_labels.json).

Usage:
    python tools/bloonwatch_replay.py CASE_FOLDER --empty 80.6 82.5 --from 83 --to 134
        [--save DIR] [--step 1.0]

CASE_FOLDER holds last_minutes.mp4 and journal.jsonl (the towers come from
the journal's place events); times are seconds into the recording (find the
empty stretch with a contact sheet of frames: the board with its first towers
and no bloons). Nothing here touches the game.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from btd6bot import bloonwatch as BW  # noqa: E402
from btd6bot import layout as L  # noqa: E402


def journal_game(folder):
    """(map name, [tower records with x, y]) of the case's journal."""
    map_name, towers = None, []
    for line in (folder / "journal.jsonl").read_text(encoding="utf-8").splitlines():
        ev = json.loads(line)
        if ev.get("ev") == "game_start":
            map_name = ev.get("map")
        elif ev.get("ev") == "place" and ev.get("x") is not None:
            towers.append(SimpleNamespace(x=ev["x"], y=ev["y"]))
    return map_name, towers


def annotate(watch, frame, boxes):
    """The frame with every blob boxed (red: deep) and its depth written."""
    x0, y0, x1, y1 = watch.playfield
    h, w = frame.shape[:2]
    out = frame.copy()
    for depth, (bx, by, bw, bh) in boxes:
        gx = int((x0 + bx / watch.shape[1] * (x1 - x0)) * w)
        gy = int((y0 + by / watch.shape[0] * (y1 - y0)) * h)
        gw = int(bw / watch.shape[1] * (x1 - x0) * w)
        gh = int(bh / watch.shape[0] * (y1 - y0) * h)
        colour = (0, 0, 255) if depth >= BW.DEEP else (0, 200, 0)
        cv2.rectangle(out, (gx, gy), (gx + gw, gy + gh), colour, 2)
        cv2.putText(out, f"{depth:.2f}", (gx, gy - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.6, colour, 2)
    return out


def play_state(frame):
    """The Play button's state in a frame: "play_idle" (round over or all
    bloons sent: Play is lit), "play_run" or "play_fast" (a round runs)."""
    from btd6bot.game import PLAY_BTN
    from btd6bot.templates import classify
    return classify(frame, ["play_idle", "play_run", "play_fast"], PLAY_BTN)[0]


def make_watch(map_name, static_mask=None):
    """A BloonWatch for the map; static_mask None keeps the code's default."""
    lay = L.LAYOUTS["16:10"]
    kw = {} if static_mask is None else {"static_mask": static_mask}
    return BW.BloonWatch(map_name, lay["playfield"], [lay["upg_left"]["box"], lay["upg_right"]["box"]],
                         [lay["lives"], lay["cash"], lay["round"]], **kw)


def replay_looks(folder, empty, first, last, step=0.2, static_mask=None, keep_frames=False, force_idle=False):
    """The watch's looks over [first, last] seconds of the recording, the way
    the bot makes them: every `step` s, with idle=True while the Play button
    is lit (Match._hold_for_clear) and False while a round runs. The empty map
    is learned from the `empty` stretch. Returns [{"t", "state", "depth",
    "boxes"}] (boxes: [(depth, (x, y, w, h))] of the blobs seen)."""
    map_name, towers = journal_game(folder)
    watch = make_watch(map_name, static_mask)
    cap = cv2.VideoCapture(str(folder / "last_minutes.mp4"))
    fps = cap.get(cv2.CAP_PROP_FPS)

    def frame_at(t):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * fps))
        ok, frame = cap.read()
        return frame if ok else None

    t = empty[0]
    while t < empty[1] and not watch.ready():
        watch.learn_empty(frame_at(t))
        t += 0.1
    if not watch.ready():
        raise SystemExit("the watch did not become ready: widen --empty")
    found = {}
    note = watch._note
    watch._note = lambda depth, frame, boxes: (found.update(boxes=boxes), note(depth, frame, boxes))[1]
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(first * fps))
    out, t, next_t = [], first, first
    while t <= last:
        ok = cap.grab()
        if not ok:
            break
        t += 1.0 / fps
        if t + 1e-9 < next_t:
            continue
        next_t += step
        ok, frame = cap.retrieve()
        if not ok:
            break
        state = play_state(frame)
        found["boxes"] = []
        kw = {"idle": force_idle or state == "play_idle"} if getattr(watch, "supports_idle", False) else {}
        depth = watch.look(frame, now=t, towers=towers, **kw)
        look = {"t": round(t, 2), "state": state, "depth": depth, "boxes": found["boxes"]}
        if keep_frames:
            look["frame"] = frame
        out.append(look)
    return out


def replay(folder, empty, first, last, step=1.0, save=None):
    """[(second, depth)] the watch reads over [first, last] of the recording."""
    readings = []
    for look in replay_looks(folder, empty, first, last, step, keep_frames=save is not None):
        readings.append((look["t"], look["depth"]))
        if save is not None:
            Path(save).mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(Path(save) / f"watch_{look['t']:06.1f}.jpg"),
                        annotate(make_watch(None), look["frame"], look["boxes"]))
    return readings


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("case", help="a loss case folder (last_minutes.mp4 and journal.jsonl)")
    ap.add_argument("--empty", type=float, nargs=2, required=True, metavar=("T0", "T1"),
                    help="seconds of the recording showing the empty map, to learn it from")
    ap.add_argument("--from", dest="first", type=float, required=True)
    ap.add_argument("--to", dest="last", type=float, required=True)
    ap.add_argument("--step", type=float, default=1.0)
    ap.add_argument("--save", help="write the boxed frames into this folder")
    args = ap.parse_args()
    for t, depth in replay(Path(args.case), args.empty, args.first, args.last, args.step, args.save):
        print(f"t={t:6.1f}  depth={depth}")


if __name__ == "__main__":
    main()
