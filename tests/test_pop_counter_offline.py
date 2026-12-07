"""Offline checks for the pop counter reader (btd6bot/popcount.py).

Fixtures (tests/fixtures/pop_counts/): 62 crops of the upgrade panel's pop
line (layout "pop_line") cut from the loss cases' last_minutes.mp4
recordings of 2026-12-05/06 (1280x800, after the game update of
2026-12-04). A file is named <case>_<second>_<side>.png: the loss case
folder's timestamp, the second of its recording, and the panel's side
(l = the panel at the left of the screen, r = at the right). labels.json
holds the count each one shows, checked by eye; null where the line has
no counter (a panel without one, or one still sliding in). They cover 0
to 38,605 on both sides, a panel caught sliding in, a panel dimmed by an
overlay, and zeros that OCR reads as "." (read as 0 since 2026-12-06 when
the glyph is one zero wide and shaped like one: popcount._lone_zero).

tests/fixtures/pop_counts_live/: 30 live crops at 1920x1200 (PopCapture,
logs/pop_capture, 2026-12-06 19:08-19:16), labels checked by eye: 0, 6, 18,
56, 121, 197, 276; 13 of the 14 first zeros came back from OCR as ".".

Measured on the 450 distinct panel reads of those recordings: 444 read
exactly, 5 zeros rejected, 1 wrong (4,740 read 4,790 - a 4 for a 9 of
the same width; not a fixture). The old fixed box read every count over
9,999 without its first digits and gave 'MO' for every zero.

Run: python tests/test_pop_counter_offline.py
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btd6bot import layout as L  # noqa: E402
from btd6bot import popcount as P  # noqa: E402
from btd6bot.hud import rec_text  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "pop_counts"
LABELS = json.loads((FIX / "labels.json").read_text())
LIVE = Path(__file__).resolve().parent / "fixtures" / "pop_counts_live"
LIVE_LABELS = json.loads((LIVE / "labels.json").read_text())
# 510 pops on a panel dimmed by an overlay: the dart is too dark to find,
# so the reader gives up on it (allowed: None, never a wrong count)
DIMMED = {"20261206_042954_0181_r.png"}


def _crop(name):
    return cv2.imread(str(FIX / name))


def test_parse_accepts_counts_as_the_game_writes_them():
    cases = {"0": 0, "o": 0, "O": 0, "6": 6, "241": 241, "1,638": 1638,
             "3.045": 3045, "29,322": 29322, "1,234,567": 1234567,
             "1.2M": 1_200_000, "15K": 15_000, "2.75B": 2_750_000_000}
    for text, want in cases.items():
        assert P.parse_pop_count(text) == want, (text, P.parse_pop_count(text))


def test_parse_rejects_misreads():
    """'MO' is the icon's rim plus the 0 (the old reader's 0); 'G00' and a
    CJK character before '241' came from the same box; '1638' lost its
    separator; '1,63' and '12,3456' have groups of the wrong length."""
    for text in ("MO", "G00", "\u7f8e241", "1638", "1,63", "12,3456", "", ".",
                 "\u3002", "D", "1.2X", "-5"):
        assert P.parse_pop_count(text) is None, text


def test_the_dart_is_found_on_both_panel_sides():
    for name, want in LABELS.items():
        if want is None or name in DIMMED:
            continue
        span = P.icon_columns(_crop(name))
        assert span is not None, name
        h = _crop(name).shape[0]
        assert P.DART_WIDTH[0] * h <= span[1] - span[0] + 1 <= P.DART_WIDTH[1] * h, (name, span)


def test_the_number_starts_after_the_burst_not_on_it():
    """6,970 sits against the burst: a box starting on the burst read it
    as 5,970. The span starts at the first digit's outline."""
    img = _crop("20261206_122435_0006_r.png")
    first, last = P.number_span(img)
    dart = P.icon_columns(img)
    assert first - dart[1] >= P.BURST_GAP * img.shape[0]
    assert P.read_pop_count(img, rec_text)[0] == 6970


def test_every_fixture_reads_right_or_not_at_all():
    """The reader may give up (None) but never give a wrong count, and it
    must read nearly all of them."""
    read = total = 0
    wrong = []
    for name, want in LABELS.items():
        got, text = P.read_pop_count(_crop(name), rec_text)
        if want is None:
            assert got is None, (name, got, text)
            continue
        total += 1
        if got == want:
            read += 1
        elif got is not None:
            wrong.append((name, want, got, text))
    assert not wrong, wrong
    assert read >= 0.9 * total, (read, total)


def test_large_counts_keep_their_leading_digits():
    """The old box (0.735-0.80) began inside counts of five digits."""
    for name in ("20261206_115757_0171_l.png", "20261206_105458_0108_r.png"):
        want = LABELS[name]
        assert want >= 10_000
        assert P.read_pop_count(_crop(name), rec_text)[0] == want, name


def test_a_line_without_the_icon_gives_no_count():
    panel = _crop("20261205_183129_0081_l.png")
    bg = np.full_like(panel, np.median(panel.reshape(-1, 3), axis=0).astype(np.uint8))
    assert P.read_pop_count(bg, rec_text) == (None, "")
    # the dart cut in half (the old box's left edge): not taken for the icon
    first = P.icon_columns(panel)[0]
    half = panel[:, first + (P.icon_columns(panel)[1] - first) // 2 + 1:]
    assert P.icon_columns(half) is None


def test_width_check_rejects_added_and_dropped_digits():
    """'323' once came back as '1' and '2,751' as '51' (1.5x upscales of
    the fixtures): well formed, wrong. The width on screen tells."""
    img = _crop("20261206_001825_0083_r.png")
    assert LABELS["20261206_001825_0083_r.png"] == 323
    for wrong in ("1", "3230", "32", "3,323"):
        assert P.read_pop_count(img, lambda im, t=wrong: (t, 1.0))[0] is None, wrong
    assert P.read_pop_count(img, lambda im: ("323", 1.0))[0] == 323


def test_pop_line_region_mirrors_to_the_left_panel():
    lay = L.LAYOUTS["16:10"]
    right, left = lay["upg_right"]["pop_line"], lay["upg_left"]["pop_line"]
    assert left == L.shift(right, -0.625), (left, right)
    assert "pops" not in lay["upg_right"]


def test_capture_keeps_first_reads_then_only_rejects_and_zeros():
    import tempfile
    folder = Path(tempfile.mkdtemp(prefix="pop_capture_"))
    cap = P.PopCapture(folder=str(folder))
    cap.FIRST, cap.REJECTED, cap.ZEROS = 2, 1, 1
    img = _crop("20261205_183129_0081_l.png")
    kept = [cap.keep(img, t, v, "t1", "dart", "0-0-0")
            for t, v in (("5", 5), ("6", 6), ("7", 7), ("MO", None), ("MO", None), ("0", 0), ("0", 0))]
    assert [k is not None for k in kept] == [True, True, False, True, False, True, False]
    rows = [json.loads(line) for line in (folder / "index.jsonl").read_text().splitlines()]
    assert [r["why"] for r in rows] == ["first", "first", "rejected", "zero"]
    assert rows[2]["text"] == "MO" and rows[2]["count"] is None
    # a flat test frame is not a screen: nothing is written
    assert cap.keep(np.zeros((34, 237, 3), np.uint8), "", None) is None


def test_live_crops_read_exactly():
    """Every live crop at the live resolution reads its count, the zeros
    OCR sees as "." included."""
    wrong = []
    for name, want in LIVE_LABELS.items():
        got, text = P.read_pop_count(cv2.imread(str(LIVE / name)), rec_text)
        if got != want:
            wrong.append((name, want, got, text))
    assert not wrong, wrong
    assert sum(1 for v in LIVE_LABELS.values() if v == 0) >= 10


def test_a_lone_dot_is_zero_only_over_a_zero():
    """OCR's "." stands for 0 only when the glyph is a zero: over a 1, a 5
    or a 6 (as wide as a 0) it stays a misread."""
    dot = lambda im: (".", 1.0)                              # noqa: E731
    zeros = [n for n, v in LABELS.items() if v == 0]
    assert zeros and all(P.read_pop_count(_crop(n), dot)[0] == 0 for n in zeros)
    for name, want in LABELS.items():
        if want in (1, 5, 6):
            assert P.read_pop_count(_crop(name), dot)[0] is None, (name, want)
    live_six = [n for n, v in LIVE_LABELS.items() if v == 6]
    assert live_six and all(P.read_pop_count(cv2.imread(str(LIVE / n)), dot)[0] is None for n in live_six)
    # a dot beside another character is not a lone dot
    assert P.read_pop_count(_crop(zeros[0]), lambda im: ("1.", 1.0))[0] is None


def test_the_zero_template_is_the_fixtures_zeros():
    """data/popcount_zero.npy is build_zero_template of the labelled zeros
    (rebuild it with that function when the fixtures change)."""
    crops = [_crop(n) for n, v in LABELS.items() if v == 0]
    assert np.allclose(np.load(P.ZERO_TEMPLATE), P.build_zero_template(crops), atol=1e-5)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
