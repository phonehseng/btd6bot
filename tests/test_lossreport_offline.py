"""The automatic loss report (btd6bot/lossreport.py, losses.py's hook, and
tools/loss_digest.py) on two real cases kept as fixtures: Castle Revenge
Impoppable lost in round 98 with $36k idle behind a $108k plan step
(journal from before the decision trace), and Ascent CHIMPS lost in round 8
to an opening the model rated 1.65. Offline: copies of the fixture folders in
a temporary folder."""
import json
import logging
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from btd6bot import losses as L           # noqa: E402
from btd6bot import lossreport as LR      # noqa: E402

logging.disable(logging.CRITICAL)
FIX = ROOT / "tests" / "fixtures"
CASTLE, ASCENT = FIX / "loss_castlerevenge_20261206", FIX / "loss_ascent_20261207"


def copy(src, tmp, name):
    dst = Path(tmp) / name
    shutil.copytree(src, dst)
    return dst


def test_idle_cash_behind_a_stalled_plan_step_is_the_top_cause_not_the_journals_placement():
    case = LR.load_case(CASTLE)
    rounds, causes = LR.analyse(case)
    assert [r["rnd"] for r in rounds] == list(range(89, 99))
    assert causes[0]["key"] == "idle_cash" and causes[0]["score"] >= 0.9
    keys = [c["key"] for c in causes]
    assert keys.index("plan_stalled") == 1                  # step 119 waited rounds 95-98
    stalled = causes[1]["evidence"][0]
    assert "step 119" in stalled and "95-98" in stalled
    # what the journal's own heuristic said was placement; it stays visible but is no longer the verdict
    end = next(e for e in case["events"] if e["ev"] == "game_end")
    assert end["cause"]["category"] == "placement" and keys.index("placement_refused") > 1


def test_the_rounds_table_has_cash_kept_spending_and_the_leak():
    rounds, _ = LR.analyse(LR.load_case(CASTLE))
    by = {r["rnd"]: r for r in rounds}
    assert by[96]["cash"] == 20868 and by[96]["spent"] == 0 and by[96]["kept"] == 20868
    assert by[91]["spent"] == 28080 and by[91]["margin"] < 1.2
    assert by[98]["leaks"] and by[98]["leaks"][0]["lost"] == 1 and by[98]["crisis"]
    assert any("cannot be paid" in line for line in by[91]["log"] + by[98]["log"])      # from game.log


def test_an_opening_rated_holding_that_leaked_is_the_model_overrating_it():
    _, causes = LR.analyse(LR.load_case(ASCENT))
    assert causes[0]["key"] == "model_overrated" and "1.65" in causes[0]["evidence"][0]


def test_timeline_and_draft_say_what_a_person_looks_for():
    case = LR.load_case(CASTLE)
    rounds, causes = LR.analyse(case)
    text = LR.timeline_md(case, rounds, causes)
    for needle in ("# Timeline: Castle Revenge impoppable, lost in round 98", "**idle_cash**", "| 96 | $20,868 |",
                   "### Round 98", "LEAK: 1 lives lost", "no decision trace", "plan step 119"):
        assert needle in text, needle
    draft = LR.diagnosis_draft(case, causes)
    assert draft.startswith(LR.AUTO_MARK) and "Most likely **idle_cash**" in draft and "## Fix" in draft


def test_writing_a_case_keeps_the_status_line_and_replaces_only_the_auto_block():
    with tempfile.TemporaryDirectory() as tmp:
        folder = copy(CASTLE, tmp, "case")
        assert LR.write_case(folder) == ["timeline.md", "diagnosis.md", "report.md"]
        report = (folder / "report.md").read_text(encoding="utf-8")
        assert "status: new" in report and report.count(LR.BEGIN_AUTO) == 1 and "likely cause (auto" in report
        assert report.index(LR.BEGIN_AUTO) < report.index("For the caretaker:")
        # the caretaker works the case: status moves on, the draft is edited by hand
        (folder / "report.md").write_text(report.replace("status: new", "status: in-progress"), encoding="utf-8")
        (folder / "diagnosis.md").write_text("# Castle Revenge\n\nThe ramp gave the plan's turn away.\n", encoding="utf-8")
        assert LR.write_case(folder) == ["timeline.md", "report.md"]       # diagnosis.md left alone
        again = (folder / "report.md").read_text(encoding="utf-8")
        assert "status: in-progress" in again and again.count(LR.BEGIN_AUTO) == 1 and again.count(LR.END_AUTO) == 1
        assert (folder / "diagnosis.md").read_text(encoding="utf-8").startswith("# Castle Revenge")
        # an untouched draft is regenerated
        folder2 = copy(ASCENT, tmp, "case2")
        LR.write_case(folder2)
        first = (folder2 / "diagnosis.md").read_text(encoding="utf-8")
        assert first.startswith(LR.AUTO_MARK)
        assert "diagnosis.md" in LR.write_case(folder2)


def test_out_dir_leaves_the_case_untouched():
    with tempfile.TemporaryDirectory() as tmp:
        folder = copy(ASCENT, tmp, "case")
        before = (folder / "report.md").read_text(encoding="utf-8")
        assert LR.write_case(folder, Path(tmp) / "out") == ["timeline.md", "diagnosis.md"]
        assert (folder / "report.md").read_text(encoding="utf-8") == before and not (folder / "timeline.md").exists()


def test_a_case_without_a_journal_gets_no_report():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "old"
        folder.mkdir()
        (folder / "report.md").write_text("# Lost\n\nstatus: new\n", encoding="utf-8")
        assert LR.write_case(folder) == [] and not (folder / "timeline.md").exists()


def test_the_nearest_still_to_a_leak():
    assert LR.frames_for(1000.0, 1000.0, 90, 3, 33) == "frames/end_031.jpg"   # at the defeat itself: 90 s after the first
    assert LR.frames_for(910.0, 1000.0, 90, 3, 33) == "frames/end_001.jpg"
    assert LR.frames_for(800.0, 1000.0, 90, 3, 33) is None                    # before the stills begin


def test_the_hook_in_losses_writes_the_report_and_never_costs_the_case():
    with tempfile.TemporaryDirectory() as tmp:
        folder = copy(ASCENT, tmp, "case")
        L._auto_report(folder)
        assert (folder / "timeline.md").exists()
        orig = LR.write_case
        try:
            LR.write_case = lambda f, *a, **k: 1 / 0
            L._auto_report(folder)                    # logged, not raised
        finally:
            LR.write_case = orig


def test_the_digest_counts_causes_across_cases():
    import loss_digest as LD
    with tempfile.TemporaryDirectory() as tmp:
        copy(CASTLE, tmp, "20261206_235118_CastleRevenge_impoppable")
        copy(ASCENT, tmp, "20261207_011626_Ascent_chimps")
        copy(ASCENT, tmp, "20261207_021626_Ascent_chimps")
        (Path(tmp) / "20261101_000000_Old_chimps").mkdir()          # a case with no journal is skipped
        (Path(tmp) / "20261101_000000_Old_chimps" / "report.md").write_text("status: new\n", encoding="utf-8")
        cases = LD.load(tmp)
        d = LD.digest(cases)
        assert d["cases"] == 3 and d["top"] == {"model_overrated": 2, "idle_cash": 1}
        ascent = next(m for m in d["maps"] if m["map"] == "Ascent")
        assert ascent["losses"] == 2 and ascent["repeated"] == ["model_overrated"]
        assert d["status"] == {"new": 3} and len(d["open"]) == 3
        text = LD.render(d)
        assert "model_overrated" in text and "Ascent chimps: model_overrated* 2" in text
        assert LD.load(tmp, map_name="ascent") and len(LD.load(tmp, map_name="ascent")) == 2
        assert LD.load(tmp, since=1.0, now=10 ** 12) == []
        json.dumps(d)                                                # --json must work


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
