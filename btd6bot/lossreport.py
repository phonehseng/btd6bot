"""The automatic loss report: what the last rounds of a lost game looked like,
and what most likely lost it, read from the case folder (losses.py) with no
hand work.

Input is the case's journal.jsonl (journal.py; the decision trace of trace.py
makes it much richer, but journals written before it work too, from the round
snapshots, purchases and leaks alone) and its game.log. Output, written into
the case folder:

    timeline.md   the last WINDOW rounds: cash, lives, the model's margin,
                  what was bought, which plan step waited, holds, leaks (with
                  lane, towers near it and the still to look at), the lines of
                  game.log that mattered; the model-versus-game summary
    diagnosis.md  a DRAFT: the ranked likely causes with their evidence and
                  the place in the code each one points at; written only when
                  there is none yet or the one there still carries AUTO_MARK
                  (a person who edits it removes that line, and it is never
                  overwritten again)
    report.md     only the block between BEGIN_AUTO and END_AUTO is replaced;
                  the human's "status: new / in-progress / handled" line and
                  everything else stay as they are

Causes are ranked by a score from 0 to 1 that says how well the evidence
fits, not a probability; each ranker returns its evidence as plain lines so a
person can check it against the timeline. The rankers: idle_cash,
plan_stalled, tower_lost, model_overrated, model_underestimated,
model_borderline, placement_refused, perception_misread, no_cover_at_leak,
property_gap, auto_start.

Run by hand:  python -m btd6bot.lossreport <case folder> [--out DIR]
              python -m btd6bot.lossreport --all [--since 24h]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

from . import journal
from . import trace as DT

WINDOW = 10               # rounds in the timeline, counting back from the death round
RECENT = 4                # rounds before the death that the cause rankers weigh most
LOG_LINES_PER_ROUND = 6   # game.log lines kept per round
MIN_PRICE = 200           # the cheapest tower, when no purchase is known (a dart is $200-215)
AUTO_MARK = "<!-- auto-draft: written by btd6bot/lossreport.py; delete this line when you edit the file by hand -->"
BEGIN_AUTO = "<!-- auto:begin -->"
END_AUTO = "<!-- auto:end -->"
STATUS_RE = re.compile(r"^status:\s*(\S+)", re.M)

# game.log lines worth a line in the timeline (what the plan waited for, what
# refused, what the reader doubted)
LOG_KEYS = re.compile(
    r"idle with|cannot be paid|did not go through|not bought|given up|give up|gave up|refus|"
    r"lost \d+ lives|crisis|misread|round tracking reset|reader returns|placement|"
    r"blimp (check|ramp)|saving for|holding round|hold", re.I)
ROUND_LINE = re.compile(r"round (\d+)\s+cash (\d+)\s+lives")

# where in the code each cause points a reader (the hint under a cause)
HINTS = {
    "idle_cash": "who kept the cash: the wait lines' cons (trace.py), Executor._waiting_line, Match._cash_held, "
                 "Executor.plan_first_yields, the crisis hold (Match._hold_for_crisis)",
    "plan_stalled": "a plan step the cash never reached: Executor._note_stuck, plan_first, the blimp ramp "
                    "(_answer_ramp) giving the plan's turn away",
    "tower_lost": "a tower gone without a sale: a map hazard (ice, panes, melt) or a placement the game dropped; "
                  "Match._follow_ground, Executor.rebuild_pending",
    "model_overrated": "the damage model rated the round holding and it leaked: dps_model (tools/rate_board.py "
                       "re-rates the board), tools/late_calibration.py",
    "model_underestimated": "the model expected a smaller leak than happened: dps_model's leak simulation "
                            "(forecast.leaks), the lethal_leak share",
    "model_borderline": "rated 0.5-1.0, not a crisis, yet the round leaked: forecast.is_crisis, LETHAL_SHARE",
    "placement_refused": "the game took no spot or steps were given up: Game.place, strategy._try_place, "
                         "the map's accepted cells (placement.py, mapgeom)",
    "perception_misread": "a screen read the bot trusted wrongly: LivesTracker, RoundVotes, hud reads "
                          "(game.log 'misread' / 'reset' lines)",
    "no_cover_at_leak": "no tower covers where the bloons got out, or the ones there popped nothing: "
                        "the lane of the leak (leak_at), placement of the build's towers",
    "property_gap": "a bloon property (camo, lead, purple...) nothing on the map pops: Executor._covers, "
                    "threats.round_signatures",
    "auto_start": "the Play button was never idle: Auto Start on (see the Auto Start setting note)",
}


# ---------------------------------------------------------------------------
# reading a case
# ---------------------------------------------------------------------------

def load_case(folder):
    """{folder, events, log, status, report} of a loss case; events and log
    are empty when the files are missing."""
    folder = Path(folder)
    events = journal.read(folder / "journal.jsonl") if (folder / "journal.jsonl").exists() else []
    try:
        log_lines = (folder / "game.log").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        log_lines = []
    try:
        report = (folder / "report.md").read_text(encoding="utf-8")
    except OSError:
        report = ""
    m = STATUS_RE.search(report)
    return {"folder": folder, "events": events, "log": log_lines, "report": report,
            "status": m.group(1) if m else None}


def game_facts(events):
    """(start event, end event, death round) of a journal."""
    start = next((e for e in events if e.get("ev") == "game_start"), {})
    end = next((e for e in reversed(events) if e.get("ev") == "game_end"), {})
    rounds = [e["rnd"] for e in events if e.get("ev") == "round" and e.get("rnd") is not None]
    death = end.get("round") if end.get("round") is not None else (rounds[-1] if rounds else None)
    return start, end, death


def log_by_round(lines):
    """{round: [log lines that matter]} - each game.log line filed under the
    latest "round N  cash ..." line before it, keeping those LOG_KEYS match."""
    out, cur = {}, None
    for line in lines:
        m = ROUND_LINE.search(line)
        if m:
            cur = int(m.group(1))
            continue
        if cur is not None and LOG_KEYS.search(line):
            out.setdefault(cur, []).append(line[:230])
    return out


# ---------------------------------------------------------------------------
# the per-round table
# ---------------------------------------------------------------------------

def _cost(e):
    return e.get("cost") if e.get("ev") != "sell" else None


def build_rounds(events, log_lines=(), window=WINDOW):
    """The last `window` rounds of the game, oldest first: a dict per round
    with cash, lives, margin, crisis, waiting (the round snapshot's idle
    line), spent, kept (cash that sat through the round), bought, sold,
    decisions (the trace's dec lines), holds, leaks (with their leak_at),
    the model-versus-game row and the log lines that matter."""
    start, end, death = game_facts(events)
    if death is None:
        return []
    by = {}

    def row(rnd):
        return by.setdefault(rnd, {"rnd": rnd, "bought": [], "sold": [], "decisions": [], "holds": [],
                                   "leaks": [], "spent": 0, "refused": [], "log": []})

    for e in events:
        rnd, ev = e.get("rnd"), e.get("ev")
        if rnd is None or ev in ("game_start", "game_end", "result", "mvg_summary"):
            continue
        r = row(rnd)
        if ev == "round":
            if e.get("setup") and "cash" in r:
                continue                       # the setup snapshot never replaces a real one
            r.update(cash=e.get("cash"), lives=e.get("lives"), margin=e.get("margin"),
                     crisis=e.get("crisis"), waiting=e.get("waiting"), depth=e.get("depth"),
                     towers=e.get("towers") or [], t=e.get("t"), reset=e.get("reset"),
                     lives_read=e.get("lives_read"), lost_in=e.get("lives_lost_round"),
                     deltas=e.get("pop_deltas") or {}, setup=e.get("setup"))
        elif ev in ("place", "upgrade"):
            r["bought"].append(e)
            r["spent"] += e.get("cost") or 0
        elif ev in ("sell", "sacrifice"):
            r["sold"].append(e)
        elif ev == "place_failed":
            r["refused"].append(e)
        elif ev == "hold":
            r["holds"].append(e)
        elif ev == "dec":
            r["decisions"].append(e)
        elif ev == "leak":
            r["leaks"].append(e)
        elif ev == "leak_at":
            r.setdefault("leak_at", []).append(e)
        elif ev == "mvg":
            r["mvg"] = e
    lines = log_by_round(log_lines)
    for rnd, ls in lines.items():
        if rnd in by:
            by[rnd]["log"] = ls[-LOG_LINES_PER_ROUND:]
    rounds = sorted(r for r in by if r <= death)[-window:]
    out = [by[r] for r in rounds]
    for r in out:
        r["kept"] = (r["cash"] - r["spent"]) if r.get("cash") is not None else None
    return out


def cheapest_price(events, death):
    """The lowest price among the last purchases before the death: the cash
    that would have bought something (as journal.cause_of_death)."""
    costs = [e.get("cost") for e in events if e.get("ev") in ("place", "upgrade") and (e.get("cost") or 0) > 0
             and (e.get("rnd") is None or death is None or e["rnd"] <= death)]
    return min(costs[-8:]) if costs else MIN_PRICE


def waits_of(r):
    """The trace's wait lines of a round (older journals: none)."""
    return [d for d in r["decisions"] if d.get("k") == "wait"]


# ---------------------------------------------------------------------------
# ranking the causes
# ---------------------------------------------------------------------------

def _money(x):
    return "?" if x is None else f"${x:,.0f}"


def _weight(rnd, death):
    """How much a round weighs for the rankers: the death round counts most."""
    return 1.0 if rnd == death else 0.7 if rnd == death - 1 else 0.5


def rank_idle_cash(ctx):
    """Cash that sat unspent through the rounds before the loss."""
    price, death = ctx["price"], ctx["death"]
    score, ev = 0.0, []
    for r in ctx["recent"]:
        waits = waits_of(r)
        # cash that could have paid the step the plan waited for, and did not
        blocked = [w for w in waits if w.get("need") is not None and (w.get("cash") or 0) >= w["need"]]
        kept = r.get("kept")
        idle = blocked or (kept is not None and kept > price and (r.get("waiting") or waits))
        if not idle:
            continue
        w = _weight(r["rnd"], death)
        score += (0.15 * w + (0.1 * w if (r.get("margin") is not None and r["margin"] < 1.0) else 0.0)
                  + (0.1 * w if blocked else 0.0))      # blocked: the cash could pay the step, something held it
        why = r.get("waiting") or (waits[0].get("a") if waits else None)
        held = sorted({k for w_ in waits for k in (w_.get("cons") or {}) if k in ("svt", "fh", "hc", "rh", "ph")})
        model = "" if r.get("margin") is None else f", the model rated it {r['margin']:.2f}"
        ev.append(f"round {r['rnd']}: {_money(kept if kept is not None else None)} kept through the round "
                  f"(started with {_money(r.get('cash'))}, bought {_money(r['spent'])}){model}"
                  + (f"; waiting: {str(why)[:80]}" if why else "")
                  + (f"; holds on: {', '.join(held)}" if held else ""))
    if not ev:
        return None
    return min(0.95, 0.35 + score), ev


def rank_plan_stalled(ctx):
    """One plan step waited through several of the last rounds."""
    steps = {}
    for r in ctx["recent"]:
        text = r.get("waiting")
        step = re.sub(r"\s*->.*$", "", str(text)) if text and str(text).startswith("plan step") else None
        if step is None:
            for w in waits_of(r):
                if w.get("due") is not None:
                    step = f"plan {w.get('a')}"
                    break
        if step:
            steps.setdefault(step, []).append(r)
    best = max(steps.items(), key=lambda kv: len(kv[1]), default=None)
    if best is None or len(best[1]) < 3:
        return None
    step, rs = best
    cash = [r["cash"] for r in rs if r.get("cash") is not None]
    ev = [f"{step[:120]} waited through rounds {rs[0]['rnd']}-{rs[-1]['rnd']}"
          + (f" while the cash grew {_money(cash[0])} -> {_money(cash[-1])}" if len(cash) > 1 else "")]
    # waiting is normal while saving for a dear step; it counts against the
    # plan when the model was warning meanwhile
    weak = sum(1 for r in rs if r.get("margin") is not None and r["margin"] < 1.0)
    return min(0.85, 0.25 + 0.1 * len(rs) + 0.12 * weak), ev


def rank_tower_lost(ctx):
    """Towers that vanished from the board without a sale, or were sold and
    bought again within a few rounds."""
    events, death = ctx["events"], ctx["death"]
    snaps = [(e["rnd"], {t[0]: t for t in e.get("towers") or []}) for e in events
             if e.get("ev") == "round" and e.get("rnd") is not None]
    sold = {e.get("tid") for e in events if e.get("ev") in ("sell", "sacrifice")}
    ev, score = [], 0.0
    for (r0, a), (r1, b) in zip(snaps, snaps[1:]):
        if r1 < death - 2 * RECENT:
            continue
        for tid, t in a.items():
            if tid not in b and tid not in sold:
                ev.append(f"{tid} ({t[1]} {t[2]}, {_money(t[3])} spent) stood in round {r0}, gone in round {r1} "
                          f"with no sale")
                score += 0.3 * _weight(r1, death)
    sells = [e for e in events if e.get("ev") in ("sell", "sacrifice") and (e.get("rnd") or 0) >= death - 2 * RECENT]
    places = [e for e in events if e.get("ev") == "place"]
    for s in sells:
        again = next((p for p in places if p.get("kind") == s.get("kind") and (p.get("t") or 0) > (s.get("t") or 0)
                      and (p.get("rnd") or 0) - (s.get("rnd") or 0) <= 3), None)
        if again:
            ev.append(f"{s.get('tid')} ({s.get('kind')}) sold in round {s.get('rnd')} and a {again.get('kind')} "
                      f"bought in round {again.get('rnd')}")
            score += 0.25
    return (min(0.8, 0.3 + score), ev[:5]) if ev else None


def _death_row(ctx):
    return next((r for r in reversed(ctx["recent"]) if r["rnd"] == ctx["death"]), None)


def rank_model(ctx):
    """The model's rating of the lost round against what happened: yields up
    to three candidates (over-rated, under-estimated leak, borderline)."""
    r = _death_row(ctx)
    if r is None or r.get("margin") is None or not (r["leaks"] or ctx["end"].get("outcome") == "defeat"):
        return []
    m, mv = r["margin"], r.get("mvg") or {}
    out = []
    exp, lost = mv.get("exp"), mv.get("lost")
    if m >= DT.OVER_RATED:
        out.append(("model_overrated", min(0.9, 0.55 + 0.15 * (m - 1.0)),
                    [f"round {r['rnd']} was rated {m:.2f} (holding) at its start and it leaked"
                     + (f"; the model expected {exp:.1f} lives lost" if exp else "")]))
    elif m >= 0.5:
        out.append(("model_borderline", 0.45, [f"round {r['rnd']} was rated {m:.2f}: risky, but not a crisis, "
                                               f"and it leaked"]))
    if exp is not None and lost and lost >= 3 * max(exp, 1.0) and m < 1.0:
        out.append(("model_underestimated", 0.5, [f"the model expected {exp:.1f} lives lost in round {r['rnd']}, "
                                                   f"{lost} went"]))
    return out


def rank_placement(ctx):
    """Placements refused, plan steps given up, waits that name the spot."""
    events, death, stats = ctx["events"], ctx["death"], ctx["stats"]
    failed = [e for e in events if e.get("ev") == "place_failed" and (e.get("rnd") or 0) >= death - DT_LOOKBACK]
    skips = [e for e in events if e.get("ev") == "dec" and e.get("k") in ("skip", "refuse")
             and (e.get("rnd") or 0) >= death - DT_LOOKBACK]
    given = (stats.get("steps_given_up") or 0) + (stats.get("steps_refused") or 0)
    n = len(failed) + len(skips) + given
    if not n:
        return None
    ev = [f"{len(failed)} placements refused, {len(skips)} plan steps skipped or refused (trace), "
          f"{given} steps given up/refused in the game's stats, in the last {DT_LOOKBACK} rounds"]
    ev += [f"round {e.get('rnd')}: {e.get('kind')} {e.get('tid')} - {e.get('reason')}" for e in failed[:3]]
    return min(0.85, 0.3 + 0.1 * n), ev


DT_LOOKBACK = journal.LOOKBACK_ROUNDS


def rank_perception(ctx):
    """Screen reads the bot had to correct or doubted."""
    events, death = ctx["events"], ctx["death"]
    near = [e for e in events if e.get("ev") == "round" and (e.get("rnd") or 0) >= death - 2 * RECENT]
    misread = [e for e in near if e.get("lives_read") is not None]
    resets = [e for e in near if e.get("reset")]
    logged = sum(1 for lines in ctx["log"].values() for line in lines
                 if re.search(r"misread|reader returns|round tracking reset", line))
    n = len(misread) + len(resets) + min(logged, 3)
    if not n:
        return None
    ev = [f"{len(misread)} round snapshots where the lives read disagreed with the confirmed count, "
          f"{len(resets)} round-tracking resets, {logged} misread lines in game.log"]
    # a misread the tracker corrected cost nothing; one in the last two rounds may have steered the end
    late = sum(1 for e in misread + resets if (e.get("rnd") or 0) >= death - 1)
    return min(0.7, 0.2 + 0.03 * n + 0.2 * late), ev


def rank_no_cover(ctx):
    """The leak's own place: nothing near it, or the towers near it popped nothing."""
    ev, score = [], 0.0
    for r in ctx["recent"]:
        for la in r.get("leak_at", []):
            near = la.get("near") or []
            where = f"round {r['rnd']}: lane {la.get('lane')}" + (f" at {la['at']}" if la.get("at") else "")
            if not near and la.get("lane") is not None:
                ev.append(f"{where}: no tower within reach of the leaking stretch")
                score = max(score, 0.8)
            elif near and all(not (t[5] or 0) for t in near):
                ev.append(f"{where}: {len(near)} towers near ({', '.join(t[0] for t in near[:4])}) "
                          f"and none gained pops in its last read")
                score = max(score, 0.6)
    return (score, ev[:4]) if ev else None


def rank_property(ctx):
    """The death round brought a property nothing on the map pops."""
    r = _death_row(ctx)
    for leak in (r or {}).get("leaks", []):
        if leak.get("uncovered"):
            return 0.9, [f"round {r['rnd']} brought {', '.join(leak['uncovered'])} that nothing on the map pops"]
    return None


def rank_auto_start(ctx):
    if ctx["stats"].get("auto_start"):
        return 0.9, ["Auto Start was on: no round could be held"]
    return None


def rank_causes(events, rounds, log_lines=()):
    """[{key, score, evidence, hint}] best first, from the journal's events
    and the case's rounds (build_rounds)."""
    start, end, death = game_facts(events)
    if death is None:
        return []
    ctx = {"events": events, "death": death, "end": end, "stats": end.get("stats") or {},
           "recent": [r for r in rounds if r["rnd"] > death - RECENT],
           "price": cheapest_price(events, death), "log": log_by_round(log_lines)}
    found = []
    for key, fn in (("idle_cash", rank_idle_cash), ("plan_stalled", rank_plan_stalled),
                    ("tower_lost", rank_tower_lost), ("placement_refused", rank_placement),
                    ("perception_misread", rank_perception), ("no_cover_at_leak", rank_no_cover),
                    ("property_gap", rank_property), ("auto_start", rank_auto_start)):
        got = fn(ctx)
        if got:
            found.append((key, got[0], got[1]))
    found += rank_model(ctx)
    ranked = [{"key": k, "score": round(s, 2), "evidence": ev, "hint": HINTS.get(k, "")}
              for k, s, ev in sorted(found, key=lambda x: -x[1])]
    return ranked or [{"key": "unknown", "score": 0.1, "evidence": ["nothing in the journal points at one cause"],
                       "hint": "read game.log and the stills by hand"}]


# ---------------------------------------------------------------------------
# the documents
# ---------------------------------------------------------------------------

def frames_for(t, lost, span, step, count):
    """The close-up still (frames/end_NNN.jpg, losses._cut) nearest to time
    `t` for a game lost at `lost`; None when `t` is outside the stills."""
    first = lost - span
    k = int(round((t - first) / step)) + 1
    return f"frames/end_{k:03d}.jpg" if 1 <= k <= count else None


def _fmt_time(t):
    return time.strftime("%H:%M:%S", time.localtime(t)) if t else "?"


def _decision_lines(r):
    """What the trace says about a round, one bullet each (waits folded)."""
    out = []
    for d in r["decisions"]:
        k = d.get("k")
        if k in ("buy", "up", "sell"):
            continue                       # listed as purchases
        bits = [f"{k}: {d.get('a')}"]
        if d.get("cash") is not None:
            bits.append(f"cash {_money(d['cash'])}")
        if d.get("need") is not None:
            bits.append(f"needs {_money(d['need'])}")
        if d.get("fr"):
            bits.append(f"refused: {d['fr']}")
        if d.get("n"):
            bits.append(f"x{d['n']} over {d.get('dt')} s")
        if d.get("cons"):
            bits.append("considered " + ", ".join(f"{a}={b}" for a, b in d["cons"].items()))
        out.append("; ".join(bits))
    return out


def _purchase_line(e):
    why = e.get("why") or {}
    if e["ev"] == "place":
        what = f"placed {e.get('kind')} {e.get('tid')}"
    else:
        what = f"upgraded {e.get('tid')} {e.get('cross_before')} -> {e.get('cross_after')}"
    return f"{what} {_money(e.get('cost'))} [{why.get('source', '?')}: {str(why.get('reason') or '')[:90]}]"


def timeline_md(case, rounds, causes, frames=None):
    """timeline.md: the last rounds, round by round. `frames`: (lost time,
    span, step, count) of the case's close-up stills, or None."""
    events = case["events"]
    start, end, death = game_facts(events)
    head = (f"# Timeline: {start.get('map', '?')} {start.get('mode', '?')}, lost in round {death}\n\n"
            f"strategy {start.get('strategy')}, hero {start.get('hero')}; cause of death in the journal: "
            f"{((end.get('cause') or {}).get('category'))} - {((end.get('cause') or {}).get('evidence'))}\n")
    if not any(e.get("ev") == "dec" for e in events):
        head += ("\n(this journal has no decision trace: waits are read from the round snapshots' idle line; "
                 "games played after the trace was added list every wait, hold and skip)\n")
    out = [head, "## Likely causes, best first\n"]
    for i, c in enumerate(causes[:5], 1):
        out.append(f"{i}. **{c['key']}** ({c['score']:.2f}): " + "; ".join(c["evidence"][:3]))
    out += ["", "## Model against game\n", _mvg_md(events), "", f"## The last {len(rounds)} rounds\n",
            "| round | cash at start | kept | lives | model | bought | lost |", "|---|---|---|---|---|---|---|"]
    for r in rounds:
        lost = sum(l.get("lost") or 0 for l in r["leaks"])
        m = "" if r.get("margin") is None else f"{r['margin']:.2f}{' crisis' if r.get('crisis') else ''}"
        out.append(f"| {r['rnd']} | {_money(r.get('cash'))} | {_money(r.get('kept'))} | {r.get('lives', '?')} | {m} | "
                   f"{len(r['bought'])} for {_money(r['spent'])} | {lost or ''} |")
    for r in rounds:
        out += ["", f"### Round {r['rnd']}"]
        if r.get("cash") is not None:
            out.append(f"- start: cash {_money(r['cash'])}, lives {r.get('lives')}, model "
                       f"{'?' if r.get('margin') is None else format(r['margin'], '.2f')}"
                       f"{', crisis round' if r.get('crisis') else ''}"
                       f"{', bloons got ' + format(r['depth'], '.0%') + ' along the route' if r.get('depth') else ''}"
                       f"{', round tracking was reset' if r.get('reset') else ''}")
        if r.get("waiting") and not waits_of(r):
            out.append(f"- idle line at the round's start: {str(r['waiting'])[:200]}")
        out += [f"- bought: {_purchase_line(e)}" for e in r["bought"][:8]]
        if len(r["bought"]) > 8:
            out.append(f"- ... and {len(r['bought']) - 8} more purchases")
        out += [f"- sold: {e.get('tid')} {e.get('kind')} {e.get('cross')} [{(e.get('why') or {}).get('reason')}]"
                for e in r["sold"]]
        out += [f"- hold: {h.get('why')} (margin {h.get('margin')}, cash {_money(h.get('cash'))})" for h in r["holds"]]
        out += [f"- refused: {e.get('kind')} {e.get('tid')}: {e.get('reason')}" for e in r["refused"]]
        out += [f"- {line}" for line in _decision_lines(r)[:12]]
        for leak in r["leaks"]:
            out.append(f"- LEAK: {leak.get('lost')} lives lost (now {leak.get('lives_after')}); round brought "
                       + ", ".join(f"{g['count']} {g['bloon']}" for g in (leak.get("groups") or [])[:5]))
        for la in r.get("leak_at", []):
            where = f"lane {la.get('lane')}" + (f" at {la['at']}" if la.get("at") else "") + f" ({la.get('src')})"
            near = ", ".join(f"{t[0]} {t[1]} {t[2]} d={t[3]} pops={t[4]} chg={t[5]}" for t in la.get("near") or [])
            still = frames_for(la.get("t"), *frames) if frames and la.get("t") else None
            out.append(f"  - where: {where}; towers near: {near or 'none'}" + (f"; still: {still}" if still else ""))
        if r.get("mvg"):
            out.append(f"- model vs game: {_mvg_line(r['mvg'])}")
        out += [f"- log: {line}" for line in r["log"]]
    return "\n".join(out) + "\n"


def _mvg_line(m):
    exp = "" if m.get("exp") is None else f", expected {m['exp']:.1f} lives ({m.get('expb')})"
    return f"{m.get('v')} - rated {m.get('m')}{exp}, lost {m.get('lost')}"


def _mvg_md(events):
    rows = DT.mvg_rows(events)
    summary = next((e for e in reversed(events) if e.get("ev") == "mvg_summary"), None) or DT.summarize_mvg(rows)
    if not summary.get("rounds"):
        return "no rated rounds in the journal"
    lines = [f"{summary['rounds']} rounds compared: " + ", ".join(f"{k} {v}" for k, v in sorted(summary["counts"].items()))]
    lines += [f"- round {w['rnd']}: {_mvg_line(w)}" for w in summary["worst"]]
    return "\n".join(lines)


def diagnosis_draft(case, causes):
    """The auto draft of diagnosis.md, in the shape the hand-written ones have."""
    start, end, death = game_facts(case["events"])
    top = causes[0]
    out = [AUTO_MARK, f"# {start.get('map', '?')} {start.get('mode', '?')}, lost round {death} - diagnosis (auto draft)",
           "", "## Cause", "",
           f"Most likely **{top['key']}** (score {top['score']:.2f}): " + "; ".join(top["evidence"][:2]),
           f"Where to look: {top['hint']}", "", "## All candidates, ranked", ""]
    for c in causes[:6]:
        out.append(f"- **{c['key']}** ({c['score']:.2f}) - " + "; ".join(c["evidence"][:3]))
    out += ["", "## Fix", "", "- (not written yet: the cause above is a guess from the journal; confirm it in "
            "timeline.md and the stills, then describe the change and its offline test here)", "",
            "Commit: (none yet)", "Evidence: timeline.md, journal.jsonl, game.log, frames/"]
    return "\n".join(out) + "\n"


def auto_block(case, causes, wrote_diagnosis):
    """The lines report.md carries between BEGIN_AUTO and END_AUTO."""
    top = causes[0]
    lines = [BEGIN_AUTO,
             f"- auto report: timeline.md (the last rounds, model against game, leaks) and a "
             f"{'draft ' if wrote_diagnosis else ''}diagnosis.md",
             f"- likely cause (auto, score {top['score']:.2f}): {top['key']} - {top['evidence'][0]}"]
    if len(causes) > 1:
        lines.append("- then: " + ", ".join(f"{c['key']} ({c['score']:.2f})" for c in causes[1:4]))
    lines.append(END_AUTO)
    return "\n".join(lines)


def put_auto_block(report, block):
    """report.md with its auto block replaced (or added before the caretaker
    note); the status line and every other line stay."""
    if BEGIN_AUTO in report and END_AUTO in report:
        a, b = report.index(BEGIN_AUTO), report.index(END_AUTO) + len(END_AUTO)
        return report[:a] + block + report[b:]
    marker = "For the caretaker:"
    if marker in report:
        i = report.index(marker)
        return report[:i] + block + "\n\n" + report[i:]
    return report.rstrip("\n") + "\n\n" + block + "\n"


def analyse(case, frames=None):
    """(rounds, causes) of a loaded case."""
    rounds = build_rounds(case["events"], case["log"])
    return rounds, rank_causes(case["events"], rounds, case["log"])


def write_case(folder, out=None, frames=None):
    """Write timeline.md, the diagnosis.md draft and report.md's auto block
    for the case in `folder` (into `out` instead, report.md excepted, when
    given). Returns the names written; a case without a journal gets none."""
    case = load_case(folder)
    if not case["events"]:
        return []
    out = Path(out) if out else case["folder"]
    out.mkdir(parents=True, exist_ok=True)
    frames = frames or _case_frames(case)
    rounds, causes = analyse(case)
    wrote = []
    (out / "timeline.md").write_text(timeline_md(case, rounds, causes, frames), encoding="utf-8")
    wrote.append("timeline.md")
    diag = out / "diagnosis.md"
    draft = not diag.exists() or diag.read_text(encoding="utf-8").startswith(AUTO_MARK)
    if draft:
        diag.write_text(diagnosis_draft(case, causes), encoding="utf-8")
        wrote.append("diagnosis.md")
    if out == case["folder"] and case["report"]:
        (out / "report.md").write_text(put_auto_block(case["report"], auto_block(case, causes, draft)),
                                       encoding="utf-8")
        wrote.append("report.md")
    return wrote


def _case_frames(case):
    """(lost time, span, step, count) of the case's close-up stills, or None."""
    folder = case["folder"]
    count = len(list((folder / "frames").glob("end_*.jpg"))) if (folder / "frames").exists() else 0
    end = next((e for e in reversed(case["events"]) if e.get("ev") == "game_end"), None)
    if not count or end is None:
        return None
    from . import losses
    # the first still is at (defeat - FINAL_SPAN); the journal's game_end is written within
    # a few seconds of the defeat, which is as exact as the 3 s step needs
    return end["t"], losses.FINAL_SPAN, losses.FINAL_STEP, count


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("case", nargs="?", help="a loss case folder")
    ap.add_argument("--out", help="write the files here instead of into the case (report.md untouched)")
    ap.add_argument("--all", action="store_true", help="every case under the losses folder that has a journal")
    ap.add_argument("--since", default="48h", help="with --all: only cases newer than this (e.g. 24h, 7d)")
    args = ap.parse_args(argv)
    from . import losses
    if args.all:
        horizon = time.time() - _seconds(args.since)
        for f in sorted(losses.LOSS_DIR.glob("*_*")):
            if (f / "journal.jsonl").exists() and (f / "report.md").stat().st_mtime >= horizon:
                print(f.name, write_case(f))
        return 0
    if not args.case:
        ap.error("give a case folder or --all")
    print(write_case(args.case, args.out))
    return 0


def _seconds(text):
    m = re.fullmatch(r"(\d+)([hd])", text.strip())
    if not m:
        raise SystemExit(f"bad --since {text!r}: use 24h or 7d")
    return int(m.group(1)) * (3600 if m.group(2) == "h" else 86400)


if __name__ == "__main__":
    sys.exit(main())
