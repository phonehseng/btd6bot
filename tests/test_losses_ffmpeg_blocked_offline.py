"""A loss is filed even when Windows refuses to start ffmpeg.

2026-12-12 19:53: Smart App Control began blocking ffmpeg.exe
(WinError 4551). losses.file_loss raised inside _cut, so the Midnight
Mansion defeat of 19:54 got a game.log and a journal but no report.md, and
no caretaker would have seen it as "status: new". The case is now filed
without the video and says why.

Run: python tests/test_losses_ffmpeg_blocked_offline.py"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import losses as L  # noqa: E402


def test_a_blocked_ffmpeg_still_files_the_case():
    game = {"map": "Midnight Mansion", "mode": "impoppable", "round": 81, "outcome": "defeat",
            "start": 1797121865.0, "end": 1797123251.0, "lines": [(1797121865.0, "I match: round 6")]}

    def blocked(*_a, **_k):
        raise OSError(4551, "An Application Control policy has blocked this file")

    saved = (L.LOSS_DIR, L._cut, L._copy_journal, L._result_for)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            L.LOSS_DIR = Path(tmp)
            L._cut, L._copy_journal, L._result_for = blocked, (lambda f, g: []), (lambda g: {})
            folder = L.file_loss("ffmpeg.exe", game)
            report = (folder / "report.md").read_text(encoding="utf-8")
        finally:
            L.LOSS_DIR, L._cut, L._copy_journal, L._result_for = saved
    assert "status: new" in report
    assert "ffmpeg could not be started" in report
    assert "older than the recorder's buffer" not in report


if __name__ == "__main__":
    test_a_blocked_ffmpeg_still_files_the_case()
    print("ok test_a_blocked_ffmpeg_still_files_the_case")
    print("all tests passed")
