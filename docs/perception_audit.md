# Perception and input audit

2026-12-07. Research and offline prototyping only: nothing here touches the
running game, the bot, the live input, Steam or Defender, and nothing is
switched on. Branch `research/perception-audit` (worktree
`.claude/worktrees/perception-audit`), not merged.

Question: the hard maps (Advanced/Expert CHIMPS, late Impoppable) need precise
placement and timing, and screen reading looks like a source of misreads,
misclicks and lag. How is the game read and clicked today, how much of the
loss record traces to that layer, what cheaper or more exact alternatives
exist, and what can be tried safely?

Short answer: the perception layer is a minority cause of losses (about 4-5 %
of the diagnosed ones; strategy is the majority) but it fails in a repeatable
way, mostly through one component (a general OCR network reading one fixed
font), and that component can be replaced offline-testably. Speed is a smaller
lever than reliability, except in modes whose rounds do not wait (Apopalypse).
Every in-process or memory option would break the "pure screen bot" property
and carries real terms-of-service risk; it is not recommended.

## 1. The current stack, as read

Premise check: it is not OpenCV template matching. `assets/` holds three
templates (`play_idle`, `play_run`, `play_fast`, for the Play button). Almost
everything else is **RapidOCR (ONNX) plus HSV colour tests plus image
differencing**.

| Thing read | How (file) | Failure modes seen | Latency |
|---|---|---|---|
| Capture | `screen.py` `PrintWindow(PW_CLIENTONLY \| PW_RENDERFULLCONTENT)` of the client area, full 1920x1200 BGR every call; `mss` fallback on a black frame. `Game.fresh()` always grabs anew (max_age 0) | a splash window with the game's title (2026-10-23); a window lying over the game while the game is foreground (2026-11-12, `obscured_by`) | 33-52 ms per full frame (section 3) |
| Cash | `hud.py` RapidOCR recognition-only on a crop, then 7 repair rules (`parse_cash`, `trim_to_digits`, `cash_prefixes`, `_without_separator`, `_dollar_read_as_four`, lower median of 3) | graffiti read as digits (Tricky Tracks 11-02/03), falling leaves ('$6.2155'), '$' read as '4' ('431,477', Alpine Run CHIMPS), comma read as dash/colon/dot, no comma ('$31380', Quad), letter inside digits ('$4HO', Spillway Impoppable) | 23 ms per crop; 3 crops + repairs 93 ms measured |
| Lives | same, plus `LivesTracker` (median of 5, vote rules, rise limits, `fixed` mode) | heart ring read as leading 2 ('286', Polyphemus); shield badge as a digit ('218', Last Resort); phantom leading 1 for CHIMPS' one life ('11', 29 of 65 reads, Ancient Portal) | as above |
| Round | OCR of two regions (normal, panel-shifted), regex, total-known repair, `Match` expected-step tracker | '/' read as a digit; jumps ('6 -> 17', '17 -> 9' Bazaar CHIMPS 12-06, twice); tracker froze at 23 while the game reached 40 (Geared) | as above |
| Tower panel open / side | OCR of the word "sell" in two candidate boxes (`_open_side`) | covered or shifted panels | 2 OCR per poll, polled 3 x 0.15 s |
| Upgrade prices, tier, closed paths | OCR of three price rows (`path_costs`), tier pips by colour, price-to-tier tables | '#2,200' for '$2,200' (path judged closed, Peninsula), CJK glyph for '$' (Spillway), tooltip hiding the price, village-discounted prices, 'Free' | 3 OCR per read |
| Pop count | `popcount.py`: finds the red dart icon, cuts the number, OCR, format and width checks, correlation template to rescue a lone "0" read as "." | 1,596 reads of 'MO' for 0, clipped leading digits (before 2026-12-06) | 23 ms + checks |
| Placement validity | `Game.probe`: ratio of red pixels on a ring of the range circle with the tower held, against a baseline frame; `is_holding`: red plus an X-shaped white mask at the cancel button | orange ground (Cracked, Mesa) passing as red; Fast Track banner text; preview stuck after a refused click (Encrypted Impoppable, 20 clicks on one bad spot) | grab + ring mask, ~0.1 s with 0.06 s settle |
| Purchase proof | cash drop within +/- band, button price change, tier pips, selection | income hiding the drop (double buys), neighbour panels | polls 0.08-0.15 s |
| Menus and screens | `menus.py`: OCR of the whole screen (about 0.85 s, `vision.py`), word groups per screen, `forbidden()` guards on purchase text | HEROES page "Selected" not read (Spring Spring CHIMPS), save-choice dialog read as reward cards (Midnight Mansion), Defeat card passing for the match screen, the 2026-12-04 update moving the Fast Track row | 0.5-0.9 s per identify |
| Victory/defeat | OCR words, Play button, lives confirmation | Defeat card shown as in-game (2026-11-04) | |
| Bloon depth | `bloonwatch.py`: per-pixel empty-map colour ranges, blobs on the route; observe only | not trusted yet | |
| Map, towers, rounds | **not read from the screen**: decoded offline from the game's bundles (`gamefiles.py`, `gamemodel.py`, `decode_sim_model.py`) | game updates change them | offline |
| Audio | `gameaudio.py`: process-loopback recording only | | |
| Input | `inputs.py`: `SetCursorPos` twice (x-3,y-3 then x,y) plus `mouse_event` down/up; `pydirectinput` for keys; guard before every event (foreground, window over game, HOLD/STOP files); Esc refused | none attributed to the mechanism itself | a click costs 0.24 s by construction (0.03 + 0.07 move, 0.07 hold, 0.07 after) |

## 2. How much of the loss record is perception or input

Sources: 981 loss case folders in `~/.btd6bot_cache/losses` (835 with a
journal cause, 798 with a caretaker diagnosis), `logs/results.jsonl` (1,837
finished games: 842 wins, 990 defeats), and the git history (`git log`).

**By the journal's own classification** (`journal.cause_of_death`, 835
losses): idle cash 357 (43 %), placement 209 (25 %), model warned but
unfunded 187 (22 %), unknown 62 (7 %), model overrated 20 (2 %). All five are
strategy or map-geometry categories; none is a reading category. ("Placement"
means plan steps given up or the game refusing spots: partly the map model
disagreeing with the game, partly the placement probe.)

**By reading the 46 distinct perception-flavoured diagnosis texts**
(52 folders of 798; I read each, the keyword hits alone over-count):

| Class | Games | Cases |
|---|---|---|
| Value misread that changed a decision | 12 or more | Polyphemus Apopalypse lives '286'; Peninsula Reverse '#2,200'; Spillway Medium '学500'; Alpine Run CHIMPS '431,477'; Last Resort Medium lives '218'; Spillway Impoppable '$4HO'; Bazaar CHIMPS x2 round counter (2026-12-06); Geared Medium round tracker; Tricky Tracks/Encrypted five games in a row with no defence (graffiti, leaves, 2026-11-02); Quad Deflation '$31380' |
| Screen/menu not recognised | 3 | Spring Spring CHIMPS (hero page), Midnight Mansion Impoppable (save dialog read as reward cards), Luminous Cove Impoppable (an idle Play button read as "between rounds", round 99 sent on top of 98) |
| UI drift after a game update | 18 | 2026-12-04 02:04-16:55: update 58 added a Mod Manager row on map select, the fixed Fast Track point (0.942) hit the wrong row; 6 diagnosis folders say so and 12 more Half Cash games say "played WITHOUT Fast Track" (the official 58.0 notes mention moving Sandbox "to fit the Mod Editor button") |
| Input state | 1 | Encrypted Impoppable: preview stuck after a refused click |
| A window over the game | 3 | Ouch Apopalypse and Luminous Cove CHIMPS (2026-11-12), Water Park CHIMPS (11-13); 86 games (9 %) logged an input pause |

About 33-40 of 798 diagnosed losses, **4-5 %**. This is a floor: the
diagnoses name a cause only when someone found it, and 357 + 62 losses are
"idle cash" or "unknown" with no reading check. The other side of the ledger:
the hard-map CHIMPS losses of 2026-12-05..07 (rounds 6-8 and 20) were opening
strength, not reading.

**By the bot's own doubt signals** (`research/incident_census.py` over all 980
game logs; a signal is not a cause, it is how often the layer had to doubt
itself):

| Signal | Games | Lines |
|---|---|---|
| probe refused a spot | 719 (73 %) | 5,595 |
| tower hotkey/probe said legal, the game refused the click | 425 (43 %) | 4,129 |
| a click on a tower opened no panel | 297 (30 %) | 1,804 |
| HUD vanished mid-purchase | 264 (27 %) | 266 |
| upgrade click not proven bought | 256 (26 %) | 763 |
| placement not proven | 135 (14 %) | 249 |
| upgrade path judged closed | 107 (11 %) | 222 |
| input paused (not foreground / covered) | 86 (9 %) | 121 |
| round tracker reset after a jump | 85 (9 %) | 168 |
| lives corrected by agreeing reads | 17 (2 %) | 22 |
| plan step stopped on an unread price | 18 (2 %) | 22 |
| pop count "0" from a foreign panel (pre-2026-12-06 reader) | 556 (57 %) | 5,764 |

Placement refusals dominate: that is map-model/projection accuracy rather than
capture or OCR, and no screen-reading change fixes it (a calibrated projection
and learned refusals do; out of scope here).

**Repair churn in the code itself:** 12 commits touch `hud.py`, 7 `screen.py`,
10 `inputs.py`, 31 `menus.py`, 57 `game.py`; about twenty commit subjects since
2026-10-21 are reading fixes of the kind "cash read: X is a misread Y" (listed by
`git log --grep`). Every
new background (scenery, season, panel, event) has so far produced a new rule.

## 3. Where the time goes

Measured offline on this laptop (i9-14900HX), **under heavy load**: other
sessions kept the CPU at 100 % during all benchmarks, so absolute numbers are
upper bounds. Scripts: `research/bench_capture.py`,
`research/eval_hud_glyphs.py`, `research/action_times.py`.

* From `logs/bot.log*` (31,219 purchase lines), gaps between consecutive
  purchases under 8 s: chained upgrade of the same tower p10 1.57 s / median
  2.18 s; upgrade of another tower p10 1.98 / 3.72 s; placement after a
  purchase p10 2.24 / 4.21 s. The p10 is the floor (cash in hand); the median
  includes saving up. `clicktime.py` measured on Apopalypse: place 3.5 s,
  upgrade 1.8 s, chained 1.1 s, 0.8 s of match loop between purchases.
* One upgrade, counted from `Game._upgrade` (estimate, not instrumented):
  3 clicks (select, path button, close) = 0.72 s of fixed move/hold/settle;
  panel poll 0.15-0.45 s, verdict poll 0.15 s+, cash_stable sleeps, deselect
  0.15 s: **about 1.3 s of fixed waits**; about 14 OCR lines (about 0.32 s at
  23 ms); about 12-14 full-frame grabs, because every read calls `fresh()`
  (about 0.4-0.7 s at 33-52 ms). That adds up to the measured 1.6-2.0 s:
  roughly **60 % waits, 20 % OCR, 20-30 % capture**.
* Capture: `mss` full 1920x1200 + BGR copy 51 ms median; `mss` of the HUD cash
  box alone **6 ms**; `PrintWindow` with the bot's flags 52 ms, with
  `PW_CLIENTONLY` only 33 ms (synthetic off-screen window; a Direct3D window
  may differ, see the live checklist). PrintWindow cannot crop before the
  copy; a region capture can. All reads of one decision could also share one
  frame.
* OCR: 22-23 ms per crop; `Hud.cash + lives + round` on a fresh `Hud`
  93 ms per frame (repairs retry); a whole-screen OCR for menus about 0.85 s.

When speed matters: only modes whose rounds do not wait (continuous sends,
Apopalypse, `clicktime.py`) and late rounds with many purchases. In CHIMPS
the cash, not the clicking, gates purchases, so speed buys little; reliability
buys more.

## 4. Offline prototype: an exact glyph reader

`research/glyph_reader.py` reads the HUD's fixed font by shape instead of with
a general OCR: white glyph bodies with a dark outline are cut out (connected
components), normalised by height, matched against stored exemplars; an
unsure glyph, a glyph cut by the crop, or a first digit away from its anchor
makes the whole read `None`. It is not imported by the bot.

`research/eval_hud_glyphs.py` compares it with the bot's own `Hud.cash/lives/
round` on 175 stored 1920x1200 frames (the Play button lit), leave-one-frame-
out, and scores both against values checked by eye (`research/hud_truth.json`;
where the readers agree, the agreed value). **Caveat:** about half of the
frames are the bot's own "round stuck" captures, saved when the round reader
had trouble, so this is a stress test, not a live error rate; and the
exemplar texts were bootstrapped from the OCR reads that fit (replace them
with glyphs taken from the game's font asset before trusting it, see the plan).

| Field | Bot OCR pipeline (single frame, fresh `Hud`) | Glyph reader |
|---|---|---|
| cash, 163 | 158 exact, 2 no read, **3 wrong** | 158 exact, 5 no read, **0 wrong** |
| lives, 163 | 150 exact, 8 no read, **5 wrong** | 154 exact, 9 no read, **0 wrong** |
| round, 145 | 142 exact, 3 no read, 0 wrong | 142 exact, 3 no read, 0 wrong |
| time per crop | 22-23 ms (3 fields with repairs: 93 ms) | about 2.7 ms, one thread, unoptimised and under load |

The 8 wrong OCR reads are the documented kinds: '4' for '$43' and '$42',
'257' for '$25', lives '10' and '17' for 1, '2001' for 200, '947' for 94, '10'
for 1. Most of the "no read" of OCR are CHIMPS' lives of 1 on bright sky and
cash over busy scenery; the glyph reader reads them. Its own refusals are
digits tinted by effects, an extra white blob beside the counter, or counters
cut by a panel. One silent wrong read (an 8 tinted by the heart's glow read
"9") appeared during development and is now caught by the anchor rule; that
failure shape (a glyph not seen) is what a production reader must keep
guarding, with temporal voting on top.

Pop counts (`research/eval_pop_glyphs.py`): on the 30 labelled live crops at
1920x1200 the glyph reader and the bot's pipeline are both 30/30 (a weak test,
14 are zeros); on the 59 labelled crops from the 1280x800 recordings it fails
(20 exact, 24 no read, **15 wrong**: glyphs only 11-13 px high, video
compression, dark-brown outlines). Do not use it below 1920x1200 or without the
anchor/length checks; it is a negative result for low resolution, not evidence
about live play.

Reproduce: `python research/eval_hud_glyphs.py`, `python
research/eval_pop_glyphs.py` (they read the main checkout's `logs/`; the OCR
reads are cached in `~/.btd6bot_cache/perception_audit_ocr_cache.json`).

## 5. Alternatives, ranked

Gain is for this setup (single-player, medals, MM, XP per hour on hard maps).
"Live" = must be tested with the game running.

| # | Option | Gain | Effort | Risk | What must be tested live |
|---|---|---|---|---|---|
| 1 | **Glyph reader for cash/lives/round**, exemplars from the game's font asset, three-read voting, OCR kept as fallback and cross-check | removes the misread class behind about a dozen losses (8 silent wrong of 326 stress fields to 0); 23 to about 2 ms per field; lets about 300 lines of repair rules go | 2-3 days | low: shadow mode first, no input change | shadow-log both readers for 20+ games; owner not needed at the laptop |
| 2 | **Frame budget and region capture**: one frame per decision, HUD and panel reads from cropped grabs (`mss` region 6 ms against 52 ms) behind the existing `obscured_by` guard | 0.3-0.6 s per upgrade at today's load; makes more polls affordable | 1-2 days | low-medium: a stale frame after a click can mis-prove a purchase; needs a freshness rule | pixel-compare PrintWindow against region grab on the real game window; check capture exclusion of the bot's HUD overlays; owner at the laptop for 10 minutes |
| 3 | **UI-drift guard for toggles and buttons**: click by a label found with OCR, then verify the state by colour, abort the game start if it did not take (Fast Track, Double Cash, mode rows) | would have saved 18 games on 2026-12-04, and every future update that moves rows | 0.5-1 day | low | a map-select pass; any game start |
| 4 | **Event-driven waits**: replace fixed 0.06-0.15 s sleeps and 0.25 s click settles by change detection on small crops (glyph/hash), 5-10 ms polling | 0.5-0.8 s per upgrade, about 1 s per placement; matters for Apopalypse and late Impoppable | 3-5 days | medium: wrong assumptions give double buys | A/B in Sandbox (no rewards, unlimited cash, no loss risk); owner starts the game |
| 5 | Click timing and `SendInput` (absolute, scan codes), holds of 1-2 frames | up to 0.15 s per click | 1 day | medium: Unity can ignore teleport moves (the bot's own two-step move exists for that); the current mechanism has worked for hundreds of thousands of clicks | Sandbox A/B only |
| 6 | Graphics Capture / DXGI (`windows-capture`, `dxcam`): GPU crop, frame timestamps | grabs 33-52 ms to a few ms; timestamps tie a read to a game moment | 2-3 days plus a pip install | medium: DXGI duplication is unsupported on the discrete GPU of a hybrid laptop (this one: Intel UHD plus RTX 4070); WGC border and borderless questions | everything; needs owner approval for the package |
| 7 | Small CNN (ONNX) for pop counts and other fixed-font text where glyph matching is too rigid | marginal after 1 | 2 days plus labelled data | low | shadow mode |
| 8 | Cheaper menu identification (pixel anchors) | small: menu time is outside the critical path, OCR survives updates better than coordinates | | | |
| 9 | Audio cues (`gameaudio.py` already records the game's own sound): a leak or round-start sound as an early event | unproven; a CHIMPS leak is one life anyway | research only | low | listen to labelled recordings offline first |
| 10 | Deterministic timing from game rules (fixed-step simulation, known round schedule): predict round end and bloon arrival rather than watch | helps ability timing and "when does round N+1 start"; the data is already in `dps_model` | existing work | low | Sandbox |
| 11 | **Read-only process memory** (`ReadProcessMemory` for cash, round, lives, tower list) | exact state, no OCR | weeks; IL2CPP offsets re-derived at every update (update 58 broke the community mod helper within a day) | **terms and ban risk, see 6** | not recommended |
| 12 | **In-process mod** (MelonLoader / BTD Mod Helper): exact state and API-driven placement | highest accuracy | weeks | **highest, see 6** | not recommended |

Not options: game save files (profile and unlocks, nothing live); the official
Mod System v1 (data only, see 6); Windows UI Automation (Unity builds expose
no widget tree unless the developer builds one; Unity 6.3 has an optional
accessibility module, nothing suggests BTD6 uses it).

## 6. Modding, memory reading and terms (web research, 2026-12-07)

Several primary pages (NK support, NK terms, SteamDB patch notes, the Mod
Helper release page) could not be fetched; much below is secondary or from
search summaries and is marked.

* **Ninja Kiwi's own Mod System v1 shipped with update 58.0** (2026-12-01/02;
  the saved wiki text of the notes says "Mod System version 1 lets you
  customize Monkeys, Projectiles, Bloons, Bloon Rounds, and more", and that
  Sandbox moved up "to allow the Mod Editor button to fit"; secondary sources
  bloon.games and igamemag; 58.1 on 2026-12-04 fixed Mod Editor bugs). The
  Mod Manager opens from the map-select screen; this is almost certainly the
  pencil/third-row toggle that shifted Fast Track. It edits data (stats,
  upgrades, rounds, icons), with no scripting mentioned; **gameplay mods give
  no Monkey Money, XP or achievements**; cosmetic mods keep rewards. It gives
  the bot nothing to read or drive, and it earns nothing.
* **Community modding** (MelonLoader 0.7.x with BTD Mod Helper by gurrenm3 and
  doombubbles; install guide on gurrenm3.github.io/BTD-Mod-Helper): needs
  MelonLoader, .NET 6, Il2CppInterop. After update 58 a contributor wrote on
  2026-12-02 (GitHub issue 373) that things broke until a new Mod Helper
  release. I found no verified autoplay mod; the exposed objects (InGame,
  Simulation, TowerManager) are from general knowledge, not a fetched source.
* **Terms and enforcement:** NK's support article "Account Flagged for
  Hacking" is reported (search summary, not read) to list "any mods", a third
  party program to edit the game, or a pirated client as grounds for a hacker
  flag, which blocks competitive events and moves the account to a hacker pool
  for co-op until support unflags it; the ToS is reported to prohibit "modify,
  hack, cheat, autoplay, bot, datasniff" without written consent (secondary,
  unverified wording). Forum posts report a "modded client detected" message.
  No kernel anti-cheat (Easy Anti-Cheat or similar) was found; progress
  syncs online, so server-side detection is plausible and unknown.
* **Read-only memory reading:** no source says it trips any detection, and none
  says it is allowed; "datasniff" in the reported ToS wording is a textual
  risk. Pointer chains and offsets would need re-deriving at each update.

Risk summary: (a) screen capture, the current method, lowest: no game file or
process is touched (note the ToS "autoplay/bot" wording may still apply to the
whole bot, as it does today); (b) memory reading: uncertain, a terms risk and a
maintenance burden; (c) an in-process mod: highest, flaggable per NK's own
article, and the bot would stop being a pure screen bot; (d) the official Mod
Manager: safe, earns nothing, helps nothing.

## 7. Staged plan

Each stage can be tried alone and rolled back by its own switch. Nothing below
is on; each needs a decision before it goes into `main`.

**Stage 0 (done on this branch).** Offline harness, census, labelled
comparison, benchmarks. Rollback: delete the branch.

**Stage 1: glyph exemplars from the game's own font.** Offline only. Read the
HUD font atlas from the game's bundles with the same read-only UnityPy copy
approach as `gamefiles.py` (the TextMeshPro font asset of the HUD numerals),
render the 12 glyphs at the HUD size, and replace the OCR-bootstrapped
exemplars; rebuild `research/hud_truth.json` accuracy. Needs: no owner. If the
font is not in a readable form, keep bootstrapped exemplars and add a few
hundred checked frames.

**Stage 2: shadow mode.** Add `btd6bot/glyphhud.py` (the reader, with the
anchor, edge and vote rules) and, behind an env flag defaulting off, have
`Hud` call it next to OCR on every read and append a line to
`logs/hud_shadow.jsonl` when the two differ (crop saved). OCR stays
authoritative. Needs: the bot running normally for 20+ games, no owner at the
laptop. Accept when over about 5,000 reads the glyph reader has zero silent
wrong reads and every disagreement is explained. Rollback: unset the flag.

**Stage 3: UI-drift guard** (independent of 1-2, can go first). Click toggles
by the OCR position of their label, verify the colour afterwards, abort and log
rather than play with the wrong boost. Needs: one game start with the owner
watching the log, or the next map-select pass.

**Stage 4: glyph reader primary.** For lives, cash and round, with the vote
and OCR as the fallback after two glyph "no reads"; remove repair rules in a
separate commit only after 50 clean games. Rollback: flag.

**Stage 5: frame budget.** One frame per decision; HUD and panel crops from
region grabs. First a live comparison tool (new, to write): capture the same
instant with PrintWindow and an `mss` region, compare pixels and timing on the
real game window, check that the bot's overlays are excluded. Needs: owner at
the laptop with the game on a menu or in Sandbox, about 10 minutes, no
purchases. Rollback: flag.

**Stage 6: event-driven waits and click timing,** in Sandbox first (no
rewards, no risk to a medal), then one real game per mode family. Needs: the
owner starts Sandbox with the bot; A/B of purchase seconds against the
`clicktime.py` numbers. Rollback: flag.

**Stage 7 (optional): Graphics Capture** if grabs are still a measurable cost
after stage 5; needs a package install (owner approval) and a hybrid-GPU test.

## 8. Needs the owner

* Whether to merge stages 1-3 (code in `btd6bot/`); this branch changes
  nothing there.
* A live session at the laptop for stage 5 and any Sandbox A/B (game running,
  bot idle or in Sandbox, nothing sent by me).
* Approval before any package install (`dxcam`, `windows-capture`).
* The modding and memory-reading options touch the game process and Ninja
  Kiwi's terms: recommended against; a decision is only needed if the owner
  wants them researched further.
* Confirm that the "no Claude attribution" rule extends to `research/` files
  (the commits here carry none).

## 9. Files

`research/glyph_reader.py` (reader), `research/eval_hud_glyphs.py` and
`research/hud_truth.json` (HUD comparison and checked values),
`research/eval_pop_glyphs.py` (pop counts), `research/bench_capture.py`
(capture timing without the game), `research/action_times.py` (purchase
timing from `bot.log`), `research/incident_census.py` (doubt signals in loss
logs).

## 10. Implementation status (2026-12-07, branch `feat/perception-shadow`)

Stages 1-3 of section 7 are in code, each behind its own switch, nothing
changes the bot's behaviour by default. Switches are flag files in the
repository root (like STOP, HOLD, NO_RECORD):

| Stage | Module | Default | Switch |
|---|---|---|---|
| 1 glyph reader | `glyphhud.py`, `perception.py`, hook: 3 decorators and 2 lines in `hud.py` | SHADOW: reads beside OCR, logs, returns the OCR value | `GLYPH_SHADOW_OFF` (no reads), `GLYPH_TIEBREAK` (glyph value only where OCR found nothing), `GLYPH_PRIMARY` (sure glyph value replaces OCR, OCR is the fallback) |
| 2 frame budget | `framebudget.py`, `Screen.grab_box` | OFF, and not hooked: needs `framebudget.maybe_attach(game)` after `Game(...)` is built | `REGION_GRAB`, `FRAME_SHARE` |
| 3 toggle guard | `toggleguard.py`, 8 lines in `Bot._set_fast_track` | LOG: checks run, behaviour unchanged | `TOGGLE_GUARD_ENFORCE` (a click on a row that is not the toggle's icon is not made), `TOGGLE_GUARD_OFF` |

**Stage 1: exemplars from the game's own font.** The HUD numerals are the
`Btd6FontTitleSDF` TextMeshPro asset (512 px atlas, 35 pt, Latin) in the
localization bundle; `hudfont.py` reads it from the cache copy with UnityPy
and draws synthetic HUD lines (white fill inside a dark outline), which
`glyphhud.features` cuts apart with the code that reads a live crop.
`tools/build_hud_glyphs.py` writes `data/hud_glyphs.npz` (1,189 exemplars,
0.5 MB) with no stored frame; `--search` re-selects the font asset after
an update. The two numbers tuned against frames are the digit height (31 px
at 1920x1200) and the SDF level counted as fill (150; 140 loses cash reads,
160 and above lose many).

Accuracy of the shipped reader, `python tools/eval_hud_glyphs.py` (175 stored
1920x1200 HUD frames, values settled by eye in `research/hud_truth.json`,
else the OCR read; no frame was used to build the exemplars):

| | exact | no read | wrong | OCR pipeline (audit) |
|---|---|---|---|---|
| cash, 163 | 158 | 5 | **0** | 158 / 2 / **3** |
| lives, 163 | 154 | 9 | **0** | 150 / 8 / **5** |
| round, 145 | 142 | 3 | **0** | 142 / 3 / 0 |

Split by a hash of the frame name, as a check on the two tuned numbers: half
0 (cash 79/80, lives 76/80, round 65/67) and half 1 (79/83, 78/83, 77/78),
0 wrong in both. Stored round-counter crops (`round_stuck_*_round*.png`, 89
captures, 14 of them without a stored frame, so judged against OCR): 87
exact, 2 no read, 0 different. Speed: 2.1-2.2 ms per crop, one thread, on a
loaded machine (OCR: 22-23 ms; the shadow hook adds about 3-5 ms per HUD read).
Caveat as in section 4: about half of the frames are the bot's own "round
stuck" captures, so this is a stress set, not a live error rate.

**Why the tie-break and primary modes are flags and not on.** With OCR
returning None the bot waits for the next frame; a glyph value would act at
once. Offline there were 0 wrong values in 326 fields, but "provably safe"
needs live evidence. The shadow log therefore records every None the
tie-break would have filled (`would_fill`) and compares the next OCR read of
that field with it (`fill_followup`).

**Stage 2 (see `tools/replay_grab_budget.py`).** One real `Game.upgrade`
replayed with real OCR on stored frames: 8 full grabs become 7 region grabs
plus 1 shared frame, about 307 ms less grab time per upgrade (modelled: 45 ms
per full grab, region 4 ms plus its pixel share), identical clicks and
identical values from `cash_stable`, `path_costs`, `_upgrade_verdict` and
`upgrade()`. Sharing alone saves nothing under a 0.05 s age rule; the saving
is the region grabs. Needs live verification with `tools/compare_grabs.py`
(overlays of the bot's own HUD windows could leak into a desktop region grab;
a self-check compares every 25th region grab with a full one and switches the
mode off after three mismatches).

**Stage 3.** The two toggles have no text label, they are icons beside a check
box; the guard finds each row by template match of its icon
(`assets/toggle_*.png`, cut by `tools/build_toggle_icons.py`), checks the click
point against that row before clicking and the box colour afterwards, and logs
to `logs/toggle_guard.jsonl`. No frame of the new three-row stack is stored,
so its test uses a synthetic one; the first live lines should show the
located row near 0.860 (Double Cash) and 0.908 (Fast Track). Auto Start is
never clicked by the bot (it only warns), so there is nothing to guard.
