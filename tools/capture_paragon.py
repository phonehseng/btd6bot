"""Save the game screen and its OCR words for the Paragon / freeplay calibration.

For the owner, while playing by hand: get the screen up (a tier-5 tower's
panel showing the Paragon button, the Paragon dialog, the dialog with the
slider moved, the Victory screen, the Freeplay note, the freeplay HUD, the
pause menu), then run

    python tools/capture_paragon.py <what>      e.g.  python tools/capture_paragon.py dialog

It only looks: no click, no key. The files land in
logs/achievement_captures/paragon_manual_<what>_<time>.png/.json, the same
format the bot's own captures use (btd6bot/paragon.py capture()).
Run it with the bot stopped (it would steal no input, but a capture of the
bot's own clicks is not what is wanted).
"""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import paragon  # noqa: E402
from btd6bot.screen import Screen  # noqa: E402
from btd6bot.vision import Vision  # noqa: E402

if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "screen"
    s = Screen()
    frame = s.grab()
    words = Vision(s).read(img=frame)
    path = paragon.capture(frame, words, f"manual_{what}", {"by": "tools/capture_paragon.py"})
    for w in sorted(words, key=lambda w: (round(w.y, 2), w.x)):
        print(f"{w.x:.3f} {w.y:.3f}  {w.text}  ({w.conf:.2f})")
    print(f"-- {len(words)} words; saved {path}")
