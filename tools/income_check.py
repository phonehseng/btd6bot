"""Measure the income multiplier live games really had, from the game journals.

The build optimizer and the replay (optimize_builds.economy) plan a round's
income as data/rounds.json "cash" (pops plus end-of-round bonus) times the
mode's multiplier: Half Cash 0.5, and Double Cash x2 where it pays
(boosts.double_cash_applies). This tool checks that against the cash the
journals logged.

For every pair of consecutive "round" events of a game, the round paid

    income = cash at the next round event - cash at this one
             + what was bought in between (place / upgrade "cost")

and the ratio income / rounds.json cash of this round is the multiplier the
game applied. Rounds whose cash the base table cannot explain are left out:
a sale or a leak in between (a sale pays cash back, a leaked bloon pays
nothing), or a board that earns cash besides pops (INCOME_BOARD: Benjamin,
Banana Farms, Jungle's Bounty, Merchantman, Rubber to Gold).

Measured 2026-12-12 on 811 journals: Impoppable/Medium/Hard with Double Cash
2.00 in every ten-round band from round 6 to 100, Half Cash with Double Cash
1.00, CHIMPS 1.00 - exactly what the model uses. Benjamin's Cyber Cash came
on top undoubled (+$140 a round at level 2-7), as economy.py counts it.
Apopalypse sends random rounds, so the round table does not apply there.

Run: python tools/income_check.py [journal dir]
"""
from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_JOURNALS = ROOT / "logs" / "journal"
ROUNDS_FILE = ROOT / "data" / "rounds.json"

# Events between two round events after which the cash difference is not
# the round's income alone.
DISTURBING_EVENTS = ("sell", "leak", "leak_at")
SPENDING_EVENTS = ("place", "upgrade")
BAND = 10                     # rounds per band in the report
MIN_SAMPLES = 30              # (mode, double cash) groups smaller than this are not reported


def _tiers(text):
    try:
        return tuple(int(x) for x in str(text).split("-"))
    except ValueError:
        return (0, 0, 0)


def earns_besides_pops(kind, tiers):
    """Does a tower of `kind` at `tiers` pay cash that is not pop cash?
    Banana Farms always; Druid x-3-x (Jungle's Bounty), Buccaneer x-x-3
    (Merchantman), Alchemist 4-x-x (Rubber to Gold)."""
    if kind == "farm":
        return True
    paths = {"druid": 1, "buccaneer": 2, "alchemist": 0}
    need = {"druid": 3, "buccaneer": 3, "alchemist": 4}
    return kind in paths and len(tiers) == 3 and tiers[paths[kind]] >= need[kind]


def income_board(round_event, hero_placed, hero):
    """Does the board standing at this round event earn besides pops?
    (Benjamin once placed, or any tower earns_besides_pops.)"""
    if hero == "benjamin" and hero_placed:
        return True
    return any(earns_besides_pops(t[1], _tiers(t[2])) for t in round_event.get("towers") or ())


def round_incomes(events):
    """[(round, income)] of one game's journal events, for the rounds whose
    income is the round's own cash alone (module docstring)."""
    start = next((e for e in events if e.get("ev") == "game_start"), {})
    hero = start.get("hero")
    out = []
    prev_i = None
    hero_placed = False
    for i, e in enumerate(events):
        if e.get("ev") == "place" and e.get("kind") == "hero":
            hero_placed = True
        if e.get("ev") != "round":
            continue
        if prev_i is not None:
            a, between = events[prev_i], events[prev_i + 1:i]
            clean = (e.get("rnd") == a.get("rnd", -1) + 1
                     and a.get("cash") is not None and e.get("cash") is not None
                     and not e.get("lives_lost_round")
                     and not any(x.get("ev") in DISTURBING_EVENTS for x in between)
                     and not income_board(a, hero_placed, hero) and not income_board(e, hero_placed, hero))
            if clean:
                spent = sum(x.get("cost") or 0 for x in between if x.get("ev") in SPENDING_EVENTS)
                out.append((a["rnd"], e["cash"] - a["cash"] + spent))
        prev_i = i
    return out


def measure(games, base_cash):
    """{(mode, double_cash): {band start: [income / base cash ratios]}}.

    games: iterables of journal events, one per game; base_cash(round_set,
    rnd) -> the round's cash at x1 (0 or None: skipped)."""
    out = defaultdict(lambda: defaultdict(list))
    for events in games:
        events = list(events)
        start = next((e for e in events if e.get("ev") == "game_start"), None)
        if start is None:
            continue
        key = (start.get("mode"), bool(start.get("double_cash")))
        for rnd, income in round_incomes(events):
            base = base_cash(start.get("round_set") or "standard", rnd)
            if base:
                out[key][(rnd - 1) // BAND * BAND + 1].append(income / base)
    return out


def _read_journal(path):
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                yield json.loads(line)
            except ValueError:
                continue


def main(argv):
    folder = Path(argv[1]) if len(argv) > 1 else DEFAULT_JOURNALS
    rounds = json.loads(ROUNDS_FILE.read_text(encoding="utf-8"))

    def base_cash(round_set, rnd):
        table = rounds.get("abr" if round_set == "abr" else "standard") or {}
        return float((table.get(str(rnd)) or {}).get("cash") or 0.0)

    result = measure((_read_journal(p) for p in sorted(folder.glob("*.jsonl"))), base_cash)
    for (mode, dc), bands in sorted(result.items(), key=lambda kv: -sum(map(len, kv[1].values()))):
        ratios = [r for v in bands.values() for r in v]
        if len(ratios) < MIN_SAMPLES:
            continue
        per_band = " ".join(f"{b}:{statistics.median(v):.2f}" for b, v in sorted(bands.items()))
        print(f"{mode:<14} double_cash={dc!s:<5} n={len(ratios):<6} median x{statistics.median(ratios):.2f}  {per_band}")


if __name__ == "__main__":
    main(sys.argv)
