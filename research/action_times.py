"""How long do the bot's purchases take, from its own log (research).

bot.log carries a timestamp on every "game: placed ..." and
"game: upgraded ..." line. Two such lines in a row that belong to the same
burst of purchases (the bot had the cash and nothing else was waited for)
are separated by exactly the time one purchase takes. A gap that is long
because the bot was saving up for the next tier is not a purchase time, so
only gaps under CAP seconds are kept, and the distribution - not the mean -
is reported.

  same tower, next tier  : a chained upgrade (panel may stay open)
  different tower        : select + read + click + verdict + close
  upgrade -> placement   : the pick-up, probe, click and proof of a tower

    python research/action_times.py [--logs DIR] [--cap 8]
"""
import argparse
import glob
import re
import statistics
from datetime import datetime
from pathlib import Path

LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3}) I game: (placed|upgraded) (\S+)")


def parse(path):
    for line in Path(path).read_text(encoding="utf-8", errors="ignore").splitlines():
        m = LINE.match(line)
        if m:
            yield datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S,%f"), m.group(2), m.group(3)


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * (len(xs) - 1)))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs", type=Path, default=Path(__file__).resolve().parents[4] / "logs")
    ap.add_argument("--cap", type=float, default=8.0)
    a = ap.parse_args()
    gaps = {"chained upgrade (same tower)": [], "upgrade of another tower": [], "placement after a purchase": []}
    n = 0
    for f in sorted(glob.glob(str(a.logs / "bot.log*"))):
        prev = None
        for t, kind, tid in parse(f):
            n += 1
            if prev is not None:
                dt = (t - prev[0]).total_seconds()
                if 0 < dt <= a.cap:
                    if kind == "placed":
                        gaps["placement after a purchase"].append(dt)
                    elif tid == prev[2]:
                        gaps["chained upgrade (same tower)"].append(dt)
                    else:
                        gaps["upgrade of another tower"].append(dt)
            prev = (t, kind, tid)
    print(n, "purchase lines;", "gaps under", a.cap, "s")
    for k, v in gaps.items():
        if v:
            print(f"{k:<32} n={len(v):5d}  p10 {pct(v, .1):.2f}  median {statistics.median(v):.2f}  "
                  f"p90 {pct(v, .9):.2f} s")


if __name__ == "__main__":
    main()
