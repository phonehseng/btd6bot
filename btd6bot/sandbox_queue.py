"""The sandbox lab's experiment queue, state, result store and idle hook.

Nothing in this module touches the game: it is plain files and plain logic,
so every part of it is tested offline (tests/test_sandbox_queue_offline.py).
The live side (clicks, screenshots) is btd6bot/sandbox.py and
btd6bot/sandbox_procedures.py; the maths that turns results into calibration
proposals is btd6bot/sandbox_analysis.py. docs/sandbox_lab.md explains the
whole lab.

Files (all under data/sandbox/, committed except state.json)
------------------------------------------------------------
experiments.yaml   the QUEUE: what to measure, written by people (or tools).
                   One entry per experiment; see parse_queue() for the fields.
state.json         what the lab has done with each entry (attempts, status,
                   the result file). Local to this machine: not committed.
results/*.json     one file per finished (or failed) run, stamped with the
                   game version it was measured on (game_version_stamp()).
ui_state.json      what the first live run learned about the Sandbox screen
                   (spacing unit, toggle look, ...; sandbox.UiState).
proposals/*.json   calibration proposals made from results (never applied
                   automatically; sandbox_analysis.py).
reports/*.md       one human-readable report per experiment.

The idle hook
-------------
run_idle() is what the bot calls when the planner has nothing to play (the
"idle ~30 min" windows). Its rules, each one a test:
  * it does nothing unless the file SANDBOX_LAB exists in the project folder
    (the owner's switch; deleting the file also stops a running lab between
    two steps);
  * it never starts, and stops at once, when a medal game is playable
    (`medal_playable()` is asked before every experiment and after it);
  * it only starts an experiment whose estimated minutes fit into the time
    left of the idle window.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import yaml

log = logging.getLogger("sandbox")

ROOT = Path(__file__).resolve().parents[1]
SANDBOX_DIR = ROOT / "data" / "sandbox"
QUEUE_FILE = SANDBOX_DIR / "experiments.yaml"
STATE_FILE = SANDBOX_DIR / "state.json"
RESULTS_DIR = SANDBOX_DIR / "results"
PROPOSALS_DIR = SANDBOX_DIR / "proposals"
REPORTS_DIR = SANDBOX_DIR / "reports"
UI_STATE_FILE = SANDBOX_DIR / "ui_state.json"
PLACEMENT_DIR = SANDBOX_DIR / "placement"
ENABLE_FILE = ROOT / "SANDBOX_LAB"

# Experiment kinds and what each needs. `required` params must be present in
# the entry's `params`; `defaults` fill in the rest (so a short queue entry
# still describes a complete experiment). The procedures that run them are
# in sandbox_procedures.PROCEDURES; a test keeps the two tables in step.
KINDS = {
    "probe_ui": {
        "required": [],
        "defaults": {"map": "Monkey Meadow"},
        "what": "learn the Sandbox screen: grid, fields, pop line, locks (run first, once per game version)",
    },
    "crossing": {
        "required": [],
        "defaults": {"map": "Monkey Meadow", "bloons": ["red", "blue", "green", "yellow", "pink"],
                     "rounds": []},
        "what": "seconds a bloon (or a whole round) takes from spawn to exit with no towers",
    },
    "sight": {
        "required": ["map", "spots"],
        "defaults": {"kind": "sniper", "tiers": [0, 0, 0], "bloon": "red", "count": 40,
                     "spacing": 6, "control": None, "repeats": 1},
        "what": "how much of the track a line-of-sight tower really sees from a spot (pops vs model)",
    },
    "throughput": {
        "required": ["map", "tower"],
        "defaults": {"bloon": "red", "count": None, "spacing": None, "camo": False, "regrow": False,
                     "fortified": False, "support": [], "max_runs": 2, "speed": "fast"},
        "what": "pops a tower (kind, crosspath, spot) makes against a designed stream vs the model",
    },
    "opening": {
        "required": ["strategy"],
        "defaults": {"rounds": [6, 7, 8, 9, 10, 12, 15, 20, 24, 28, 33, 39], "difficulty": None,
                     "map": None, "cash_scale": 1.0},
        "what": "run a build's opening board against rounds 6-40 with the live game's own rounds",
    },
    "placement": {
        "required": ["map", "kinds"],
        "defaults": {"step": 0.03, "area": [0.02, 0.06, 0.85, 0.94], "mode": "probe", "spots": [],
                     "click_disagreements": True, "max_clicks": 40},
        "what": "which cells the game accepts for a tower kind (probe grid, then clicks to settle)",
    },
}

STATUSES = ("queued", "running", "done", "failed", "blocked")
BLOCKED_RETRY_S = 24 * 3600        # a blocked entry (sandbox locked on its map, ...) is retried after a day
RUNNING_STALE_S = 3 * 3600         # a "running" entry this old died with the bot: run it again
FAILED_RETRY_S = 6 * 3600          # a failed attempt waits this long before the next one


# ---------------------------------------------------------------------------
# The queue file
# ---------------------------------------------------------------------------

@dataclass
class Experiment:
    """One queue entry.

    id           unique, file-name safe ("sight_balance_start_sniper")
    kind         a key of KINDS
    params       what the procedure needs (KINDS[kind]["required"], plus the
                 kind's defaults for the rest)
    priority     lower runs first (1 = most valuable)
    needs        ids that must be `done` first (probe_ui before anything else)
    max_attempts failed runs allowed before the entry is left alone
    est_minutes  about how long the live run takes; the idle hook starts it
                 only when this fits into the idle window
    why          the question it answers (shown in the report)
    """
    id: str
    kind: str
    params: dict = field(default_factory=dict)
    priority: int = 5
    needs: list = field(default_factory=list)
    max_attempts: int = 3
    est_minutes: float = 8.0
    why: str = ""

    @property
    def map_name(self):
        """The map the experiment runs on (None: any map whose Sandbox is open)."""
        return self.params.get("map")


def parse_queue(text):
    """The queue from YAML text: a list of Experiment, validated.

    The file is a mapping with an `experiments:` list; each entry has `id`,
    `kind`, optional `priority`, `needs`, `max_attempts`, `est_minutes`,
    `why`, and everything else under `params:`. All problems are collected
    and raised together as one ValueError, so a bad edit shows every mistake
    at once."""
    doc = yaml.safe_load(text) or {}
    entries = doc.get("experiments") or []
    problems, out, seen = [], [], set()
    for i, e in enumerate(entries):
        where = f"entry {i} ({e.get('id', '?') if isinstance(e, dict) else '?'})"
        if not isinstance(e, dict):
            problems.append(f"{where}: not a mapping")
            continue
        eid, kind = e.get("id"), e.get("kind")
        if not eid or not re.fullmatch(r"[A-Za-z0-9_.-]+", str(eid)):
            problems.append(f"{where}: id must be letters, digits, _ . -")
            continue
        if eid in seen:
            problems.append(f"{where}: duplicate id")
        seen.add(eid)
        if kind not in KINDS:
            problems.append(f"{where}: unknown kind {kind!r} (known: {', '.join(KINDS)})")
            continue
        params = {**KINDS[kind]["defaults"], **(e.get("params") or {})}
        missing = [k for k in KINDS[kind]["required"] if params.get(k) in (None, "", [])]
        if missing:
            problems.append(f"{where}: missing params {missing}")
        out.append(Experiment(id=str(eid), kind=kind, params=params,
                              priority=int(e.get("priority", 5)), needs=list(e.get("needs") or []),
                              max_attempts=int(e.get("max_attempts", 3)),
                              est_minutes=float(e.get("est_minutes", 8.0)), why=str(e.get("why", "")).strip()))
    ids = {x.id for x in out}
    for x in out:
        for n in x.needs:
            if n not in ids:
                problems.append(f"{x.id}: needs unknown experiment {n!r}")
    if problems:
        raise ValueError("experiment queue problems:\n  " + "\n  ".join(problems))
    return out


def load_queue(path=None):
    """The queue file's experiments ([] when the file does not exist)."""
    path = Path(path or QUEUE_FILE)
    if not path.exists():
        return []
    return parse_queue(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# State: what happened to each entry
# ---------------------------------------------------------------------------

def load_state(path=None):
    """{experiment id: {"status", "attempts", "at", "result", "note"}}."""
    try:
        return json.loads(Path(path or STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state, path=None):
    path = Path(path or STATE_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def _status(state, exp_id, now):
    """The entry's effective status: a stale `running` counts as queued, a
    blocked or failed entry is held back for its retry delay."""
    s = state.get(exp_id) or {}
    status = s.get("status", "queued")
    age = now - s.get("at", 0)
    if status == "running" and age > RUNNING_STALE_S:
        return "queued"
    if status == "blocked" and age > BLOCKED_RETRY_S:
        return "queued"
    if status == "failed" and age > FAILED_RETRY_S:
        return "queued"
    return status


def pick_next(queue, state, now, budget_s=None, runnable=None):
    """The experiment to run next, or None.

    Order: priority (lower first), then queue order. An entry is skipped when
    it is not `queued` (done, running, blocked, failed and still cooling
    down), has used all its attempts, waits for an unfinished `needs`, does
    not fit into `budget_s` seconds (est_minutes), or `runnable(exp)` says
    the live game cannot run it now (e.g. its map's Sandbox is locked)."""
    done = {x.id for x in queue if _status(state, x.id, now) == "done"}
    ranked = sorted(enumerate(queue), key=lambda t: (t[1].priority, t[0]))
    for _, exp in ranked:
        if _status(state, exp.id, now) != "queued":
            continue
        if (state.get(exp.id) or {}).get("attempts", 0) >= exp.max_attempts:
            continue
        if any(n not in done for n in exp.needs):
            continue
        if budget_s is not None and exp.est_minutes * 60 > budget_s:
            continue
        if runnable is not None and not runnable(exp):
            continue
        return exp
    return None


def mark(state, exp, status, now, result=None, note="", refund=False):
    """Record a run's outcome in `state` (attempts count runs that started).
    refund: the run did not really happen (a medal game became playable and
    the lab stepped aside), so its attempt is given back."""
    s = state.setdefault(exp.id, {"attempts": 0})
    if status == "running":
        s["attempts"] = s.get("attempts", 0) + 1
    if refund:
        s["attempts"] = max(0, s.get("attempts", 0) - 1)
    s.update(status=status, at=now, note=note)
    if result:
        s["result"] = result
    return state


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

_STAMP_CACHE = []        # [time, stamp] of the last lookup of the installed game
_VERSION_RE = re.compile(rb"(?<![0-9.])(5[0-9]\.[0-9]{1,2})(?![0-9])")


def read_game_version(install):
    """({"version": "58.1", "steam_build": "27107919"}) of an installed game.

    The version text is the first "5x.y" string in BloonsTD6_Data/
    globalgamemanagers (Unity's player settings keep the application version
    there; 58.1 on 2026-12-07), the build id is Steam's, from the library's
    appmanifest_960090.acf two folders up. Either may be None."""
    out = {"version": None, "steam_build": None}
    install = Path(install)
    try:
        m = _VERSION_RE.search((install / "BloonsTD6_Data" / "globalgamemanagers").read_bytes())
        out["version"] = m.group(1).decode() if m else None
    except OSError:
        pass
    try:
        acf = (install.parents[1] / "appmanifest_960090.acf").read_text(errors="ignore")
        m = re.search(r'"buildid"\s+"(\d+)"', acf)
        out["steam_build"] = m.group(1) if m else None
    except (OSError, IndexError):
        pass
    return out


def game_version_stamp(install=None, source=None):
    """Which game these measurements belong to, as a dict.

    A measurement is only worth anything for the game version it was made
    on: towers and bloons change with updates (docs/update_2026-12-04.md).
    The stamp holds the game's version text and Steam build id
    (read_game_version) and the game_data bundle's file name (its hash
    changes with every content update; data/game_data/source.json, written
    by gamedata.refresh). Any part may be None; the stamp as a whole is what
    analysis compares (stamp_key). Finding the install runs PowerShell, so a
    lookup of the installed game is remembered for ten minutes."""
    cacheable = install is None and source is None
    if cacheable and _STAMP_CACHE and time.time() - _STAMP_CACHE[0] < 600:
        return dict(_STAMP_CACHE[1])
    stamp = {"version": None, "steam_build": None, "bundle": None}
    try:
        src = Path(source or ROOT / "data" / "game_data" / "source.json")
        stamp["bundle"] = json.loads(src.read_text(encoding="utf-8")).get("bundle")
    except (OSError, ValueError):
        pass
    try:
        if install is None:
            from .gamefiles import find_install
            install = find_install()
        if install:
            stamp.update(read_game_version(install))
    except Exception:           # a missing install must not stop a measurement
        pass
    if cacheable:
        _STAMP_CACHE[:] = [time.time(), dict(stamp)]
    return stamp


def stamp_key(stamp):
    """A short comparable string for a version stamp."""
    stamp = stamp or {}
    return "%s|%s|%s" % (stamp.get("version") or "?", stamp.get("steam_build") or "?",
                         (stamp.get("bundle") or "?")[-12:])


def result_path(exp_id, when=None, folder=None):
    """data/sandbox/results/<id>__<YYYYmmdd_HHMMSS>.json"""
    when = when or time.time()
    stamp = datetime.fromtimestamp(when).strftime("%Y%m%d_%H%M%S")
    return Path(folder or RESULTS_DIR) / f"{exp_id}__{stamp}.json"


def write_result(exp, outcome, measurements=None, flags=None, stills=None, started=None,
                 stamp=None, folder=None, now=None):
    """Write one run's result file and return its path.

    outcome: "ok" (measurements are usable), "aborted" (the lab stopped on an
    unrecognised screen, a medal game becoming playable, ...) or "error".
    flags: short strings for anything a reader must know ("pop line
    unreadable", "tier 4 locked in Sandbox", ...). stills: files kept under
    logs/sandbox_capture/ that show what the run saw."""
    now = now or time.time()
    doc = {"id": exp.id, "kind": exp.kind, "params": exp.params, "why": exp.why,
           "game": stamp if stamp is not None else game_version_stamp(),
           "started": started or now, "finished": now, "outcome": outcome,
           "flags": list(flags or []), "measurements": measurements or {}, "stills": list(stills or [])}
    path = result_path(exp.id, now, folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=1, default=_json_default), encoding="utf-8")
    return path


def _json_default(o):
    """numpy numbers and Paths in a result."""
    if hasattr(o, "item"):
        return o.item()
    if isinstance(o, Path):
        return str(o)
    if isinstance(o, (set, frozenset)):
        return sorted(o)
    raise TypeError(f"not JSON serialisable: {type(o).__name__}")


def load_results(folder=None, kind=None, exp_id=None, game=None, outcome="ok"):
    """Result documents, oldest first. game: only those measured on this
    version stamp (stamp_key); outcome None: every outcome."""
    out = []
    for f in sorted(Path(folder or RESULTS_DIR).glob("*.json")):
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if kind and doc.get("kind") != kind:
            continue
        if exp_id and doc.get("id") != exp_id:
            continue
        if outcome and doc.get("outcome") != outcome:
            continue
        if game and stamp_key(doc.get("game")) != game:
            continue
        doc["_file"] = f.name
        out.append(doc)
    return out


# ---------------------------------------------------------------------------
# The idle hook
# ---------------------------------------------------------------------------

def enabled(enable_file=None):
    """The owner's switch: the SANDBOX_LAB file exists."""
    return Path(enable_file or ENABLE_FILE).exists()


def finish(exp, outcome, measurements, flags, stills, started, err="", state_file=None,
           results_folder=None, now=None):
    """Write a run's result file and update the entry's state; returns the
    result's path. Outcome mapping: ok -> done, blocked -> blocked, aborted
    -> queued again with its attempt refunded (the lab stepped aside, the
    run did not really happen), anything else -> failed."""
    now = now or time.time()
    path = write_result(exp, outcome, measurements, flags, stills, started=started,
                        folder=results_folder, now=now)
    status = {"ok": "done", "blocked": "blocked", "aborted": "queued"}.get(outcome, "failed")
    state = load_state(state_file)
    save_state(mark(state, exp, status, now, result=path.name, note=err or ";".join(flags)[:200],
                    refund=outcome == "aborted"), state_file)
    return path


def run_idle(adapter, budget_s, queue=None, state_file=None, results_folder=None,
             enable_file=None, now=time.time, reraise=()):
    """Run queued experiments while the bot would otherwise idle.

    adapter provides the live side (a fake in the tests):
      adapter.medal_playable() -> bool   True when the planner has a game
      adapter.runnable(exp) -> bool      the live game can run it now
      adapter.stale(exp) -> bool         (optional) a finished entry whose result
                                         no longer holds (probe_ui after a game
                                         update) and must run again
      adapter.run(exp) -> (outcome, measurements, flags, stills)
    budget_s: seconds of the idle window. reraise: exception classes that
    must reach the caller (the bot's own stop requests, inputs.Aborted and
    FocusLost); the interrupted entry goes back to the queue with its attempt
    refunded. Returns the number of experiments
    that were started (the caller then re-plans: the game is at the main
    menu again afterwards)."""
    if not enabled(enable_file):
        return 0
    queue = load_queue() if queue is None else queue
    ran = 0
    deadline = now() + budget_s
    while enabled(enable_file):
        if adapter.medal_playable():
            log.info("sandbox lab: a medal game is playable - stopping")
            break
        state = load_state(state_file)
        stale = getattr(adapter, "stale", None)
        for x in queue:
            if stale and (state.get(x.id) or {}).get("status") == "done" and stale(x):
                state[x.id] = {"attempts": 0, "status": "queued", "at": now(), "note": "result is out of date"}
        exp = pick_next(queue, state, now(), budget_s=deadline - now(), runnable=adapter.runnable)
        if exp is None:
            break
        started = now()
        save_state(mark(state, exp, "running", started), state_file)
        log.info("sandbox lab: running %s (%s)", exp.id, exp.kind)
        try:
            outcome, measurements, flags, stills = adapter.run(exp)
            err = ""
        except reraise:
            save_state(mark(load_state(state_file), exp, "queued", now(), note="interrupted", refund=True),
                       state_file)
            raise
        except Exception as e:           # nothing else a lab run raises may reach the bot's main loop
            log.exception("sandbox lab: %s failed", exp.id)
            outcome, measurements, flags, stills, err = "error", {}, [f"{type(e).__name__}: {e}"[:200]], [], str(e)[:200]
        finish(exp, outcome, measurements, flags, stills, started, err, state_file, results_folder, now())
        ran += 1
        if outcome == "aborted":
            break
    return ran
