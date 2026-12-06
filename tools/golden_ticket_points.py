"""Turn a Golden Ticket capture into confirmed landmark points.

The bot's capture build (strategies/achievements/ach_golden_ticket_capture.yaml)
saves, on Candy Falls before round 1 and without clicking anything:

    logs/achievement_captures/golden_ticket_before_r1_<time>.png         the screen
    logs/achievement_captures/golden_ticket_before_r1_<time>_points.png  ... with the current points
    logs/achievement_captures/golden_ticket_before_r1_<time>.json        OCR, round, points

Procedure (by hand, no game needed):
  1. Open the _points.png. Yellow circles 1-8 are the current points of
     data/golden_ticket.json, in click order; grey boxes are HUD zones no
     point may enter. Find each hidden Monkey Loompa on the plain .png (top-
     right corner, house door, chocolate waterfall, top-left corner, river's
     right side between the middle and lower lanes, bottom-right corner,
     watermill, bottom-left corner).
  2. Move any point that is off, in pixels of the capture or in screen
     fractions:
        python tools/golden_ticket_points.py set house_door 728 186 --capture <png>
        python tools/golden_ticket_points.py set watermill 0.484 0.146
  3. Look again:
        python tools/golden_ticket_points.py show <png>      (writes <png>_check.png)
  4. Confirm (refused while a point is outside the play field or on the HUD):
        python tools/golden_ticket_points.py confirm --capture <png>
     From then on the capture build is no longer bot-ready and the clicking
     build ach_golden_ticket is (strategy.readiness). `unconfirm` undoes it.
  `list` prints the points and their problems.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btd6bot import goldenticket as G  # noqa: E402

DEFAULT_SIZE = (1280, 800)   # the game client the bot plays in


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write(path, d):
    Path(path).write_text(json.dumps(d, indent=1) + "\n", encoding="utf-8")


def _size(capture):
    if not capture:
        return DEFAULT_SIZE
    img = cv2.imread(str(capture))
    if img is None:
        sys.exit(f"cannot read {capture}")
    return img.shape[1], img.shape[0]


def to_fractions(x, y, size):
    """Pixels of a capture -> screen fractions; values <= 1 already are."""
    if x <= 1 and y <= 1:
        return round(float(x), 4), round(float(y), 4)
    w, h = size
    return round(x / w, 4), round(y / h, 4)


def cmd_list(args):
    cal = G.load_calibration(args.file)
    print(f"confirmed: {cal['confirmed']}   source: {cal.get('source', '-')}")
    for i, name in enumerate(G.LANDMARKS, 1):
        p = cal["points"].get(name)
        print(f"  {i} {name:34s} {p}")
    probs = G.point_problems(cal["points"])
    print("problems:", "; ".join(probs) if probs else "none")


def cmd_show(args):
    img = cv2.imread(args.capture)
    if img is None:
        sys.exit(f"cannot read {args.capture}")
    cal = G.load_calibration(args.file)
    out = Path(args.capture).with_name(Path(args.capture).stem + "_check.png")
    cv2.imwrite(str(out), G.draw_points(img, cal["points"]))
    h, w = img.shape[:2]
    for i, name in enumerate(G.LANDMARKS, 1):
        p = cal["points"].get(name)
        if p:
            print(f"  {i} {name:34s} ({p[0]:.3f}, {p[1]:.3f})  = pixel ({p[0] * w:.0f}, {p[1] * h:.0f})")
    print("written:", out)


def cmd_set(args):
    if args.name not in G.LANDMARKS:
        sys.exit(f"unknown landmark {args.name}; one of {', '.join(G.LANDMARKS)}")
    d = _read(args.file)
    fx, fy = to_fractions(args.x, args.y, _size(args.capture))
    d.setdefault("points", {})[args.name] = [fx, fy]
    d["confirmed"] = False        # a moved point needs another look
    _write(args.file, d)
    probs = G.point_problems(G.load_calibration(args.file)["points"])
    print(f"{args.name} = ({fx}, {fy}); confirmed reset to false")
    if probs:
        print("problems:", "; ".join(probs))


def cmd_confirm(args):
    d = _read(args.file)
    probs = G.point_problems(G.load_calibration(args.file)["points"])
    if probs:
        sys.exit("not confirmed: " + "; ".join(probs))
    d["confirmed"] = True
    d["source"] = (f"confirmed {time.strftime('%Y-%m-%d')} from "
                   f"{Path(args.capture).name if args.capture else 'a capture'}")
    _write(args.file, d)
    print("confirmed:", d["source"])


def cmd_unconfirm(args):
    d = _read(args.file)
    d["confirmed"] = False
    _write(args.file, d)
    print("confirmed: false")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", default=str(G.CALIBRATION_FILE), help="calibration file")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    p = sub.add_parser("show")
    p.add_argument("capture")
    p = sub.add_parser("set")
    p.add_argument("name")
    p.add_argument("x", type=float)
    p.add_argument("y", type=float)
    p.add_argument("--capture", help="capture the pixels refer to (default size 1280x800)")
    p = sub.add_parser("confirm")
    p.add_argument("--capture")
    sub.add_parser("unconfirm")
    args = ap.parse_args(argv)
    {"list": cmd_list, "show": cmd_show, "set": cmd_set,
     "confirm": cmd_confirm, "unconfirm": cmd_unconfirm}[args.cmd](args)


if __name__ == "__main__":
    main()
