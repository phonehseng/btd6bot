"""Before round 1: the setup screen check, the starter tower and the free openers."""
import time

from . import towers as T
from .match_support import log

# Seconds the opening build may take under continuous sends (rules
# `continuous`, Apopalypse). The game runs from the moment it loads - the
# Play button already shows fast forward and bloons are on the track - so
# the opening build is not "before Play": every second of it is a second
# of bloons that the match loop's leak watch, panic buys and round tracking
# do not see. On 2026-12-13 Geared Apopalypse lost 139 of its 150 lives
# during an 80-second opening (round 15 to 16), and Sanctuary Apopalypse
# lost all 150 inside the 110 s it spent there, its platforms followed as
# if the rounds stood still. The match loop buys the rest of the plan.
CONTINUOUS_SETUP_SECONDS = 15


class MatchSetupMixin:
    def setup(self, max_seconds=60):
        """Before the first round: buy everything affordable from the plan.
        Fast Track starts Hard at round ~22 with thousands in cash (double with
        Double Cash): that money must become a full defence before Play, since
        those rounds come fast and mixed - so spend down, plan first, then surplus."""
        t = time.time()
        idle = 0
        rnd = self.g.round()
        self._follow_track(rnd if rnd is not None else 1)   # before the first tower goes down
        late = rnd is not None and rnd >= 10
        if late:
            max_seconds = 150
            log.info("game starts at round %d (Fast Track?) - building the full defence first", rnd)
        continuous = bool(self.ex.rules.get("continuous"))
        if continuous:
            max_seconds = min(max_seconds, CONTINUOUS_SETUP_SECONDS)
            log.info("continuous sends: the game is already running - opening build capped at %d s",
                     max_seconds)
        if self.ex.rules.get("buy_all_upfront"):
            # no income (Deflation): the round waits for Play and the cash
            # never grows, so the build may take as long as it needs
            max_seconds = 600
        # failed spots are blocked one by one, so keep trying for a while
        # before concluding nothing can be placed (never start undefended).
        # On a late (Fast Track) start every dollar goes in before Play: Dark
        # Path Hard started round 22 with $6,025 unspent - the old loop gave up
        # after 4 idle passes whatever the cash - and lost 47 lives in seconds.
        cash = None
        while time.time() - t < max_seconds and idle < 8:
            self._setup_screen_check()
            cash = self.g.cash_stable()
            # one life and one tower so far: the plan may not spend the
            # money a second tower needs (_opener_reserve)
            plan_cash = cash if cash is None else max(0, cash - self._opener_reserve())
            # before Play the platforms stand as in the round before; under
            # continuous sends there is no "before Play", they move already
            self.ex.play_running = continuous
            self._follow_platforms(rnd)
            bought = self.ex.tick(plan_cash, rnd)
            if not bought and late and cash is not None and cash > 600 and self._opening_surplus_ok():
                bought = self.ex.surplus(cash, rnd)
            if bought:
                idle = 0
            else:
                idle += 1
            if self.ex.defended() and idle >= 2 and (not late or (cash or 0) < 600):
                break
        if late and cash is not None and cash >= 600:
            log.warning("starting round %s with $%d unspent: %s", rnd, cash,
                        getattr(self.ex, "waiting", "nothing more could be bought"))
        self._setup_screen_check()
        if not self.ex.defended():
            self._place_starter(rnd)
        elif self._lone_opener():
            # one life and one tower: a second, cheap one from the change
            log.info("one-life opening with a single tower - adding a cheap opener beside it")
            self._place_starter(rnd, need_placed=True)
        self._place_free_openers(rnd)
        # kept for the error play() raises when nothing went down: Tricky
        # Tracks Easy failed twice with no placement line at all, which points
        # at the cash reading rather than at the spots (108 valid offline)
        self._setup_cash = cash
        return self.ex.defended()

    def _setup_screen_check(self):
        """During the opening build: once a placement found the HUD gone
        (Game.screen_ok set screen_lost), look at the screen, close a popup
        over the match and allow clicks again when the HUD is back.

        The match loop does this for every pass (play), but the opening
        build ran before it: on Sunken Columns Double HP (2026-11-09 07:53)
        a stray click had opened an obstacle's "Remove for $1,000" box
        before the first placement, every plan step then waited "(screen)"
        for 20 s, and the game was refused with "no defence could be
        placed". Menus.dismiss_popup closes such a box with its red X and
        never confirms a purchase."""
        if not self.g.screen_lost:
            return
        menus = getattr(self, "menus", None)
        if menus is None:
            return
        st = menus.identify()
        log.info("opening build: the HUD is covered (%s) - looking for a popup", st)
        if st in ("in_game", "unknown"):
            menus.dismiss_popup()
        elif st not in ("victory", "defeat", *self.MENU_SCREENS):
            self._off_screen(st)        # level up, reward screens, pause ...
        if self.g.in_game():
            log.info("opening build: the HUD is back - placing again")
            self.g.screen_lost = False

    def _opening_surplus_ok(self):
        """May surplus() spend between plan steps of the opening build?

        With income, yes: a Fast Track start must become a defence before
        Play, whatever the plan is waiting on. With no income (Deflation)
        the plan and its fill were designed for the whole bank, so surplus
        waits until both are exhausted. Quad Deflation (2026-11-05, case
        20261105_004356): one tick between two plan steps bought nothing,
        surplus put $21,600 into a Crossbow Master, and the fill's eight
        bombs, five snipers and three spike factories - the towers the
        build's round 47-59 margins rested on - were never afforded."""
        if not self.ex.rules.get("buy_all_upfront"):
            return True
        return self.ex.plan_exhausted()

    def _lone_opener(self):
        """True when a one-life game (CHIMPS) is about to start with a single
        non-hero tower. Winter Park CHIMPS (2026-11-05, case
        20261105_161336): the plan's $430 buccaneer left $220, its next step
        was a $280 tack, and round 6 began with the buccaneer alone. The
        damage model rated that round 2.8, yet one red slipped past the lone
        tower's single darts and the game was lost 12 seconds in. A second
        tower costs the change in hand and covers the misses of the first.

        A build that writes `starter: none` opts out (_no_starter): on its map
        no legal cell lets the cheap second tower reach the track, and the
        change is worth more as the opener's next upgrade."""
        if not self.ex.rules.get("one_life") or self._no_starter():
            return False
        return sum(1 for p in self.g.towers.values() if p.kind != "hero") == 1

    def _no_starter(self):
        """True when the build says `starter: none`: no second tower beside
        a lone opener, and no cash kept back for one.

        Sulfur Springs CHIMPS (2026-11-07, games 18:43 and 19:57): the
        starter dart stood at (0.473, 0.871) and at (0.345, 0.078), and the
        recordings show it never threw a dart - the legal cells near the
        track's first quarter are cliffs out of a dart's reach. Both games
        were lost in round 9 to its 30 greens with the boat at 1-0-0, $10
        short of Double Shot (2-0-0, $460). Without the $215 starter the
        boat has Faster Shooting from round 7's start and Double Shot from
        round 9's start."""
        strat = getattr(self.ex, "strat", None)
        if not isinstance(strat, dict):
            return False
        # A build that caps the towers it may buy (2TC: two, ever) has an
        # exact tower list: a starter would take one of its purchases, and
        # its own second tower would then never be placed.
        cons = strat.get("constraints") or {}
        if cons.get("max_towers_purchased") is not None or cons.get("max_towers_on_screen") is not None:
            return True
        if strat.get("starter") != "none":
            return False
        # `starter: none` on a build whose plan opens with its hero meant "the
        # hero is the opener". The executor no longer lets that hero open
        # alone (PermissionsMixin._tower_before_hero moves the first tower
        # ahead of it), so the hero's price is not spent before round 6 and
        # the change belongs to a cheap second tower, as for any lone opener.
        return not self._hero_opening_moved(strat)

    @staticmethod
    def _hero_opening_moved(strat):
        """True when the build's own plan opens with its hero and the executor
        moves the first tower ahead of it (`starter: none`, no `hero_opens`).

        Cargo, Cornfield and Enchanted Glade CHIMPS (2026-12-13 12:33-12:37,
        loss cases 20261213_1234*): the reorder put a boomerang or a dart down
        first, the plan then waited for the $585-650 hero, `starter: none`
        kept the change ($310-435) from buying a second tower, and round 6
        was lost 8-9 s after Play with that one 0-0-0 tower on the track."""
        if strat.get("hero_opens"):
            return False
        first = next((st for st in strat.get("plan") or []
                      if isinstance(st, dict) and st.get("do") == "place"), None)
        return first is not None and first.get("kind") == "hero"

    def _opener_reserve(self):
        """Cash the plan must leave untouched before the first Play of a
        one-life game while a single non-hero tower stands: the price of the
        cheapest opener this game allows, so _place_starter can still add a
        second tower beside the first (_lone_opener).

        Alpine Run CHIMPS (2026-11-06, journal 20261106_101656): the plan put
        $635 of the $650 start into one tack (place, 0-1-0, 0-2-0). The
        second-tower check came after that and found $15, so round 6 started
        with the tack alone and a bloon slipped between its eight tack lines
        30 seconds in. With this reserve the tack stops at 0-1-0 and a dart
        goes down next to it; the plan's 0-2-0 follows from round 6's pops.
        0 when the game has lives to spare or the tower count is not one."""
        if not self._lone_opener():
            return 0
        spec = self._starter_spec()
        if spec is not None:
            # the build names its starter: keep back that tower's price
            price = self.g.price(spec["kind"])
            if price is not None and price != float("inf"):
                return price
        prices = [self.g.price(k) for k in self.ex.CHEAP_OPENERS if self.ex.kind_allowed(k)]
        prices = [p for p in prices if p is not None and p != float("inf")]
        return min(prices) if prices else 0

    def _starter_spec(self):
        """The build's own starter tower, `starter: {kind: dart, at: [fx, fy]}`
        at the top of a strategy file, or None (then the cheapest allowed
        opener goes on the entrance part of the track, as before).

        Sulfur Springs CHIMPS (2026-11-07 18:43): the same build that held
        rounds 6-39 at 16:01 lost round 9 because the starter dart, refused
        at (0.526, 0.181), went to (0.473, 0.871), where it popped almost
        nothing; every lost boat opening had such a starter. A build can now
        put it where it covers what the opener cannot. A kind the game does
        not allow is ignored."""
        strat = getattr(self.ex, "strat", None)
        spec = strat.get("starter") if isinstance(strat, dict) else None
        if not isinstance(spec, dict) or spec.get("kind") not in T.TOWERS:
            return None
        if not self.ex.kind_allowed(spec["kind"]):
            return None
        return spec

    def _starter_steps(self):
        """The place steps _place_starter tries, in order: the build's own
        starter at its spot (a refused spot moves a few cells, then anywhere:
        Executor's `at` fallback), then the cheapest allowed openers on the
        entrance part of the track."""
        steps = []
        spec = self._starter_spec()
        if spec is not None:
            step = {"do": "place", "id": "starter", "kind": spec["kind"], "role": "dps"}
            if spec.get("at"):
                step["at"] = [float(v) for v in spec["at"]]
            else:
                step["segment"] = [0.05, 0.45]
            steps.append(step)
        for kind in self._opener_kinds():
            if self.ex.kind_allowed(kind) and not (spec is not None and kind == spec["kind"]):
                steps.append({"do": "place", "id": "starter", "kind": kind, "role": "dps",
                              "segment": [0.05, 0.45]})
        return steps

    # With this many bloon paths left unguarded by the towers that stand, one
    # more short-range opener cannot close them all: the sniper goes first.
    SNIPER_FIRST_OPEN_LANES = 2

    def _opener_kinds(self):
        """The cheap openers in the order _place_starter tries them: the
        executor's CHEAP_OPENERS, with the sniper in front when the towers
        that stand leave SNIPER_FIRST_OPEN_LANES or more bloon paths open
        (Executor.open_lanes).

        Spillway Impoppable (2026-11-11): bloons come down four lanes and n1
        guards the top-left one. At 04:18 the starter was a sniper, which
        shoots into every lane from where it stands, and rounds 6-39 were
        held; at 15:41 it was a sub in the left pool, in reach of one lane's
        end, and round 7 was lost eight seconds in with bloons on three
        lanes nothing could shoot at."""
        kinds = list(self.ex.CHEAP_OPENERS)
        open_lanes = getattr(self.ex, "open_lanes", None)
        if "sniper" in kinds and open_lanes is not None \
                and open_lanes() >= self.SNIPER_FIRST_OPEN_LANES:
            kinds.remove("sniper")
            kinds.insert(0, "sniper")
        return kinds

    def _place_starter(self, rnd, tries=6, need_placed=False):
        """Only the hero is down and the plan's next tower is not affordable
        yet (Easy: hero $460 of $650, tack $260): buy the cheapest opener
        tower near the entrance so no round starts with the hero alone.
        need_placed: the defence counts as defended already (a one-life
        game's single tower, _lone_opener), so only an actual placement
        ends the search."""
        for step in self._starter_steps():
            kind = step["kind"]
            result = cash = None
            for _ in range(tries):     # each refused spot is blocked; try the next
                cash = self.g.cash_stable()
                with self.ex.why("starter", "opener before the plan is affordable"):
                    result = self.ex.try_step(step, cash, rnd)
                if result == "done" or (self.ex.defended() and not need_placed):
                    log.info("starter tower placed: %s", kind)
                    return True
                time.sleep(0.3)
            # Spillway Impoppable (2026-11-11 15:41): the dart, the boomerang
            # and the sniper were passed over without a line in the log, and
            # the recording shows none of them was ever picked up. The reason
            # is written down so that the next such game names it.
            log.info("starter %s not placed after %d tries: last answer '%s' (%s), cash read %s, "
                     "price %s", kind, tries, result, self.g.fail_reason, cash, self.g.price(kind))
        return False

    def _place_free_openers(self, rnd, tries=3):
        """Before the first Play of a one-life game: put down every cheap
        opener the shop gives away (Game.read_free_kinds), on the entrance
        part of the track like the starter. Returns the kinds placed.

        Dark Dungeons, Flooded Valley and Muddy Puddles Impoppable
        (2026-11-11 16:50, 17:02, 17:07): each game was lost in round 6 or 7
        with n1 and one starter down, while the shop's Dart Monkey tile said
        "Free" in every still (Bonus Monkey! knowledge) - a third tower that
        costs nothing was left in the shop. The starter is bought first, so
        the money kept back for it (_opener_reserve) is spent as before.

        Only kinds of Executor.CHEAP_OPENERS are placed: a free Glue Gunner
        pops nothing by itself. Not in games with lives to spare, with
        `starter: none`, or in achievement builds, whose tower list is
        exact."""
        strat = getattr(self.ex, "strat", None)
        if not self.ex.rules.get("one_life") or self._no_starter() \
                or (isinstance(strat, dict) and strat.get("achievement")):
            return []
        read = getattr(self.g, "read_free_kinds", None)
        free = read() if read is not None else ()
        placed = []
        for kind in self.ex.CHEAP_OPENERS:
            if kind not in free or not self.ex.kind_allowed(kind):
                continue
            step = {"do": "place", "id": f"bonus_{kind}", "kind": kind, "role": "dps",
                    "segment": [0.05, 0.45]}
            result = None
            for _ in range(tries):      # each refused spot is blocked; try the next
                with self.ex.why("starter", "the shop gives this tower away"):
                    result = self.ex.try_step(step, self.g.cash_stable(), rnd)
                if result == "done":
                    log.info("free opener placed: %s", kind)
                    placed.append(kind)
                    break
                time.sleep(0.3)
            else:
                log.info("free %s not placed after %d tries: last answer '%s' (%s)",
                         kind, tries, result, self.g.fail_reason)
        return placed
