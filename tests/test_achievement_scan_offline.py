"""Offline checks for the achievement scan's reader (btd6bot/achievements.py):
how OCR'd cards are matched to the catalog, the screen title, the scroll
step, and what a scan saves.

The fixture tests/fixtures/achievement_scan_20261205.json is the main
account's scan of 2026-12-05 02:02 as the bot saved it: 117 cards, among
them six garbled ones ("AcHlevements", "eRLeAGL", "seAsoneD", "MODYSSeu",
"IGHouse", "Completeagi"), and no World League Training although the
account held 188,405 of its 150,000 Beast Handler XP.

Run: python tests/test_achievement_scan_offline.py
"""
import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btd6bot import achievements as A  # noqa: E402
from btd6bot.vision import Word  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"
SCAN = json.loads((FIX / "achievement_scan_20261205.json").read_text(encoding="utf-8"))["cards"]


def test_every_rightly_titled_card_is_found_by_its_description_alone():
    """The fallback for garbled titles, run on the real OCR'd descriptions
    of the cards whose title was read right: it names the same card or
    nothing - never another one (siblings such as Glittering Gold "Pop 100
    Golden Bloons" and Glorious Gold "Pop 500" included)."""
    descs = A._catalog_descs()
    right = wrong = 0
    for name, card in SCAN.items():
        if name not in descs:
            continue
        got = A._desc_match(card["desc"], descs)
        if got == name:
            right += 1
        elif got is not None:
            wrong += 1
            print("wrong:", name, "->", got, card["desc"])
    assert wrong == 0
    assert right >= 105, right          # 110 of 111 on 2026-12-05 ("Deploya tier" is too short)


def test_garbled_titles_are_filed_under_their_real_names():
    """The scan's duplicates came from titles half under the screen title;
    by their descriptions they are cards already read, not new ones."""
    catalog, descs = A._catalog_names(), A._catalog_descs()
    want = {"eRLeAGL": "Monkey Avenger League", "seAsoneD": "Seasoned Adventurer",
            "MODYSSeu": "Modysseus Rises"}
    for raw, real in want.items():
        assert A.resolve_card({"name": raw, "desc": SCAN[raw]["desc"]}, catalog, descs) == (real, "desc"), raw
    # too little text to tell: kept aside, never guessed
    for raw in ("IGHouse", "Completeagi"):
        assert A.resolve_card({"name": raw, "desc": SCAN[raw]["desc"]}, catalog, descs) == (None, None), raw
    assert A.resolve_card({"name": "PowerUser", "desc": ""}, catalog, descs) == ("Power User", "name")


def test_the_screen_title_is_no_card():
    """"AcHlevements" (the screen's title) with the tail of Sapper's text
    under it was saved as a COMPLETE card; matched by that text it would
    have marked Sapper (36 %) complete. Neither the title nor anything on
    or above it is read as a card."""
    assert A._is_header("AcHlevements") and A._is_header("ACHIEVEMENTS")
    assert not A._is_header("Achievement of Achievements") and not A._is_header("AchievementofAchievements")
    words = [Word("AcHlevements", 0.25, 0.06, 0.2, 0.04, 0.9),
             Word("sta-kills and Fort stripping for best results.", 0.25, 0.10, 0.3, 0.02, 0.9),
             Word("COMPLETE", 0.35, 0.21, 0.1, 0.03, 0.9),
             Word("StickySituation", 0.25, 0.30, 0.1, 0.03, 0.9),
             Word("Glue500,000 Bloons", 0.25, 0.34, 0.3, 0.02, 0.9),
             Word("39%", 0.35, 0.45, 0.05, 0.03, 0.9)]
    cards = A.parse_cards(words, A._catalog_names())
    assert [c["name"] for c in cards] == ["Sticky Situation"], cards


def test_numbers_survive_the_ocr():
    assert A._numbers("Rope in 3,0o0 MoAB-Class Bloons") == ("3000",)
    assert A._numbers("Redeploy1,oo0 monkeytowers") == ("1000",)
    assert A._numbers("Pop5,000,000Fortified Bloons") == ("5000000",)
    assert A._numbers("Win 25 times with Monkey Teams") == ("25",)
    assert A._numbers("Pop some Bloons") == ()


def test_a_page_step_keeps_every_card_row_whole_on_some_page():
    """A row is read only while all of it is on screen; the page step must
    be shorter than the scroll range over which it is (see SCROLL_TICKS),
    with the tick slack on top. 15 ticks a page lost a row in every few."""
    step = A.SCROLL_TICKS * A.WHEEL_TICK * A.TICK_SLACK
    assert step <= A.LIST_VISIBLE - A.CARD_HEIGHT
    assert 15 * A.WHEEL_TICK > A.LIST_VISIBLE - A.CARD_HEIGHT     # the old step did not fit
    # the walk may still cover the whole catalog and as many screens of blank cards as before
    assert A.page_limit(162) * A.SCROLL_TICKS * A.WHEEL_TICK / A.ROW_PITCH >= 1.4 * 81
    assert A.STALE_PAGES * A.SCROLL_TICKS * A.WHEEL_TICK >= 6 * 15 * A.WHEEL_TICK


# -- a scan over a fake list, with the real catalog -------------------------------------
COLUMNS, ROWS = (0.25, 0.75), (0.30, 0.59)


class CatalogList:
    """A list of real catalog cards, four a page, the way the game draws
    them (title, description below, status lower down); `garble` maps a
    card name to the title the OCR makes of it."""

    def __init__(self, cards, garble=None):
        self.cards, self.garble, self.top = cards, garble or {}, 0
        self.words = []
        self.last_frame = None      # no frame: nothing is dumped

    def read(self, scale=0.5):
        out = [Word("ACHIEVEMENTS", 0.5, 0.05, 0.2, 0.03, 0.9)]
        for i, c in enumerate(self.cards[self.top:self.top + 4]):
            x, y = COLUMNS[i % 2], ROWS[i // 2]
            title = self.garble.get(c["name"], c["name"].replace(" ", ""))
            out.append(Word(title, x, y, 0.1, 0.03, 0.9))
            out.append(Word(c["desc"], x, y + 0.04, 0.3, 0.02, 0.9))
            st = "COMPLETE" if c["status"] == "complete" else f"{c['progress']}%"
            out.append(Word(st, x + 0.1, y + 0.15, 0.08, 0.03, 0.9))
        self.words = out
        return out

    def identify(self, read=True):
        return "main_menu"

    def has(self, *keys, words=None):
        from btd6bot.vision import norm
        return any(norm(k) in norm(w.text) for w in (words or self.words) for k in keys)

    def find(self, *keys, words=None, region=None):
        return None

    def wait_for(self, targets, timeout=6.0, cheap_in_game=True):
        return "main_menu"


class Scroller:
    def __init__(self, fake):
        self.fake = fake

    def click(self, x, y):
        pass

    def drag(self, *a, **k):
        pass

    def scroll(self, ticks, x, y):
        self.fake.top = min(self.fake.top + 4, max(0, len(self.fake.cards) - 4))


def test_a_scan_files_garbled_cards_under_catalog_names_and_keeps_the_rest_aside():
    descs = A._catalog_descs()
    cards = [{"name": n, "desc": descs[n], "status": "complete", "progress": None}
             for n in ("Sapper", "Monkey Avenger League", "World League Training", "Life Experience",
                       "Invigoration", "Big Spender")]
    cards[0].update(status="progress", progress=36)
    cards.append({"name": "Brand New One", "desc": "Do a thing nobody has catalogued yet", "status": "progress",
                  "progress": 3})
    cards.append({"name": "Grasshopper", "desc": descs["Grasshopper"], "status": "complete", "progress": None})
    fake = CatalogList(cards, garble={"Monkey Avenger League": "eRLeAGL", "Life Experience": "LIfeEXPERIENCC"})
    ach = A.Achievements(None, Scroller(fake), fake)
    with tempfile.TemporaryDirectory() as d, \
            mock.patch.object(A, "STATE", Path(d) / "state.json"), \
            mock.patch.object(A.time, "sleep", lambda s: None):
        seen = ach.scan(collect=False)
        saved = json.loads(A.STATE.read_text(encoding="utf-8"))
    assert set(seen) == {"Sapper", "Monkey Avenger League", "World League Training", "Life Experience",
                         "Invigoration", "Big Spender", "Grasshopper"}, sorted(seen)
    assert seen["Sapper"]["status"] == "progress" and seen["Sapper"]["progress"] == 36
    assert seen["Monkey Avenger League"]["how"] == "desc"
    assert [u["name"] for u in saved["unmatched"]] == ["BrandNewOne"]
    assert saved["ended"] == "the end of the list" and saved["pages"] >= 2
    missed = A.Achievements.not_read(seen)
    assert "World League Training" not in missed and "Power User" in missed
    assert not any(n in missed for n in ("Co-op Popper", "Full Strength Posse"))  # co-op, DLC


def test_a_title_reading_beats_a_description_reading():
    by_title = {"desc": "x", "status": "progress", "progress": 36, "how": "name"}
    by_text = {"desc": "x", "status": "complete", "progress": None, "how": "desc"}
    assert not A.Achievements._better(by_text, by_title)
    assert A.Achievements._better(by_title, by_text)
    assert A.Achievements._better(dict(by_title, progress=37), by_title)     # the later screen


def test_page_dumps_hold_the_frame_and_the_words():
    import numpy as np
    fake = CatalogList([])
    fake.last_frame = np.zeros((8, 8, 3), np.uint8)
    ach = A.Achievements(None, Scroller(fake), fake)
    words = [Word("PowerUser", 0.25, 0.3, 0.1, 0.03, 0.9)]
    with tempfile.TemporaryDirectory() as d, mock.patch.object(A, "SCAN_DUMP", Path(d) / "scan"):
        ach._dump_page(3, words, [{"name": "Power User", "desc": "Use Powers 25 times", "status": "progress",
                                   "progress": 36, "y": 0.3, "resolved": "Power User", "how": "name"}])
        page = json.loads((A.SCAN_DUMP / "page_003.json").read_text(encoding="utf-8"))
        assert (A.SCAN_DUMP / "page_003.jpg").exists()
        assert page["words"][0][0] == "PowerUser" and page["cards"][0]["resolved"] == "Power User"
        A.Achievements._clear_dump()
        assert not list(A.SCAN_DUMP.glob("page_*"))


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
    print("all tests passed")
