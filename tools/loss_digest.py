"""Patterns across the recent loss cases: which causes lose games, on which maps.

Reads every case folder under ~/.btd6bot_cache/losses that has a journal.jsonl
(btd6bot/losses.py), ranks its likely causes the way the automatic loss report
does (btd6bot/lossreport.py) and counts them:

  * losses by top cause, and by top cause per mode
  * per map: how many losses, the causes they share (a repeated cause on one
    map is the pattern worth a fix first)
  * how the model's rating of the lost round compared with the game
    (rated holding and leaked, rated weak, ...)
  * the cases still "status: new" with their top cause

Run: python tools/loss_digest.py [--since 48h|7d|all] [--mode chimps] [--map Ascent]
                                 [--status new] [--min-score 0.5] [--json] [--dir DIR]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from btd6bot import lossreport as LR   # noqa: E402
from btd6bot import trace as DT        # noqa: E402

LOSS_DIR = Path.home() / ".btd6bot_cache" / "losses"
MIN_SCORE = 0.5    # a cause under this score is "unclear" in the counts


def parse_since(text):
    """Seconds for 48h / 7d, None for "all"."""
    if text == "all":
        return None
    m = re.fullmatch(r"(\d+)([hd])", text.strip())
    if not m:
        raise SystemExit(f"bad --since {text!r}: use 48h, 7d or all")
    return int(m.group(1)) * (3600 if m.group(2) == "h" else 86400)


def case_summary(folder):
    """One case as a dict (name, map, mode, round, status, causes, the lost
    round's model verdict), or None when it has no journal."""
    case = LR.load_case(folder)
    if not case["events"]:
        return None
    start, end, death = LR.game_facts(case["events"])
    rounds, causes = LR.analyse(case)
    row = next((r for r in rounds if r["rnd"] == death), {})
    rows = DT.mvg_rows(case["events"])
    lost_row = next((m for m in rows if m.get("rnd") == death), None)
    return {"case": case["folder"].name, "map": start.get("map"), "mode": start.get("mode"),
            "strategy": start.get("strategy"), "round": death, "status": case["status"],
            "causes": [(c["key"], c["score"]) for c in causes],
            "top": causes[0]["key"] if causes and causes[0]["score"] >= MIN_SCORE else "unclear",
            "top_score": causes[0]["score"] if causes else 0.0,
            "margin": row.get("margin"), "verdict": (lost_row or {}).get("v"),
            "kept": row.get("kept"), "journal_cause": ((case["events"] and next(
                (e.get("cause") or {} for e in reversed(case["events"]) if e.get("ev") == "game_end"), {})) or {}).get("category")}


def load(folder_dir, since=None, mode=None, map_name=None, status=None, now=None):
    """Summaries of the cases that pass the filters, oldest first."""
    now = now or time.time()
    out = []
    for f in sorted(Path(folder_dir).glob("*_*")):
        report = f / "report.md"
        try:
            if since is not None and now - report.stat().st_mtime > since:
                continue
        except OSError:
            continue
        s = case_summary(f)
        if s is None:
            continue
        if mode and s["mode"] != mode or map_name and (s["map"] or "").lower() != map_name.lower():
            continue
        if status and s["status"] != status:
            continue
        out.append(s)
    return out


def digest(cases, min_score=MIN_SCORE):
    """The counts over a list of case summaries."""
    top = Counter(c["top"] for c in cases)
    by_mode = defaultdict(Counter)
    by_map = defaultdict(list)
    verdicts = Counter()
    secondary = Counter()
    for c in cases:
        by_mode[c["mode"]][c["top"]] += 1
        by_map[(c["map"], c["mode"])].append(c)
        verdicts[c["verdict"] or "unrated"] += 1
        secondary.update(k for k, s in c["causes"][1:] if s >= min_score)
    maps = []
    for (name, mode), cs in sorted(by_map.items(), key=lambda kv: -len(kv[1])):
        causes = Counter(c["top"] for c in cs)
        maps.append({"map": name, "mode": mode, "losses": len(cs), "causes": dict(causes),
                     "repeated": [k for k, n in causes.items() if n >= 2 and k != "unclear"],
                     "rounds": [c["round"] for c in cs]})
    return {"cases": len(cases), "top": dict(top.most_common()), "by_mode": {m: dict(c) for m, c in by_mode.items()},
            "also": dict(secondary.most_common()), "maps": maps, "lost_round_verdict": dict(verdicts),
            "status": dict(Counter(c["status"] or "?" for c in cases)),
            "open": [{"case": c["case"], "top": c["top"], "score": c["top_score"], "round": c["round"]}
                     for c in cases if c["status"] in ("new", None)]}


def render(d):
    """The digest as text."""
    out = [f"{d['cases']} loss cases with a journal; status: "
           + ", ".join(f"{k} {v}" for k, v in sorted(d["status"].items())), "", "Top cause (score >= "
           f"{MIN_SCORE}):"]
    out += [f"  {n:4d}  {k}" for k, n in d["top"].items()]
    if d["also"]:
        out += ["", "Also present (second-ranked and below):"] + [f"  {n:4d}  {k}" for k, n in d["also"].items()]
    out += ["", "By mode:"]
    for m, c in sorted(d["by_mode"].items(), key=lambda kv: str(kv[0])):
        out.append(f"  {m}: " + ", ".join(f"{k} {n}" for k, n in sorted(c.items(), key=lambda kv: -kv[1])))
    out += ["", "The lost round, rated by the model: " + ", ".join(f"{k} {v}" for k, v in d["lost_round_verdict"].items()),
            "", "Maps with most losses (a cause repeated on one map is marked *):"]
    for m in d["maps"][:15]:
        out.append(f"  {m['losses']:3d}  {m['map']} {m['mode']}: "
                   + ", ".join(f"{k}{'*' if k in m['repeated'] else ''} {n}" for k, n in m["causes"].items())
                   + f"  (rounds {m['rounds']})")
    if d["open"]:
        out += ["", "Cases still new:"]
        out += [f"  {o['case']}: {o['top']} ({o['score']:.2f}), round {o['round']}" for o in d["open"][-15:]]
    return "\n".join(out)


def main(argv=None, loss_dir=LOSS_DIR):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--since", default="48h")
    ap.add_argument("--mode")
    ap.add_argument("--map", dest="map_name")
    ap.add_argument("--status")
    ap.add_argument("--min-score", type=float, default=MIN_SCORE)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--dir", default=None, help="the losses folder (default ~/.btd6bot_cache/losses)")
    args = ap.parse_args(argv)
    cases = load(args.dir or loss_dir, parse_since(args.since), args.mode, args.map_name, args.status)
    d = digest(cases, args.min_score)
    print(json.dumps(d, indent=1) if args.json else render(d))
    return d


if __name__ == "__main__":
    main()
