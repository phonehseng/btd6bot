"""The decision trace: why the bot did, or did not, spend its cash.

The journal (journal.py) says WHAT happened in a game; a lost game then
needed an hour of hand reading to see WHY: which plan step waited with the
cash in hand, which hold kept it, what the damage model had said about the
round that leaked. This module adds three kinds of journal line, written
from inside the running game with a handful of cheap hooks, and keeps the
analysis (lossreport.py) offline.

    dec      one decision. Compact keys, only those that are set:
               k     kind: buy (a tower placed), up (an upgrade), sell,
                     refuse (the game took no spot), hold (Play held back),
                     wait (the plan, then nothing, could spend), skip (a
                     plan step dropped)
               a     what: "place dart x0", "up d1 1-0-0->2-0-0", the waiting
                     plan step, ...
               c     cost, for a purchase
               src   who asked for the purchase (Executor.why: plan, answer,
                     panic, reinforce, surplus, ramp, fill, deferred ...)
               r     the reason it gave
               due   index of the plan step that was due
               need  what the waiting step costs
               fr    why the waiting step could not go (Game.fail_reason)
               cash, lv, m   cash in hand, lives and the model's margin for
                     the round, as the last HUD read and forecast had them
               cons  what else was considered: plan_first (pf), a threat's
                     answer being saved for (svt), a firm hold (fh), cash
                     kept for a far threat (hc), cash reinforce saves (rh),
                     a weak look-ahead (wk), a crisis round (cr), the fill
                     yielding (fy), set-aside steps (dfr), whether reinforce
                     (rf) and surplus (su) bought and what the threat check
                     did (thr)
               n, dt how often the same wait repeated, over how many seconds
    leak_at  each leak: the lane and screen position where bloons got out
             (the bloon watch's deepest blob, else the lanes the round uses),
             the round's bloon types, and the towers standing near that lane
             with their pop counts and last pop change
    mvg      model versus game, once per round: the margin, the lives the
             model expected to lose and the bloons it let through, against
             the lives that really went (judge)
    mvg_summary  at the game's end, the biggest disagreements (summarize_mvg)

Cost: the hooks add one call per loop pass (Trace.after_tick: reading a dozen
attributes and comparing a tuple), wrappers around four methods (a try/
except and a few reads per call), and the journal's observers for events
that were being written anyway. Nothing reads the screen or asks the model
a new question (forecast.expected_leaked reads what the forecast has
remembered). Bounded: MAX_PER_ROUND / MAX_PER_GAME decision lines (waits are
folded into one line per streak, purchases and leaks are never dropped).
tools/trace_bench.py measures it.

Observe only: any failure switches the trace off for the rest of the game
(like the journal), it never costs a game.
"""
from __future__ import annotations

import functools
import logging
import time

from . import journal

log = logging.getLogger("trace")

MAX_PER_ROUND = 30      # decision lines per round (purchases and leaks excepted)
MAX_PER_GAME = 1500     # ... and per game; ~250 bytes each, so ~400 KB at the very most
REPEAT_S = 20.0         # a wait that goes on is written again this often (cash growing)
TEXT_MAX = 90           # reasons and waiting lines are cut to this many characters
LEAK_TRAIL_S = 8.0      # a leak is placed from the bloon watch's looks this far back
TOWER_NEAR = 0.12       # a tower this close (screen-width fraction) to the leaking
                        # stretch of a lane is "near" it (calibrated on dart/boomerang
                        # reach, ~0.06-0.12 of the width; longer-ranged towers count
                        # as near from further, which is the point of listing them)
NEAR_LISTED = 8         # towers listed per leak
EXIT_STRETCH = 0.25     # the part of a lane before the leak point that counts
SUMMARY_TOP = 5         # disagreements kept in the game's summary
OVER_RATED = 1.0        # a round rated at or above this that leaked: the model overrated it

# events the observer turns into decision lines: event name -> decision kind
PURCHASE_KINDS = {"place": "buy", "upgrade": "up", "sell": "sell", "sacrifice": "sell"}
OWN_EVENTS = ("dec", "leak_at", "mvg", "mvg_summary")


# ---------------------------------------------------------------------------
# pure helpers (offline tests, lossreport.py)
# ---------------------------------------------------------------------------

def cut(text, n=TEXT_MAX):
    """`text` as a string of at most n characters (None stays None)."""
    if text is None:
        return None
    text = str(text)
    return text if len(text) <= n else text[:n - 1] + "~"


def step_label(step):
    """A plan step in a few words: "upgrade d1 2-0-0", "place n0 ninja"."""
    if not isinstance(step, dict):
        return cut(step, 40)
    bits = [step.get("do"), step.get("id"), step.get("to") or step.get("kind") or step.get("path")]
    return " ".join(str(b) for b in bits if b not in (None, ""))


def short_wait(head, plan, idx):
    """A waiting line in few words: "plan step 7 {...} -> wait (None)" becomes
    "step 7 upgrade n2 2-0-4 -> wait" when the plan is at hand."""
    if head.startswith("plan step") and plan is not None and idx is not None and 0 <= idx < len(plan):
        result = head.rsplit("->", 1)[-1].split("(")[0].strip() if "->" in head else "wait"
        return f"step {idx} {step_label(plan[idx])} -> {result}"
    return head


def judge(margin, expected_lives, lost):
    """How the model's view of a round compares with what happened.

    margin: the model's margin as the round started (None: not rated);
    expected_lives: lives its full-strength simulation lets through (None:
    not asked, which is the case for a round rated 1 or more); lost: lives
    that really went. Returns (verdict, score):

      "over"   the model had the round holding (margin >= OVER_RATED, or a
               simulation that lets nothing through) and it leaked; scored by
               the lives lost, heavier the more sure the model was
      "under"  the model expected a leak that did not come; scored by half
               the lives expected
      "off"    both leaked, by different amounts; scored by the difference
      "ok"     they agree (score 0), or the round was not rated"""
    lost = lost or 0
    expected = expected_lives or 0
    if lost > 0 and ((margin is not None and margin >= OVER_RATED)
                     or (expected_lives is not None and expected_lives < 1)):
        return "over", lost * (1.0 + max(margin or 0.0, 0.0))
    if lost <= 0 and expected >= 1:
        return "under", expected * 0.5
    if lost > 0 and expected_lives is not None and abs(lost - expected) >= max(2.0, 0.5 * expected):
        return "off", abs(lost - expected)
    return "ok", 0.0


def summarize_mvg(rows, top=SUMMARY_TOP):
    """The game's model-versus-game summary from its mvg rows: counts of
    each verdict and the `top` biggest disagreements, worst first."""
    counts = {}
    for r in rows:
        counts[r.get("v", "ok")] = counts.get(r.get("v", "ok"), 0) + 1
    bad = sorted((r for r in rows if r.get("v", "ok") != "ok"), key=lambda r: -(r.get("score") or 0))
    keep = ("rnd", "v", "m", "exp", "expb", "lost", "pops", "score")
    return {"rounds": len(rows), "counts": counts,
            "worst": [{k: r[k] for k in keep if r.get(k) is not None} for r in bad[:top]]}


def mvg_rows(events):
    """The per-round model-versus-game rows of a journal: its mvg events, or,
    for a journal written before the trace, rows rebuilt from the round and
    leak events (no expected bloons then, the margin alone)."""
    rows = [e for e in events if e.get("ev") == "mvg"]
    if rows:
        return rows
    rounds = [e for e in events if e.get("ev") == "round" and not e.get("setup")]
    leaks = {}
    for e in events:
        if e.get("ev") == "leak":
            leaks[e.get("rnd")] = leaks.get(e.get("rnd"), 0) + (e.get("lost") or 0)
    out = []
    for e in rounds:
        rnd = e.get("rnd")
        if rnd is None:
            continue
        lost = leaks.get(rnd, 0)
        v, score = judge(e.get("margin"), None, lost)
        out.append({"ev": "mvg", "rnd": rnd, "m": _r(e.get("margin")), "lost": lost, "v": v, "score": round(score, 2),
                    "rebuilt": True})
    return out


class LaneMap:
    """The map's bloon lanes in screen fractions, for placing a leak.

    lanes: [(name, points, hittable)] - points an (n, 2) array of screen
    fractions along the lane from entrance to exit, hittable a bool per point
    (False under tunnels and off screen: where bloons cannot be shot)."""

    def __init__(self, lanes, scenarios=None):
        import numpy as np
        self.np = np
        self.lanes = []
        for name, pts, hit in lanes:
            pts = np.asarray(pts, float).reshape(-1, 2)
            hit = np.asarray(hit, bool)
            step = np.linalg.norm(np.diff(pts, axis=0), axis=1) if len(pts) > 1 else np.zeros(0)
            dist = np.concatenate([[0.0], np.cumsum(step)])
            prog = dist / dist[-1] if len(dist) and dist[-1] > 0 else np.zeros(len(pts))
            self.lanes.append({"name": name, "pts": pts, "hit": hit, "prog": prog})
        self.scenarios = scenarios      # scenario -> lane indices (None: every lane)

    @classmethod
    def from_track(cls, track):
        """The lanes of a dps_model.Track."""
        lanes = [(p.get("name"), track.proj.to_frac(p["xyz"]), p["hittable"]) for p in track.paths]
        return cls(lanes, getattr(track, "scenarios", None))

    def locate(self, fx, fy):
        """(lane index, progress 0..1, distance) of the lane point nearest the
        screen position, over every lane."""
        np = self.np
        best = None
        for i, lane in enumerate(self.lanes):
            if not len(lane["pts"]):
                continue
            d = np.hypot(lane["pts"][:, 0] - fx, lane["pts"][:, 1] - fy)
            j = int(d.argmin())
            if best is None or d[j] < best[2]:
                best = (i, float(lane["prog"][j]), float(d[j]))
        return best

    def lanes_in_use(self, track, rnd):
        """Indices of the lanes round `rnd` can come down (Track.scenarios_in)."""
        try:
            used = {i for s in track.scenarios_in(rnd) for i in track.scenarios[s]}
            return sorted(used) or list(range(len(self.lanes)))
        except Exception:
            return list(range(len(self.lanes)))

    def exit_of(self, i):
        """(fx, fy, progress) of the last point of lane `i` where bloons can still be hit."""
        lane = self.lanes[i]
        idx = [k for k, ok in enumerate(lane["hit"]) if ok] or [len(lane["pts"]) - 1]
        k = idx[-1]
        return float(lane["pts"][k][0]), float(lane["pts"][k][1]), float(lane["prog"][k])

    def distance_to_stretch(self, i, prog, fx, fy):
        """Distance from a screen position to lane `i` between progress
        `prog` - EXIT_STRETCH and the end."""
        np = self.np
        lane = self.lanes[i]
        sel = lane["prog"] >= prog - EXIT_STRETCH
        pts = lane["pts"][sel] if sel.any() else lane["pts"]
        return float(np.hypot(pts[:, 0] - fx, pts[:, 1] - fy).min())


def near_towers(lanes, lane_i, prog, towers, deltas, limit=NEAR_LISTED):
    """Towers within TOWER_NEAR of the stretch of lane `lane_i` that ends at
    progress `prog`, nearest first: [[tid, kind, crosspath, distance, pops,
    last pop change]]. `towers`: objects with tid, kind, x, y (and crosspath,
    pops); `deltas`: {tid: [pops, change, rounds]} as the round events
    recorded them."""
    out = []
    for p in towers:
        d = lanes.distance_to_stretch(lane_i, prog, p.x, p.y)
        if d <= TOWER_NEAR:
            last = deltas.get(p.tid) or [None, None, None]
            out.append([p.tid, p.kind, getattr(p, "crosspath", None), round(d, 3),
                        getattr(p, "pops", None), last[1]])
    out.sort(key=lambda r: r[3])
    return out[:limit]


def type_counts(groups, top=5):
    """[[bloon, count]] of a leak event's groups, biggest share first."""
    per = {}
    for g in groups or ():
        label = ("camo " if g.get("camo") else "") + ("fort " if g.get("fortified") else "") + str(g.get("bloon"))
        per[label] = per.get(label, 0) + (g.get("count") or 0)
    return [[k, v] for k, v in sorted(per.items(), key=lambda kv: -kv[1])[:top]]


# ---------------------------------------------------------------------------
# the live trace
# ---------------------------------------------------------------------------

class NullTrace:
    """The trace when no game journal runs: every call does nothing."""
    active = False

    def after_tick(self, *args, **kwargs):
        pass

    def finish(self):
        pass


NULL = NullTrace()
_current = NULL


def current():
    """The running game's trace, or NULL (also once its journal has closed)."""
    if _current is not NULL and _current.jr is not journal.current():
        return NULL
    return _current


def begin(match):
    """Start tracing the game `match` plays (called once, after the journal
    started); returns the trace. A failure here only means no trace."""
    global _current
    _current = NULL
    try:
        jr = journal.current()
        if not jr.active:
            return NULL
        tr = Trace(match, jr)
        tr.install()
        _current = tr
    except Exception:
        log.exception("could not start the decision trace - playing without it")
        _current = NULL
    return _current


class Trace:
    """One game's decision trace (module docstring)."""
    active = True

    def __init__(self, match, jr):
        self.match = match
        self.jr = jr
        self.off = False
        self.cash = self.lives = self.margin = None    # as of the last tick / round event
        self.rnd = None
        self._pending = None          # the last tick, written when the next one starts
        self._streak = None           # the wait being repeated (see _wait)
        self._n_game = 0
        self._n_round = {}            # round -> decision lines written
        self._dropped = 0             # lines the caps held back
        self._cons = {}               # what reinforce / surplus / the threat check did since the last tick
        self._open = None             # the round being played: {rnd, margin, exp, expb}
        self._mvg = []                # this game's mvg rows
        self._deltas = {}             # tid -> [pops, change, rounds] from the round events
        self._lanes = None            # LaneMap, built at the first leak
        self._lanes_failed = False

    # -- installing ----------------------------------------------------------
    def install(self):
        """Hook the journal's events and wrap the four methods whose results
        say what was considered (instance attributes: the classes stay as
        they are, and a fake without the method is left alone)."""
        self.jr.observers.append(self.on_event)
        ex = getattr(self.match, "ex", None)
        self._wrap(ex, "try_step", self._saw_step)
        self._wrap(ex, "_threat_tick", self._saw_threat)
        self._wrap(ex, "surplus", self._saw_surplus)
        self._wrap(self.match, "_reinforce", self._saw_reinforce)

    def _wrap(self, obj, name, record):
        """Replace obj.<name> by a function that calls it, then record(args,
        result). The wrapped call's own exceptions pass through unchanged."""
        orig = getattr(obj, name, None) if obj is not None else None
        if not callable(orig):
            return

        @functools.wraps(orig)
        def wrapper(*args, **kwargs):
            out = orig(*args, **kwargs)
            if not self.off:
                try:
                    record(args, out)
                except Exception:
                    self._fail("recording " + name)
            return out

        try:
            setattr(obj, name, wrapper)
        except (AttributeError, TypeError):
            pass

    def _fail(self, what):
        log.exception("decision trace failed (%s) - off for the rest of this game", what)
        self.off = True

    def _saw_step(self, args, result):
        """Executor.try_step(step, cash, rnd): a skipped step is a decision."""
        if result == "skip":
            ex = self.match.ex
            self._flush()
            self._dec("skip", step_label(args[0]), fr=cut(getattr(getattr(ex, "g", None), "fail_reason", None)),
                      due=getattr(ex, "idx", None))

    def _saw_threat(self, args, result):
        """Executor._threat_tick: None = nothing due, True = it bought, False = it holds."""
        if result is not None:
            self._cons["thr"] = "act" if result else "hold"

    def _saw_surplus(self, args, result):
        self._cons["su"] = bool(result)

    def _saw_reinforce(self, args, result):
        self._cons["rf"] = bool(result)

    # -- the hook in the match loop ------------------------------------------
    def after_tick(self, match, cash, rnd, lives, dropped, bought):
        """Called after every Executor.tick: remember what the plan did and
        what held it (written when the next pass begins, once reinforce and
        surplus have had their say)."""
        if self.off:
            return
        try:
            self._flush()
            ex = match.ex
            self.cash, self.rnd = cash, rnd
            self.lives = getattr(getattr(match, "_lives", None), "confirmed", lives)
            self.margin = getattr(match, "_margins", {}).get(rnd)
            if bought:
                self._cons = {}
                self._pending = None
                return
            waiting = getattr(ex, "waiting", None)
            if waiting is None:
                self._pending = None
                return
            self._pending = {"cash": cash, "rnd": rnd, "lv": self.lives, "m": self.margin,
                             "head": str(waiting).split(" - offered")[0], "plan": getattr(ex, "plan", None),
                             "idx": getattr(ex, "idx", None), "need": getattr(ex, "wait_cost", None),
                             "fr": getattr(getattr(ex, "g", None), "fail_reason", None),
                             "cons": self._considered(match, ex, rnd), "t": time.time()}
        except Exception:
            self._fail("tick")

    def _considered(self, match, ex, rnd):
        """What besides the plan was in play this pass (the cons key, only
        what is set), with reinforce's, surplus' and the threat check's own
        results since the last pass."""
        plan_first = getattr(ex, "plan_first", None)
        pairs = {"pf": plan_first() if callable(plan_first) else None,
                 "svt": getattr(ex, "saving_for_threat", None), "fh": getattr(ex, "firm_hold", None),
                 "hc": getattr(ex, "held_cash", None), "rh": getattr(ex, "reinforce_hold", None),
                 "ph": getattr(ex, "plan_hold_due", None),
                 "wk": getattr(match, "_weak_round", None) == rnd and rnd is not None,
                 "cr": match._in_crisis(rnd) if hasattr(match, "_in_crisis") else None,
                 "fy": str(getattr(ex, "waiting", "")).startswith("fill yields"),
                 "dfr": len(getattr(ex, "deferred", ()) or ())}
        out = {k: (round(v) if isinstance(v, float) else v) for k, v in pairs.items() if v}
        out.update(self._cons)
        self._cons = {}
        return out

    def _flush(self):
        """Write the pending tick as a wait line, folded into its streak."""
        tk, self._pending = self._pending, None
        if tk is None:
            return
        key = (tk["rnd"], tk["idx"], tk["head"], tk["fr"], tuple(sorted(
            (k, bool(v)) for k, v in tk["cons"].items() if k in ("svt", "fh", "hc", "rh", "ph", "wk", "cr", "fy"))))
        s = self._streak
        if s is not None and s["key"] == key:
            s["n"] += 1
            s["last"] = tk
            if tk["t"] - s["written"] >= REPEAT_S:
                self._write_streak(s)
            return
        self._close_streak()
        self._streak = {"key": key, "first": tk, "last": tk, "n": 1, "written": tk["t"]}
        self._dec("wait", cut(short_wait(tk["head"], tk["plan"], tk["idx"])), cash=tk["cash"], lv=tk["lv"], m=tk["m"], need=_money(tk["need"]),
                  fr=cut(tk["fr"], 40), due=tk["idx"], cons=tk["cons"] or None)

    def _write_streak(self, s):
        """The repeat line of a wait that goes on: how often, how long, the cash now."""
        last, first = s["last"], s["first"]
        s["written"] = last["t"]
        self._dec("wait", cut(short_wait(first["head"], first["plan"], first["idx"])), cash=last["cash"], lv=last["lv"], m=last["m"],
                  need=_money(last["need"]), due=first["idx"], n=s["n"], dt=round(last["t"] - first["t"], 1),
                  cons=last["cons"] or None)

    def _close_streak(self):
        s, self._streak = self._streak, None
        if s is not None and s["n"] > 1 and s["last"]["t"] > s["written"]:
            self._write_streak(s)

    # -- writing -------------------------------------------------------------
    def _dec(self, k, a, force=False, **fields):
        """Write one decision line, unless the caps hold it back (a purchase
        or a leak is never held back)."""
        rnd = self.rnd
        if not force and (self._n_game >= MAX_PER_GAME or self._n_round.get(rnd, 0) >= MAX_PER_ROUND):
            self._dropped += 1
            return
        self._n_game += 1
        self._n_round[rnd] = self._n_round.get(rnd, 0) + 1
        if "cash" not in fields:
            fields.update(cash=self.cash, lv=self.lives, m=self.margin)
        line = {key: v for key, v in fields.items() if v not in (None, {}, [])}
        self.jr.event("dec", k=k, a=a, **line)

    # -- the journal's events ------------------------------------------------
    def on_event(self, e):
        """Called with every journal event once written."""
        ev = e.get("ev")
        if self.off or ev in OWN_EVENTS:
            return
        try:
            if ev in PURCHASE_KINDS:
                self._purchase(e)
            elif ev == "place_failed":
                self._flush()
                self._dec("refuse", f"{e.get('kind')} {e.get('tid')}", fr=cut(e.get("reason"), 40), force=True)
            elif ev == "hold":
                self._flush()
                self._close_streak()
                self._dec("hold", cut(e.get("why")), cash=e.get("cash"), lv=self.lives, m=e.get("margin"),
                          force=True)
            elif ev == "round":
                self._round(e)
            elif ev == "leak":
                self._leak(e)
            elif ev == "game_end":
                self._end(e)
        except Exception:
            self._fail(f"event {ev}")

    def _purchase(self, e):
        """A place, upgrade or sell: one decision line with who asked, why,
        the cash and the plan step that was due."""
        self._flush()
        self._close_streak()
        why = e.get("why") or {}
        if e["ev"] == "place":
            what, cost = f"place {e.get('kind')} {e.get('tid')}", e.get("cost")
        elif e["ev"] == "upgrade":
            what = f"up {e.get('tid')} {e.get('cross_before')}->{e.get('cross_after')}"
            cost = e.get("cost")
        else:
            what, cost = f"sell {e.get('tid')} {e.get('kind')} {e.get('cross')}", e.get("spent")
        self._dec(PURCHASE_KINDS[e["ev"]], what, c=cost, src=why.get("source"), r=cut(why.get("reason")),
                  due=why.get("step_idx"), force=True)

    def _round(self, e):
        """A round snapshot: close the round just played with its mvg row,
        remember the pop changes, and rate the new round's expectation."""
        self._flush()
        self._close_streak()
        for tid, d in (e.get("pop_deltas") or {}).items():
            self._deltas[tid] = d
        if self._open is not None and not e.get("setup"):
            self._write_mvg(self._open, e.get("lives_lost_round") or 0, e.get("pop_deltas"))
        self.rnd, self.cash, self.lives, self.margin = e.get("rnd"), e.get("cash"), e.get("lives"), e.get("margin")
        exp = None
        try:
            fc = getattr(self.match, "forecast", None)
            exp = fc.expected_leaked(list(self.match.g.towers.values()), self.rnd) if fc is not None else None
        except Exception:
            exp = None
        self._open = {"rnd": self.rnd, "margin": e.get("margin"),
                      "exp": None if exp is None else exp[0], "expb": None if exp is None else exp[1]}

    def _write_mvg(self, o, lost, deltas):
        """The mvg line of the round `o` that has just ended with `lost` lives gone."""
        v, score = judge(o["margin"], o["exp"], lost)
        gains = [d[1] for d in (deltas or {}).values() if d and d[1] is not None and d[2] == 1]
        row = {"rnd": o["rnd"], "m": _r(o["margin"]), "exp": _r(o["exp"]),
               "expb": {k: round(n, 1) for k, n in (o["expb"] or {}).items() if n >= 0.05} or None,
               "lost": lost, "pops": sum(gains) if gains else None, "v": v, "score": round(score, 2)}
        row = {k: x for k, x in row.items() if x is not None}
        self._mvg.append(row)
        self.jr.event("mvg", **{**row, "rnd": o["rnd"]})

    def _leak(self, e):
        """A leak: where the bloons got out and which towers stood there."""
        self._flush()
        self._close_streak()
        rnd = e.get("rnd")
        at = self._place_leak(e)
        row = {"lost": e.get("lost"), "lives_after": e.get("lives_after"), "types": type_counts(e.get("groups")),
               **at}
        self.jr.event("leak_at", rnd=rnd, **{k: v for k, v in row.items() if v not in (None, [], {})})

    def _place_leak(self, e):
        """lane, lane_i, at, depth, src and the towers near, for a leak event:
        from the bloon watch's latest deepest blob, else from the lanes the
        round uses; {} when the map's lanes are not known."""
        lanes, track = self._lane_map()
        if lanes is None:
            return {}
        match = self.match
        towers = list(match.g.towers.values())
        t = e.get("t") or time.time()
        trail = [x for x in getattr(getattr(match, "watch", None), "trail", ()) if t - LEAK_TRAIL_S <= x[0] <= t + 1]
        if trail:
            _, depth, fx, fy = max(trail, key=lambda x: (x[1], x[0]))
            i, prog, dist = lanes.locate(fx, fy)
            return {"lane": lanes.lanes[i]["name"], "lane_i": i, "at": [round(fx, 3), round(fy, 3)],
                    "depth": round(depth, 2), "src": "watch",
                    "near": near_towers(lanes, i, prog, towers, self._deltas)}
        used = lanes.lanes_in_use(track, e.get("rnd"))
        near, seen = [], set()
        for i in used:
            for row in near_towers(lanes, i, lanes.exit_of(i)[2], towers, self._deltas):
                if row[0] not in seen:
                    seen.add(row[0])
                    near.append(row)
        near.sort(key=lambda r: r[3])
        return {"lane": "|".join(str(lanes.lanes[i]["name"]) for i in used), "src": "geometry",
                "near": near[:NEAR_LISTED]}

    def _lane_map(self):
        """(LaneMap, Track) of this game's map, built once; (None, None) when
        the forecast has no track (no geometry, or off)."""
        fc = getattr(self.match, "forecast", None)
        track = getattr(fc, "track", None)
        if track is None:
            return None, None
        if self._lanes is None and not self._lanes_failed:
            try:
                self._lanes = LaneMap.from_track(track)
            except Exception:
                self._lanes_failed = True
                log.exception("trace: the map's lanes could not be built")
        return self._lanes, track

    def _end(self, e):
        """The game ended: the last round's mvg row, the summary, and a note
        of the lines the caps held back."""
        self._flush()
        self._close_streak()
        if self._open is not None:
            lost = sum(x.get("lost") or 0 for x in self.jr.events
                       if x.get("ev") == "leak" and x.get("rnd") == self._open["rnd"])
            self._write_mvg(self._open, lost, None)
            self._open = None
        self.jr.event("mvg_summary", **summarize_mvg(self._mvg))
        if self._dropped:
            self.jr.event("dec", k="overflow", a=f"{self._dropped} decision lines held back by the caps")


def _r(x, n=2):
    return None if x is None else round(x, n)


def _money(x):
    return None if x is None else int(round(x))
