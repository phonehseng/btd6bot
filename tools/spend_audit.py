"""Where the late-game money went: an audit of every one-life journal.

For each Impoppable / CHIMPS game in logs/journal that reached round FROM_ROUND,
every purchase from that round on is classed by the layer that made it:

  plan       the build's own steps (plan, deferred, fill)
  reinforce  the damage model's pick that it rates as lifting a round
  blind      a reinforce purchase rated as lifting nothing ("0.34 -> 0.34":
             the dearest-upgrade and new-kind fallbacks)
  ramp       the blimp check's buys
  surplus / threat   spare-cash tiers and threat answers

Reinforce's own reason ("round R a->b") gives its rating change, so its gain
per $100k is printed; the other layers log no rating. Then the losses with the
most money that bought nothing (blind spend, and the bank at the last round),
and the plan steps that waited four or more rounds as the current step.

Run: python tools/spend_audit.py [journal-name-prefix, e.g. 20261212]
"""
import collections
import glob
import json
import os
import re
import sys

FROM_ROUND = 60
LAST_ROUNDS = 10        # "before the loss": purchases this many rounds before it
LONG_WAIT = 4           # a plan step current for this many rounds is listed
GAIN = re.compile(r"round (\d+) ([\d.]+)->([\d.]+)")
CLASS = {"plan": "plan", "deferred": "plan", "fill": "plan", "ramp": "ramp"}


def events(path):
    """The journal's events, skipping lines that do not parse."""
    out = []
    with open(path, encoding="utf8") as f:
        for line in f:
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def classify(e, goal_gain):
    """(class, rating gain or None) of a place/upgrade event. A reinforce
    goal's later tiers carry the gain its first tier was bought for."""
    why = e.get("why") or {}
    source, reason = why.get("source"), why.get("reason") or ""
    cls, gain = CLASS.get(source, source), None
    if source == "reinforce":
        m = GAIN.search(reason)
        if m:
            gain = float(m.group(3)) - float(m.group(2))
            goal_gain[e.get("tid")] = gain
        elif reason.startswith("goal"):
            gain = goal_gain.get(e.get("tid"))
        if gain is not None and gain < 0.01:
            cls = "blind"
    return cls, gain


def audit(prefix=""):
    spend, count, gains, before_loss = (collections.Counter() for _ in range(4))
    games, waits = [], []
    for path in sorted(glob.glob(os.path.join("logs", "journal", prefix + "*.jsonl"))):
        ev = events(path)
        start = next((e for e in ev if e.get("ev") == "game_start"), {})
        end = next((e for e in ev if e.get("ev") == "game_end"), None)
        if start.get("mode") not in ("impoppable", "chimps") or not end or (end.get("round") or 0) < FROM_ROUND:
            continue
        lost, last = end.get("outcome") == "defeat", end.get("round") or 0
        game = dict(name=os.path.basename(path), lost=lost, round=last, blind=0, by=collections.Counter())
        goal_gain = {}
        for e in ev:
            if e.get("ev") not in ("place", "upgrade") or e.get("rnd", 0) < FROM_ROUND:
                continue
            cls, gain = classify(e, goal_gain)
            cost = e.get("cost", 0)
            spend[cls] += cost
            count[cls] += 1
            game["by"][cls] += cost
            if gain is not None:
                gains[cls] += gain
            if cls == "blind":
                game["blind"] += cost
            if lost and e["rnd"] >= last - LAST_ROUNDS:
                before_loss[cls] += cost
        rounds = [e for e in ev if e.get("ev") == "round" and e.get("rnd", 0) >= FROM_ROUND]
        game["bank"] = (rounds[-1].get("cash") or 0) if rounds else 0
        run = None
        for e in rounds + [{}]:
            line = e.get("waiting") or ""
            if run and run[0] == line and e:
                run[2], run[3] = e["rnd"], max(run[3], e.get("cash") or 0)
                continue
            if run and run[0] and run[2] - run[1] >= LONG_WAIT:
                waits.append((game["name"], lost, last, *run))
            run = [line, e.get("rnd"), e.get("rnd"), e.get("cash") or 0] if e else None
        games.append(game)

    print(f"{len(games)} games from round {FROM_ROUND}, {sum(g['lost'] for g in games)} lost")
    for cls in sorted(spend, key=spend.get, reverse=True):
        print(f"  {cls:10s} ${spend[cls]:>12,}  {count[cls]:5d} buys  rating gain per $100k "
              f"{gains[cls] / max(spend[cls], 1) * 1e5:6.3f}  in the {LAST_ROUNDS} rounds before a loss "
              f"${before_loss[cls]:,}")
    print("\nlosses with the most money that bought nothing (blind spend + bank at the end)")
    for g in sorted((g for g in games if g["lost"]), key=lambda g: -(g["blind"] + g["bank"]))[:20]:
        print(f"  {g['name']}  r{g['round']}  blind ${g['blind']:,}  bank ${g['bank']:,}  {dict(g['by'])}")
    print(f"\nplan steps current for {LONG_WAIT}+ rounds")
    for name, lost, last, line, first, until, most in sorted(waits, key=lambda w: w[4] - w[5])[:30]:
        print(f"  {name}  {'lost' if lost else 'won'} r{last}  r{first}-{until}  bank up to ${most:,}  {line[:80]}")


if __name__ == "__main__":
    audit(sys.argv[1] if len(sys.argv) > 1 else "")
