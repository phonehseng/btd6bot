"""Replay the last N recorded games through the pick policy.

Run: python tools/simulate_pick_policy.py [--last 200] [--results PATH] [--log-dir DIR]
     [--no-alternatives] [--account PATH]

Why
---
btd6bot/pick_policy.py decides which one-life retries are played and what
the bot picks instead. This tool asks, of the games that were really
played, how many it would have refused - and how many of those were won.
It reads logs/results.jsonl, the bot logs (to tell a CHIMPS_WATCH game from
a planner game) and the git history of the strategy files; it never touches
the game, the bot or the live files.

How a game is judged
--------------------
For every one-life game (CHIMPS, Impoppable) in the window, in order:

* The build it was played on is the strategy file as it stood on main when
  the game started (the newest first-parent commit of the file before the
  game began; "landed on main" is when the live bot could run it). Results
  rows from before 2026-12-06 carry no version hash, so the tool uses the
  file's git blob hash as the version of every row, old or new.
* The rows before it are the history the judge sees (pick_policy.RetryJudge
  on the real records; ratings are the live replay, retry.rate_round, with
  today's damage model, so both versions of a build are rated by one model).
* A CHIMPS_WATCH game (read from "NEXT: [OWNER] ... CHIMPS_WATCH" lines in
  logs/bot.log*) is judged as the watch judges it (line edited, no free
  second try); any other one-life game as the planner path does (one free
  second try on an unchanged build, nothing after).
* A game the judge refuses is "avoided". Each game is judged against what
  really happened before it, not against a history changed by the games the
  policy would have skipped (so a chain of refusals is counted once per
  game, not once per decision).

What it cannot tell
-------------------
What the bot would have played in the freed minutes depends on the account
and the benches of that moment, which the logs do not hold. The report
therefore prices them at the current planner ranking (medals per hour of
the best games now, rank_games on the live account) as an estimate, and
lists what the idle fallback would pick now.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from btd6bot import pick_policy as PP  # noqa: E402
from btd6bot import retry  # noqa: E402

ONE_LIFE = ("chimps", "impoppable")
NEXT_RE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ \w runner: NEXT: \[(\w+)\] (.+?) / (\w+) with (\S+?):")
IDLE_RE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ \w runner: planner has nothing to play - waiting (\d+) min")


def git(*args: str) -> str:
    out = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, encoding="utf-8")
    return out.stdout if out.returncode == 0 else ""


class History:
    """The strategy files as they stood on main at any time (first-parent
    commits of each file), as raw YAML dicts."""

    def __init__(self):
        self._files = retry._strategy_files()
        self._commits: dict[str, list[tuple[int, str]]] = {}
        self._yaml: dict[tuple[str, str], dict | None] = {}
        self._blobs: dict[tuple[str, str], str | None] = {}

    def _path(self, sid: str) -> str | None:
        files = self._files.get(sid)
        return str(files[0].relative_to(ROOT)).replace("\\", "/") if files else None

    def at(self, sid: str, ts: float) -> tuple[str | None, dict | None]:
        """(blob hash, raw YAML) of build `sid` as it stood at time `ts`."""
        path = self._path(sid)
        if path is None:
            return None, None
        if sid not in self._commits:
            lines = git("log", "--first-parent", "--format=%ct %H", "--", path).splitlines()
            self._commits[sid] = sorted((int(a), b) for a, b in (l.split() for l in lines if l.strip()))
        pick = None
        for ct, sha in self._commits[sid]:
            if ct <= ts:
                pick = sha
        if pick is None:
            return None, None
        key = (pick, path)
        if key not in self._yaml:
            text = git("show", f"{pick}:{path}")
            try:
                self._yaml[key] = yaml.safe_load(text) if text else None
            except yaml.YAMLError:
                self._yaml[key] = None
        if key not in self._blobs:
            self._blobs[key] = git("rev-parse", f"{pick}:{path}").strip()[:12] or None
        return self._blobs[key], self._yaml[key]


def watch_games(log_dir: Path) -> list[tuple[float, str, str, str]]:
    """[(time, map, mode, strategy)] of the NEXT lines that came from CHIMPS_WATCH."""
    out = []
    for f in sorted(log_dir.glob("bot.log*")):
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for line in text.splitlines():
            m = NEXT_RE.match(line)
            if m and m.group(2) == "OWNER" and "CHIMPS_WATCH" in line:
                t = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
                out.append((t, m.group(3), m.group(4), m.group(5)))
    return sorted(out)


def idle_naps(log_dir: Path, since: float) -> list[tuple[float, int]]:
    out = []
    for f in sorted(log_dir.glob("bot.log*")):
        for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = IDLE_RE.match(line)
            if m:
                t = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
                if t >= since:
                    out.append((t, int(m.group(2))))
    return sorted(set(out))


def is_watch(row: dict, watches: list, pad: float = 900.0) -> bool:
    """Was this game picked by the CHIMPS_WATCH: a watch NEXT line for its
    map and mode shortly before it started."""
    start = float(row["t"]) - float(row.get("minutes") or 0) * 60
    return any(w[1] == row["map"] and w[2] == row["mode"] and start - pad <= w[0] <= start + 120
               for w in watches)


def simulate(rows: list[dict], window: list[dict], watches: list, account) -> list[dict]:
    """The judge's verdict for every one-life game of `window`."""
    hist = History()
    out = []
    # every one-life row with the blob hash of its build as its version, once
    versioned = []
    for r in rows:
        r2 = dict(r)
        b, _ = (hist.at(r["strategy"], float(r["t"]) - float(r.get("minutes") or 0) * 60)
                if r["mode"] in ONE_LIFE else (None, None))
        r2["version"] = f"{b}.sim" if b else None
        versioned.append(r2)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for n, row in enumerate(window):
            if row["mode"] not in ONE_LIFE:
                continue
            sid = row["strategy"]
            start = float(row["t"]) - float(row.get("minutes") or 0) * 60
            blob_now, strat_now = hist.at(sid, start)
            if strat_now is None:
                out.append({"row": row, "code": "no-file", "reason": "strategy file not in git history",
                            "allow": True, "watch": False})
                continue
            # the history the judge sees: every counted row before this game, versioned by blob hash
            before = []
            for r in rows:
                if float(r["t"]) - float(r.get("minutes") or 0) * 60 >= start - 1:
                    break
                r2 = dict(r)
                b, _ = hist.at(r["strategy"], float(r["t"]) - float(r.get("minutes") or 0) * 60) \
                    if r["mode"] in ONE_LIFE else (None, None)
                r2["version"] = f"{b}.sim" if b else None
                before.append(r2)
            then = next((r for r in reversed(before) if (r["map"], r["mode"], r["strategy"]) ==
                         (row["map"], row["mode"], sid) and retry.counts(r)), None)
            store = PP.SnapshotStore(tmp / f"snaps{n}")
            if then is not None and then.get("version"):
                _, strat_then = hist.at(sid, float(then["t"]) - float(then.get("minutes") or 0) * 60)
                if strat_then is not None:
                    store.folder.mkdir(parents=True, exist_ok=True)
                    (store.folder / f"{retry.version_parts(then['version'])[0]}.json").write_text(
                        json.dumps(strat_then, default=str), encoding="utf-8")
            strat_now = dict(strat_now)
            strat_now.setdefault("id", sid)
            strats = {sid: strat_now}
            version_of = lambda s, b=blob_now: f"{b}.sim"           # noqa: E731
            death = retry.DeathRoundCheck(strats, version_of, account, rows=before,
                                          path=tmp / f"death{n}.json")
            judge = PP.RetryJudge(strats, before, version_of, death, store, account, now=start)
            watch = is_watch(row, watches)
            v = judge.judge(row["map"], row["mode"], sid, line_changed=watch, allow_unchanged_once=not watch)
            out.append({"row": row, "code": v.code, "reason": v.reason, "allow": v.allow, "watch": watch,
                        "round_then": v.rating_then, "round_now": v.rating_now})
    return out


def report(results: list[dict], window: list[dict], naps: list, alternatives: list[str]) -> None:
    total_min = sum(float(r.get("minutes") or 0) for r in window)
    one = [x for x in results]
    avoided = [x for x in one if not x["allow"]]
    wins_lost = [x for x in avoided if x["row"]["outcome"] == "victory"]
    wasted = sum(float(x["row"].get("minutes") or 0) for x in avoided)
    print(f"Window: {len(window)} games, {total_min / 60:.1f} h played "
          f"({time.strftime('%m-%d %H:%M', time.localtime(window[0]['t']))} to "
          f"{time.strftime('%m-%d %H:%M', time.localtime(window[-1]['t']))}).")
    print(f"One-life games (CHIMPS, Impoppable): {len(one)}; wins among them: "
          f"{sum(x['row']['outcome'] == 'victory' for x in one)}.")
    print(f"Refused by the policy: {len(avoided)} ({sum(x['watch'] for x in avoided)} CHIMPS_WATCH picks); "
          f"{wasted:.0f} min = {wasted / 60:.1f} h freed ({100 * wasted / total_min:.0f}% of the window).")
    print(f"Wins that would have been refused: {len(wins_lost)}"
          + ("".join(f"\n   {x['row']['map']} {x['row']['mode']} ({x['code']}: {x['reason']})" for x in wins_lost)))
    print("\nBy verdict:")
    for code, n in Counter(x["code"] for x in one).most_common():
        mins = sum(float(x["row"].get("minutes") or 0) for x in one if x["code"] == code)
        print(f"  {code:18s} {n:3d} games {mins:6.0f} min")
    by_map = defaultdict(list)
    for x in avoided:
        by_map[(x["row"]["map"], x["row"]["mode"])].append(x)
    print("\nRefused attempts by map (the repeated deaths):")
    for (m, mode), xs in sorted(by_map.items(), key=lambda kv: -len(kv[1])):
        rounds = ",".join(str(x["row"].get("round")) for x in xs)
        print(f"  {m} {mode}: {len(xs)} refused (rounds {rounds}; {Counter(x['code'] for x in xs).most_common(2)})")
    allowed_losses = [x for x in one if x["allow"] and x["row"]["outcome"] != "victory"]
    print(f"\nAllowed one-life games that still lost: {len(allowed_losses)} "
          f"({sum(float(x['row'].get('minutes') or 0) for x in allowed_losses):.0f} min)")
    print("\nThe 12 longest refused games:")
    for x in sorted(avoided, key=lambda x: -float(x["row"].get("minutes") or 0))[:12]:
        r = x["row"]
        print(f"  {time.strftime('%m-%d %H:%M', time.localtime(r['t']))} {r['map']} {r['mode']} "
              f"r{r.get('round')} {r.get('minutes')} min [{x['code']}] {x['reason']}")
    print(f"\nIdle naps in the window: {len(naps)} ({sum(m for _, m in naps)} min).")
    if alternatives:
        print("\nWhat the freed minutes would buy (current planner ranking, medals per hour):")
        for line in alternatives:
            print("  " + line)


def subset_line(results: list[dict], since: float, label: str) -> None:
    """The headline numbers for the games started at or after `since` (the
    stretch the owner's report describes: 2026-12-06 04:00 on)."""
    sub = [x for x in results if float(x["row"]["t"]) - float(x["row"].get("minutes") or 0) * 60 >= since]
    chimps = [x for x in sub if x["row"]["mode"] == "chimps"]
    ref_c = [x for x in chimps if not x["allow"]]
    ref = [x for x in sub if not x["allow"]]
    mins = lambda xs: sum(float(x["row"].get("minutes") or 0) for x in xs)    # noqa: E731
    wins = lambda xs: sum(x["row"]["outcome"] == "victory" for x in xs)       # noqa: E731
    print(f"\n{label}: {len(sub)} one-life games ({wins(sub)} won, {mins(sub):.0f} min); "
          f"CHIMPS {len(chimps)} games ({wins(chimps)} won, {mins(chimps):.0f} min).")
    print(f"  refused: {len(ref)} one-life ({mins(ref):.0f} min, {wins(ref)} of them won), "
          f"of which CHIMPS {len(ref_c)} ({mins(ref_c):.0f} min, {wins(ref_c)} won); "
          f"left: {len(sub) - len(ref)} games, {mins(sub) - mins(ref):.0f} min, {wins(sub) - wins(ref)} won.")


def alternatives_now(freed_hours: float, account_path: str | None) -> list[str]:
    """The best games by medals per hour on the live account now, and the
    medals the freed hours are worth at the average of the top five."""
    from btd6bot import runner as R
    from btd6bot.account import AccountState
    from btd6bot.planner import rank_games
    from btd6bot.strategy import load_all
    account = AccountState.load(account_path or R.current_path())
    specs = R.planner_specs(load_all(), account)
    _, _, cands = rank_games(account, specs, below_bar=True, struck_too=True)
    ranked = sorted((c for c in cands if c.mode != "chimps"), key=lambda c: -c.mph)
    lines = PP.top_lines(ranked, 8)
    top = [c.mph for c in ranked[:5]]
    if top:
        avg = sum(top) / len(top)
        lines.append(f"freed {freed_hours:.1f} h x {avg:.2f} medals/h (mean of the top five) = "
                     f"{freed_hours * avg:.1f} expected medals")
    pool = [c for c in cands]
    choice = PP.choose_fallback(pool, unstartable=lambda c: False, fresh_since_loss=lambda c: True,
                                one_life_ok=lambda c: PP.Verdict(False, "unchanged", "assumed unchanged"))
    lines.append(f"idle fallback with every one-life game stopped: {choice.kind} - {choice.reason}")
    return lines


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--last", type=int, default=200)
    ap.add_argument("--results", default=str(ROOT / "logs" / "results.jsonl"))
    ap.add_argument("--log-dir", default=str(ROOT / "logs"))
    ap.add_argument("--account", default=None)
    ap.add_argument("--since", default="2026-12-06 04:00",
                    help="also summarise the games started from this local time on")
    ap.add_argument("--no-alternatives", action="store_true")
    args = ap.parse_args()
    rows = retry.read_results(args.results)
    window = rows[-args.last:]
    from btd6bot import runner as R
    from btd6bot.account import AccountState
    account = AccountState.load(args.account or R.current_path())
    watches = watch_games(Path(args.log_dir))
    results = simulate(rows, window, watches, account)
    avoided_h = sum(float(x["row"].get("minutes") or 0) for x in results if not x["allow"]) / 60
    naps = idle_naps(Path(args.log_dir), float(window[0]["t"]))
    alts = [] if args.no_alternatives else alternatives_now(avoided_h, args.account)
    report(results, window, naps, alts)
    since = time.mktime(time.strptime(args.since, "%Y-%m-%d %H:%M"))
    subset_line(results, since, f"Since {args.since}")


if __name__ == "__main__":
    main()
