"""Playing one game from the first placement to the victory/defeat screen."""
import logging
import time

from . import clicktime as CT
from . import freeplay as FP
from . import hudstate
from . import journal
from . import status
from . import threats as TH
from . import trace as DT      # the decision trace (trace.py)
from .vision import norm
from . import towers as T
from .abilities import AbilityPlanner
from .bloonwatch import BloonWatch
from . import reinforce as R
from .forecast import CRISIS_MARGIN, RoundForecast, lowest
from .towerxp import TowerXpCounter
from .carried import CarriedTowers


from .maplearn import PathTracer
from .match_support import (  # noqa: F401 - re-exported: other modules import these from here
    AUTO_START_ROUNDS,
    BANANA_EVERY,
    CLEAR_CAPPED_ROUNDS,
    CLEAR_HOLD_MAX_S,
    CLEAR_LOOKS,
    CRISIS_HOLD_BUSY_S,
    CRISIS_HOLD_CASH_RISE,
    CRISIS_HOLD_IDLE_S,
    CRISIS_HOLD_MIN_CASH,
    CRISIS_HOLD_ONE_LIFE_S,
    CRISIS_HOLD_REBUILD_S,
    CRISIS_HOLD_S,
    EMPTY_LOOK_GAP,
    GAME_HARD_LIMIT_FACTOR,
    IDLE_SPEND_MIN_CASH,
    IN_ROUND_POWERS_AFTER,
    IN_ROUND_POWERS_UNTIL,
    LOOP_STALL_S,
    LivesTracker,
    LoopBeat,
    NO_DEFENCE_ERROR,
    NO_INCOME_MIN_MARGIN,
    PARK_EVERY,
    PARK_SLACK,
    PARK_WINDOW,
    PLAN_YIELD_DEPTH,
    PLAN_YIELD_LOOKBACK,
    POP_READS_PER_WINDOW,
    POP_READ_EVERY,
    POP_READ_ONE_LIFE_MARGIN,
    POP_READ_SKIP,
    REINFORCE_EVERY,
    REINFORCE_WAIT,
    ROUND_STALL_S,
    RoundVotes,
    WATCH_EVERY,
    WeakBuild,
    _hero_id,
    _misread_note,
    densest_track_point,
    lives_gainers,
    log,
    too_weak_to_start,
    xp_knowledge,
)
from .match_setup import MatchSetupMixin
from .match_rounds import MatchRoundsMixin
from .match_holds import MatchHoldsMixin
from .match_follow import MatchFollowMixin
from .match_report import MatchReportMixin
from .match_spend import MatchSpendMixin
from .match_watch import MatchWatchMixin
from .match_end import MatchEndMixin


class Match(MatchSetupMixin, MatchRoundsMixin, MatchHoldsMixin, MatchFollowMixin, MatchReportMixin, MatchSpendMixin, MatchWatchMixin, MatchEndMixin):
    def __init__(self, game, menus, model, executor, account=None, on_tower_choice=None, extras=None):
        self.g = game
        # powers.InGameExtras (Powers / Instas for achievements) or None
        self.extras = extras
        self.menus = menus
        self.m = model
        self.ex = executor
        self.account = account
        self.tracer = PathTracer(model)
        self.on_tower_choice = on_tower_choice
        self.stats = {"start": time.time(), "rounds": 0, "lives_lost": 0, "panic": 0}
        self._prev_lives_read = None
        rules = getattr(executor, "rules", None) or {}
        self._lives = LivesTracker(rules.get("lives"), fixed=bool(rules.get("one_life")))
        self._round_votes = RoundVotes(continuous=bool(rules.get("continuous")))
        # Geared's gears turn after each round and carry their towers with
        # them: their remembered click spots are turned too (carried.py)
        try:
            self._carried = CarriedTowers.for_map(getattr(model, "name", None), model.playfield)
        except Exception:
            log.exception("could not set up towers on rotating ground - their spots stay fixed")
            self._carried = None
        # Erosion's bloons take a new path every 18 rounds: the track is
        # repainted for the round's path phase as rounds pass (_follow_track)
        self._phase_geom, self._reverse = self._path_phases(model)
        # rounds the map's melts come before the trigger rounds in this game:
        # MELT_LEAD from the start on maps with path phases (Erosion), raised
        # by _melt_check if a melt comes earlier still
        self._ground_lead = self._default_ground_lead()
        self.ex.melt_check = self._melt_check
        self._t_round_change = time.time()   # when the tracked round last changed
        self._t_round_read = self._t_round_change   # when the round reader last returned a round
        self._live_from = None               # when Play last went live (_note_round_live)
        self._last_buy = time.time()
        self._last_wait_log = 0.0
        self._t_bananas = 0.0      # last pass over the farms' bananas
        self._t_park = 0.0         # last cursor park (PARK_EVERY)
        self._t_pop_read = 0.0     # last scheduled pop read (POP_READ_EVERY)
        self._pop_window = (None, 0)  # (round, reads made in its between-rounds window)
        self._pop_journaled = {}   # tid -> (pops, round) as the last round event recorded them
        self._park = None          # (heat grid, where the cursor rests on it: the busiest track)
        self.abil = AbilityPlanner(getattr(game, "hero", None), getattr(executor, "rules", None))
        # a plan's `do: ability` step takes its hotkey guesses and the hero's
        # placement round from the same planner (Executor._try_ability)
        executor.abil = self.abil
        self._in_round = False
        self._played_round = None   # the round last seen running (_follow_round_end)
        # the damage model's view of each round as it starts (forecast.py)
        # (the hero is rated at its estimated level: forecast.hero_level)
        self.forecast = RoundForecast(getattr(model, "name", None), getattr(executor, "mode", None),
                                      getattr(model, "sight", None),
                                      (getattr(model, "sight_height", None), getattr(model, "ground_height", None)),
                                      hero=getattr(game, "hero", None),
                                      knowledge=xp_knowledge(account, getattr(executor, "rules", None)))
        # The executor asks the same model about the same boards (surplus's
        # _lifts_now, the blimp check, margin_now): one forecast for both,
        # so what one has rated the other does not rate again
        # (forecast._memo). It built its own on first use before.
        if getattr(executor, "forecast", None) is None:
            try:
                executor.forecast = self.forecast
            except AttributeError:      # a test fake that takes no attributes
                pass
        self._weak_round = None     # a round whose look-ahead is weak: reinforce (reinforce.py)
        self._t_reinforce = 0.0
        self._saving_until = 0.0    # reinforce saves for a dearer purchase until then
        self._crisis_round = None
        self._crisis_hold = {}      # round -> time Play started waiting, or False (no hold)
        self._crisis_cash = None     # (round, cash at the last rise, when it rose) during a crisis hold
        self._clear_hold = {}       # round -> [time Play started waiting, empty looks], or False
        self._idle_seen = False     # the Play button was seen idle between rounds
        # how far along the route the bloons really get (bloonwatch.py; observe only)
        self.watch = self._make_watch()
        # tower XP this game earns, round by round (towerxp.py): the paragon
        # focus works from the account's XP, read from the game once a day
        from .strategy import PRICE_FAMILY
        self.tower_xp = TowerXpCounter(getattr(model, "name", None),
                                       xp_knowledge(account, getattr(executor, "rules", None)),
                                       PRICE_FAMILY.get(getattr(executor, "mode", None), "medium"))
        self._t_watch = 0.0
        self.depths = []           # per-round summaries of the watch
        # the game journal (journal.py): what is bought and why, round
        # snapshots, leaks and the cause of a defeat, one file per game
        self._margins = {}         # round -> the damage model's margin as it started
        self._round_lost = 0       # lives lost in the round being played
        self._leak_rounds = set()  # rounds with a leak in the journal
        self._threat_holds = set()  # rounds whose threat hold is in the journal
        self._hud_sizes = {}        # kind -> ghost sizes for the big HUD (hudstate.tower_sizes)
        # selling is refused by Game itself in modes that forbid it (CHIMPS)
        game.no_sell = bool(getattr(executor, "no_sell", False))
        try:
            journal.start_game(getattr(model, "name", None), getattr(executor, "mode", None),
                               (getattr(executor, "strat", None) or {}).get("id"),
                               getattr(game, "hero", None), getattr(executor, "rules", None),
                               account, executor)
        except Exception:          # an observer must never cost a game
            log.exception("could not start the game journal - playing without it")
        DT.begin(self)             # the decision trace hooks the journal and the executor (never raises)
        # the big HUD's view of the match (hudstate.py; observe only)
        hudstate.start_game(map=getattr(model, "name", None), mode=getattr(executor, "mode", None),
                            strategy=(getattr(executor, "strat", None) or {}).get("id"),
                            hero=getattr(game, "hero", None), end_round=rules.get("end_round"))

    def _make_watch(self):
        try:
            lay = getattr(self.g, "lay", None) or {}
            panels = [lay[s]["box"] for s in ("upg_left", "upg_right") if s in lay]
            hud = [lay[s] for s in ("lives", "cash", "round") if s in lay]
            return BloonWatch(getattr(self.m, "name", None), self.m.playfield, panels, hud)
        except Exception as e:      # an observer must never cost a game
            log.info("bloon watch not available: %s", e)
            return None

    def _exclude(self):
        out = []
        for p in self.g.towers.values():
            cx, cy = self.m.frac_to_cell(p.x, p.y)
            if p.kind == "hero":
                r = self.m.radius_cells(T.HEROES.get(self.g.hero, {}).get("range") or 40, self.g.s.width)
            else:
                r = self.m.radius_cells(T.TOWERS[p.kind].get("range") or 40, self.g.s.width)
            out.append((cx, cy, min(r * 1.15, 25)))
        return out

    def play(self, max_minutes=None):
        if max_minutes is None:
            # long modes need longer: CHIMPS (rounds 6-100) runs 40-50 minutes
            # on fast forward; give every game about 45 s per round, at least an hour
            rounds = self.ex.rules.get("end_round", 80) - self.ex.rules.get("start_round", 1) + 1
            max_minutes = max(60, 0.75 * rounds)
        self._pre_round()
        if not self.setup():
            raise RuntimeError(f"{NO_DEFENCE_ERROR} - refusing to start the round "
                               f"(cash read {getattr(self, '_setup_cash', None)}, "
                               f"plan: {getattr(self.ex, 'waiting', None) or 'nothing tried'})")
        self._check_no_income_build()
        self._learn_empty_map()
        self._achievement_extras()
        self.g.go_fast(allow_start=True)
        self._in_round = True
        last_round = self.g.round()
        self._first_round = last_round          # the in-round Powers wait for the round after it
        self._lives.update(self.g.lives())
        # the defence built before Play, as the first round snapshot
        self._journal_round(last_round, self.g.cash_stable(), setup=True)
        self.tracer.start_round()
        t_hud = t_ability = 0.0
        cash = None
        t_pass = time.time()
        try:
            while True:
                try:
                    return self._play_loop(max_minutes, last_round, t_hud, t_ability, cash, t_pass)
                except FP.Continue:
                    # the Victory screen led into freeplay (_finish): play on,
                    # the time limit stretched by the freeplay's own (the
                    # freeplay leaves by itself when that is up)
                    last_round = self.g.round() or last_round
                    max_minutes += float(self._freeplay().opts.get("max_minutes", 60)) + 5
                    t_pass = time.time()
        finally:
            LoopBeat.stop()

    def _freeplay(self):
        """The match's freeplay.Freeplay, or None when the strategy does not
        ask for freeplay (every normal build): made on first use."""
        if not hasattr(self, "_fp"):
            self._fp = FP.Freeplay.for_strategy(getattr(self.ex, "strat", None))
        return self._fp

    def _mark(self, phase, now=None):
        """Note which phase of the play loop starts now (LoopBeat), and keep
        the slowest phase since the last _take_slowest as (name, seconds)."""
        now = time.time() if now is None else now
        prev, t0 = getattr(self, "_phase", ""), getattr(self, "_t_phase", now)
        if prev and now - t0 > getattr(self, "_slowest", ("", 0.0))[1]:
            self._slowest = (prev, now - t0)
        self._phase, self._t_phase = phase, now
        LoopBeat.mark(phase, now)

    def _take_slowest(self):
        """The slowest phase marked since the last call, and start afresh."""
        slow = getattr(self, "_slowest", ("", 0.0))
        self._slowest = ("", 0.0)
        return slow

    def _after_stall(self, away, slowest, f):
        """The last pass of the play loop took `away` seconds, most of them
        in `slowest` (name, seconds): look at the screen before anything
        else - the game may have ended meanwhile. Returns the outcome when
        it has, else None."""
        name, secs = slowest
        log.warning("match loop was held up %.0f s (%.0f s of it in %s) - looking for an end screen",
                    away, secs, name or "?")
        st = self.menus.identify()
        if st in ("victory", "defeat") and self._real_end(st, f):
            return st
        if st not in ("in_game", "unknown"):
            return self._off_screen(st)
        return None

    def _play_loop(self, max_minutes, last_round, t_hud, t_ability, cash, t_pass):
        while not self._out_of_time(max_minutes):
            self._mark("screen grab")
            f = self.g.fresh()
            self._mark("pass start")
            slowest = self._take_slowest()
            away, t_pass = time.time() - t_pass, time.time()
            if away > LOOP_STALL_S and self.g.in_game(f):
                outcome = self._after_stall(away, slowest, f)
                if outcome:
                    return self._finish(outcome, last_round)
                if self.g.towers:    # abilities first: they may be due by now
                    t_ability = time.time()
                    self._abilities(last_round)
            if not self.g.in_game(f):
                outcome = self._off_screen()
                if outcome:
                    return self._finish(outcome, last_round)
                continue
            self.g.screen_lost = False      # the HUD is back: clicks are safe again
            now = time.time()
            end_round = self.ex.rules.get("end_round", 80)
            # the end screen is looked for from 3 rounds before the end: a round
            # reader stuck at 39 of 40 once hid a VICTORY screen for 4 minutes
            # while placement clicks landed on it (Downstream Easy)
            if last_round is not None and last_round >= end_round - 3 and now - getattr(self, "_t_end", 0) > 2.5:
                # final round: the victory overlay dims but does not hide the HUD
                self._t_end = now
                self._mark("end screen check")
                st = self.menus.identify()
                if st in ("victory", "defeat") and self._real_end(st, f):
                    return self._finish(st, last_round)
            if self._frozen(f, now):
                # a modal popup pauses the game while the HUD stays visible
                self._mark("frozen screen")
                st = self.menus.identify()
                log.info("screen frozen (%s) - looking for a popup", st)
                if st == "game_error":
                    # the game crashed under the match: not a loss of this map
                    raise RuntimeError("the game showed its own error dialog")
                if st in ("victory", "defeat") and self._real_end(st, f):
                    return self._finish(st, last_round)  # the end screen overlays the HUD
                if st == "defeat":
                    self.g.close_panels()
                    continue
                if st in ("in_game", "unknown"):
                    self.menus.dismiss_popup()
                else:
                    self._off_screen(st)
                continue
            if self.m.rounds_traced < 25:  # the track is learned by then
                self.tracer.feed(f, self._exclude())
            if self._in_round and now - self._t_watch > WATCH_EVERY:
                self._t_watch = now
                self._mark("bloon watch")
                self._watch_look(f, now)
            dropped = False
            if now - t_hud > 0.35:
                t_hud = now
                self._mark("HUD read")
                cash = self.g.hud.cash(f)
                rnd = self.g.hud.round(f)
                self._note_round_read(rnd, now)
                lives = self.g.hud.lives(f)
                if (cash is None or lives is None) and self.g.close_panels():
                    continue
                # leaks, misreads and upward corrections: see LivesTracker
                self._lives.can_gain = lives_gainers(self.g.towers.values(), getattr(self.g, "hero", None))
                lost = self._lives.update(lives)
                if lost:
                    self.stats["lives_lost"] += lost
                    dropped = True
                    log.warning("lost %d lives (now %d)", lost, self._lives.confirmed)
                    self._round_lost += lost
                    self._journal_leak(last_round, lost, self._lives.confirmed)
                    # abilities first: a key press takes milliseconds, the panic
                    # purchases below take seconds (Water Park: Rapid Shot came
                    # 4 s after the first leak, behind the buying)
                    if self.g.towers:
                        t_ability = now
                        self._mark("abilities")
                        self._abilities(last_round, dropped=True)
                self._prev_lives_read = lives
                self._report_stuck_round(f, rnd, last_round, now)
                rnd = self._infer_round(rnd, last_round, now)
                # rounds only move forward, one or two at a time
                if rnd is not None and last_round is not None and last_round < rnd <= last_round + 2:
                    self.tracer.end_round()
                    self.tracer.start_round()
                    self.stats["rounds"] += rnd - last_round
                    self._mark("round change")
                    if self.stats["rounds"] % 5 == 0:
                        self.m.save()
                    self._watch_round_end(last_round)
                    for done in range(last_round, rnd):     # rounds completed: XP paid
                        self.tower_xp.round_end(done, list(self.g.towers.values()))
                    self._follow_ground(last_round, rnd)
                    self._follow_track(rnd)
                    # the confirmed count, not the raw read: Party Parade Hard
                    # (2026-11-05) logged "lives 1001" for twelve rounds while
                    # LivesTracker rightly held 100 - a misleading line for
                    # anyone reading game.log after a loss
                    log.info("round %d  cash %s  lives %s%s", rnd, cash, self._lives.confirmed,
                             _misread_note(lives, self._lives.confirmed))
                    status.in_game(f"round {rnd}, ${cash}, {self._lives.confirmed} lives")
                    self._note_round_length(now - self._t_round_change, rnd - last_round)
                    last_round = rnd
                    self._t_round_change = now
                    self._forecast_round(rnd)
                    self._journal_round(rnd, cash, lives)
                    # once a round: a tower whose range barely reaches the
                    # track is sold, its cash goes to towers that pop bloons
                    try:
                        self.ex.sell_useless(rnd, lives_dropped=dropped)
                    except Exception:
                        log.exception("selling useless towers failed - carrying on")
                elif rnd is not None and rnd != last_round:
                    # a reading outside the expected step: adopt it only once
                    # later readings agree (RoundVotes) - a wrong round
                    # misfires threats, a stuck one ignores them
                    if self._round_votes.vote(rnd, last_round, now - self._t_round_change):
                        log.info("round tracking reset %s -> %s", last_round, rnd)
                        self._follow_ground(last_round, rnd)
                        self._follow_track(rnd)
                        last_round = rnd
                        self._t_round_change = now
                        self._forecast_round(rnd)
                        self._journal_round(rnd, cash, lives, reset=True)
                self.ex.reinforce_hold = self._reinforce_hold(last_round, dropped)
                # an idle tick here runs reinforce: the fill may yield to it
                # while a round ahead is rated under 1.0 (Executor._fill_yields)
                self.ex.reinforce_live = True
                self._mark("plan tick")
                self._note_round_live(now)
                self.ex.play_running = self._in_round
                self._follow_round_end(last_round)
                self._follow_platforms(last_round)
                bought = self.ex.tick(cash, last_round, lives_dropped=dropped)
                DT.current().after_tick(self, cash, last_round, lives, dropped, bought)
                fp = self._freeplay()
                if fp is not None and fp.should_leave(self.ex, self._lives.confirmed):
                    return self._finish(fp.leave(self.g, self.menus), last_round)
                if getattr(self.g, "unconfirmed_streak", 0) >= 2 or self.g.screen_lost:
                    # Placements that leave no tower are clicks landing on
                    # something else - an end screen or a popup over the game
                    # (a missed Victory screen once took four minutes of them);
                    # screen_lost means a placement or selection found the HUD
                    # gone (Game.screen_ok): look at the screen before
                    # clicking any more.
                    self.g.unconfirmed_streak = 0
                    st = self.menus.identify()
                    if st in ("victory", "defeat") and self._real_end(st, self.g.fresh()):
                        return self._finish(st, last_round)
                    if st not in ("in_game", "unknown"):
                        outcome = self._off_screen(st)
                        if outcome:
                            return self._finish(outcome, last_round)
                        continue
                weak = self._weak_round is not None and self._weak_round == last_round
                crisis = dropped or self._in_crisis(last_round)
                saving = (getattr(self.ex, "wait_cost", None) and cash is not None
                          and cash < self.ex.wait_cost and not crisis)
                # Saving up for a big upgrade is fine, briefly - these are seconds
                # of fast-forward, several rounds; never while lives are falling
                # (losses showed $3-6k idle during leaks) or in a round the
                # damage model expects to leak.
                patience = 0 if crisis else (12 if saving else 3)
                # Play held for a round rated a crisis (_hold_for_crisis) counts
                # as one here: the hold exists to spend in
                holding = bool(self._crisis_hold.get(last_round))
                if (not bought and cash is not None
                        and cash > self.spend_floor(weak, crisis or holding)
                        and now - self._last_buy > patience):
                    # cash is piling up while the plan waits: say why, then spend it
                    if now - self._last_wait_log > 20:
                        self._last_wait_log = now
                        log.info("idle with $%d: %s", cash, getattr(self.ex, "waiting", "?"))
                    held = self._cash_held(dropped, crisis)
                    # a plan_first build's plan owns the cash (Executor.plan_first),
                    # unless its waiting step cannot come before a near round
                    # rated a crisis (Executor.plan_first_yields)
                    if weak and not self._plan_lets_reinforce(cash, last_round):
                        weak = False
                    # one time budget for the model's choices of this pass,
                    # reinforce's look and the surplus rating after it
                    # (reinforce.LOOK_BUDGET_S): together they held the loop
                    # up 16-77 s at a time on X Factor Impoppable (2026-11-10)
                    spend_deadline = R.look_deadline()
                    if weak and not held and now - self._t_reinforce > REINFORCE_EVERY:
                        # the coming rounds look weak: the damage model picks
                        # what the spare cash buys (reinforce.py), the plan's
                        # own steps and patience keep their place before it
                        self._t_reinforce = now
                        self._mark("reinforce")
                        bought = self._reinforce(cash, last_round, deadline=spend_deadline)
                    # reinforce is saving for a purchase that holds the weakest
                    # round: the usual spending would eat that cash
                    # (under IDLE_SPEND_MIN_CASH only the model's own choice
                    # above spends: the usual spending keeps its floor)
                    if (not bought and cash > IDLE_SPEND_MIN_CASH
                            and not (weak and now < self._saving_until)):
                        # with lives to spare a waiting plan step claims the
                        # bank only while the look-ahead is weak (plan_claim)
                        self.ex.lookahead_weak = weak
                        self._mark("surplus")
                        bought = self.ex.surplus(cash, last_round, deadline=spend_deadline)
                if bought:
                    # when the purchase went through, not when this pass began:
                    # a pass with a failed placement, a reinforce look and a
                    # surplus buy took 16 s on Erosion Impoppable (2026-11-12
                    # 10:56, loss case 20261112_105806), and stamped with the
                    # pass's start the buy at its end already counted as 16 s
                    # idle to the crisis hold (_hold_for_crisis), which let
                    # Play go with $22,040 before a round rated 0.11
                    self._last_buy = time.time()
                    if dropped:
                        self.stats["panic"] += 1
                    t_hud = 0  # re-read cash right away after spending
                if not bought:
                    self._park_cursor(now)
                # bananas pay only when the cursor passes over them
                if now - self._t_bananas > BANANA_EVERY:
                    self._t_bananas = now
                    self._mark("bananas")
                    got = self.g.collect_bananas()
                    if got:
                        self.stats["banana_moves"] = self.stats.get("banana_moves", 0) + got
                self._mark("Play button")
                self._hud_update(cash, last_round)
                st = self.g.button_state()
                # a pass that read a pop count does not press Play: the next
                # pass looks at the purchases first again
                reading = (st == "play_idle" and not bought
                           and self._read_stale_pops(now, last_round, cash))
                if st in ("play_idle", "play_run", "play_fast"):
                    self._note_round_end(self._in_round, st, now)
                    self._in_round = st != "play_idle"
                    self._idle_seen = self._idle_seen or st == "play_idle"
                if st == "play_run":
                    self.g.go_fast(allow_start=False)
                elif st == "play_idle" and not reading and self.ex.defended() \
                        and not self._hold_round(last_round, cash) and not self._hold_for_clear(last_round, f, now):
                    self.g.go_fast(allow_start=True)
                    self._in_round = True
                if self._in_round_powers_due(now, last_round, dropped):
                    # once a game; the panel covers the tower list for a few seconds
                    self._mark("achievement powers")
                    self._achievement_extras(phase="round")
                    t_hud = 0               # re-read the HUD right after
            if self.g.towers and now - t_ability > 1.0:
                t_ability = now
                self._mark("abilities")
                self._abilities(last_round)
            time.sleep(0.02)
        return self._finish("timeout", last_round)