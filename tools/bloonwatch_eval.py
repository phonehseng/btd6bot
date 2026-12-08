"""Score the bloon watch on labelled stretches of stored recordings, offline.

Why
---
Backlog 117: the watch read the game's lane-marker chevrons as bloons at the
route's ends, which held Play 20-26 s per round on maps that show them
(Match._hold_for_clear). Any change to the watch has to show two numbers on
real frames, not synthetic ones:

  * false looks: looks that read a depth > 0 while the labels say the track is
    empty (what costs the time), and the hold they would cause: seconds from
    the Play button lighting up until CLEAR_LOOKS looks in a row read nothing,
    capped at CLEAR_HOLD_MAX_S like the bot;
  * kept looks: looks that read a depth > 0 while the labels say real bloons
    are on the route (recall: a watch that loses these presses Play with
    bloons still on the track).

The labels are tests/fixtures/bloonwatch_labels.json, written by looking at
the recordings' frames (tools/bloonwatch_replay.py --save draws the blobs):

    {"cases": [{"case": "<folder in ~/.btd6bot_cache/losses>",
                "empty": [t0, t1],        # seconds of the empty map to learn
                "span": [t0, t1],         # seconds to replay
                "intervals": [{"from": t, "to": t, "state": "play_idle",
                               "truth": "empty" | "bloons", "note": "..."}]}]}

"state" is the Play button's state the interval is about (labels only count
looks of that state). Usage:

    python tools/bloonwatch_eval.py [--labels FILE] [--case SUBSTRING] [--step 0.4]

Prints one row per case for the old reading (lane-marker learning off) and
the new one (on). Nothing here touches the game.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from btd6bot.match_support import CLEAR_HOLD_MAX_S, CLEAR_LOOKS  # noqa: E402
import bloonwatch_replay as R  # noqa: E402

LABELS = ROOT / "tests" / "fixtures" / "bloonwatch_labels.json"
CACHE = Path.home() / ".btd6bot_cache" / "losses"


def hold_seconds(looks):
    """Seconds the bot would hold Play in each idle stretch of `looks`
    ({"t", "state", "depth"}): from the stretch's first look until
    CLEAR_LOOKS looks in a row read nothing, at most CLEAR_HOLD_MAX_S (a stretch
    that ends first counts up to its end). [(start, seconds)]."""
    holds, start, quiet, last_t, open_ = [], None, 0, None, False
    for look in looks:
        if look["state"] != "play_idle":
            if open_:
                holds.append((start, min(last_t - start, CLEAR_HOLD_MAX_S)))
            start, open_ = None, False
            continue
        if start is None:
            start, quiet, open_ = look["t"], 0, True
        last_t = look["t"]
        if not open_:
            continue
        if look["depth"] is not None:
            quiet = 0 if look["depth"] else quiet + 1
        if quiet >= CLEAR_LOOKS or look["t"] - start > CLEAR_HOLD_MAX_S:
            holds.append((start, min(look["t"] - start, CLEAR_HOLD_MAX_S)))
            open_ = False
    if open_:
        holds.append((start, min(last_t - start, CLEAR_HOLD_MAX_S)))
    return holds


def score(case, static_mask, step):
    """{"false", "empty", "kept", "bloons", "hold_s", "holds"} of one labelled case."""
    folder = CACHE / case["case"]
    looks = R.replay_looks(folder, case["empty"], case["span"][0], case["span"][1], step, static_mask)
    out = {"false": 0, "empty": 0, "kept": 0, "bloons": 0}
    for look in looks:
        for iv in case["intervals"]:
            if iv["from"] <= look["t"] <= iv["to"] and look["state"] == iv.get("state", "play_idle"):
                seen = bool(look["depth"])
                if iv["truth"] == "empty":
                    out["empty"] += 1
                    out["false"] += seen
                else:
                    out["bloons"] += 1
                    out["kept"] += seen
    # holds: from the first labelled-empty Play-lit stretch on (the looks
    # before it are the empty map being learned)
    first = min((iv["from"] for iv in case["intervals"] if iv["truth"] == "empty"), default=0)
    holds = hold_seconds([look for look in looks if look["t"] >= first])
    out["holds"] = len(holds)
    out["hold_s"] = round(sum(s for _, s in holds), 1)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--labels", default=str(LABELS))
    ap.add_argument("--case", default="", help="only cases whose folder name contains this")
    ap.add_argument("--step", type=float, default=0.4, help="seconds between looks")
    args = ap.parse_args()
    cases = [c for c in json.loads(Path(args.labels).read_text(encoding="utf-8"))["cases"] if args.case in c["case"]]
    total = {False: {}, True: {}}
    print(f"{'case':44s} {'':3s} {'false/empty':>12s} {'kept/bloons':>12s} {'holds':>6s} {'hold s':>7s}")
    for case in cases:
        if not (CACHE / case["case"] / "last_minutes.mp4").exists():
            print(f"{case['case']:44s} (recording not in the cache)")
            continue
        for mask in (False, True):
            r = score(case, mask, args.step)
            for k, v in r.items():
                total[mask][k] = total[mask].get(k, 0) + v
            print(f"{case['case'][:44]:44s} {'new' if mask else 'old':3s} {r['false']:>5d}/{r['empty']:<6d} "
                  f"{r['kept']:>5d}/{r['bloons']:<6d} {r['holds']:>6d} {r['hold_s']:>7.1f}")
    for mask in (False, True):
        r = total[mask]
        if r:
            print(f"{'TOTAL':44s} {'new' if mask else 'old':3s} {r['false']:>5d}/{r['empty']:<6d} "
                  f"{r['kept']:>5d}/{r['bloons']:<6d} {r['holds']:>6d} {r['hold_s']:>7.1f}")


if __name__ == "__main__":
    main()
