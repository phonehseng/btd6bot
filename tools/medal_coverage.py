"""Medal coverage audit: every open single-player map x mode medal on an
account, the builds that could win it, how they have done and what blocks it.

Why
---
Since the BTD6 update of 2026-12-04 the bot won 2 of 111 games: it had run
out of medals its builds can win and looped through the same last resorts.
The people and agents writing new builds (Impoppable, Apopalypse / Half
Cash, CHIMPS) need one list of what is missing; this writes it.

For each open medal:
  * the builds that fit it as the live planner sees them (runner.planner_specs,
    planner._strategy_fits / _strategy_available), a map's own build marked *;
    also a map's own build file for the mode that the planner cannot use, with
    the reason (not bot-ready, threats it does not answer on this account ...);
  * the planner's p for each (planner.win_probability, with the calibration
    rank_games uses) against the mode's bar (planner.p_threshold);
  * the live record from logs/results.jsonl: games, wins, best round and the
    usual round of death (the most common defeat round of the last 10 losses);
  * the round the damage model rated weakest in the last game of the best
    build (the lowest `margin` of the journal's round events, logs/journal and
    the loss case folders);
  * whether the build is stale (btd6bot/retry.py: lost retry.STREAK_LIMIT in a
    row on its current version) and the map/mode's bench.

Blockers, most basic first (the table is sorted by them):
  1 map-wont-open     the bot cannot open the map (bench "failed to start")
  2 no-build          no build fits the medal
  3 general-only      no map build, and no fitting build has won any mode
                      of this map
  4 map-build-loses   the map's own build has lost and never won here
  5 map-build-untried the map's own build has not been played here yet
  6 general-won-map   no map build; a fitting general build won another mode
                      of this map, but none clears this mode's bar
  7 locked            a build clears the bar, but the mode needs another
                      medal of the map first (Double HP needs Magic Only ...)
  8 playable          the best build clears the mode's bar
A locked medal with a blocker before "locked" keeps that blocker (it needs a
build either way) and says "locked" in its notes.

Usage:
    python tools/medal_coverage.py [--root PATH] [--account UID] [--out docs/medal_coverage.md]

--root: the checkout whose logs/ and data/accounts/ are read (default this
one); the strategies and code are always this checkout's, so a worktree can
audit the live bot's records against its own builds.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from btd6bot import planner as P                                   # noqa: E402
from btd6bot import account as A                                  # noqa: E402
from btd6bot import retry                                          # noqa: E402
from btd6bot.account import EXCLUDED_MODES, MODES, AccountState    # noqa: E402
from btd6bot.strategy import MODE_RULES, load_all                  # noqa: E402

BLOCKERS = ("map-wont-open", "no-build", "general-only", "map-build-loses",
            "map-build-untried", "general-won-map", "locked", "playable")
BLOCKER_TEXT = {
    "map-wont-open": "the bot cannot open the map (search finds no card)",
    "no-build": "no build fits this medal",
    "general-only": "no map build, and no fitting build has won any mode of this map",
    "map-build-loses": "the map's own build has lost here and never won",
    "map-build-untried": "the map's own build has not been played here yet",
    "general-won-map": "no map build; a fitting general build won another mode of this map, "
                       "but none clears this mode's bar",
    "locked": "a build clears the bar, but the mode waits for another medal of the map",
    "playable": "the best build clears the mode's bar",
}
LOSS_DIR = Path.home() / ".btd6bot_cache" / "losses"
RECENT_LOSSES = 10      # the usual round of death is read from this many last losses


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------

def records(rows):
    """{(map, mode, strategy): {games, wins, best, deaths}} from results rows
    (only wins and defeats; timeouts and abandoned games say nothing)."""
    out = defaultdict(lambda: {"games": 0, "wins": 0, "best": 0, "deaths": []})
    for r in rows:
        if r.get("outcome") not in ("victory", "defeat"):
            continue
        rec = out[(r.get("map"), r.get("mode"), r.get("strategy"))]
        rec["games"] += 1
        rnd = int(r.get("round") or 0)
        rec["best"] = max(rec["best"], rnd)
        if r.get("outcome") == "victory":
            rec["wins"] += 1
        elif rnd:
            rec["deaths"].append(rnd)
    return out


def usual_death(deaths):
    """The most common defeat round of the last RECENT_LOSSES losses (the
    median when no round repeats), or None."""
    last = deaths[-RECENT_LOSSES:]
    if not last:
        return None
    rnd, n = Counter(last).most_common(1)[0]
    return rnd if n > 1 else int(statistics.median(last))


def journal_files(root):
    """Every game journal: logs/journal/*.jsonl and the loss cases' copies,
    each game once (by file name), newest last."""
    found = {}
    for f in (root / "logs" / "journal").glob("*.jsonl"):
        found[f.name] = f
    for f in LOSS_DIR.glob("*/journal.jsonl") if LOSS_DIR.is_dir() else ():
        found.setdefault(f.parent.name + ".jsonl", f)
    return [found[k] for k in sorted(found)]


def weakest_rounds(root):
    """{(map, mode, strategy): (round, margin, journal name)} - in the newest
    journal of each build, the round the damage model rated lowest. Rounds
    past the mode's last round are HUD misreads and left out (Midnight
    Mansion Impoppable logged a "round 132")."""
    out = {}
    for f in journal_files(root):
        head, worst = None, None
        try:
            for line in f.read_text(encoding="utf-8").splitlines():
                e = json.loads(line)
                if e.get("ev") == "game_start":
                    head = e
                    last = int((MODE_RULES.get(e.get("mode"), {}) or {}).get("end_round") or 100)
                elif (e.get("ev") == "round" and e.get("margin") is not None and head
                      and int(e.get("rnd") or 0) <= last):
                    if worst is None or e["margin"] < worst[1]:
                        worst = (e.get("rnd"), float(e["margin"]))
        except (OSError, ValueError):
            continue
        if head and worst:
            out[(head.get("map"), head.get("mode"), head.get("strategy"))] = (*worst, f.name)
    return out


def bench_reasons(root, uid):
    """{"Map|mode": (why, ends)} for every bench on record; `ends` is None
    once it has run out (the reason file keeps the last reason, which still
    tells a map that would not open)."""
    acc_dir = root / "data" / "accounts"
    try:
        ends = json.loads((acc_dir / f"{uid}.bench.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        ends = {}
    try:
        why = json.loads((acc_dir / f"{uid}.bench_why.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        why = {}
    now = time.time()
    return {k: (str((why.get(k) or {}).get("why", "?")), ends[k] if ends.get(k, 0) > now else None)
            for k in set(ends) | set(why)}


def watch_lines(root):
    """{(map, mode): strategy} named in the CHIMPS_WATCH file."""
    out = {}
    try:
        lines = (root / "CHIMPS_WATCH").read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for raw in lines:
        parts = [p.strip() for p in raw.split("#", 1)[0].split("/")]
        if len(parts) >= 3:
            out[(parts[0], parts[1].lower())] = parts[2]
    return out


# ---------------------------------------------------------------------------
# The audit
# ---------------------------------------------------------------------------

def unusable_map_builds(strats, specs_by_id, map_name, mode):
    """[(strategy id, why)] - the map's own build files for `mode` that the
    planner does not offer."""
    out = []
    for sid, s in strats.items():
        if s.get("source") not in ("maps", "optimized") or s.get("map") != map_name:
            continue
        if mode not in (s.get("modes") or []):
            continue
        spec = specs_by_id.get(sid)
        if spec is not None and mode in spec.modes:
            continue
        reasons = s.get("bot_ready_reasons") or []
        why = "; ".join(map(str, reasons[:2])) if reasons else "the planner leaves it out on this account " \
              "(a threat it does not answer with the unlocked upgrades, or a boost it needs)"
        out.append((sid, why))
    return out


def audit(account, strats, rows, root, uid):
    """One dict per open medal (see the module docstring), unsorted."""
    from btd6bot.runner import planner_specs
    specs = planner_specs(strats, account)
    specs_by_id = {s.id: s for s in specs}
    norm = P._normalise_strategies(specs)
    calib = P._Calibration(account, norm)
    usable = {sid: s for sid, s in norm.items() if P._strategy_available(s, account)[0]}
    rec = records(rows)
    weak = weakest_rounds(root)
    benches = bench_reasons(root, uid)
    watch = watch_lines(root)
    # the stale rule as the bot at `root` applies it: its play code and the
    # modification times of its files (rows written before versions were)
    retry.STRAT_DIR, retry._files_by_id = root / "strategies", None
    check = retry.StaleCheck(strats, results=root / "logs" / "results.jsonl", folder=root / "btd6bot")
    # maps the bot failed to open and never played: every medal of theirs
    # waits for that (Scrapyardderby, found on the cards on 2026-12-04, gives
    # "No Information to Display" when searched under that name)
    played_maps = {r.get("map") for r in rows}
    wont_open = {k.split("|")[0] for k, (why, _) in benches.items()
                 if why == "failed to start" and k.split("|")[0] not in played_maps}
    out = []
    for m in P._all_maps():
        if not account.map_unlocked(m):
            continue
        cat = account.map_category(m)
        for mode in MODES:
            if mode in EXCLUDED_MODES or account.has_medal(m, mode):
                continue
            builds = []
            for s in usable.values():
                if s.achievement or not P._strategy_fits(s, m, cat, mode):
                    continue
                p, n = P.win_probability(account, s, m, mode, calib=calib)
                r = rec.get((m, mode, s.id)) or {"games": 0, "wins": 0, "best": 0, "deaths": []}
                builds.append({"id": s.id, "own": P.is_own_map_build(s, m), "p": p, "n": n, **r,
                               "usual": usual_death(r["deaths"]), "weak": weak.get((m, mode, s.id))})
            builds.sort(key=lambda b: (b["own"], b["p"], b["wins"], b["best"]), reverse=True)
            stale = check.stale((m, mode, b["id"]) for b in builds)
            for b in builds:
                b["stale"] = stale.get((m, mode, b["id"]))
            mm = [r for (rm, rmode, _), r in rec.items() if rm == m and rmode == mode]
            games = sum(r["games"] for r in mm)
            wins = sum(r["wins"] for r in mm)
            bar = P.p_threshold(mode)
            best_p = max((b["p"] for b in builds), default=0.0)
            own = [b for b in builds if b["own"]]
            bench = benches.get(f"{m}|{mode}")
            locked = not account.mode_unlocked(m, mode)
            if m in wont_open:
                blocker = "map-wont-open"
            elif not builds:
                blocker = "no-build"
            elif best_p >= bar:
                blocker = "locked" if locked else "playable"
            elif not own:
                won_map = any(r["wins"] for (rm, _, sid), r in rec.items()
                              if rm == m and sid in {b["id"] for b in builds})
                blocker = "general-won-map" if won_map else "general-only"
            elif not any(b["games"] for b in own):
                blocker = "map-build-untried"
            else:
                blocker = "map-build-loses"     # an open medal: nothing has won it
            out.append({
                "map": m, "mode": mode, "category": cat, "ease": P.CATEGORY_EASE.get(cat, 0),
                "locked": locked, "requires": MODES[mode].requires,
                "blocker": blocker, "bar": bar, "best_p": best_p, "builds": builds,
                "games": games, "wins": wins, "bench": bench, "watch": watch.get((m, mode)),
                "one_life": bool(MODE_RULES.get(mode, {}).get("one_life")),
                "unusable": unusable_map_builds(strats, specs_by_id, m, mode),
            })
    return out


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------

def _build_cell(b):
    star = "*" if b["own"] else ""
    rec = f"{b['wins']}-{b['games'] - b['wins']}" if b["games"] else "unplayed"
    extra = []
    if b["games"]:
        extra.append(f"best r{b['best']}")
        if b["usual"]:
            extra.append(f"dies r{b['usual']}")
    if b["weak"]:
        extra.append(f"model weakest r{b['weak'][0]} ({b['weak'][1]:.2f})")
    if b["stale"]:
        extra.append(f"STALE {b['stale']}x")
    return f"{b['id']}{star} p={b['p']:.2f} {rec}" + (f" ({', '.join(extra)})" if extra else "")


def markdown(rows, account_id, level, stamp):
    """The report: a summary by blocker, the medals with no credible build,
    then every open medal sorted by blocker, map category and map."""
    rows = sorted(rows, key=lambda r: (BLOCKERS.index(r["blocker"]), r["ease"], r["map"], r["mode"]))
    by = Counter(r["blocker"] for r in rows)
    no_credible = [r for r in rows if r["blocker"] in ("map-wont-open", "no-build", "general-only")]
    stale = sum(1 for r in rows for b in r["builds"] if b["stale"])
    out = [
        "# Medal coverage",
        "",
        f"Written by `tools/medal_coverage.py` on {stamp} for account {account_id} (level {level}). "
        "Regenerate it rather than editing it by hand.",
        "",
        f"**{len(rows)} open single-player medals.** {len(no_credible)} have no credible build "
        "(the map does not open, no build fits, or only general builds that never won the medal). "
        f"{stale} (map, mode, build) combinations are stale: lost {retry.STREAK_LIMIT}+ in a row on "
        "their current build and play code, so the bot will not play them again until one changes "
        "(btd6bot/retry.py).",
        "",
        "| Blocker | Medals | Meaning |",
        "|---|---:|---|",
    ]
    out += [f"| {b} | {by.get(b, 0)} | {BLOCKER_TEXT[b]} |" for b in BLOCKERS]
    out += ["", "How to read a build: `id*` is the map's own build; `p` the planner's win chance "
            "against the mode's bar; `W-L` the record on this map/mode (logs/results.jsonl); "
            "`dies rN` the usual round of death of the last 10 losses; `model weakest rN (m)` the "
            "round the damage model rated lowest in the build's last game here, with its margin "
            "(under 1 = the model expected a leak); `STALE n` lost n in a row unchanged.", ""]
    modes = [m for m in MODES if any(r["mode"] == m for r in rows)]
    out += ["## Open medals by mode and blocker", "",
            "| Mode | " + " | ".join(BLOCKERS) + " | total |",
            "|---|" + "---:|" * (len(BLOCKERS) + 1)]
    for mode in modes:
        c = Counter(r["blocker"] for r in rows if r["mode"] == mode)
        out.append(f"| {mode} | " + " | ".join(str(c.get(b, 0) or "") for b in BLOCKERS)
                   + f" | {sum(c.values())} |")
    out.append("")
    for title, kinds in (("Needs a map build (no build fits, or only general builds that never "
                          "won this map)", ("no-build", "general-only")),
                         ("The map's own build loses (fix the build)", ("map-build-loses",))):
        by_mode = defaultdict(list)
        for r in rows:
            if r["blocker"] in kinds:
                by_mode[r["mode"]].append(r["map"] + (" (locked)" if r["locked"] else ""))
        if by_mode:
            out += [f"## {title}", "", "| Mode | Maps |", "|---|---|"]
            out += [f"| {mode} | {', '.join(sorted(maps))} |" for mode, maps in sorted(by_mode.items())]
            out.append("")
    wont = sorted({r["map"] for r in rows if r["blocker"] == "map-wont-open"})
    if wont:
        out += ["## Maps the bot cannot open", "",
                f"{', '.join(wont)}: every open medal of these maps waits for the map to open. "
                "The search box is typed the name the map-select sweep read off the card, and "
                "the game's search finds nothing under it (bot.log: \"open_map: no search result "
                "matching\", the results panel reading \"No Information to Display\").", ""]
    out += ["## Every open medal", "",
            "| Blocker | Map | Cat | Mode | Bar | Record (all builds) | Builds (best first, top 3) | Notes |",
            "|---|---|---|---|---:|---|---|---|"]
    for r in rows:
        notes = []
        if r["locked"]:
            notes.append(f"locked: needs {r['requires']}")
        if r["one_life"]:
            notes.append("one life")
        if r["bench"] and r["bench"][1]:
            notes.append(f"benched ({r['bench'][0]}) until "
                         f"{time.strftime('%m-%d %H:%M', time.localtime(r['bench'][1]))}")
        elif r["blocker"] == "map-wont-open":
            notes.append("last bench: failed to start")
        if r["watch"]:
            notes.append(f"CHIMPS_WATCH: {r['watch']}")
        if r["mode"] == "chimps" and r["blocker"] != "playable":
            notes.append("CHIMPS is never a last resort: only over its bar or via CHIMPS_WATCH")
        for sid, why in r["unusable"][:2]:
            notes.append(f"{sid} not offered: {why if len(why) <= 90 else why[:87] + '...'}")
        if len(r["builds"]) > 3:
            notes.append(f"{len(r['builds']) - 3} more builds fit")
        record = f"{r['wins']}-{r['games'] - r['wins']}" if r["games"] else "unplayed"
        builds = "<br>".join(_build_cell(b) for b in r["builds"][:3]) or "-"
        out.append(f"| {r['blocker']} | {r['map']} | {r['category'][:3]} | {r['mode']} | {r['bar']:.2f} "
                   f"| {record} | {builds} | {'; '.join(notes)} |")
    out.append("")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", type=Path, default=ROOT,
                    help="checkout whose logs/ and data/accounts/ are read (default: this one)")
    ap.add_argument("--account", help="account id (default: data/current_account.txt under --root)")
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "medal_coverage.md")
    ap.add_argument("--json", action="store_true", help="print the rows as JSON instead")
    a = ap.parse_args(argv)
    root = a.root.resolve()
    uid = a.account or (root / "data" / "current_account.txt").read_text(encoding="utf-8").strip()
    # maps the live bot found on the map-select cards (account.register_map)
    A.DISCOVERED_MAPS_FILE = root / "data" / "maps_discovered.json"
    A._load_discovered_maps()
    account = AccountState.load(str(root / "data" / "accounts" / f"{uid}.json"))
    strats = load_all()
    rows = audit(account, strats, retry.read_results(root / "logs" / "results.jsonl"), root, uid)
    if a.json:
        print(json.dumps(rows, indent=1, default=str))
        return 0
    text = markdown(rows, uid, account.player_level, time.strftime("%Y-%m-%d %H:%M"))
    a.out.write_text(text, encoding="utf-8")
    by = Counter(r["blocker"] for r in rows)
    print(f"{len(rows)} open medals -> {a.out}: " + ", ".join(f"{b} {by[b]}" for b in BLOCKERS if by[b]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
