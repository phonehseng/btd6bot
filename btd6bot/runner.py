"""Top level: pick the next game, navigate to it, play it, record it, repeat."""
import logging
import time
from itertools import islice

import numpy as np

from . import hudstate
from . import layout as L
from . import progress
from . import towers as T
from .account import AccountState, canonical_map
from .achievements import Achievements
from .xpspend import forget_short, strategy_towers, sync_all, unlock_for_strategy, unlock_paragons
from .mk import Knowledge
from .identity import current_path, is_stale, load_for, mark_synced, read_user_id
from .choices import tower_chooser
from .game import Game
from .inputs import Aborted, FocusLost, Input, kill_requested
from .maplearn import MapModel
from .match import NO_DEFENCE_ERROR, Match, WeakBuild
from .menus import Menus
from .scanner import scan_placement, scan_water
from .screen import GameNotFound, Screen
from .strategy import PRICE_FAMILY, Executor, coverage, hero_for, invested_cash, load_all, usable
from .pick_policy import (STUCK_XP_REST_H, RetryJudge, SnapshotStore, choose_fallback, choose_soonest_rested,
                          choose_stuck_xp, drop_unfit_fallbacks, top_lines)
from .retry import STREAK_LIMIT, DeathRoundCheck, StaleCheck, loss_streak, version_birth
from .retry import counts as retry_counts
from .vision import norm

log = logging.getLogger("runner")

MODE_BUTTON_TEXT = {
    "standard": "standard", "primary_only": "primaryonly", "deflation": "deflation",
    "military_only": "militaryonly", "apopalypse": "apopalypse", "reverse": "reverse",
    "magic_only": "magicmonkeysonly", "double_hp": "doublehpmoabs", "half_cash": "halfcash",
    "abr": "alternatebloonsrounds", "impoppable": "impoppable", "chimps": "chimps",
}

# mode button icon centres on each difficulty's mode screen (calibrated live
# 2026-10-21, 1920x1200); OCR misreads the two-line labels ("MAGIGMONKeYS")
MODE_BUTTON_POS = {
    "standard": (0.313, 0.55),
    "primary_only": (0.5, 0.42), "deflation": (0.688, 0.41),
    "military_only": (0.5, 0.42), "apopalypse": (0.688, 0.41), "reverse": (0.5, 0.68),
    "magic_only": (0.5, 0.42), "double_hp": (0.688, 0.42), "half_cash": (0.875, 0.42),
    "abr": (0.5, 0.69), "impoppable": (0.688, 0.69), "chimps": (0.875, 0.69),
}

ROOT_DIR = __import__("pathlib").Path(__file__).resolve().parents[1]
ID_CHECK_EVERY = 10                   # games between account (User ID) checks
ACH_EVERY = 24 * 3600                  # seconds between full achievement scans (badge claims in between)
PAUSE_FILE = ROOT_DIR / "PAUSE"        # create it to park the bot at the main menu
# The owner's pick for the next game: a line "Map / mode [/ strategy]", e.g.
# "Alpine Run / chimps". Played once (the file is removed when the game is
# chosen) ahead of the planner's order; a beaten or unplayable pick is
# ignored with a log line and the planner's order is used. A one-life pick
# (Impoppable, CHIMPS) under its win-chance bar is refused unless the line
# ends with "!force", e.g. "Alpine Run / chimps !force".
NEXT_FILE = ROOT_DIR / "NEXT"
FORCE_TAG = "!force"
# One-life games that lost and are being fixed: one "Map / mode / strategy"
# line each, e.g. "Firing Range / chimps / firingrange_chimps". Each line is
# played (forced, as a NEXT line ending "!force") once per version of its
# build - the build's loaded content plus the line itself - and not again
# until that changes. In between the bot plays its usual medals instead of
# replaying a game the model already expects to lose (owner, 2026-11-13:
# "work on easier medals in between solutions while immediately going for
# chimps when it updates"). Only the line and the build count - not the play
# code, which lands many times a day; a code fix that leaves the build alone
# is retried by editing the line, e.g. appending " # rev 2" - and a changed
# line is played only if the round it last died on now rates 1.0 or more
# (retry.DeathRoundCheck). A
# beaten line is skipped (never replay) and can be deleted. The same
# once-per-version idea covers every other mode through retry.py (a build
# that lost twice in a row unchanged is not picked again).
CHIMPS_WATCH_FILE = ROOT_DIR / "CHIMPS_WATCH"
CHIMPS_WATCH_STATE = ROOT_DIR / "logs" / "chimps_watch_tried.json"
# A build whose base_success for a mode is this or less is parked: kept as a
# record after a better build replaced it, never what a CHIMPS_WATCH line
# should play. Spring Spring CHIMPS (2026-11-13 03:35, loss case
# 20261113_040648_SpringSpring_chimps): the watch line named the parked
# springspring_chimps (base_success 0.05, "does not reach round 95 there",
# nine losses) instead of springspring_chimps_guide, and the game was lost
# on round 95 as the nine before it.
PARKED_SUCCESS = 0.05
from .status import STATE_FILE, set_state  # noqa: E402,F401


ACH_STAMP = ROOT_DIR / "logs" / "achievements_scanned_at.txt"
# time of the full scan after which the ribbon's badge was still lit: the
# badge is then ignored until the next full scan (see _achievements_if_due)
ACH_MUTE = ROOT_DIR / "logs" / "achievements_badge_muted.txt"
MEDAL_SWEEP_EVERY = 24 * 3600          # seconds between map-select medal sweeps per account
# An audit asked for between the daily sweeps (a map our notes call
# black-bordered is picked, or a card disagrees with our notes) waits at least
# this long after the last sweep, so a disagreement the sweep cannot settle
# (a card it cannot read clearly) does not page through the maps every game.
MEDAL_AUDIT_GAP = 3600
# Waiting (nothing to play, an error loop, PAUSE): the supervisor's watchdog
# (run_forever.ps1) kills a bot whose logs/bot.log and logs/state.txt have not
# changed for 10 minutes, so long waits refresh the status this often.
IDLE_STATUS_EVERY = 120
IDLE_NAP_S = 1800                      # nap when the planner has nothing to play (Bot.idle_seconds)
IDLE_NAP_MIN_S = 60                    # ... at least this long, however soon a retry is due
IDLE_POLL = 5                        # seconds between checks for PAUSE / new code while waiting
# Consecutive game-loop errors, kept on disk so a restart does not reset them
ERROR_FILE = ROOT_DIR / "logs" / "error_streak.json"
ERROR_STREAK_WAIT = 3                  # the same error this many games in a row = a bot bug
ERROR_BENCH_AFTER = 2                  # failures of one map/mode before it is benched
# A no-income build left before Play (match.WeakBuild) is benched for a day;
# the same unchanged build left again doubles that, up to a week. The model's
# verdict on an unchanged build does not change from one day to the next
# unless the model itself is edited (WEAK_VERDICT_MODULES below):
# Cargo (0.63), Quad (0.06), Castle Revenge (0.32-0.42) and Party Parade
# (0.06) Deflation were each opened, built and left on three days of
# 2026-11-06..10, about six minutes of play time per visit.
WEAK_BENCH_HOURS = 24
# With every open medal benched, a map/mode benched after a loss at least
# this long ago is played again rather than idling (Bot._retry_benched).
BENCH_RETRY_AFTER_H = 1.0
LOSS_BENCH_HOURS = 12                  # how long a lost game sits out
RETRYABLE_BENCHES = frozenset({"defeat", "loss", "unfinished game"})
WEAK_BENCH_MAX_HOURS = 7 * 24
# The modules the verdict before Play is computed by (match.too_weak_to_start
# reads forecast.worst, which plays the rounds in dps_model on gamemodel's
# numbers). An edit to any of them may change the verdict on an unchanged
# build (model_fingerprint, Bot._lift_outdated_weak_benches).
WEAK_VERDICT_MODULES = ("dps_model.py", "forecast.py", "gamemodel.py")
# ... but a weak bench sits at least this long before a changed model lifts
# it, so a day of model edits does not open, build and leave the same map
# after every one of them (about three minutes a visit).
WEAK_RECHECK_AFTER_H = 6.0
WEAK_BENCH_MARK = " rated "            # in the `why` of a bench set by _left_before_play


def build_fingerprint(strat):
    """A short hash of a strategy's whole definition (the dict load_all gives).
    Any edit to the build - a spot, a step, a tower - changes it."""
    import hashlib
    import json
    text = json.dumps(strat, sort_keys=True, default=str)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def model_fingerprint(folder=None):
    """A short hash of the damage model's code (WEAK_VERDICT_MODULES in
    `folder`, the btd6bot package by default). Any edit to the model changes
    it; a module that cannot be read counts as empty."""
    import hashlib
    from pathlib import Path
    folder = Path(folder) if folder else Path(__file__).resolve().parent
    digest = hashlib.sha1()
    for name in WEAK_VERDICT_MODULES:
        try:
            digest.update((folder / name).read_bytes())
        except OSError:
            pass
    return digest.hexdigest()[:12]


def weak_bench_hours(previous, strategy_id, fingerprint, model=None):
    """How long to bench a map/mode whose build was just left before Play,
    and the record to keep for next time.

    `previous` is the record kept from the last time this map/mode was left
    (None if never). Left again with the same, unchanged build under the
    same damage model (`model`, a model_fingerprint), the bench doubles
    (24 h, 48 h, 96 h, then a week); another strategy, an edited build or an
    edited model starts again at a day, so a fix is tried the next day."""
    previous = previous or {}
    same = previous.get("build") == [strategy_id, fingerprint] and previous.get("model") == model
    n = previous["n"] + 1 if same else 1
    hours = min(WEAK_BENCH_HOURS * 2 ** (n - 1), WEAK_BENCH_MAX_HOURS)
    return hours, {"n": n, "build": [strategy_id, fingerprint], "model": model}


def outdated_weak_benches(records, reasons, benches, model, now):
    """The benched map/modes ("Map|mode" keys) whose weak-build verdict came
    from a damage model that has been edited since.

    Why: on 2026-11-11 11:19 `solo_dart` on Party Parade Deflation was left
    before Play, "round 31 rated 0.06". The model was corrected that evening
    (a lone blimp takes one lane, each round rated on its own paths), and at
    01:50 the same unchanged build rated 1.20 and won without losing a life.
    Erosion, Dark Dungeons and Midnight Mansion Deflation, left at the same
    0.06 at 17:05-17:15, stayed benched for two days on the old verdict - at
    01:56 they were all the planner had, and the bot napped for an hour.

    records: <account>.weak.json ({key: {n, build, model}}; a record from
             before the model was noted has no "model" and counts as old).
    reasons: the bench reasons ({key: {why, since}}).
    benches: the running benches ({key: end time}).
    model:   model_fingerprint() of the code this bot runs.
    A bench is named only when it is the weak-build one (WEAK_BENCH_MARK in
    its reason - a later defeat's bench is left alone) and has sat for
    WEAK_RECHECK_AFTER_H."""
    out = []
    for key, rec in records.items():
        reason = reasons.get(key) or {}
        if key not in benches or WEAK_BENCH_MARK not in str(reason.get("why", "")):
            continue
        if rec.get("model") == model:
            continue
        if now - (reason.get("since") or 0) >= WEAK_RECHECK_AFTER_H * 3600:
            out.append(key)
    return sorted(out)


def _read_stamp(path):
    """Unix time stored in a small text file, 0.0 if missing or unreadable."""
    try:
        return float(path.read_text().strip())
    except (OSError, ValueError):
        return 0.0


def _write_stamp(path, t):
    try:
        path.write_text(str(t))
    except OSError:
        pass


def _ach_last():
    return _read_stamp(ACH_STAMP)


def _ach_mark(t):
    _write_stamp(ACH_STAMP, t)


def _medal_sweep_file(uid):
    """Per account, next to its state file (like identity's .synced stamp)."""
    return ROOT_DIR / "data" / "accounts" / f"{uid}.medals_swept"


def _medal_sweep_due(uid, now=None):
    """Has this account's map-select medal sweep not run for a day?"""
    return (now or time.time()) - _read_stamp(_medal_sweep_file(uid)) > MEDAL_SWEEP_EVERY


def apply_card_audit(account, found, now=None):
    """Make the account's medals match the map cards read by a medal scan.

    found: {map name: [(medals, frame_kind), ...]} - the card's first read
    and, for cards medals.wants_second_look picked, a second one. Each card
    goes through medals.audit_card: unclear cards change nothing, medals a
    card clearly shows are added, medals it clearly does not show are removed
    once a second read agrees, except ones the bot won in the last
    medals.RECENT_WIN_GUARD. Every change is logged per map and mode.
    Returns {"added": n, "removed": n}."""
    from .medals import audit_card, recent_wins
    now = time.time() if now is None else now
    just_won = recent_wins(account.history, now)
    added = removed = 0
    unsure, kept = [], []
    for name, reads in found.items():
        m = canonical_map(name)
        rec = account.medals.setdefault(m, {})
        res = audit_card(rec, reads, protected={mode for mp, mode in just_won if mp == m})
        if res["unsure"]:
            unsure.append(name)
            continue
        for mode in res["add"]:
            rec[mode] = True
            added += 1
        for mode in res["remove"]:
            rec.pop(mode, None)
            removed += 1
            log.warning("medal scan: %s %s removed - the card does not show it", m, mode)
        for mode in res["guarded"]:
            log.info("medal scan: %s %s not on the card yet, kept - the bot won it moments ago", m, mode)
        kept += [f"{m} {mode}" for mode in res["kept"]]
        if res["add"]:
            log.info("medal scan: %s adopted from the card: %s", m, ", ".join(res["add"]))
    if unsure:
        log.info("medal scan: cards not read clearly, left as they are: %s", ", ".join(unsure))
    if kept:
        log.info("medal scan: medals on record the cards did not show, kept until a "
                 "second read agrees: %s", ", ".join(kept))
    return {"added": added, "removed": removed}


def _load_errors():
    """{"sig": last error signature, "streak": times in a row, "maps":
    {"map|mode": failures}} from ERROR_FILE (empty when missing)."""
    import json
    try:
        d = json.loads(ERROR_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    return {"sig": d.get("sig"), "streak": int(d.get("streak", 0)), "maps": dict(d.get("maps", {}))}


# The game being played, kept on disk while it runs. A bot that was stopped
# or killed on the game's Victory screen (2026-10-23: Karts N Darts Easy was
# won, the bot hung there and was restarted, the win was never written down
# and the map was played again) finds it at the next start and records the win.
GAME_FILE = ROOT_DIR / "logs" / "game_in_progress.json"


def _note_game_started(plan):
    import json
    try:
        GAME_FILE.write_text(json.dumps({"map": plan.map, "mode": plan.mode_key,
                                         "strategy": plan.strategy_id, "t": time.time(),
                                         "version": getattr(plan, "version", None)}),
                             encoding="utf-8")
    except OSError:
        log.warning("could not note the game in progress")


def xp_focus(plan, strat):
    """What this game is biased toward for tower XP, in words for the HUD,
    or None: an XP build's `xp_target` (surplus cash goes into that tower
    first) and the planner's paragon focus (it chose this game partly
    because its towers feed a paragon)."""
    import re
    parts = []
    target = strat.get("xp_target") if isinstance(strat, dict) else None
    if target:
        parts.append(f"{target} - surplus goes into it first")
    m = re.search(r"paragon focus: (.+?\))\)?(,|$)", getattr(plan, "reason", "") or "")
    if m:
        parts.append(f"paragon: {m.group(1)}")
    return "; ".join(parts) or None


def _note_game_over():
    from .status import set_focus
    set_focus(None)
    try:
        GAME_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def _game_in_progress():
    """(map, mode, strategy) of the game the last bot started and never
    finished, or None."""
    import json
    try:
        g = json.loads(GAME_FILE.read_text(encoding="utf-8"))
        return g["map"], g["mode"], g["strategy"]
    except (OSError, ValueError, KeyError):
        return None


def _one_life(mode):
    """Is `mode` a one-life mode (Impoppable, CHIMPS: strategy rules "one_life")?"""
    from .strategy import rules
    return bool(rules(mode).get("one_life"))


def _game_version():
    """The play version (retry.play_version) noted with the game in
    progress, or None."""
    import json
    try:
        return json.loads(GAME_FILE.read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError, AttributeError):
        return None


def _note_game_stopped():
    """The owner stopped the bot mid-game (STOP/HOLD): the game in progress
    is marked so the next start does not count it as a loss."""
    import json
    try:
        g = json.loads(GAME_FILE.read_text(encoding="utf-8"))
        g["stopped"] = True
        GAME_FILE.write_text(json.dumps(g), encoding="utf-8")
    except (OSError, ValueError):
        pass


def _game_was_stopped():
    import json
    try:
        return bool(json.loads(GAME_FILE.read_text(encoding="utf-8")).get("stopped"))
    except (OSError, ValueError):
        return False


def _save_errors(errors):
    import json
    try:
        ERROR_FILE.parent.mkdir(exist_ok=True)
        ERROR_FILE.write_text(json.dumps(errors, indent=1), encoding="utf-8")
    except OSError:
        pass


def _error_signature(e):
    """Which bug an exception is: its type and the bot function that raised
    it. The message is left out on purpose, as it may name the map: the same
    bug on 13 maps must count as one streak, not 13 different errors."""
    import traceback
    from pathlib import Path
    frames = [f for f in traceback.extract_tb(e.__traceback__) if "btd6bot" in f.filename]
    where = f"{Path(frames[-1].filename).name}:{frames[-1].name}" if frames else "?"
    return f"{type(e).__name__} in {where}"


def outside_cause(outcome, screen):
    """Why a game that was not won is not the map's (or the plan's) fault,
    else None. Such a game is neither recorded as a loss nor benched.
      * "abandoned": match.py saw the menus come back mid-game while the bot
        still had more than 20 lives (it calls that "abandoned", fewer is a
        "defeat"). Log evidence: Tree Stump medium ended at round 59 of 60
        with 149 lives (2026-10-22 01:39) and was benched 12 h as a loss.
      * the title or account screen after the game: someone signed in to
        another account mid-game (the game restarts to its title screen)."""
    if outcome == "abandoned":
        return "left the game with more than 20 lives"
    if screen in ("title", "account"):
        return f"the game went to the {screen} screen"
    return None


def tab_first_pages(reads):
    """Map-select category tab -> names on its first page, keeping only the
    tabs whose page is unambiguous. reads: {category: set of normalised
    names read right after clicking that tab}. Two tabs that read two or more
    of the same names did not both switch pages (a locked tab, a click lost
    in a transition): neither can tell its category apart, so both become
    empty. Before, the last of them won: Expert's read of the Beginner page
    put six Beginner maps under "expert" on both accounts."""
    out = dict(reads)
    for a in reads:
        for b in reads:
            if a < b and len(reads[a] & reads[b]) >= 2:
                out[a], out[b] = set(), set()
    return out


def page_category(keys, names, first_pages, current, known):
    """Category of one map-select page (every category starts on a new page,
    so a page holds a single category):
      1. the category of the known maps on it, when at least two agree and
         none disagrees (known: {map: category}, the game's own data),
      2. else the one tab whose first page shares two or more names with it,
      3. else the page continues the current category (None before any).
    keys: the page's normalised label texts; names: the maps they matched."""
    from collections import Counter
    votes = Counter(known[n] for n in names if n in known)
    if len(votes) == 1 and sum(votes.values()) >= 2:
        return next(iter(votes))
    tabs = [cat for cat, first in first_pages.items() if first and len(keys & first) >= 2]
    return tabs[0] if len(tabs) == 1 else current


def _code_imports():
    """Does the code on disk import (and do the strategies load) in a fresh interpreter?"""
    import subprocess
    import sys
    try:
        r = subprocess.run([sys.executable, "-c",
                            "import btd6bot.runner, btd6bot.strategy as s; s.load_all()"],
                           cwd=str(ROOT_DIR), capture_output=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
        return r.returncode == 0
    except Exception:
        return False


BATCH_STRATEGY_DIRS = ("optimized", "maps")   # written in batches: no reload per file


def _code_stamp():
    """Latest modification time of the bot's code and strategy files.

    strategies/optimized and strategies/maps are left out: a batch of
    tools/optimize_builds.py, or research agents writing map builds, add a
    file every minute or two, and each one made the bot exit and reload
    between games (2026-10-22). Their builds are re-read in-process between
    games instead (see _batch_stamp and BotRunner._reload_batch_builds)."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    files = list((root / "btd6bot").glob("*.py")) + [
        f for f in (root / "strategies").rglob("*.yaml") if f.parent.name not in BATCH_STRATEGY_DIRS]
    # capture-first calibrations: a person confirming one makes its build
    # ready, which only a fresh load sees (planner_specs)
    files += [f for f in (root / "data" / name for name in CALIBRATION_FILES) if f.exists()]
    # the game model's stamp: written only when a game update was extracted
    # (gamemodel.refresh at start-up), so the bot then restarts with fresh
    # tables instead of keeping numbers other modules derived from the old ones
    files += [f for f in (root / "data" / "game_model" / "source.json",) if f.exists()]
    return max((f.stat().st_mtime for f in files), default=0)


# Calibration files of the capture-first achievement routines (goldenticket,
# paragon, targetpoint): the bot reloads when one changes (_code_stamp).
CALIBRATION_FILES = ("golden_ticket.json", "paragon_ui.json", "target_point_calibration.json")


def _batch_stamp():
    """Latest modification time of the batch-written builds
    (strategies/optimized and strategies/maps), which _code_stamp leaves out.

    Why it exists: on 2026-11-07 a new Frozen Over CHIMPS build was merged
    into strategies/maps at 04:37 and a NEXT file asked for that game at
    04:43, but the bot had loaded its strategies at 03:27 and never re-read
    them - it played the OLD build (the one that had already lost at round
    56) and lost at round 95. A change here does not need a restart, only a
    fresh load_all(), so the runner re-reads the builds between games."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "strategies"
    files = [f for d in BATCH_STRATEGY_DIRS for f in (root / d).rglob("*.yaml")]
    return max((f.stat().st_mtime for f in files), default=0)


def game_difficulty(plan):
    """The price table the in-game model (Game) uses for `plan`: the mode's
    price family (strategy.PRICE_FAMILY), not the difficulty button.

    CHIMPS is a Hard mode in the game (prices x1.08, gamemodel.MODE_MODS),
    not Impoppable (x1.2). Pricing it as Impoppable expected Obyn at $780
    (he costs $700) and a Super Monkey at $3,000 ($2,700); with a 2-0-2
    village the panel prices then fell below every discount the tier reader
    allows (Game._tier_for_price), so a drifted tier could not be put right
    (the Polyphemus CHIMPS loss). Menus still click plan.difficulty and
    plan.mode, so CHIMPS is still the mode started."""
    fallback = plan.difficulty if plan.difficulty in ("easy", "medium", "hard") else "hard"
    return PRICE_FAMILY.get(plan.mode_key, fallback)


def _tested(account, sid, mode):
    """Has this strategy won this mode on this account before?"""
    for key, st in (account.strategy_stats or {}).items():
        if sid in key and mode in key and st.get("wins", 0) > 0:
            return True
    return False


def damage_kinds(strat):
    """Tower kinds a plan places to do its damage: role "dps" (the default
    role), not support/exit/far towers (villages, alchemists' buffs, spike
    factories at the exit, farms). Used by the planner's map fit."""
    kinds = []
    for st in strat.get("plan", []) + strat.get("fill", []):
        kind = st.get("kind")
        if st.get("do") == "place" and kind and kind != "hero" and st.get("role", "dps") == "dps":
            if kind not in kinds:
                kinds.append(kind)
    return kinds


def placed_counts(strat):
    """{kind: how many towers of it the `plan` places} (heroes left out).
    The planner checks a water build's subs against the room the map's
    water has for them (mapfit "room", planner._water_towers_have_no_spot)."""
    counts = {}
    for st in strat.get("plan", []):
        kind = st.get("kind")
        if st.get("do") == "place" and kind and kind != "hero":
            counts[kind] = counts.get(kind, 0) + 1
    return counts


def planner_specs(strats, account):
    from .planner import StrategySpec
    from .strategy import achievement_strategies
    specs = []
    wanted = set(achievement_strategies(strats, Achievements.load()))
    # Games count toward a build's win chance only on the version it has
    # now (retry.py): an edit to the build or to the play code starts it
    # again from its prior. The Impoppable map builds rebuilt on 2026-12-06
    # kept the ids whose old versions had lost 2-4 games each, and those
    # losses (with the calibration they fed: x0.3) held them at p 0.005-0.09
    # (patspond_impoppable: prior 0.68, record 0-4, x0.3), so the rebuilt plans would
    # rarely have been picked. Like a hand-set `revised` stamp, the version's
    # birth hides only older games; a later hand stamp still wins.
    from .retry import version_stamps
    stamps = version_stamps(strats)
    for s in strats.values():
        p = s.get("planner") or {}
        allow = s["id"] in wanted
        if s.get("achievement") and not allow:
            continue  # achievement plans only while their achievement is wanted
        boosts = getattr(account, "boosts", None) or {}
        if any(not boosts.get(b) for b in s.get("needs_boosts") or ()):
            continue  # an optimized build planned on income this account lacks
        modes = [m for m in s.get("modes", []) if usable(s, m, account, allow_achievement=allow)[0]]
        # only modes whose threats (camo, lead, MOAB ... DDT) this build answers
        # with the upgrades this account has actually unlocked
        modes = [m for m in modes if coverage(s, m, account)[0]]
        if not modes:
            continue
        # Full upgrade requirements: the planner lowers the win chance for
        # upgrades not yet unlocked (unknown = locked), it no longer blocks.
        reqs = dict(p.get("towers") or {})
        base = {m: v for m, v in (p.get("base_success") or {}).items() if m in modes}
        bot_ready = s.get("bot_ready")
        if s.get("achievement") and bot_ready:
            # an achievement build ready at load can stop being ready between
            # games without its file changing: a capture-first try was saved
            # (Cave Monkey then waits for its confirmation), so it is asked
            # again. (The other way - a calibration file confirmed - takes a
            # reload: usable() above keeps refusing a build loaded not ready.)
            from .strategy import readiness
            bot_ready = not readiness(s)
            if not bot_ready:
                continue
        hero = hero_for(s, account)
        if s.get("hero") and hero != s["hero"]:
            # the plan leans on a hero we do not own yet: be less sure of it
            base = {m: v * 0.85 for m, v in base.items()}
        # untested on this account: never trust a declared Hard+ prior above 0.85
        for m in base:
            if m not in ("easy", "primary_only", "medium") and not _tested(account, s["id"], m):
                base[m] = min(base[m], 0.85)
        specs.append(StrategySpec.from_any({
            "id": s["id"],
            "towers": reqs,
            "modes": modes,
            "base_success": base,
            "heroes": [hero],
            "achievement": s.get("achievement"), "bot_ready": bot_ready,
            "map": s.get("map"), "constraints": s.get("constraints"),
            "wins_needed": s.get("wins_needed"),
            "maps": p.get("maps"), "excluded_maps": p.get("excluded_maps"),
            "excluded_by_mode": p.get("excluded_by_mode"),
            "categories": p.get("categories"), "minutes": p.get("minutes"),
            # tower XP follows invested cash: which towers this game levels up
            "cost_share": invested_cash(s),
            # the towers that do the damage: can they reach this map's track?
            "dps_kinds": damage_kinds(s),
            # how many of each tower the plan places: is there water for them?
            "placed": placed_counts(s),
            # a generated solo XP build: calibrated with the whole family
            "xp_target": s.get("xp_target"),
            # games before the build's last repair do not count (build_record)
            "revised": max(str(p.get("revised") or ""), stamps.get(s["id"], "")) or None,
            # an achievement plan on a map's proven build (strategy.extends_problems)
            "extends": s.get("extends"),
        }))
    return specs


def _looks_like_map_name(text):
    """A plausible map title (letters, digits, spaces, ' # &), not OCR debris
    such as a medal count or a hero level."""
    import re
    t = text.strip()
    return len(re.sub(r"[^A-Za-z]", "", t)) >= 4 and re.fullmatch(r"[A-Za-z0-9 '#&.!-]+", t) is not None


def beginner_before_safe_mode(cands, benched):
    """The games safe mode lets through ahead of its confident games: open
    medals on a planner.CHIMPS_FIRST_CATEGORY (Beginner) map that clear their
    own bar and are not benched (`benched(map, mode)`) - in the planner's
    order. A CHIMPS game also needs a build made for its map
    (planner.is_own_map_build).

    The owner (2026-11-05 15:30) chose this for the Beginner CHIMPS builds
    when told that safe mode (64 wins to leave) plays only games at
    p >= CONFIDENT_P while an untested map build is capped just under it.
    On 2026-11-06 the map cards showed that the Beginner maps without a
    black border also lack Apopalypse and Half Cash (a misread medal sweep
    had recorded them as earned); their black borders are the owner's first
    goal too, so every open Beginner medal goes first. Everything else in
    safe mode is unchanged."""
    from .planner import CATEGORY_EASE, CHIMPS_FIRST_CATEGORY, is_own_map_build
    ease = CATEGORY_EASE[CHIMPS_FIRST_CATEGORY]
    return [c for c in cands
            if c.ease == ease and getattr(c, "ok", False)
            and getattr(c, "tier", None) not in (None, "LAST", "ACH")   # ACH: a replay, no medal
            and (c.mode != "chimps" or is_own_map_build(c.s, c.map))
            and not benched(c.map, c.mode)]


RUNNER_UPS = 4    # runner-up games the big HUD lists under the planner's pick


def _show_choice(pick, phase, others):
    """The planner's pick and its runner-ups for the big HUD (hudstate.py);
    `others` yields the remaining candidates, best first (only the first
    RUNNER_UPS are taken from it). Observe only."""
    def brief(c):
        return {"map": c.map, "mode": c.mode, "strategy": c.s.id, "p": round(c.p, 3),
                "score": round(c.score, 1), "minutes": round(c.minutes, 1), "tier": getattr(c, "tier", None)}
    try:
        hudstate.update(force=True, planner={"phase": phase, "pick": dict(brief(pick), notes=list(pick.notes)),
                                             "runner_ups": [brief(c) for c in islice(others, RUNNER_UPS)]})
    except Exception:
        log.exception("HUD planner note failed - carrying on")


def _title_fits(target, t):
    """map_title_matches' letter test for norm()ed `target` and title `t`."""
    if not t:
        return False
    if target in t or (t in target and len(t) > 4):
        return True
    return (len(t) == len(target) and len(t) >= 5
            and sum(a != b for a, b in zip(t, target)) <= 1)


def map_title_matches(target, text, maps=None):
    """Does a map card's OCR'd title `text` name the map `target` (already
    norm()ed)? Contained either way (a part over 4 letters), or the same
    length with at most one letter misread: X Factor's card read "XFAGTOR"
    on 2026-11-09 (C as G) and the map was benched for 2 hours.

    ... and no other map fits the title better. One map's name can hold
    another's: searching "Scrapyard Derby" may list the Scrapyard card too,
    whose title is inside the target, and searching "Scrapyard" may list
    Scrapyard Derby, whose title holds it. Each title goes to the map whose
    name is closest to it in length among those it fits (`maps`: the
    display names, account.MAPS by default), so neither search opens the
    other map."""
    t = norm(text)
    if not _title_fits(target, t):
        return False
    if t == target:
        # An exact read is the best fit there can be. Without this, "DarkPath"
        # (no space) also fit "Park Path" with one letter misread, tied on
        # length, and Dark Path was benched as "failed to start" on 2026-12-06
        # and again 2026-12-07 until the bot had nothing left to play.
        return True
    if maps is None:
        from .account import MAPS
        maps = MAPS
    rivals = [norm(m) for m in maps]
    rivals = [r for r in rivals if r != target and _title_fits(r, t)]
    mine = abs(len(t) - len(target))
    return all(abs(len(t) - len(r)) > mine for r in rivals)


class Bot:
    def __init__(self, account_path=None):
        import ctypes
        # ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED: no sleep, no screen-off
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000003)
        self.s = self._attach_screen()
        self.inp = Input(self.s)
        self.lay = L.get(self.s.width, self.s.height)
        self.account = AccountState.load(account_path or current_path())
        # status effects in the damage model: too slow for the live time
        # budgets yet (dps_model.LIVE_STATUS_RATING); offline tools keep them
        from . import dps_model
        dps_model.STATUS_RATING = dps_model.LIVE_STATUS_RATING
        self.menus = Menus(self.s, self.inp)
        self.strats = load_all()
        self.failures = 0
        self.bad = set()        # (map, mode) that failed to start this session
        self._level_synced = False
        self.skip_known = None
        self._roster_done = False
        self._ach_at = _ach_last()  # every ACH_EVERY, remembered across restarts
        self.uid = None             # signed-in account, read from Settings
        self._games_since_id = 0
        self._mm_before = None
        self._games_since_mk = 99  # check Monkey Knowledge at session start, then on the badge (or every 99 games)
        self._hero_failed = set()  # heroes the picker could not equip this session
        self._errors = _load_errors()  # error streak, survives restarts (see _game_error)
        self._medals_due = False   # sweep map medals at the next account check (account switched)
        self._medal_audit_why = None   # why the cards should be re-read before the next game
        self._auto_start_seen = False  # the last game saw BTD6's Auto Start on (_warn_auto_start)

    # -- navigation ---------------------------------------------------------------
    def to_main_menu(self, tries=12):
        unknown_streak = 0
        for _ in range(tries):
            st = self.menus.identify()
            unknown_streak = unknown_streak + 1 if st == "unknown" else 0
            log.info("screen: %s", st)
            if st == "main_menu":
                return True
            if st == "pause":
                self.menus.click_word("home")
            elif st == "mode_intro_play":
                self._press_intro_play()      # into the game; it is left from there as usual
            elif st == "game_error":
                # the game's own error dialog: its EXIT button closes the
                # game (nothing was won or lost); the bot then waits for it
                # to be opened again - it never opens the game itself
                log.warning("the game showed its own error dialog - pressing EXIT")
                self.menus.click_word("exit")
                time.sleep(3)
            elif st == "victory":
                self._credit_unfinished_win()
                self.menus.leave_victory()
            elif st == "defeat":
                self.menus.leave_defeat()
            elif st in ("map_select", "difficulty", "mode_select", "hero_select", "upgrade_tree",
                        "profile", "overwrite", "account", "monkeys_menu", "legends"):
                self.inp.click(0.044, 0.055)  # back arrow
                time.sleep(0.4)
            elif st == "save_choice":
                # keep the local save, never the cloud one (menus.handle_save_choice)
                self.menus.handle_save_choice()
                time.sleep(0.6)
            elif st in ("collection_event", "reward_cards", "insta_reward"):
                self.menus.handle_collection_event()
            elif st == "level_up":
                self.menus.handle_level_up()
            elif st == "tower_choice":
                self._tower_choice()
            elif st == "title":
                if not self.menus.click_word("start"):
                    self.inp.click(0.5, 0.9)
                time.sleep(3.0)
            elif st == "in_game":
                self.inp.click(*self.lay["gear"])
                time.sleep(0.8)
            else:
                # transitions read as "unknown" for a moment: wait before acting,
                # and only fall back to the back arrow after repeated unknowns
                if not self.menus.dismiss_popup():
                    time.sleep(0.6)
                    if unknown_streak >= 3:
                        self.inp.click(0.044, 0.055)
                        time.sleep(1.0)
        return False

    def _tower_choice(self):
        name = self.menus.handle_tower_choice(tower_chooser(self.account))
        tid = T.find_tower(name) if name else None
        if tid:
            self.account.unlock_tower(tid)
            self.account.save()

    def read_level(self):
        """Player level from the star badge on the main menu."""
        from .hud import parse_int, rec_text
        from .vision import crop
        # The badge is centred on the star, so a three-digit level is wider than
        # a two-digit one: at level 138 the leading "1" spans x 0.089-0.099, and
        # the old box (from x 0.095) cut it in half, so live reads came back "38".
        # This box holds three digits and stops before the XP bar's text (x 0.14).
        box = (0.083, 0.03, 0.13, 0.08)
        f = self.s.grab()
        lvl = parse_int(rec_text(crop(f, box))[0])
        time.sleep(0.3)
        lvl2 = parse_int(rec_text(crop(self.s.grab(), box))[0])
        # two agreeing reads; between games the level only rises a few steps, but
        # the first read of a session may adopt any save file's level
        cur = self.account.player_level
        plausible = cur <= lvl2 <= cur + 4 if self._level_synced else (lvl2 or 0) >= 1
        if lvl and lvl == lvl2 and not plausible and self._level_synced:
            log.warning("level reads %d but notes say %d - checking which account is signed in",
                        lvl, cur)
            self._check_account(force=True)
            return lvl
        if lvl and lvl == lvl2 and plausible:
            if lvl > cur + 4:
                log.warning("adopting save-file level %d (notes said %d)", lvl, cur)
            self._level_synced = True
            events = self.account.sync_level(lvl)
            for e in events:
                log.info(e)
            # tower choices are made on screen as they come up; don't queue them
            self.account.pending_tower_choices.clear()
            self.account.save()
            self._show_level(lvl, f)
        return lvl

    # XP bar text right of the level star: "678,907/2,750,000"
    XP_BAR_BOX = (0.145, 0.035, 0.295, 0.075)

    def _show_level(self, lvl, frame):
        """Put the level and the XP bar's numbers on the HUD. The game's own
        bar is read because account.xp_for_level is far off at high levels
        (level 142 needs 2,750,000 XP, not ~100k)."""
        from .hud import parse_xp_bar, rec_text
        from .status import set_level
        from .vision import crop
        set_level(lvl, parse_xp_bar(rec_text(crop(frame, self.XP_BAR_BOX))[0]))

    def _note_boosts(self):
        """On map select: read the Double Cash / Fast Track toggles and keep
        what the account owns with it (the planner's win chances depend on
        it). A boost once seen on stays owned: the bot itself switches Fast
        Track off for some modes (_set_fast_track), and an Impoppable game
        must not make the next Medium look like a game without Fast Track.
        Returns the toggles as seen now."""
        from . import boosts
        seen = boosts.read(self.s.grab())
        owned = dict(self.account.boosts or {})
        merged = {k: bool(seen.get(k) or owned.get(k)) for k in set(seen) | set(owned)}
        if merged != owned:
            log.info("boosts on this account: %s", ", ".join(k for k, v in merged.items() if v) or "none")
            self.account.boosts = merged
            self.account.save()
        return seen

    def _set_fast_track(self, mode, seen, strategy=None):
        """Switch the Fast Track toggle on map select to what `mode` and the
        game's `strategy` want (boosts.fast_track_wanted: off for Impoppable
        and for builds marked `fast_track: false`, on elsewhere) when the
        account owns it. Clicks the box at most twice and re-reads it; a
        toggle that will not change is logged and the game goes on as it is
        (the match reads its real start round either way)."""
        from . import boosts, toggleguard
        if not (self.account.boosts or {}).get("fast_track"):
            return
        want = boosts.fast_track_wanted(mode, strategy)
        for _ in range(2):
            if seen.get("fast_track") == want:
                return
            seen_was = bool(seen.get("fast_track"))
            before = self.s.grab()
            fx, fy = boosts.toggle_point(before, "fast_track")
            if not toggleguard.click_allowed(before, "fast_track", (fx, fy)):
                return False           # TOGGLE_GUARD_ENFORCE: the point is not Fast Track's row
            self.inp.click(fx, fy)
            time.sleep(0.6)
            after = self.s.grab()
            seen = boosts.read(after)
            toggleguard.note_after(before, after, "fast_track", not seen_was)
            log.info("Fast Track switched %s for %s", "on" if seen.get("fast_track") else "off", mode)
        if seen.get("fast_track") != want:
            log.warning("Fast Track toggle stayed %s for %s - playing as it is",
                        "on" if seen.get("fast_track") else "off", mode)

    def open_map(self, map_name, mode=None, strategy=None):
        """Main menu -> map select -> search -> map's difficulty screen. With
        `mode`, the Fast Track toggle is set for it (and the game's `strategy`
        dict, when given) on the way (_set_fast_track)."""
        set_state(f"opening map {map_name}")
        for attempt in range(4):
            self.inp.click(0.5, 0.88)  # PLAY
            st = self.menus.wait_for("map_select", timeout=5)
            if st == "map_select":
                break
            log.info("after PLAY: %s", st)
            if st != "main_menu":
                self.menus.dismiss_popup()
                self.to_main_menu()
        else:
            log.warning("open_map: PLAY did not reach map select")
            return False
        seen = self._note_boosts()
        if mode:
            self._set_fast_track(mode, seen, strategy)
        self.inp.click(0.044, 0.154)  # search (magnifier)
        time.sleep(0.5)
        self.inp.click(0.52, 0.04)    # focus the search box
        time.sleep(0.2)
        self.inp.type_text(map_name)
        target = norm(map_name)
        label = None
        end = time.time() + 5
        reads = 0
        while label is None and time.time() < end:  # results filter in as you type
            time.sleep(0.3)
            # every other read at full resolution: at half, the titles of some
            # cards were never read (Candy Falls, Frozen Over, Polyphemus:
            # only the search box's own text came back, and the maps were benched)
            reads += 1
            for w in sorted(self.menus.read(scale=1.0 if reads % 2 == 0 else 0.5), key=lambda w: (w.y, w.x)):
                if w.y < 0.1 or w.y > 0.9:
                    continue  # the search box itself / bottom buttons
                if map_title_matches(target, w.text):
                    label = w
                    break
        if label is None:
            log.warning("open_map: no search result matching %r (saw %s)", map_name,
                        [w.text for w in self.menus.words][:12])
            return False
        self.sync_medals(map_name, label)
        if self.skip_known and self.skip_known(map_name):
            return "known"
        for _ in range(3):
            self.inp.click(label.x, min(0.95, label.y + 0.1))  # thumbnail sits under the name
            if self.menus.wait_for("difficulty", timeout=4) == "difficulty":
                return True
            if not self.menus.has("clicktounlock", "tounlock"):
                break
            log.info("unlocking map %s", map_name)  # first click unlocks a new map (free)
            time.sleep(1.5)
        # A slow load can pass the 4 s wait: Castle Revenge (2026-11-09 04:54)
        # showed its difficulty screen just after it, and the map was benched.
        screen = self.menus.wait_for("difficulty", timeout=3)
        if screen == "difficulty":
            log.info("open_map: %s's difficulty screen came after a slow load", map_name)
            return True
        log.warning("open_map: clicking %s did not open its difficulty screen (screen: %s, saw %s)",
                    map_name, screen, [w.text for w in self.menus.words][:12])
        return False

    # Map-select screen (calibrated 2026-10-21, 1920x1200): category tabs along
    # the bottom, page arrow on the right. Every category starts on a new page.
    CATEGORY_TABS = {"beginner": (0.282, 0.93), "intermediate": (0.427, 0.93),
                     "advanced": (0.573, 0.93), "expert": (0.719, 0.93)}
    NEXT_PAGE = (0.903, 0.40)

    def _page_names(self):
        """OCR the map-name labels on the current map-select page.
        Returns [(text, (col, row))] for words sitting on a card's name label."""
        from .medals import grid_cell
        out = []
        for w in self.menus.read():
            if not 0.1 < w.y < 0.75:
                continue
            cell = grid_cell(w.x, w.y)
            if cell is not None and len(w.text.strip()) >= 3:
                out.append((w.text.strip(), cell))
        return out

    def _match_map(self, text):
        """Known map for an OCR'd label, tolerating small misreads; else None."""
        import difflib
        from .account import MAPS, _norm
        key = _norm(text)
        names = {_norm(m): m for m in MAPS}
        if key in names:
            return names[key]
        close = difflib.get_close_matches(key, names, n=1, cutoff=0.8) if len(key) >= 5 else []
        return names[close[0]] if close else None

    def _read_category_tabs(self):
        """On the map-select screen: click each category tab, read its first
        page and its unlock bar. Stores account.category_progress and
        returns {category: normalised names on its first page} (empty for a
        tab whose page could not be told apart, see tab_first_pages)."""
        import re
        from .account import _norm
        reads = {}
        for cat, pos in self.CATEGORY_TABS.items():
            self.inp.click(*pos)
            time.sleep(0.8)
            reads[cat] = {_norm(t) for t, _ in self._page_names()}
            # A locked category shows its unlock bar at the top ("7 / 12" map wins) ...
            bar = next((re.search(r"(\d+)\s*/\s*(\d+)", w.text) for w in self.menus.words
                        if w.y < 0.08 and re.search(r"\d+\s*/\s*\d+", w.text)), None)
            # ... or, on Expert, a banner: "Beat 13 more maps to unlock all Expert maps"
            more = next((re.search(r"beat\s*(\d+)\s*more", w.text, re.I) for w in self.menus.words
                         if re.search(r"beat\s*\d+\s*more", w.text, re.I)), None)
            if bar and int(bar.group(1)) < int(bar.group(2)):
                self.account.category_progress[cat] = [int(bar.group(1)), int(bar.group(2))]
                log.info("medal scan: %s maps locked (%s/%s map wins)", cat, bar.group(1), bar.group(2))
            elif more:
                self.account.category_progress[cat] = [0, int(more.group(1))]
                log.info("medal scan: %s maps locked (%s more wins needed)", cat, more.group(1))
            else:
                self.account.category_progress[cat] = [1, 1]  # no bar: unlocked
        first = tab_first_pages(reads)
        unclear = [cat for cat in reads if reads[cat] and not first[cat]]
        if unclear:
            log.warning("medal scan: tabs %s showed the same page - not using them to tell categories", unclear)
        return first

    def scan_all_medals(self, max_pages=30):
        """Read every map card on the map-select pages (~30 s for ~90 maps):
          * make the account's medals match the cards that read clearly
            (apply_card_audit): add medals a save made elsewhere has, and
            remove ones the card does not show - after a second look at that
            card, never one the bot itself just won - and
          * register maps the code does not know yet (new game updates), under
            the category tab they are listed in.
        Returns the number of maps read."""
        from . import mapgeom
        from .account import MAPS, _norm, canonical_map, register_map
        from .medals import grid_card_frame, read_grid_detail, wants_second_look
        set_state("reading map medals from the map select pages")
        self.inp.click(0.5, 0.88)  # PLAY
        if self.menus.wait_for("map_select", timeout=6) != "map_select":
            log.warning("medal scan: PLAY did not reach map select")
            self.to_main_menu()
            return 0
        # first page of each category tab -> lets us tell which category a
        # page belongs to while paging through everything below
        first_page = self._read_category_tabs()
        self.inp.click(*self.CATEGORY_TABS["beginner"])
        time.sleep(0.8)

        # A map belongs to the category of the page it is read on. Pages are
        # told apart by the game's own map data first and by an unambiguous
        # tab match second (page_category); until either says, no category is
        # recorded at all.
        category = None
        seen_pages, found, new_maps = [], {}, []
        for _ in range(max_pages):
            time.sleep(0.5)
            frame = self.s.grab()
            labels = [(text, cell, self._match_map(text)) for text, cell in self._page_names()]
            category = page_category({_norm(t) for t, _, _ in labels}, [n for _, _, n in labels if n],
                                     first_page, category, MAPS)
            page = []
            for text, cell, name in labels:
                if name is None and category and _looks_like_map_name(text) and mapgeom.unknown_map_id(text):
                    # a card for a map bundle the game has and our list lacks
                    name = text.strip().title()
                    if register_map(name, category):
                        new_maps.append(f"{name} ({category})")
                if name is None or name in page:
                    continue
                page.append(name)
                if category and not self.account.note_map_category(name, category):
                    log.warning("medal scan: %s read on a %s page, but the game data lists it as %s",
                                name, category, self.account.map_category(name))
                found[name] = [(read_grid_detail(frame, *cell), grid_card_frame(frame, *cell))]
            # A card that would take a medal away (or a map our notes call
            # black-bordered under a gold frame) is read once more, a moment
            # later, before anything is removed: a page still sliding in or
            # a popup edge must not cost a real medal.
            second = [name for name in page
                      if wants_second_look(self.account.medals.get(canonical_map(name), {}), *found[name][0])]
            if second:
                time.sleep(0.4)
                again = self.s.grab()
                for text, cell, name in labels:
                    if name in second and len(found[name]) == 1:
                        found[name].append((read_grid_detail(again, *cell), grid_card_frame(again, *cell)))
            if not page or page in seen_pages:
                break  # wrapped around to a page we already read
            seen_pages.append(page)
            self.inp.click(*self.NEXT_PAGE)
        changed = apply_card_audit(self.account, found)
        odd = self.account.out_of_chain_medals()
        if odd:   # kept: earned in someone else's co-op lobby (see AccountState.out_of_chain_medals)
            log.info("%d medals earned outside the unlock chain (co-op): %s", len(odd), odd[:8])
        self.account.save()
        log.info("medal scan: %d maps read on %d pages, %d medals adopted, %d removed", len(found),
                 len(seen_pages), changed["added"], changed["removed"])
        if new_maps:
            log.warning("new maps found and added: %s", ", ".join(new_maps))
        self.to_main_menu()
        return len(found)

    def _audit_black_bordered_pick(self, plan):
        """The planner picked a map whose every medal is in our notes: the
        notes may be wrong (the misread medals of 2026-11-06 hid Apopalypse
        and Half Cash), so the cards are read before playing it. Returns True
        when the scan ran."""
        if not self.account.black_bordered(plan.map):
            return False
        self._medal_audit_why = f"the planner picked {plan.map}, which our notes call black-bordered"
        return self._audit_medals_if_asked()

    def _audit_medals_if_asked(self):
        """Run the medal scan when something asked for it (_medal_audit_why),
        at most once per MEDAL_AUDIT_GAP after the last scan of this account.
        Returns True when the scan ran."""
        why, self._medal_audit_why = self._medal_audit_why, None
        if not why:
            return False
        stamp = _medal_sweep_file(self.uid or current_path().stem)
        ago = time.time() - _read_stamp(stamp)
        if ago < MEDAL_AUDIT_GAP:
            log.info("medal scan wanted (%s) but the cards were read %d min ago - not again yet",
                     why, ago // 60)
            return False
        log.warning("medal scan: checking every map card - %s", why)
        read = self.scan_all_medals()
        if read:
            _write_stamp(stamp, time.time())
        self.to_main_menu()
        return bool(read)

    def _refresh_map_geometry(self):
        """Read maps that are new or changed in the game files (a game update
        adds or rebuilds map bundles). Takes ~15 s the first time, ~1 s after."""
        try:
            from . import gamedata, gamefiles
            gamefiles.refresh(status=set_state)
            gamedata.refresh()   # round sets and achievements
            from . import mapfit
            mapfit.refresh()     # which towers can reach each map's track
        except Exception:  # never let this stop the bot: learning still works
            log.exception("reading map geometry from the game files failed")
        self._refresh_game_model()

    def _refresh_game_model(self):
        """Re-extract the tower / upgrade / bloon model (data/game_model and
        what is derived from it: attacks.json, the bloon knowledge base) when
        the game updated. Until 2026-12-06 nothing called this, and the bot
        played the 2026-12-04 update with the 2026-10-22 prices and attack
        stats. A fresh extraction changes data/game_model/source.json, which
        _code_stamp watches: the bot then restarts before its next game, so
        no module keeps numbers it derived from the old tables."""
        try:
            from . import gamemodel
            if gamemodel.refresh():
                log.warning("game model re-extracted for the updated game - restarting to use it")
        except Exception:  # gamemodel.refresh never raises; this is only a guard
            log.exception("refreshing the game model failed")

    def _use_geometry(self, model, map_name, reverse=False):
        """Fill the model from the game's own map files when they are available
        (exact track, progress, placement and sight blockers - no learning).
        Re-applied when the game updates the map, the scan was dropped, or the
        saved model lacks a grid apply() fills (MapModel.has_geometry_grids:
        models saved before the sight heights were kept, which left the live
        forecast and placement without them while the offline replay, which
        applies the geometry afresh, had them).
        Returns True when the model now holds game geometry."""
        from . import mapgeom
        from .tracklearn import LEARNED_ROUNDS
        geom = mapgeom.load(map_name)
        if geom is None:
            return False
        # the stamp names the game bundle AND our extraction version, so both a
        # game update and an improved extractor re-apply the geometry
        stamp = f'{geom.get("bundle")}#v{geom.get("version")}'
        mapgeom.forget_pane_refusals(model, geom)
        # refusals learned under another geometry stamp (and the ones from
        # before refusals carried one) no longer speak for this map
        model.expire_refusals(stamp)
        if model.geometry_bundle == stamp and model.scanned("land") and model.has_geometry_grids():
            return True
        mapgeom.apply(model, geom)
        if reverse:  # Reverse runs the same track backwards
            model.t_sum = np.where(model.t_cnt > 0, model.t_cnt - model.t_sum, 0).astype(np.float32)
        model.geometry_bundle = stamp
        model.rounds_traced = max(model.rounds_traced, LEARNED_ROUNDS)  # no noisy in-game tracing
        model.save()
        return True

    def _learn_track_if_needed(self, map_name):
        """First visit (or a model learned the old, noisy way): trace the
        track in Sandbox before playing for real."""
        from . import mapgeom
        from .tracklearn import learn_track, needs_sandbox, sandbox_difficulty
        if mapgeom.load(map_name) is not None:
            return  # the game's own map files describe this map exactly
        if not needs_sandbox(MapModel.load(map_name, self.lay["playfield"])):
            return
        if sandbox_difficulty(self.account, map_name) is None:
            return  # Sandbox still locked on this map: the in-game tracer has to do
        try:
            learn_track(self, map_name)
        except (FocusLost, Aborted):
            raise
        except Exception:
            log.exception("sandbox track learning failed - playing with the old model")
        self.to_main_menu()

    def sync_medals(self, map_name, label):
        """Adopt the medals the save file shows on this map's card."""
        from .account import canonical_map
        from .medals import card_frame, read_card
        shot = self.s.grab()
        seen = read_card(shot, label.x, label.y)
        # The search card's slots are unreliable (they invented a Hard medal on
        # Luminous Cove and Impoppable ones): log only. The map-select sweep
        # (scan_all_medals, daily per account) sets medals from the cards.
        if any(seen.values()):
            log.info("search card for %s suggests %s (not adopted)", map_name,
                     [d for d, e in seen.items() if e])
        # Its frame is trusted further: a gold frame on a map our notes call
        # black-bordered, or a black one on a map they do not, means our
        # notes and the save disagree - the cards are read before the next game.
        border = card_frame(shot, label.x, label.y)
        ours = self.account.black_bordered(map_name)
        if border is not None and (border == "black") != ours:
            log.warning("%s card shows a %s frame but our notes %s every medal", map_name, border,
                        "have" if ours else "lack")
            self._medal_audit_why = f"the {map_name} card's frame disagrees with our notes"
        seen = {}
        rec = self.account.medals.setdefault(canonical_map(map_name), {})
        new = [d for d, earned in seen.items() if earned and not rec.get(d)]
        for d in new:
            rec[d] = True
        if new:
            log.info("save file shows medals on %s not in our notes: %s", map_name, new)
            self.account.save()

    def start(self, plan):
        # a first-time medal that the card shows as already earned: replan
        self.skip_known = (lambda m: plan.first_time and self.account.has_medal(m, plan.mode_key))
        opened = self.open_map(plan.map, plan.mode_key, (self.strats or {}).get(plan.strategy_id))
        if opened == "known":
            log.info("%s %s already earned on this save - replanning", plan.map, plan.mode_key)
            self.to_main_menu()
            return "known"
        if not opened:
            log.error("could not open map %s", plan.map)
            return False
        # clicks made during a screen transition are dropped: retry each step
        for _ in range(3):
            self.menus.read()
            if self.menus.click_word(plan.difficulty, dy=-0.09, region=(0, 0.3, 1, 0.7)) and                     self.menus.wait_for("mode_select", timeout=3) == "mode_select":
                break
        else:
            log.warning("start: difficulty %s did not open its modes", plan.difficulty)
            return False
        clicked_any = False
        for _ in range(3):
            words = self.menus.read()
            if clicked_any and not self._still_on_mode_select():
                break       # the last click took: the map is loading
            clicked = self.menus.click_word(MODE_BUTTON_TEXT.get(plan.mode, plan.mode), dy=-0.08)
            if not clicked and plan.mode in MODE_BUTTON_POS:
                x, y = MODE_BUTTON_POS[plan.mode]
                # the label sits under the icon: never click a slot labelled Sandbox
                near = [w for w in words if abs(w.x - x) < 0.09 and 0.03 < w.y - y < 0.14]
                if any("sandbox" in norm(w.text) for w in near):
                    log.warning("start: %s slot shows Sandbox - not clicking", plan.mode)
                    return False
                log.info("click mode %s at its slot (label %s)", plan.mode, [w.text for w in near][:2])
                self.inp.click(x, y)
                clicked = True
            if clicked:
                clicked_any = True
                if self.menus.wait_for({"in_game", "overwrite", "unknown"}, timeout=3) != "mode_select":
                    break
        else:
            if clicked_any and plan.mode != "standard":
                # The button was there and took three clicks, yet the screen
                # stayed on mode select: the game has the mode padlocked.
                log.warning("start: mode %s did not start - its button is locked", plan.mode)
                return "locked"
            log.warning("start: mode %s did not start", plan.mode)
            return False
        end = time.time() + self.LOAD_WAIT_S  # loading, overwrite prompt, mode intro popups
        while time.time() < end:
            st = self.menus.wait_for({"in_game", "overwrite", "mode_intro_play"}, timeout=3)
            if st == "in_game":
                self._close_mode_intro()
                return True
            if st == "mode_intro_play":
                self._press_intro_play()
            elif st == "overwrite":
                self.menus.click_word("ok", "yes", "overwrite")
            elif st == "unknown":
                self.menus.dismiss_popup()
        return self.menus.in_game()

    # How long a map may take to load after the mode click before the start
    # counts as failed. It was 30 s: Apopalypse games whose intro box came
    # about 24 s after the click started fine, but five loads between
    # 2026-11-09 23:50 and 2026-11-10 02:19 (Sanctuary twice, #Ouch, Workshop,
    # Erosion) took 33-48 s. Each one was logged "failed to start", the game
    # was left from the pause menu as soon as it appeared and the map was
    # benched for 2 hours - a lost game every half hour. A failed start
    # costs far more than waiting longer for one that is only slow.
    LOAD_WAIT_S = 75

    def _still_on_mode_select(self):
        """Before clicking a mode a second time: is the mode-select screen
        really still up, in the read just made (Menus.words)?

        Sunken Columns Double HP (2026-11-09 07:53): the first click on the
        mode's slot worked and the map started loading, but the wait after
        it ended on a look taken before the game had reacted (its OCR, slowed
        by the loading, ran past the 3 s timeout), so it returned
        "mode_select". The retry then clicked the slot blind over the
        LOADING screen, the click reached the map as it appeared, hit the
        water there and opened "Remove for $1,000"; the box covered the HUD
        and no tower could be placed. A second click is only for a screen
        that still shows the modes."""
        st = self.menus.identify(read=False)
        if st == "mode_select":
            return True
        log.info("start: the mode screen is gone (%s) after the click - not clicking again", st)
        return False

    # The intro box of a mode ("DEFLATION - Start at round 31 with $40,400
    # cash, but you can't earn any more. OK") sits over a game that already
    # reads as in_game (the HUD shows around it), and until its OK is clicked
    # no tower can be picked up: Alpine Run Deflation tried 14 pick-ups and
    # gave the game up. Its OK button sits in this region. A box that comes
    # up later than this check (Cargo Impoppable, 2026-11-05) is closed by
    # Game.hold when a pick-up fails (Game.close_intro_box).
    MODE_INTRO_OK = Game.INTRO_OK_REGION

    # The green Play arrow of a mode intro box without text on its button
    # (Apopalypse) sits low in the middle of the box.
    INTRO_PLAY_REGION = (0.4, 0.6, 0.6, 0.82)

    def _press_intro_play(self):
        """Press the green Play arrow of a mode's intro box (found by its
        colour: the button has no text). It only loads the map - the bot
        still builds its defence before the first wave starts."""
        from .game import _colour_blob
        spot = _colour_blob(self.s.grab(), self.INTRO_PLAY_REGION, (40, 120, 120), (85, 255, 255))
        if spot is None:
            log.warning("mode intro box: no green Play arrow found")
            return False
        log.info("mode intro box: pressing its Play arrow at %.3f,%.3f", *spot)
        self.inp.click(*spot)
        time.sleep(1.0)
        return True

    def _close_mode_intro(self):
        """Click the OK of a mode's intro box if one is up (game just loaded)."""
        for _ in range(3):
            time.sleep(0.8)
            self.menus.read()
            w = self.menus.find("ok", region=self.MODE_INTRO_OK)
            if w is None:
                return
            log.info("mode intro box: clicking %r", w.text)
            self.inp.click(w.x, w.y)

    # -- one game ------------------------------------------------------------------
    def play(self, plan):
        strat = self.strats[plan.strategy_id]
        ok, why = usable(strat, plan.mode_key, self.account, map_name=plan.map,
                         allow_achievement=bool(strat.get("achievement")))
        if not ok:
            raise RuntimeError(f"{plan.strategy_id} not usable for {plan.map} {plan.mode_key}: {why}")
        diff = game_difficulty(plan)
        # the hero was equipped from the main menu (equip_hero_for); the game
        # reads the equipped hero's name again when it is placed
        hero = self.account_selected_hero()
        g = Game(self.s, self.inp, self.lay, difficulty=diff, hero=hero)
        self.menus.g = g
        # probe which towers the hotkeys can pick up, once per session
        # (later unlocks are seen on the level-up screen). Only towers the
        # account is not known to own, and that this mode lets us place
        # (Primary Only etc.), are worth a press: probing every tower took
        # ~17 s per session and 80 s in Primary Only.
        if self._roster_done:
            roster = {}
        else:
            from .strategy import MODE_TOWER_FILTER
            only = MODE_TOWER_FILTER.get(plan.mode_key)
            unknown = [k for k, t in T.TOWERS.items()
                       if k not in self.account.unlocked_towers and only in (None, t["category"])]
            roster = g.probe_roster(unknown) if unknown else {}
        self._roster_done = True
        # The probe only ADDS towers. Ownership is read in the Monkeys menu
        # (xpspend.sync_all); a probe can fail wholesale (a popup, a slow
        # load) and once removed every tower, leaving a hero alone to lose.
        if roster and not any(roster.values()):
            log.warning("roster probe found no tower at all - ignoring it")
        for kind, ok in roster.items():
            if ok:
                self.account.unlocked_towers.add(kind)
        self.account.save()
        from .strategy import rules
        # Reverse runs the same track backwards: its progress map is mirrored
        key = plan.map + (" reverse" if rules(plan.mode_key).get("reversed") else "")
        model = MapModel.load(key, self.lay["playfield"])
        if not self._use_geometry(model, plan.map, reverse=key != plan.map) and key != plan.map:
            base = MapModel.load(plan.map, self.lay["playfield"])
            if not model.scanned("land"):
                model.scan = dict(base.scan)  # placement is identical
            if base.sandbox_rounds and not model.sandbox_rounds:
                from .tracklearn import reversed_from
                reversed_from(base, model)
        if not model.scanned("land"):
            log.info("first visit to %s: scanning placement", plan.map)
            set_state("first visit: scanning where towers can be placed")
            scan_placement(g, model, "dart", "land")
            model.save()
        # water towers in this plan: find the water once (cheap, land-blocked cells only)
        steps = strat.get("plan", []) + strat.get("fill", [])
        kinds = {st.get("kind") for st in steps} | set((strat.get("planner") or {}).get("towers") or {})
        water = sorted(k for k in kinds if k in T.TOWERS
                       and T.TOWERS[k]["placement"] in ("water", "land_or_water"))
        if T.HEROES.get(hero, {}).get("placement") in ("water", "land_or_water"):
            water.append("hero")
        if water and (not model.water_scanned() or model.water_pending() > 3):
            log.info("scanning water on %s for %s", plan.map, water)
            scan_water(g, model, "sub" if "sub" in water else ("hero" if water == ["hero"] else water[0]))
            model.save()
        # status effects in the damage model for this game's mode: on in
        # CHIMPS, where the builds' late games stand on stuns (dps_model.
        # live_status_rating; Firing Range CHIMPS 2026-11-13 rated round 95
        # 0.44 live where its build's replay said 0.86)
        from . import dps_model
        dps_model.STATUS_RATING = dps_model.live_status_rating(plan.mode_key)
        ex = Executor(g, model, strat, plan.mode_key, self.account)
        g.on_hero = lambda hid: setattr(self.account, "selected_hero", hid)
        # Powers / Instas for their achievements while a card wants them:
        # Instas before round 1, Powers in an early round, in every mode
        # that allows Powers (powers.plan_extras)
        try:
            from . import powers
            extras = powers.plan_extras(plan, strat, self.uid or current_path().stem)
        except Exception:
            log.exception("achievement: could not plan powers/instas - playing without")
            extras = None
        res = Match(g, self.menus, model, ex, self.account,
                    on_tower_choice=tower_chooser(self.account), extras=extras).play()
        # Match saw the Play button never idle: BTD6's Auto Start is on
        # (warned before the next one-life game, see _warn_auto_start)
        self._auto_start_seen = bool(res.get("auto_start"))
        won = res.get("outcome") == "victory"
        # towers that played earned XP: their "can't afford" notes are stale
        forget_short(self.account, {p.kind for p in g.towers.values()} | strategy_towers(strat))
        cause, mm = self._leave_finished_game(plan, res.get("outcome"))
        res["mm"] = mm
        # Note: Monkey Money gained is NOT proof of a win (level-up rewards pay
        # too: an abandoned Tree Stump game "paid" 200). The medal sweep, which
        # reads every map card daily, is what settles medals.
        if cause:
            # not a loss of this map or strategy: no stats, and run() does not bench it
            res["outside_cause"] = cause
            log.warning("%s %s ended early: %s - not recorded as a loss", plan.map, plan.mode_key, cause)
        else:
            self.account.record_result(plan.map, plan.mode_key, plan.strategy_id, won,
                                       round_reached=res.get("round"), minutes=res.get("minutes"),
                                       mm_gained=mm, hero=hero, tower_xp_gained=res.get("tower_xp"))
            if res.get("tower_xp"):
                log.info("tower XP this game (counted): %s", ", ".join(
                    f"{k} {v:,}" for k, v in sorted(res["tower_xp"].items(), key=lambda kv: -kv[1])))
        self.account.save()
        return res

    def _leave_finished_game(self, plan, outcome):
        """Leave the end screen of a game Match has finished and return
        (outside cause or None, Monkey Money gained or None).

        The outcome is already known here, so nothing on the way home may
        lose it. Sanctuary Apopalypse (2026-11-10 17:16) was lost at round 45;
        BTD6, at 37 GB after two and a half days, then froze on the loading
        screen behind the Home button. When the frozen game was closed the
        screen read raised GameNotFound out of play(), run() only waited for
        the game, and the defeat was never recorded or benched: six minutes
        later the planner chose the same game again.

        So a game that closes (GameNotFound) or goes behind another window
        (FocusLost) while the bot is leaving costs only what is read on the
        way: the Monkey Money, and the look at the screen that tells a
        sign-in to another account apart from a loss. The caller records the
        result, and the main loop meets the missing game at its next screen
        read and waits for it there. An owner stop (Aborted) still stops."""
        won = outcome == "victory"
        cause = None if won else outside_cause(outcome, None)
        try:
            # a game not won may have ended for a reason outside the map: look
            # at the screen before leaving it (see outside_cause)
            screen = None if won else self.menus.identify()
            cause = None if won else outside_cause(outcome, screen)
            if screen in ("title", "account"):
                self._games_since_id = ID_CHECK_EVERY  # read the User ID before the next game
            if won:
                self.menus.leave_victory()
            else:
                self.menus.leave_defeat()
            # the Monkey Money total on the main menu, before vs after, is the game's real reward
            mm_after = self.read_mm()
        except (GameNotFound, FocusLost) as e:
            log.warning("%s %s: could not leave the %s screen (%s) - the result is kept",
                        plan.map, plan.mode_key, outcome, e)
            return cause, None
        if self._mm_before is not None and mm_after is not None and 0 <= mm_after - self._mm_before < 5000:
            return cause, mm_after - self._mm_before
        return cause, None

    def read_mm(self):
        """Monkey Money on the main menu (two agreeing reads), else None."""
        if self.menus.identify() != "main_menu":
            return None
        from .hud import parse_int, rec_text
        from .vision import crop
        reads = []
        for _ in range(2):
            reads.append(parse_int(rec_text(crop(self.s.grab(), (0.895, 0.025, 0.955, 0.09)))[0]))
            time.sleep(0.2)
        if reads[0] is not None and reads[0] == reads[1]:
            self.account.monkey_money = reads[0]
            return reads[0]
        return None

    def _reload_batch_builds(self):
        """Re-read every strategy when strategies/maps or strategies/optimized
        changed since the last load (between games only).

        Those folders are written in batches, so they do not make the bot
        exit and restart (_code_stamp); but a game must never be played from
        a stale copy of its build. A load that fails (a half-written file)
        keeps the builds already in memory and is retried next time, because
        the stamp is only moved on after a good load."""
        stamp = _batch_stamp()
        if stamp == getattr(self, "_batch_stamp", stamp):
            return False
        try:
            fresh = load_all()
        except Exception as e:     # half-written YAML: keep playing the loaded builds
            log.error("map/optimized builds changed but do not load (%s) - keeping the loaded ones", e)
            return False
        changed = sorted(k for k in set(fresh) | set(self.strats)
                         if fresh.get(k) != self.strats.get(k))
        self.strats = fresh
        self._batch_stamp = stamp
        log.info("map/optimized builds changed - re-read %d strategies (%d differ: %s)",
                 len(fresh), len(changed), ", ".join(changed[:8]) + (" ..." if len(changed) > 8 else ""))
        return True

    def run(self, hours=8.0):
        end = time.time() + hours * 3600
        code_stamp = _code_stamp()
        self._batch_stamp = _batch_stamp()
        self._refresh_map_geometry()
        progress.write(self.account, "starting")
        settled = False     # the last bot's unfinished game (see _settle_unfinished_game)
        while time.time() < end:
            plan = None
            if PAUSE_FILE.exists():
                self.pause_at_menu()
                continue
            if _code_stamp() != code_stamp:
                # between games: exit so the supervisor restarts us on the new code,
                # but only if it imports cleanly (a half-saved edit must not kill us)
                if _code_imports():
                    log.warning("code or strategies changed - exiting to reload")
                    raise SystemExit(4)
                log.error("changed code does not import - staying on the running version")
                code_stamp = _code_stamp()
            self._reload_batch_builds()
            self._lift_outdated_weak_benches()
            if not self.wait_until_offline():
                continue
            if self.failures >= 8:
                log.error("too many consecutive failures; stopping")
                return
            try:
                if not self.to_main_menu():
                    log.error("cannot reach main menu")
                    self.failures += 1
                    time.sleep(5)
                    continue
                if not settled:
                    settled = True
                    self._settle_unfinished_game()
                self._check_account()
                if self._audit_medals_if_asked():
                    continue    # medals changed: plan again from the corrected notes
                self.read_level()
                # which heroes the account owns, from the HEROES screen (weekly)
                try:
                    from .heroes import HeroPicker
                    set_state("checking which heroes the account owns")
                    HeroPicker(self.s, self.inp, self.menus, self.account).scan_owned_if_due()
                except (FocusLost, Aborted):
                    raise
                except Exception:
                    log.exception("hero scan failed")
                    self.to_main_menu()
                # Monkey Knowledge: once per session, then only when the game
                # puts its "!" badge on the Knowledge button (new points).
                # Each visit reads the unspent points from the screen; the
                # first one (and then weekly) also discovers every node's
                # learned state, with screenshots in logs/mk_capture/ (mk.py)
                from .mk import KNOWLEDGE_BUTTON
                mk_due = self._games_since_mk >= 99 or self.menus.has_badge(*KNOWLEDGE_BUTTON)
                if self.account.player_level >= 30 and mk_due:
                    self._games_since_mk = 0
                    try:  # spend new Monkey Knowledge points (MM / XP boosts first)
                        set_state("checking Monkey Knowledge")
                        got = Knowledge(self.s, self.inp, self.menus, self.account).run()
                        if got:
                            log.info("Monkey Knowledge: %s", got)
                    except (FocusLost, Aborted):
                        raise
                    except Exception:
                        log.exception("Monkey Knowledge spending failed")
                    self.to_main_menu()
                # Achievements: claim when the ribbon shows its "!" badge; the
                # full progress scan the planner uses runs at most daily
                self._achievements_if_due()
                # Daily Reward chest: a few tries a day at most (dailychest.py)
                self._daily_chest_if_due()
                # small achievement routines (hero skin, quests look, power
                # shop): each only while its card is wanted, capped per day
                self._achievement_tasks_if_due()
                plan = self.next_plan()
                if plan is None:
                    nap = self.idle_seconds()
                    log.error("planner has nothing to play - waiting %.0f min (%s)", nap / 60,
                              "benches expire, XP grows" if nap >= IDLE_NAP_S
                              else "until a benched loss is due for its retry")
                    self._idle_work()
                    if self._sandbox_lab_while_idle(nap):
                        continue        # the lab used the window: plan again from the main menu
                    self._idle(nap, "idle: nothing to play", code_stamp)
                    continue
                if self._audit_black_bordered_pick(plan):
                    continue    # medals changed: plan again from the corrected notes
                log.info("NEXT: %s", plan.reason)
                self._warn_auto_start(plan)
                set_state(f"opening {plan.map} {plan.mode_key}", game=f"{plan.map} {plan.mode_key}")
                self._mm_before = self.read_mm()
                try:  # spend tower XP on this plan's upgrades before it needs them
                    set_state("unlocking upgrades with tower XP")
                    got = unlock_for_strategy(self.s, self.inp, self.menus, self.account,
                                              self.strats[plan.strategy_id])
                    if got:
                        log.info("unlocked before the game: %s", got)
                except (FocusLost, Aborted):
                    raise
                except Exception:
                    log.exception("XP spending failed - continuing")
                    self.to_main_menu()
                self._learn_track_if_needed(plan.map)
                if not self.equip_hero_for(plan) and self._needs_its_hero(plan):
                    continue
                started = self.start(plan)
                if started == "known":
                    continue
                if started == "locked":
                    # our medals say the prerequisite is earned (e.g. as a
                    # co-op guest) but the game keeps the mode locked: stop
                    # planning it and its siblings instead of benching for 2 h
                    # and failing again (Lotus Island, 2026-11-03)
                    noted = self.account.note_mode_locked(plan.map, plan.mode_key)
                    self.account.save()
                    log.warning("%s: %s locked in the game although our medals unlock it - "
                                "not planned for %d days: %s", plan.map, plan.mode_key,
                                self.account.LOCK_RECHECK_DAYS, ", ".join(noted))
                    self.to_main_menu()
                    continue
                if not started:
                    log.error("failed to start %s %s - skipping it this session",
                              plan.map, plan.mode_key)
                    self.bench(plan.map, plan.mode_key, hours=2, why="failed to start")
                    self.failures += 1
                    continue
                _note_game_started(plan)
                self.account.note_mode_started(plan.map, plan.mode_key)
                from .status import set_focus
                set_focus(xp_focus(plan, self.strats[plan.strategy_id]))
                # the plan's towers earn XP from here on (even if the game breaks)
                forget_short(self.account, strategy_towers(self.strats[plan.strategy_id]))
                res = self.play(plan)
                self._games_since_id += 1
                self._games_since_mk += 1
                if res.get("outcome") != "victory" and not res.get("outside_cause"):
                    self.bench(plan.map, plan.mode_key, hours=12, why=res.get("outcome", "loss"))
                self._note_placement(plan, res)
                log.info("RESULT %s", res)
                self._game_done(plan)
                progress.record_result(plan, res)
                from . import safety
                safety.after_game(res.get("outcome"))
                progress.write(self.account, "game finished")
                self.failures = 0
            except Aborted:
                _note_game_stopped()   # a no-op between games (no file)
                raise
            except GameNotFound:
                self.wait_for_game()
            except FocusLost as e:
                log.warning("%s - waiting for the game to be in front again", e)
                time.sleep(10)
            except WeakBuild as e:
                self._left_before_play(plan, e)
                self.to_main_menu()
            except Exception as e:
                log.exception("game loop error - recovering to main menu")
                self.failures += 1
                if NO_DEFENCE_ERROR in str(e):
                    self._note_placement(plan, {"outcome": "no defence"})
                # bench only a map/mode that fails twice; wait instead when the
                # same error repeats game after game (a bot bug, not a bad map)
                self._game_error(e, plan, code_stamp)

    def _left_before_play(self, plan, e):
        """A no-income build the damage model says would lose (WeakBuild):
        the game is left before Play - nothing won or lost - and the map/mode
        stays out of the plan for a day. Not an error, so no error streak.

        The game was noted as in progress when it started (GAME_FILE), so
        that note is cleared here: otherwise a bot restarted before the next
        game (a code reload) finds it and records a defeat for a game that
        never began. Quad Deflation (2026-11-09 13:40) was left that way at
        round 33 rated 0.06, the bot reloaded at 13:41, and the new one wrote
        down a loss, benched the map again and counted it in safe mode.

        The bench grows when the same unchanged build is left again
        (weak_bench_hours); the record is kept in <account>.weak.json."""
        import json
        log.warning("%s %s: %s", plan.map, plan.mode_key, e)
        path = self._weak_file()
        try:
            records = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            records = {}
        key = f"{plan.map}|{plan.mode_key}"
        hours, records[key] = weak_bench_hours(
            records.get(key), plan.strategy_id, build_fingerprint(self.strats.get(plan.strategy_id)),
            model=model_fingerprint())
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(records, indent=1), encoding="utf-8")
        except OSError:
            log.exception("could not save the weak-build record")
        self.bench(plan.map, plan.mode_key, hours=hours,
                   why=f"{plan.strategy_id} rated {e.margin:.2f}, left {records[key]['n']}x")
        _note_game_over()

    def _note_placement(self, plan, res):
        """Keep the account's per-map placement record (planner prior) up to date.

        A win on the map clears it. A game that never got its defence down
        ("no defence could be placed") or was lost after a plan step was given
        up because every spot was refused adds one: on Tricky Tracks both
        happened and the planner still rated every mode there p=0.98.

        Only steps the game refused spots for count (stats "steps_refused").
        A step given up after 0 refused spots found no legal spot in reach
        on the bot's own map data: the build does not fit the map, which the
        planner's own map-fit gates judge. Counted as trouble, it doubted every
        build on the map: Geared kept 2 counts from general builds with "0
        legal cells" for their ninjas and darts (2026-11-04/05), Peninsula one
        from an Apopalypse ninja with "no spot found" (2026-11-06), and each
        count took the map's own builds' p down by 0.7 as well."""
        outcome = res.get("outcome")
        if outcome == "victory":
            if not self.account.placement_trouble.get(canonical_map(plan.map)):
                return      # nothing to forget, nothing to save
            self.account.note_map_won(plan.map)
        elif outcome == "no defence" or (res.get("steps_refused") and not res.get("outside_cause")):
            n = self.account.note_placement_trouble(plan.map)
            log.warning("%s: the defence could not be built (%s) - placement trouble %d, "
                        "every mode there is trusted less until a win", plan.map, outcome, n)
        else:
            return
        try:
            self.account.save()
        except OSError:
            log.exception("could not save the placement record")

    def _check_account(self, force=False):
        """Read the signed-in account's User ID; switch state files if it changed,
        and fully re-sync an account that is new or not synced for a day."""
        if not force and self._games_since_id < ID_CHECK_EVERY and self.uid:
            return
        self._games_since_id = 0
        uid = read_user_id(self.s, self.inp, self.menus)
        if not uid:
            log.warning("could not read the account's User ID")
            return
        if uid != self.uid:
            previous = self.uid or current_path().stem  # after a restart: the last run's account
            if previous != uid:
                log.warning("account changed: %s -> %s", previous, uid)
                self._medals_due = True  # another save: its medals may differ from our notes
            self.account, is_new = load_for(uid)
            self.uid = uid
            self._level_synced = False
            self._roster_done = False  # re-probe towers in the next game
            if is_new:
                self._ach_at = 0.0  # scan achievements right away
        if is_stale(uid):
            log.info("syncing account %s from the game (upgrades, level)", uid)
            set_state("reading the account: owned towers and upgrade trees")
            sync_all(self.s, self.inp, self.menus, self.account)
            self.to_main_menu()
            mark_synced(uid)
        self._unlock_ready_paragons()
        if self._medals_due or _medal_sweep_due(uid):
            # ~40 s: every map's medals (and any new maps) at once. It used to
            # run at every process start - 14 sweeps in one night of code
            # reloads (2026-10-21/22), 13 of them adopting 0 medals. Our own
            # wins are recorded as they happen, so a daily sweep (or one after
            # an account switch) is enough; it stays authoritative when it runs.
            if self.scan_all_medals():
                _write_stamp(_medal_sweep_file(uid), time.time())
                self._medals_due = False
            self.to_main_menu()

    # -- benches: (map, mode) that just lost or broke are not retried for a while
    def _bench_file(self):
        return ROOT_DIR / "data" / "accounts" / f"{self.uid or 'default'}.bench.json"

    def _weak_file(self):
        """Where the builds left before Play are recorded (weak_bench_hours)."""
        return ROOT_DIR / "data" / "accounts" / f"{self.uid or 'default'}.weak.json"

    def _benches(self):
        import json
        try:
            d = json.loads(self._bench_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        now = time.time()
        return {k: v for k, v in d.items() if v > now}

    def bench(self, map_name, mode, hours, why=""):
        import json
        d = self._benches()
        key = f"{map_name}|{mode}"
        d[key] = time.time() + hours * 3600
        reasons = self._bench_reasons()
        reasons[key] = {"why": why, "since": time.time()}
        try:
            self._bench_file().parent.mkdir(parents=True, exist_ok=True)
            self._bench_file().write_text(json.dumps(d), encoding="utf-8")
            self._bench_why_file().write_text(json.dumps(reasons), encoding="utf-8")
        except OSError:
            pass
        log.warning("benched %s %s for %gh (%s)", map_name, mode, hours, why)

    def _lift_outdated_weak_benches(self):
        """Between games: end the weak-build benches whose verdict an edited
        damage model may have changed (outdated_weak_benches), so the build
        is rated again on the map - left once more before Play if it is still
        weak, with nothing lost. Returns the keys set free.

        The weak record forgets the old verdict too, so a second leave counts
        as the first under the new model (a day, not a doubled bench)."""
        import json
        try:
            records = json.loads(self._weak_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        benches = self._benches()
        free = outdated_weak_benches(records, self._bench_reasons(), benches,
                                     model_fingerprint(), time.time())
        if not free:
            return []
        for key in free:
            benches.pop(key, None)
            records.pop(key, None)
        try:
            self._bench_file().write_text(json.dumps(benches), encoding="utf-8")
            self._weak_file().write_text(json.dumps(records, indent=1), encoding="utf-8")
        except OSError:
            log.exception("could not lift the outdated weak-build benches")
            return []
        log.warning("the damage model changed since these builds were left before Play - "
                    "bench lifted, rated again on the map: %s", ", ".join(free))
        return free

    def _bench_why_file(self):
        """Why and since when each bench was set ({key: {why, since}})."""
        return ROOT_DIR / "data" / "accounts" / f"{self.uid or 'default'}.bench_why.json"

    def _bench_reasons(self):
        import json
        try:
            return dict(json.loads(self._bench_why_file().read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return {}

    def _retry_benched(self, cands):
        """When every candidate is benched: the one that only sits out a loss
        and was lost longest ago (at least BENCH_RETRY_AFTER_H) - or None. Benches set for errors or games that would not start
        (their `why` is not a game outcome) are kept: those fail again at
        once.

        Owner, 2026-11-11: "dont let it idle this long". From 13:57 the bot
        napped in 30-minute steps with all 37 open map/mode pairs benched
        for 12 h after the morning's losses - each of which already had its
        change on main (every loss is reviewed and altered). A retry plays
        the game again with that change; a loss earns rounds of XP, an idle
        half hour earns nothing."""
        reasons = self._bench_reasons()
        benches = self._benches()
        now = time.time()
        ready, due = [], []
        for i, c in enumerate(cands):
            key = f"{c.map}|{c.mode}"
            if (c.map, c.mode) in self.bad or key not in benches:
                continue
            r = reasons.get(key) or {}
            why = str(r.get("why", "defeat"))
            if why not in RETRYABLE_BENCHES:
                continue
            since = r.get("since") or (benches[key] - LOSS_BENCH_HOURS * 3600)
            if now - since >= BENCH_RETRY_AFTER_H * 3600:
                ready.append((since, i, c))
            else:
                due.append(since + BENCH_RETRY_AFTER_H * 3600 - now)
        # With none ready yet: how long until the first one is, for run()'s
        # nap (idle_seconds). On 2026-11-11 22:25 the bot napped its fixed
        # 30 minutes although two lost games came up for their retry 11 and
        # 20 minutes into it.
        self._retry_due_in = min(due) if due and not ready else None
        # the loss longest ago first, so the retries go round the benched
        # games instead of replaying the planner's favourite every hour
        return min(ready, key=lambda t: (t[0], t[1]))[2] if ready else None

    def _sandbox_lab_while_idle(self, window_s):
        """Use an idle window for queued Sandbox experiments (btd6bot/sandbox.py,
        docs/sandbox_lab.md). Only while the SANDBOX_LAB file exists, never
        while a medal game is playable (the lab asks the planner before each
        experiment and every two minutes during one). True when at least one
        experiment ran, so run() plans again; the lab always ends at the main
        menu. Nothing it raises reaches the main loop."""
        try:
            from . import sandbox_queue as Q
            if not Q.enabled():
                return False
            from .sandbox import LabAdapter
            set_state("idle: running Sandbox lab experiments")
            return Q.run_idle(LabAdapter(self), window_s, reraise=(FocusLost, Aborted)) > 0
        except (FocusLost, Aborted):
            raise
        except Exception:
            log.exception("sandbox lab failed - idling instead")
            try:
                self.to_main_menu()
            except Exception:
                pass
            return False

    def idle_seconds(self):
        """How long run() naps when the planner has nothing to play:
        IDLE_NAP_S, or less when a benched loss comes up for its retry
        sooner (_retry_benched) - never under IDLE_NAP_MIN_S."""
        due = getattr(self, "_retry_due_in", None)
        if due is None:
            return IDLE_NAP_S
        return max(IDLE_NAP_MIN_S, min(IDLE_NAP_S, due + 1))

    def benched(self, map_name, mode):
        return f"{map_name}|{mode}" in self._benches() or (map_name, mode) in self.bad

    def account_selected_hero(self):
        return getattr(self.account, "selected_hero", None) or "quincy"

    def equip_hero_for(self, plan):
        """Before opening the map: equip the hero the plan's strategy wants
        (strategy.hero_for: its own hero if owned, else the best owned one its
        constraints allow). Nothing happens when it is already equipped.
        True when the wanted hero is the one equipped afterwards."""
        hero = hero_for(self.strats[plan.strategy_id], self.account)
        if not hero or hero == getattr(self.account, "selected_hero", None):
            return True
        if hero in self._hero_failed:
            return False   # the picker could not find it this session; don't retry every game
        if not self.select_hero(hero):
            self._hero_failed.add(hero)
            return False
        return True

    def _needs_its_hero(self, plan):
        """After the build's hero could not be equipped: True (and the game
        is skipped for this session) when `plan` is a one-life game. A one-life
        build is timed to its hero's price and help: Spring Spring CHIMPS lost
        round 33 on 2026-11-08 with Obyn ($700) instead of Quincy ($585), $238
        short of the Destroyer that held the round in the game before.
        Multi-life games still go ahead with the equipped hero."""
        from .strategy import rules
        if not rules(plan.mode_key).get("one_life"):
            return False
        log.warning("%s %s is a one-life game and its hero could not be equipped "
                    "(still %s) - not played this session", plan.map, plan.mode_key,
                    self.account_selected_hero())
        self.bad.add((plan.map, plan.mode_key))
        return True

    def select_hero(self, hero):
        """Equip `hero` in the HEROES menu of the main menu (heroes.HeroPicker:
        clicks the portraits and reads the name each one shows) and record it
        as account.selected_hero. True when it is equipped."""
        from .heroes import HeroPicker
        set_state(f"equipping hero {hero}")
        try:
            ok = HeroPicker(self.s, self.inp, self.menus, self.account).select(hero)
        except (FocusLost, Aborted):
            raise
        except Exception:
            log.exception("hero selection failed")
            ok = False
        if not ok:
            log.warning("could not equip %s - keeping %s", hero, self.account_selected_hero())
        self.to_main_menu()
        return ok

    def wait_until_offline(self, poll=30):
        """The bot only plays while the game is offline (dummy account rule).
        Returns True when it may play; otherwise parks at the main menu, says
        why in the status line, waits `poll` seconds and returns False."""
        from . import offline
        ok, reason = offline.check()
        if ok:
            if getattr(self, "_online_reason", None):
                log.warning("%s - resuming", reason)
                self._online_reason = None
            return True
        if reason != getattr(self, "_online_reason", None):
            log.error("%s - not playing until the game is offline "
                      "(block BloonsTD6.exe in Windows Firewall; see README)", reason)
            self._online_reason = reason
            self.to_main_menu()
        set_state(f"waiting: {reason}")
        progress.write(self.account, f"waiting: {reason}")
        end = time.time() + poll
        while time.time() < end and not PAUSE_FILE.exists():
            time.sleep(2)
        return False

    def _unlock_ready_paragons(self):
        """Between games: buy every paragon the tower XP now pays for (the
        games' XP is counted as it is earned, towerxp.py). Only towers with
        all three tier 5s; the XP on screen decides (xpspend.unlock_paragons)."""
        from .planner import paragon_status
        try:
            ready = [t for t in paragon_status(self.account).banked
                     if list(self.account.upgrades(t)) == [5, 5, 5]]
        except Exception:
            log.exception("paragon check failed")
            return
        if not ready:
            return
        log.info("paragon XP reached for %s - unlocking", ", ".join(ready))
        set_state(f"unlocking paragons: {', '.join(ready)}")
        try:
            unlock_paragons(self.s, self.inp, self.menus, self.account, ready)
        finally:
            self.to_main_menu()
            self.account.save()

    def pause_at_menu(self):
        """Park at the main menu while the PAUSE file exists (between games only),
        so a developer can use the game safely."""
        self.to_main_menu()
        log.warning("PAUSE file present - idling at the main menu")
        set_state("paused")
        # Refresh the status now and then: without it the watchdog killed the
        # parked bot every ~11 minutes (log 2026-10-22: restarts at 02:47,
        # 02:58, 03:09, 03:21), and each restart clicked back to the main
        # menu - under the developer's mouse.
        shown = time.time()
        while PAUSE_FILE.exists():
            time.sleep(3)
            if time.time() - shown > IDLE_STATUS_EVERY:
                set_state("paused")
                shown = time.time()
        log.warning("PAUSE file removed - resuming")
        set_state("resuming")

    def _idle(self, seconds, why, code_stamp=None):
        """Wait up to `seconds` without looking hung: the supervisor's watchdog
        kills a bot whose log and status file stay unchanged for 10 minutes,
        and a single 30-minute time.sleep() did exactly that. The status is
        refreshed every IDLE_STATUS_EVERY s. Ends early when the PAUSE file
        appears or the code changes, so a fix loads at once."""
        end = time.time() + seconds
        next_status = 0.0
        while time.time() < end:
            if PAUSE_FILE.exists() or (code_stamp is not None and _code_stamp() != code_stamp):
                return
            if time.time() >= next_status:
                set_state(f"{why} ({(end - time.time()) / 60:.0f} min left)")
                next_status = time.time() + IDLE_STATUS_EVERY
            time.sleep(min(IDLE_POLL, max(0.0, end - time.time())))

    def _achievements_if_due(self):
        """Claim achievement rewards when the ribbon shows its "!" badge, and
        read every card's progress (which the planner uses) at most once per
        ACH_EVERY. The badge used to start that full scan: 204 s and 192 s
        only 28 minutes apart (log 2026-10-22 02:02 and 02:30); a claim pass
        reads one or two pages (Achievements.claim).
        If the badge is still lit after a claim pass, the full scan runs at
        once; if even that leaves it lit, the badge means something the bot
        cannot act on, and it is ignored until the next daily scan - so it
        can never start a scan before every game."""
        from .achievements import BADGE
        full = time.time() - self._ach_at > ACH_EVERY
        badge = (not full and _read_stamp(ACH_MUTE) < self._ach_at
                 and self.menus.has_badge(*BADGE))
        if not (full or badge):
            return
        ach = Achievements(self.s, self.inp, self.menus)
        try:
            if badge:
                set_state("claiming achievement rewards")
                ach.claim()
                time.sleep(1.0)  # let the main menu redraw the ribbon before judging its badge
                full = self.menus.has_badge(*BADGE)
                if full:
                    log.warning("achievements badge still lit after claiming - reading the whole list")
            if full:
                self._ach_at = time.time()
                _ach_mark(self._ach_at)
                set_state("scanning achievements, claiming rewards")
                ach.scan(collect=True)
                if self.menus.has_badge(*BADGE):
                    log.warning("achievements badge still lit after a full scan - ignoring it until the next one")
                    _write_stamp(ACH_MUTE, self._ach_at)
        except (FocusLost, Aborted):
            raise
        except Exception:
            log.exception("achievements failed")
        self.to_main_menu()

    def _daily_chest_if_due(self):
        """Open the main menu's Daily Reward chest when it is due. The chest
        belongs to the signed-in account, so its record in
        logs/daily_chest.json is kept per User ID. dailychest.run_if_due
        decides (at most MAX_TRIES_PER_DAY clicks a day) and logs
        "daily chest: ..." lines; this only makes sure the bot is back on
        the main menu afterwards. It costs nothing when not due (one frame
        grab, no OCR); DailyChest.claim checks for the main menu itself."""
        from . import dailychest
        key = self.uid or current_path().stem
        try:
            if dailychest.run_if_due(self.s, self.inp, self.menus, key) is None:
                return            # not due: nothing was clicked
        except (FocusLost, Aborted):
            raise
        except Exception:
            log.exception("daily chest failed")
        self.to_main_menu()

    def _achievement_tasks_if_due(self):
        """Main-menu achievement routines, each a no-op unless its card is
        wanted in the current scan (achtasks.wanted) and today's caps allow
        it (logs/achievement_tasks.json, per User ID):
          * heroskin  - Lookin fab: equip an owned hero skin (once);
          * quests    - First Steps: look at the Quests menu (look only);
          * powershop - Power User / Empowered: buy one cheap Power with
                        Monkey Money when the last game found none owned.
        Each logs "achievement: ..." lines. A failure never ends the bot;
        the bot is back on the main menu afterwards."""
        from . import achtasks, heroskin, powershop, quests
        key = self.uid or current_path().stem
        try:
            statuses = achtasks.card_statuses()
        except Exception:
            log.exception("achievement: could not read the achievement scan")
            return
        tasks = (
            ("hero skin", lambda b: heroskin.run_if_due(self.s, self.inp, self.menus, self.account, key,
                                                        statuses, budget=b)),
            ("quests look", lambda b: quests.run_if_due(self.s, self.inp, self.menus, key, statuses, budget=b)),
            ("power shop", lambda b: powershop.run_if_needed(self.s, self.inp, self.menus, key, self.read_mm,
                                                             statuses, budget=b)),
        )
        for name, task in tasks:
            try:
                if task(achtasks.Budget(key)) is None:
                    continue          # not due: nothing was clicked
            except (FocusLost, Aborted):
                raise
            except Exception:
                log.exception("achievement: %s failed", name)
            self.to_main_menu()

    def _game_error(self, e, plan, code_stamp=None):
        """After a game-loop error: bench the map only when the same map and
        mode failed twice, and stop benching altogether when the same error
        hits game after game - that is a bug in the bot, not a bad map (log
        2026-10-22 02:04-02:15: one setup bug benched 13 maps for 6 h each).
        The counts are kept on disk, so a restart does not reset them.

        An error at the very end of a game can leave its Victory screen up
        (Candy Falls Easy, 2026-10-22: a screen-capture failure on the last
        round): that game was won, and is recorded as a win - else its medal
        stays unknown and the planner plays the map/mode again."""
        if plan is not None:
            try:
                won = self.menus.identify() == "victory"
            except Exception:
                won = False
            if won:
                log.warning("%s %s: error at the end, but the Victory screen is up - recorded as a win",
                            plan.map, plan.mode_key)
                self.account.record_result(plan.map, plan.mode_key, plan.strategy_id, True)
                self.account.save()
                self._game_done(plan)
                return
        errors = self._errors
        sig = _error_signature(e)
        errors["streak"] = errors["streak"] + 1 if sig == errors["sig"] else 1
        errors["sig"] = sig
        key = f"{plan.map}|{plan.mode_key}" if plan is not None else None
        if key:
            errors["maps"][key] = errors["maps"].get(key, 0) + 1
        _save_errors(errors)
        if errors["streak"] >= ERROR_STREAK_WAIT:
            log.error("the same error in %d games in a row (%s: %s) - not benching maps; "
                      "waiting 10 min for a code fix", errors["streak"], sig, e)
            self._idle(600, f"error loop: {sig}: {str(e)[:80]}", code_stamp)
        elif key and errors["maps"][key] >= ERROR_BENCH_AFTER:
            self.bench(plan.map, plan.mode_key, hours=6, why=f"error twice: {sig}")
            errors["maps"].pop(key)
            _save_errors(errors)
        elif key:
            log.warning("%s %s failed (%s) - it is benched only if it fails again", plan.map, plan.mode_key, sig)

    def _credit_unfinished_win(self):
        """A Victory screen with a game noted as in progress: the last bot
        won that game but stopped before writing it down. Record the win, or
        the planner would play the map/mode again."""
        game = _game_in_progress()
        if not game:
            return
        map_name, mode, strategy = game
        log.warning("Victory screen of an unfinished %s %s - recorded as a win", map_name, mode)
        try:
            self.account.record_result(map_name, mode, strategy, True)
            self.account.save()
        except Exception:
            log.exception("could not record the unfinished win")
        _note_game_over()

    def _settle_unfinished_game(self):
        """At start-up, at the main menu: a game the last bot started but
        neither finished nor won (no Victory screen was up) ended while no
        bot watched - a crash, a hang the supervisor killed, a reboot.
        It counts as a defeat and is benched, or the planner picks it again
        straight away: Cargo Double HP (2026-11-03) was lost at 17:02 while
        the bot hung, never written down, and lost again at 17:30.
        A game the owner stopped (STOP/HOLD) is only forgotten."""
        game = _game_in_progress()
        if not game:
            return
        map_name, mode, strategy = game
        if _game_was_stopped():
            log.info("%s %s was stopped by the owner mid-game - not counted", map_name, mode)
            _note_game_over()
            return
        log.warning("%s %s was left unfinished by the last bot (crash or hang) - "
                    "recorded as a defeat", map_name, mode)
        try:
            self.account.record_result(map_name, mode, strategy, False)
            self.account.save()
        except Exception:
            log.exception("could not record the unfinished game")
        self.bench(map_name, mode, hours=12, why="unfinished game")
        from types import SimpleNamespace
        plan = SimpleNamespace(map=map_name, mode_key=mode, strategy_id=strategy,
                               version=_game_version())
        res = {"outcome": "defeat", "unfinished": True}
        progress.record_result(plan, res)
        from . import safety
        safety.after_game("defeat")
        _note_game_over()

    def _game_done(self, plan):
        """A game ran to its end: the error streak and this map's count reset."""
        _note_game_over()
        self._errors["sig"], self._errors["streak"] = None, 0
        self._errors["maps"].pop(f"{plan.map}|{plan.mode_key}", None)
        _save_errors(self._errors)

    @staticmethod
    def _attach_screen():
        """The game's window - waiting, without launching anything, until the
        person at the PC has BTD6 open."""
        from .status import set_state
        noted = 0.0
        while True:
            try:
                return Screen()
            except GameNotFound:
                if kill_requested():
                    raise Aborted("stop requested")
                if time.time() - noted >= 120:
                    noted = time.time()
                    log.warning("BTD6 is not open - paused until it is")
                    set_state("paused: BTD6 is not open - waiting for it")
                time.sleep(5)

    def wait_for_game(self):
        """BTD6 closed or crashed: pause until the person at the PC opens it
        again. The bot never launches the game itself (owner's rule,
        2026-10-23)."""
        from .status import set_state
        log.error("BTD6 window not found - paused until the game is open again")
        noted = 0.0
        while True:
            if kill_requested():
                raise Aborted("stop requested")
            try:
                self.s.refresh()
                break
            except GameNotFound:
                if time.time() - noted >= 120:   # keep the watchdog fed
                    noted = time.time()
                    set_state("paused: BTD6 is not open - waiting for it")
                time.sleep(5)
        log.info("BTD6 is open again (%dx%d) - resuming", self.s.width, self.s.height)

    def owners_pick(self, specs):
        """The game named in the NEXT file as a GamePlan, or None. The file
        is consumed either way so a bad line is not retried every game.

        The line is "Map / mode [/ strategy]" (NEXT_FILE). Without a named
        strategy the fitting one with the highest win chance is used. The
        pick is refused, with a warning, when:

        - the map/mode is already beaten (never replay), unless the named
          strategy is an achievement build (achievement replays allowed);
        - the mode is locked on this account (CHIMPS needs the map's
          Impoppable medal: AccountState.mode_unlocked);
        - the mode is one-life (Impoppable, CHIMPS: rules "one_life") and
          the win chance - planner.win_probability with the calibration
          rank_games uses - is under the mode's bar (planner.p_threshold),
          unless the line ends with "!force" (FORCE_TAG). A one-life game
          has no second chance; "!force" is the owner taking that risk on
          purpose.

        The plan carries the computed p, which is also logged."""
        try:
            line = NEXT_FILE.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        NEXT_FILE.unlink(missing_ok=True)
        force = line.lower().endswith(FORCE_TAG)
        if force:
            line = line[:-len(FORCE_TAG)].rstrip(" /")
        return self._pick_from_line(line, specs, force)

    def _pick_from_line(self, line, specs, force):
        """owners_pick's checks and GamePlan for one "Map / mode [/ strategy]"
        line (FORCE_TAG already stripped into `force`); None when refused."""
        from .planner import (GamePlan, _Calibration, _normalise_strategies, _strategy_available,
                              _strategy_fits, p_threshold, win_probability)
        from .account import MODES
        from .strategy import rules
        parts = [p.strip() for p in line.split("/")]
        if len(parts) < 2:
            log.warning("NEXT file ignored: expected 'Map / mode [/ strategy]', got %r", line)
            return None
        mode = parts[1].lower()
        try:
            m = canonical_map(parts[0])
        except KeyError:
            m = None
        if m is None or mode not in MODES:
            log.warning("NEXT file ignored: unknown map or mode in %r", line)
            return None
        beaten = self.account.has_medal(m, mode)
        if not self.account.mode_unlocked(m, mode):
            req = MODES[mode].requires
            log.warning("NEXT file ignored: %s %s is locked on this account%s", m, mode,
                        f" (it needs the {req} medal there)" if req else "")
            return None
        strats = _normalise_strategies(specs)
        calib = _Calibration(self.account, strats)   # as rank_games builds it (planner._candidates)

        def p_of(x):
            return win_probability(self.account, x, m, mode, calib=calib)[0]

        if len(parts) > 2:
            s = strats.get(parts[2])
        else:
            # the strategy with the best odds for this mode, among those that
            # fit the map and that the account can field
            cat = self.account.map_category(m)
            fit = [x for x in strats.values()
                   if _strategy_fits(x, m, cat, mode) and _strategy_available(x, self.account)[0]]
            s = max(fit, key=p_of, default=None)
        if s is None:
            log.warning("NEXT file ignored: no strategy for %s %s", m, mode)
            return None
        # Never replay a beaten map/mode - except with an achievement build,
        # which the owner allowed on 2026-11-07 ("achievement replays"):
        # Logs Hard is beaten, but ach_kali_maaaaaaaa is played there.
        if beaten and not getattr(s, "achievement", None):
            log.warning("NEXT file ignored: %s %s is already beaten", m, mode)
            return None
        p = p_of(s)
        bar = p_threshold(mode)
        log.info("NEXT file: %s %s with %s, p=%.2f (bar %.2f)%s", m, mode, s.id, p, bar,
                 " - forced" if force else "")
        if rules(mode).get("one_life") and p < bar:
            if not force:
                log.warning("NEXT file ignored: %s %s with %s is one-life and p=%.2f is under its "
                            "bar %.2f - end the line with %r to play it anyway",
                            m, mode, s.id, p, bar, FORCE_TAG)
                return None
            log.warning("NEXT file: %s %s forced at p=%.2f, under its bar %.2f", m, mode, p, bar)
        mi = MODES[mode]
        reason = (f"[OWNER] {m} / {mode} with {s.id}: the NEXT file, p={p:.2f}"
                  + (" (forced)" if force else ""))
        return GamePlan(map=m, difficulty=mi.difficulty, mode=mi.ui_mode, mode_key=mode,
                        strategy_id=s.id, hero=(s.heroes or (None,))[0], reason=reason,
                        reasons=[reason], phase="OWNER", p_win=round(p, 3),
                        expected_minutes=mi.minutes, expected_xp=0, expected_mm=0,
                        score=0.0, first_time=not beaten)

    def _watch_fingerprint(self, line, sid, legacy=False):
        """Version of a CHIMPS_WATCH line: a hash of the line and of its
        strategy's loaded content (extends resolved), so an edited build or
        an edited line counts as new.

        Keys that say nothing about how the build plays
        (pick_policy.DIFF_IGNORED_KEYS: bot_ready and its reasons, planner,
        notes ...) are left out. bot_ready_reasons is derived at load time
        from map data that other sessions rewrite, and on 2026-12-12 its
        drift made unchanged builds look new; the retry judge reads a new
        version of an unchanged build as an edited line, so Another Brick
        CHIMPS replayed its lost build unchanged at 04:02 and 07:37.
        legacy: the hash of the whole content, as written before that fix."""
        import hashlib
        import json
        from .pick_policy import DIFF_IGNORED_KEYS
        strat = self.strats.get(sid)
        if not legacy and isinstance(strat, dict):
            strat = {k: v for k, v in strat.items() if k not in DIFF_IGNORED_KEYS}
        body = json.dumps(strat, sort_keys=True, default=str)
        return hashlib.sha1((line + "\n" + body).encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _save_watch_state(tried):
        """Write the CHIMPS_WATCH versions tried ({line key: version})."""
        import json
        try:
            CHIMPS_WATCH_STATE.parent.mkdir(parents=True, exist_ok=True)
            CHIMPS_WATCH_STATE.write_text(json.dumps(tried, indent=1), encoding="utf-8")
        except OSError as e:
            log.warning("CHIMPS_WATCH state not saved (%s) - the line may be played again", e)

    def _parked(self, sid, mode):
        """Is build `sid` parked for `mode`: its planner.base_success there
        PARKED_SUCCESS or less, the mark a build gets when a better one
        replaces it (e.g. springspring_chimps, parked 2026-11-12 for
        springspring_chimps_guide)? A build that names no base_success for
        the mode is not."""
        base = (((self.strats or {}).get(sid) or {}).get("planner") or {}).get("base_success") or {}
        value = base.get(mode) if isinstance(base, dict) else None
        return value is not None and float(value) <= PARKED_SUCCESS

    def watched_chimps_pick(self, specs, code=None, death=None, judge=None, peek=False):
        """The first CHIMPS_WATCH line whose build changed since it was last
        tried, as a forced GamePlan; None when every line was tried as it
        stands (the planner's medals are played meanwhile). The version is
        recorded when the game is picked, so a loss is not replayed until
        the build, the line or the play code changes.

        Only the build's own content and the line count, never the play
        code (owner's coordinator, 2026-12-06): code lands many times a day,
        and for a few hours that day every CHIMPS line came back with each
        landing - Bazaar, Rake and Moon Landing replayed openings the model
        already rated lost on the round they died. A code fix that should
        retry a line is announced by editing the line ("# rev 2"). A state
        entry written while the code counted ("<line hash>.<code hash>")
        is read by its line hash, so this change replays nothing either.

        A changed line is played only if the one-life retry rule allows it
        (judge: pick_policy.RetryJudge, 2026-12-07): the round its last game
        was lost on rates DEATH_ROUND_BAR or more and better than on the
        version that lost, the edit touches a step bought by that round, and
        the map has rested WATCH_COOLDOWN_H hours (or the rating rose by
        MATERIAL_RISE). A judge that says wait for the cooldown does not use
        the version up: the line comes back once the rest is over. Without a
        judge, `death` (retry.DeathRoundCheck) applies the older rating-only
        check; with neither the line is played. `code` is no longer used.

        peek: do not record the version when a game is picked; the caller
        decides whether to play it and then calls commit_watch(plan)."""
        import json
        try:
            lines = CHIMPS_WATCH_FILE.read_text(encoding="utf-8").splitlines()
        except OSError:
            return None
        try:
            tried = json.loads(CHIMPS_WATCH_STATE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            tried = {}
        for raw in lines:
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            parts = [p.strip() for p in line.split("/")]
            if len(parts) < 3:
                log.warning("CHIMPS_WATCH line ignored: expected 'Map / mode / strategy', got %r", line)
                continue
            key = " / ".join(parts[:2]).lower()
            fp = self._watch_fingerprint(raw.strip(), parts[2])
            before = str(tried.get(key) or "").split(".", 1)[0]
            if before and before == self._watch_fingerprint(raw.strip(), parts[2], legacy=True):
                tried[key] = fp      # tried under the old hash: the same version
                self._save_watch_state(tried)
                continue
            if before == fp:
                continue
            if self._parked(parts[2], parts[1].lower()):
                # the line names a build that was parked for a better one:
                # play the map's best build for the mode instead (as a line
                # without a strategy does)
                log.warning("CHIMPS_WATCH: %s is parked (base_success %.2f or less) - playing the best "
                            "build for %s / %s instead; name that build in the line",
                            parts[2], PARKED_SUCCESS, parts[0], parts[1])
                line = " / ".join(parts[:2])
            plan = self._pick_from_line(line, specs, force=True)
            wait = False        # a rest that will end: the version is not used up
            verdict = None
            if plan is not None and judge is not None:
                verdict = judge.judge(plan.map, plan.mode_key, plan.strategy_id, line_changed=True)
                if not verdict.allow:
                    log.info("CHIMPS_WATCH: %s not played (%s): %s", line, verdict.code, verdict.reason)
                    wait = verdict.code == "cooldown"
                    plan = None
            elif plan is not None and death is not None and death.blocks(plan.map, plan.mode_key,
                                                                         plan.strategy_id):
                plan = None          # still dies where it died: this version is done
            if not wait and not (peek and plan is not None):
                tried[key] = fp      # refused or picked: this version is done either way
                self._save_watch_state(tried)
            if plan is not None:
                log.info("CHIMPS_WATCH: %s changed since its last try - %s", line,
                         "candidate" if peek else "playing it now")
                plan.reason = plan.reason.replace("the NEXT file", "CHIMPS_WATCH, its build changed")
                if verdict is not None:
                    plan.reason += f" [{verdict.code}: {verdict.reason}]"
                plan.reasons = [plan.reason]
                plan.watch_state = (key, fp)
                return plan
        return None

    def commit_watch(self, plan):
        """Record the version of the CHIMPS_WATCH line `plan` came from
        (watched_chimps_pick with peek=True) as tried."""
        import json
        stamp = getattr(plan, "watch_state", None)
        if not stamp:
            return
        try:
            tried = json.loads(CHIMPS_WATCH_STATE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            tried = {}
        tried[stamp[0]] = stamp[1]
        self._save_watch_state(tried)

    def _plan_for(self, c, phase, reasons, check):
        """The GamePlan of planner candidate `c` (phase `phase`), with the
        play version its result will be recorded on (retry.play_version)."""
        from .planner import GamePlan
        from .account import MODES
        mi = MODES[c.mode]
        hero = (c.s.heroes or (None,))[0]
        store = getattr(self, "_snapshots", None)
        if store is not None:      # keep the build this game is played on, for the next diff
            store.save(self.strats.get(c.s.id))
        return GamePlan(
            map=c.map, difficulty=mi.difficulty, mode=mi.ui_mode, mode_key=c.mode,
            strategy_id=c.s.id, hero=hero,
            reason=f"[{phase}] {c.map} / {c.mode} with {c.s.id}: score {c.score:,.0f}/min; "
                   + ", ".join(c.notes),
            reasons=reasons, phase=phase, p_win=round(c.p, 3),
            expected_minutes=round(c.minutes, 1), expected_xp=0, expected_mm=0,
            score=round(c.score, 1), first_time=c.first, version=check.version(c.s.id))

    def _log_stale(self, streaks):
        """One log line naming the stale builds left out of this pick
        (retry.STREAK_LIMIT losses in a row on their current version)."""
        if not streaks:
            return
        worst = sorted(streaks.items(), key=lambda kv: -kv[1])
        log.info("not retried until their build or play code changes (%d stale, lost %d+ in a row "
                 "unchanged): %s", len(worst), STREAK_LIMIT,
                 ", ".join(f"{m}/{mode}/{sid} {n}x" for (m, mode, sid), n in worst[:6])
                 + (" ..." if len(worst) > 6 else ""))

    def _playable_now(self, c):
        """May candidate `c` be started now as far as benches go: not
        benched, or benched only after a loss at least BENCH_RETRY_AFTER_H
        ago (what _retry_benched would retry)? Never a map/mode that failed
        to start this session."""
        if (c.map, c.mode) in self.bad:
            return False
        key = f"{c.map}|{c.mode}"
        benches = self._benches()
        if key not in benches:
            return True
        r = self._bench_reasons().get(key) or {}
        if str(r.get("why", "defeat")) not in RETRYABLE_BENCHES:
            return False
        since = r.get("since") or (benches[key] - LOSS_BENCH_HOURS * 3600)
        return time.time() - since >= BENCH_RETRY_AFTER_H * 3600

    @staticmethod
    def _dedupe(cands):
        """`cands` without repeated (map, mode, strategy), first kept."""
        seen, out = set(), []
        for c in cands:
            if (c.map, c.mode, c.s.id) not in seen:
                seen.add((c.map, c.mode, c.s.id))
                out.append(c)
        return out

    def _just_lost(self, c, check):
        """Is `c` the bot's last game, lost on the build it still has?
        (pick_policy.choose_soonest_rested does not bring such a game back
        while its rest runs.)"""
        rows = [r for r in check.rows if retry_counts(r)]      # oldest first
        if not rows:
            return False
        last = rows[-1]
        if (last.get("map"), last.get("mode"), last.get("strategy")) != (c.map, c.mode, c.s.id):
            return False
        mine = [r for r in check.rows if (r.get("map"), r.get("mode"), r.get("strategy")) == (c.map, c.mode, c.s.id)]
        return loss_streak(mine, check.version(c.s.id), version_birth(c.s.id, self.strats)) > 0

    def _rest_left(self, c, check, unstartable):
        """Seconds until candidate `c` may be played by the earlier idle
        fallbacks (0 when it may now), or None when it may not be played at
        all (unstartable(c): a non-loss bench or failed to start). Its loss
        bench must be BENCH_RETRY_AFTER_H old; a round-stuck build
        (check.stuck_cands) must also not have played within
        STUCK_XP_REST_H (pick_policy.choose_stuck_xp)."""
        if (c.map, c.mode) in self.bad or unstartable(c):
            return None
        now = time.time()
        left = 0.0
        key = f"{c.map}|{c.mode}"
        benches = self._benches()
        if key in benches:
            r = self._bench_reasons().get(key) or {}
            since = r.get("since") or (benches[key] - LOSS_BENCH_HOURS * 3600)
            left = max(left, since + BENCH_RETRY_AFTER_H * 3600 - now)
        if any(s is c for s in getattr(check, "stuck_cands", ())):
            last = max((float(r.get("t") or 0) for r in check.rows
                        if (r.get("map"), r.get("mode"), r.get("strategy")) == (c.map, c.mode, c.s.id)),
                       default=0.0)
            left = max(left, last + STUCK_XP_REST_H * 3600 - now)
        return max(0.0, left)

    def _best_xp_stale(self, stale):
        """The fallback when no fresh game can be played: among the stale
        candidates playable now (_playable_now), the one with the most
        expected medals per hour (pick_policy.medals_per_hour) - a one-life
        build only when it changed since its losses (RetryJudge). None when
        there is none; _retry_due_in then says when a bench ends.

        No beaten map/mode is ever among them (the planner never offers a
        replay outside achievement plans), so this keeps the owner's rules:
        no replays, and a lost game is simply lost (no Monkey Money
        continues)."""
        judge = getattr(self, "_judge", None)
        ready = sorted((c for c in stale if self._playable_now(c)),
                       key=lambda c: (-getattr(c, "mph", 0.0), -c.score))
        if not ready:
            if stale:
                self._retry_benched(stale)      # for idle_seconds: when the first bench ends
            return None
        for c in ready:     # best first; a one-life game is judged only when its turn comes
            # A stale one-life build lost twice on this very version: it is
            # not played again unchanged (Haunted lost round 89-94 five
            # times, Bazaar round 14 four times, 2026-12-06, all through here).
            if not (judge is not None and _one_life(c.mode) and judge.blocks(c.map, c.mode, c.s.id)):
                return c
        return None

    def _warn_auto_start(self, plan):
        """Warn when the last game saw BTD6's Auto Start on and `plan` is a
        one-life game: with Auto Start each round begins by itself, so the
        bot cannot hold a round to finish buying. A log line only - game
        settings are the owner's to change, and play goes on."""
        from .strategy import rules
        if getattr(self, "_auto_start_seen", False) and rules(plan.mode_key).get("one_life"):
            log.warning("Auto Start was ON in the last game and %s %s is a one-life game: please "
                        "turn Auto Start off in BTD6's settings so the bot can finish buying "
                        "before each round", plan.map, plan.mode_key)

    def next_plan(self):
        """Best plan whose (map, mode) has not failed to start this session.

        Order: the owner's NEXT file, a changed CHIMPS_WATCH line, then the
        planner's candidates without the stale builds (retry.py: lost
        STREAK_LIMIT in a row on the version they have now) - the tiered
        games, the last resorts, a benched loss due for its retry, the
        struck-out last resorts. With none of those playable, the stale
        build with the best XP/Monkey Money score (_best_xp_stale) rather
        than idling; only with nothing at all does the bot nap."""
        from .planner import rank_games
        from . import safety
        from .planner import EASY_FAMILY, MEDIUM_FAMILY
        specs = planner_specs(self.strats, self.account)
        self._retry_due_in = None     # set again by _retry_benched when it finds none ready
        # the stale-build rule (retry.py): one check per pick, with the play
        # code hashed and logs/results.jsonl read once
        check = StaleCheck(self.strats)
        # one-life retries: the round the last game died on is rated first
        # (retry.DeathRoundCheck); the owner's NEXT pick is never checked
        death = DeathRoundCheck(self.strats, check.version, self.account, rows=check.rows)
        self._death = death
        # an edited build with a long same-round losing record comes back only
        # when this replay rates its death round held (retry.losing_record)
        check.death = death
        # the retry rule for one-life games (pick_policy.RetryJudge): builds
        # kept per version so the next edit can be diffed against the one
        # that lost; the games below consult it, and so does the watch
        store = SnapshotStore()
        store.seed_from_current(self.strats, check.rows)
        self._snapshots = store
        judge = RetryJudge(self.strats, check.rows, check.version, death, store, self.account)
        self._judge = judge
        pick = self.owners_pick(specs)
        if pick is not None:
            pick.version = check.version(pick.strategy_id)
            store.save(self.strats.get(pick.strategy_id))
            return pick
        # a changed CHIMPS_WATCH line the judge allows is a candidate, not a
        # command: it is played if no other game has more medals per hour
        watch = self.watched_chimps_pick(specs, death=death, judge=judge, peek=True)
        # below_bar: after the tiered games come the open medals under every
        # bar (tier LAST, surest first) - the bot never idles while medals
        # are open, it plays the surest of them instead
        phase, reasons, cands = rank_games(self.account, specs, below_bar=True)
        # builds that lost STREAK_LIMIT games in a row on the version they
        # have now are not retried until it changes (retry.py); they come
        # back only as the best-XP fallback below, when nothing else is left
        cands, stale, streaks = check.split(cands)
        self._log_stale(streaks)
        if cands:
            log.info("top by medals/h: %s", " | ".join(top_lines(cands)))
        if watch is not None:
            plan = self._watch_or_better(watch, cands, judge, check, store)
            if plan is not None:
                return plan
        if safety.active():
            # loss circuit breaker (safety.py): Easy-family medals, then
            # Medium-family once those are all earned, else anything left -
            # the surest first: confident games, the easiest maps, the
            # highest p. (Hard-first order put Ravine, an Expert map, first:
            # lost at round 18 right after the breaker tripped.)
            #
            # Only confident games (p >= CONFIDENT_P) are played in safe mode;
            # with none left the bot idles. Once the confident Medium games
            # ran out (2026-11-03), safe mode went on to p 0.78-0.84 games
            # with no record - High Finance, Cornfield and Sanctuary Medium,
            # lost one after another within 15 minutes.
            #
            # When no confident game is left, the normal order is played
            # instead of idling: from 02:57 to 15:41 on 2026-11-03 the bot
            # idled in 30-minute naps with 172 medals open, and the owner's
            # rule is to keep playing Hard-family medals in medal order even
            # at p 0.71-0.84.
            from .planner import CONFIDENT_P
            first = beginner_before_safe_mode(cands, self.benched)
            sure = [c for c in cands if c.p >= CONFIDENT_P and not self.benched(c.map, c.mode)]
            if first:
                log.info("safe mode: %d open Beginner medal(s) go first "
                         "(the owner's order, 2026-11-05)", len(first))
                cands = first
                phase = "BEGINNER"
            elif len(sure) < len(cands):
                log.info("safe mode: %d games under p=%.2f are not played", len(cands) - len(sure), CONFIDENT_P)
            if first:
                pass                  # the CHIMPS games above, in the planner's order
            elif sure:
                cands = sure
                for family in (EASY_FAMILY, MEDIUM_FAMILY):
                    safe = [c for c in cands if c.mode in family]
                    if safe:
                        cands = safe
                        break
                cands = sorted(cands, key=lambda c: (c.ease, c.p), reverse=True)
                phase = "SAFE"
            else:
                log.warning("safe mode: no confident game left - playing the normal medal order")
            log.info("%s", safety.status())
        retry = None
        wider = None      # the last resorts that struck out too, once asked for
        if all(self.benched(c.map, c.mode) for c in cands):
            retry = self._retry_benched(cands)
            if retry is None:
                # None of these benches may be retried (or none yet): look
                # again with the last resorts that struck out. At 01:56 on
                # 2026-11-12 the list held only three Deflation medals,
                # benched for two days as "rated 0.06, left 2x", and the bot
                # napped although 14 lost games were due for their retry.
                # A loss due for its retry goes first (its change is in);
                # with none due, a struck-out game that is not benched is
                # still played rather than napping.
                _, _, wider = rank_games(self.account, specs, below_bar=True, struck_too=True)
                wider, more_stale, more = check.split(wider)
                known = {(c.map, c.mode, c.s.id) for c in stale}
                stale += [c for c in more_stale if (c.map, c.mode, c.s.id) not in known]
                streaks.update(more)
                if len(wider) > len(cands):
                    retry = self._retry_benched(wider)
                    cands = [retry] if retry is not None else wider
            if retry is not None:
                log.warning("every open medal is benched - playing %s/%s again (lost over %g h ago, "
                            "its change is in) rather than idling", retry.map, retry.mode,
                            BENCH_RETRY_AFTER_H)
        for c in cands:
            if self.benched(c.map, c.mode) and c is not retry:
                continue
            if _one_life(c.mode) and judge.blocks(c.map, c.mode, c.s.id, allow_unchanged_once=True):
                continue
            if getattr(c, "tier", None) == "LAST":   # every tiered game is benched or used up
                log.warning("last resort: no open medal clears its bar - playing the surest, "
                            "%s/%s p=%.2f, rather than idling", c.map, c.mode, c.p)
                phase = "LAST"
            elif getattr(c, "tier", None) == "ACH":   # an achievement plan replaying its map/mode
                log.info("achievement replay: %s/%s with %s for %s (p=%.2f)", c.map, c.mode, c.s.id,
                         c.s.achievement, c.p)
                phase = "ACH"
            if c is retry:
                phase = "RETRY"
            _show_choice(c, phase, (o for o in cands if o is not c and not self.benched(o.map, o.mode)))
            return self._plan_for(c, phase, reasons, check)
        # Every fresh game is benched or there is none: rather than idle, the
        # stale build that earns the most XP and Monkey Money per minute
        # (owner, 2026-12-06: "never idle while any medal is playable").
        xp = self._best_xp_stale(stale)
        if xp is not None:
            n = streaks.get((xp.map, xp.mode, xp.s.id), 0)
            log.warning("every open medal is benched or its build is stale - playing %s/%s with %s "
                        "(%.2f medals/h; lost %dx in a row on this version)",
                        xp.map, xp.mode, xp.s.id, getattr(xp, "mph", 0.0), n)
            xp.notes.append(f"stale ({n} losses in a row on this version): played for XP, "
                            "nothing fresher is open")
            _show_choice(xp, "XP", (o for o in stale if o is not xp))
            return self._plan_for(xp, "XP", reasons, check)
        # Nothing fresh, nothing stale worth its minutes: before the bot naps,
        # the best allowed alternative (pick_policy.choose_fallback)
        plan = self._idle_fallback(specs, cands, wider, stale, judge, check, reasons)
        if plan is not None:
            return plan
        # Nothing to play (run() then idles): say why. The planner only offers
        # first-time medals that clear their win-chance bar; its first reason
        # line explains an empty list.
        log.warning("%s", "nothing to play right now: every winnable first-time medal is "
                          "benched after a recent loss or error" if cands else reasons[0])
        return None

    def _watch_or_better(self, watch, cands, judge, check, store):
        """The changed CHIMPS_WATCH game `watch` (the judge allows it) or
        None: it is played unless a game the planner offers has more
        expected medals per hour (pick_policy.medals_per_hour) - an
        Impoppable fix on an open map, an easy medal not yet won. The
        watch's version is recorded as tried only when it is played, so a
        game that waits is looked at again at the next pick."""
        from .pick_policy import plan_medals_per_hour
        mine = plan_medals_per_hour(watch, self.account, check.rows)
        rivals = [c for c in cands
                  if not self.benched(c.map, c.mode)
                  and not (_one_life(c.mode) and judge.blocks(c.map, c.mode, c.s.id, allow_unchanged_once=True))]
        best = max(rivals, key=lambda c: getattr(c, "mph", 0.0), default=None)
        if best is not None and getattr(best, "mph", 0.0) > mine:
            log.info("CHIMPS_WATCH: %s / %s waits - %.2f medals/h against %.2f for %s/%s with %s",
                     watch.map, watch.mode_key, mine, getattr(best, "mph", 0.0), best.map, best.mode, best.s.id)
            return None
        log.info("CHIMPS_WATCH: %s / %s goes first - %.2f medals/h%s", watch.map, watch.mode_key, mine,
                 "" if best is None else f" against {getattr(best, 'mph', 0.0):.2f} for the best other game")
        watch.reason += f" [{mine:.2f} medals/h]"
        watch.reasons = [watch.reason]
        self.commit_watch(watch)
        watch.version = check.version(watch.strategy_id)
        store.save(self.strats.get(watch.strategy_id))
        return watch

    def _idle_fallback(self, specs, cands, wider, stale, judge, check, reasons):
        """The planner has nothing the normal order may play: pick the best
        allowed alternative (pick_policy.choose_fallback) instead of napping
        30 minutes. A GamePlan, or None after the idle work is done and the
        bot should nap.

        2026-12-07 01:23: every Impoppable and Half Cash medal had lost
        within the hour, the CHIMPS lines had just been tried, and the bot
        napped while Beginner and achievement games were still allowed."""
        from .planner import rank_games
        if wider is None:
            _, _, wider = rank_games(self.account, specs, below_bar=True, struck_too=True)
            wider, more_stale, more = check.split(wider)
            stale = list(stale) + more_stale
        pool, seen = [], set()
        for c in list(cands) + list(wider) + list(stale):
            if (c.map, c.mode, c.s.id) not in seen:
                seen.add((c.map, c.mode, c.s.id))
                pool.append(c)
        # No fallback plays a build far below a sibling for the same medal or
        # one that lost 10+ games on one round without a win
        # (pick_policy.fallback_unfit; Bloody Puddles guide, 2026-12-14 04:43)
        pool, dropped = drop_unfit_fallbacks(pool, specs, check.rows)
        stuck_pool, more = drop_unfit_fallbacks(getattr(check, "stuck_cands", ()), specs, check.rows)
        for c, why_not in dropped + more:
            log.info("fallback skips %s/%s/%s: %s", c.map, c.mode, c.s.id, why_not)
        benches, why = self._benches(), self._bench_reasons()

        def unstartable(c):
            if (c.map, c.mode) in self.bad:
                return True
            key = f"{c.map}|{c.mode}"
            return key in benches and str((why.get(key) or {}).get("why", "defeat")) not in RETRYABLE_BENCHES

        def fresh_since_loss(c):
            rows = [r for r in check.rows if (r.get("map"), r.get("mode"), r.get("strategy"))
                    == (c.map, c.mode, c.s.id)]
            return loss_streak(rows, check.version(c.s.id), version_birth(c.s.id, self.strats)) == 0

        choice = choose_fallback(pool, unstartable=unstartable, fresh_since_loss=fresh_since_loss,
                                 one_life_ok=lambda c: judge.judge(c.map, c.mode, c.s.id),
                                 rested=self._playable_now)
        log.warning("nothing in the normal order is playable - fallback: %s (%s)", choice.kind, choice.reason)
        if choice.kind in ("easy", "achievement", "one-life", "xp-retry"):
            c = choice.cand
            c.notes.append(f"fallback ({choice.kind}): {choice.reason}")
            phase = {"easy": "FALLBACK", "achievement": "ACH", "one-life": "FALLBACK", "xp-retry": "FALLBACK"}[choice.kind]
            _show_choice(c, phase, (o for o in pool if o is not c))
            return self._plan_for(c, phase, reasons, check)
        # Before napping: a round-stuck build that rested, for its XP
        # (pick_policy.choose_stuck_xp; 2026-12-12 23:03 napped with all
        # twelve open medals round-stuck)
        stuck = choose_stuck_xp(stuck_pool, check.rows,
                                startable=lambda c: not unstartable(c) and self._playable_now(c))
        if stuck is not None:
            c = stuck.cand
            log.warning("nothing in the normal order is playable - fallback: %s (%s)", stuck.kind, stuck.reason)
            c.notes.append(f"fallback ({stuck.kind}): {stuck.reason}")
            _show_choice(c, "XP", ())
            return self._plan_for(c, "XP", reasons, check)
        # Still nothing: every legal game is resting (a loss within the retry
        # wait, a round-stuck build played within STUCK_XP_REST_H). The one
        # whose rest ends soonest goes now rather than a nap
        # (pick_policy.choose_soonest_rested; 52 min napped on 2026-12-13).
        soon = choose_soonest_rested(self._dedupe(list(pool) + list(stuck_pool)),
                                     rest_left=lambda c: self._rest_left(c, check, unstartable),
                                     just_lost=lambda c: self._just_lost(c, check))
        if soon is not None:
            c = soon.cand
            log.warning("nothing in the normal order is playable - fallback: %s (%s)", soon.kind, soon.reason)
            c.notes.append(f"fallback ({soon.kind}): {soon.reason}")
            _show_choice(c, "XP", ())
            return self._plan_for(c, "XP", reasons, check)
        # Nothing to play. The idle work (XP, Monkey Knowledge) is done by
        # run() when the bot really idles, not here: the Sandbox lab asks
        # next_plan() every couple of minutes while an experiment runs, and
        # clicks in the menus would break it.
        self._idle_pool = pool
        return None

    def _idle_work(self):
        """Useful things to do when the bot is about to nap (run() calls it
        once per idle window, before the Sandbox lab and the nap): the next
        Monkey Knowledge visit is brought forward (its points are read from
        the screen; it runs at the top of the next loop), and tower XP is
        spent on the upgrades of the build the planner would play first -
        the same unlock a game does before it starts, a nap earlier."""
        self._games_since_mk = 99
        pool = getattr(self, "_idle_pool", None)
        if not pool:
            return
        best = max(pool, key=lambda c: getattr(c, "mph", 0.0))
        try:
            set_state("unlocking upgrades with tower XP while idle")
            got = unlock_for_strategy(self.s, self.inp, self.menus, self.account, self.strats[best.s.id])
            if got:
                log.info("unlocked while idle for %s: %s", best.s.id, got)
        except (FocusLost, Aborted):
            raise
        except Exception:
            log.exception("idle XP spending failed - carrying on")
            self.to_main_menu()
