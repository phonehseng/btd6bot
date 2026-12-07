"""LIVE comparison of the two ways to capture the game: PrintWindow of the
whole window (Screen.grab, what the bot uses) and an mss region grab
(Screen.grab_box, what btd6bot/framebudget.py would use). For the owner to
run by hand with the game on a menu or in Sandbox and the bot idle; it sends
no input and changes nothing. The bot's own tools stay as they are, so run it
once with the bot's HUD overlays (glass_hud / big_hud) switched ON and once
OFF to see whether they leak into the region grab.

    python tools/compare_grabs.py [--repeats 20]

For the HUD strip and for the right-hand panel column it reports, over N
repeats: time of the full grab and of the region grab, and the mean absolute
pixel difference between the region and the same box cut from the full grab
taken right after it. A static menu should give a difference near 0; a
difference above framebudget.SELF_CHECK_MAX_DIFF means region grabs would not
be trusted (the self-check would switch them off). Verdict at the end.
"""
import argparse
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from btd6bot import framebudget as FB  # noqa: E402
from btd6bot import layout as L  # noqa: E402
from btd6bot.screen import Screen  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeats", type=int, default=20)
    a = ap.parse_args()
    screen = Screen()
    lay = L.get(screen.width, screen.height)
    print(f"window {screen.width}x{screen.height}; obscured by: {screen.obscured_by()}")
    boxes = {"hud strip": None, "panel column": FB.pixel_box((screen.height, screen.width), lay["upg_right"]["box"])}
    hud = [FB.pixel_box((screen.height, screen.width), r) for r in FB.hud_regions(lay)]
    boxes["hud strip"] = hud[0]
    for b in hud[1:]:
        boxes["hud strip"] = FB.union(boxes["hud strip"], b)
    worst = 0.0
    for name, box in boxes.items():
        y0, y1, x0, x1 = box
        full_ms, region_ms, diffs = [], [], []
        for _ in range(a.repeats):
            t0 = time.perf_counter()
            pixels = screen.grab_box(box)
            region_ms.append(1000 * (time.perf_counter() - t0))
            t0 = time.perf_counter()
            full = screen.grab()
            full_ms.append(1000 * (time.perf_counter() - t0))
            if pixels is None:
                diffs.append(255.0)
                continue
            diffs.append(float(np.abs(full[y0:y1, x0:x1].astype(np.int16) - pixels.astype(np.int16)).mean()))
        worst = max(worst, max(diffs))
        print(f"{name:13} box {box}  full grab {np.median(full_ms):.1f} ms, region grab {np.median(region_ms):.1f} ms, "
              f"mean abs diff median {np.median(diffs):.2f} max {max(diffs):.2f}")
    ok = worst <= FB.SELF_CHECK_MAX_DIFF
    print("VERDICT:", "region grabs match PrintWindow here (still repeat with the overlays on/off and in a match)"
          if ok else f"MISMATCH (worst {worst:.1f} > {FB.SELF_CHECK_MAX_DIFF}): an overlay or a capture difference "
          "reaches the region grab - do not enable REGION_GRAB")


if __name__ == "__main__":
    main()
