"""Cut the map-select toggle icons (assets/toggle_*.png) out of a real frame.

The Double Cash and Fast Track toggles under CHANGE HERO carry no text, only
an icon (orange coins "x2", a stopwatch with a fast-forward mark) and a check
box. btd6bot/toggleguard.py finds each row by matching that icon, so the bot
can tell when an update moves the rows (2026-12-04: a third row pushed Fast
Track up and the bot's fixed click point hit the wrong row).

The templates come from docs/screens/mapselect_all.png, a 1920x1200 frame of
the two-row layout. Re-run after the game changes the icons:

    python tools/build_toggle_icons.py [frame.png]

A frame of any layout works as long as the crop boxes below are moved to
where its icons are (pixels at 1920x1200).
"""
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
# name -> (x0, y0, x1, y1) of the icon in the reference frame
BOXES = {
    "double_cash": (234, 1046, 274, 1088),
    "fast_track": (235, 1110, 275, 1146),
}


def main(frame_path=None):
    path = Path(frame_path) if frame_path else ROOT / "docs" / "screens" / "mapselect_all.png"
    frame = cv2.imread(str(path))
    if frame is None or frame.shape[:2] != (1200, 1920):
        raise SystemExit(f"{path}: not a 1920x1200 frame")
    for name, (x0, y0, x1, y1) in BOXES.items():
        out = ROOT / "assets" / f"toggle_{name}.png"
        cv2.imwrite(str(out), frame[y0:y1, x0:x1])
        print("wrote", out)


if __name__ == "__main__":
    main(*sys.argv[1:2])
