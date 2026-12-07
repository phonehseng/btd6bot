"""Count perception and input friction in the lost games' own logs (research).

Each lost game keeps game.log (the bot's log cut to that game) in
~/.btd6bot_cache/losses/<case>/. The bot writes a recognisable line every
time one of its readers or clicks is doubtful. This script counts, per
signal, in how many games it appeared and how many times, over all of them.
It cannot say a signal CAUSED a loss - a refused spot is also just a wall on
the map - it says how often the screen-reading and click layer had to
doubt itself, which is the headroom a better reader could take away.

    python research/incident_census.py [--losses DIR]
"""
import argparse
import collections
import glob
import re
from pathlib import Path

# signal -> (regex on a log line, what it means)
SIGNALS = {
    "round_reset": (r"round tracking reset", "round counter read jumped; tracker reset"),
    "lives_corrected": (r"lives tracking corrected", "lives read corrected by agreeing reads"),
    "lives_not_believed": (r"'defeat' read with|ignoring 'defeat' screen", "defeat screen vs lives disagree"),
    "unconfirmed_place": (r"NOT confirmed", "placement could not be proven (cash/panel)"),
    "select_failed": (r"could not select", "click on a tower opened no panel"),
    "click_refused": (r"refused the click", "probe said legal, game refused the click"),
    "spot_invalid": (r"invalid for", "probe (red range ring) refused a spot"),
    "pop_not_count": (r"pop counter text .* is not a count", "pop-count crop unreadable"),
    "pop_zero_unproven": (r"pop count of 0 from a panel that is not provably", "pop 0 from foreign panel"),
    "path_closed": (r"path \d is closed or maxed", "upgrade path judged closed"),
    "not_bought": (r"upgrade \S+ path \d not bought", "upgrade click not proven"),
    "paused_focus": (r"paused: ", "input paused: not foreground / covered"),
    "hold_failed": (r"could not pick up", "tower hotkey pick-up failed"),
    "screen_lost": (r"match HUD is gone", "HUD vanished mid-purchase"),
    "wait_unreadable": (r"wait \((?:unread|unverified)\)", "plan step stopped on an unread price or unproven purchase"),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--losses", type=Path, default=Path.home() / ".btd6bot_cache" / "losses")
    a = ap.parse_args()
    files = sorted(glob.glob(str(a.losses / "*" / "game.log")))
    games = collections.Counter()
    hits = collections.Counter()
    pats = {k: re.compile(v[0]) for k, v in SIGNALS.items()}
    for f in files:
        seen = set()
        for line in Path(f).read_text(encoding="utf-8", errors="ignore").splitlines():
            for k, p in pats.items():
                if p.search(line):
                    hits[k] += 1
                    seen.add(k)
        for k in seen:
            games[k] += 1
    print(f"{len(files)} lost games with a game.log")
    print(f"{'signal':<20}{'games':>7}{'share':>8}{'lines':>9}  meaning")
    for k, (_, what) in SIGNALS.items():
        print(f"{k:<20}{games[k]:>7}{games[k] / max(1, len(files)):>8.0%}{hits[k]:>9}  {what}")


if __name__ == "__main__":
    main()
