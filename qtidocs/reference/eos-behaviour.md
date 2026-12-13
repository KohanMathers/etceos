---
title: Eos behaviour notes
description: How Eos actually behaves over OSC, as tested on ETCnomad 3.3.11, and what is not yet verified.
order: 2
---

# Eos behaviour notes

ETC's OSC documentation leaves gaps, and some of it doesn't match what Eos does. Everything on this page was checked against **ETCnomad 3.3.11.29** (fixture library 3.3.11.2) in December 2026, using the probe scripts in the repository's `tools/` folder. etceos is built around these results.

## Connection

- TCP port 3037 (Third Party OSC) with SLIP framing works with no console setup.
- `/eos/user/auto` hands out a high, unused user number (4000 in testing).
- `/eos/filter/add` patterns with `*` wildcards work for every output etceos uses.
- `/eos/ping` echoes its arguments back on `/eos/out/ping`.

## Command line

- The echo on `/eos/out/cmd` has two arguments: the text and an error flag (`1` = error). The reason follows `Error :` in the text: `LIVE: Group 9999 Error : Group Does Not Exist`.
- **Eos reformats the echo:**
  - `At` becomes `@`, and `Time 3` becomes `Time 0:03`;
  - the active cue is prefixed (`LIVE: Cue 2 / 1 : ...`);
  - a magic sheet or the patch display shows its own prefix.
- **Eos doesn't flag every bad command.** `Chan 0 At 50#` became `Chan 50` and `Chan 1 At At#` became `Chan 1 Level`, both with the error flag at 0. That's why etceos validates first.
- **Delete needs only one Enter** on ETCnomad: no "Please Confirm" appeared.
- **Recording a part into an existing cue asks "Please Confirm"**, with the error flag set.
- **A bare cue number means the current list.** Right after recording 6/1, `Cue 1 Label Epsilon#` labelled 6/1. etceos always sends the list.
- **`/` needs spaces around it.** `11 At 2/1#` lost the address; `11 At 2 / 1#` patched universe 2, address 1.
- **A `Record` on its own records every channel with a non-home value.** `Chan 1 Thru 5#` followed by `Record Group 1#` stored channels 1–10, so selective records must be one command.
- **Labelling a list's first cue can label the list.** Labelling the first cue of a cue list that has no label also labels the list.

## Timing

| Command | Recorded |
| --- | --- |
| `Time 2` | Up 2 only; down stays unset |
| `Time 3 / 5` | Up 3, down 5 |
| `Time / 4` | Down 4 only |
| `Time 3 / 5 Delay 1` | Up 3, down 5, **down** delay 1 (after a split time, `Delay` lands on the down side) |
| `Delay 1 Time 3 / 5` | Both delays 1 |
| `Time 3 Delay 1 Time / 5 Delay / 2` | Up 3 delay 1, down 5 delay 2 |
| `Time 3 Delay 1 Time / 5` | Up 3 delay 1, down 5 delay **1** (copied from the up side) |

## OSC addresses

| Address | What Eos does |
| --- | --- |
| `/eos/group=<n>` | Selects the group's channels |
| `/eos/<ip/fp/cp/bp/preset>=<n>` | Applies it to the **current selection** |
| `/eos/<ip/fp/cp/bp/preset>/fire=<n>` | **Recall From**: selects the stored channels and applies |
| `/eos/fx=<n>` | Applies the effect to the current selection |
| `Stop_Effect Effect <n>#` | Accepted. `Effect <n> Stop_Effect#` is a syntax error |
| `/eos/macro/select=<n>` | Syntax error: macros have no "select" |
| `/eos/chan=<n>` | **Toggles** an already-selected channel off (`Chan 1 - 1`) |
| `/eos/chan/<n>/full`, `/out`, `/home`, `/at` | Work as named |
| `/eos/sub/<n>=<level>` | Sets the sub's level; there's no echo |
| `/eos/sub/<n>/fire` 1.0, then 0.0 | Bump press and release; sends `/eos/out/event/sub/<n>` 1 then 0 |
| `/eos/cue/<list>/<cue>/fire` | Fires the cue; sends `/eos/out/event/cue/<list>/<cue>/fire` |
| `/eos/set/macro/<n>/label`, `/eos/set/pixmap/<n>/label` | Labels an existing object; doesn't create one |

**Parameter wheels:** `/eos/out/active/wheel/<i>` is sent only when the selection *changes*. Labels look like `Intens  [50]`.

## Banks

- **Fader bank setup:** `/eos/fader/<bank>/config/<page>/<count>` (the page comes before the count).
- **Fader levels** come back on the input address `/eos/fader/<bank>/<fader>`.
- **Fader names** come on `/eos/out/fader/<bank>/<fader>/name`, and ranges on `/eos/out/fader/range/<bank>/<fader>`.
- **`/eos/out/fader/<bank>` carries the bank's current page**, not a label.
- **Direct-select bank setup:** `/eos/ds/<bank>/<target>[/flexi]/<page>/<count>`.
- **Each direct-select button** comes on `/eos/out/ds/<bank>/<button>` with a label and a target number. Empty slots still report their number.
- **The direct-select bank label carries the page:** `Groups [2]`.
- **Paging works two ways:** `/eos/ds/<bank>/page/<±n>` and re-sending the setup with a page. Eos stops at the last page that holds targets.

## Show data

- Every `/eos/get` type parses with the argument orders in [Reply formats](/reference/reply-formats).
- **Cue parts are separate items**, and the cue count includes them.
- **An empty sub-list** arrives with only the index and UID.
- **A one-channel list** arrives as an int; several arrive as a range string (`"1-5"`).

## USITT ASCII

A round trip through ETCnomad's File > Import confirmed these features of the writer:
- groups as `$Group` with wrapped `$$ChanList` lines;
- `$CueList` headers with labels;
- hex levels;
- `$$TimeUp` with delays;
- `$$Follow` and `$$Link`.

A plain `Group` record imports as a **preset**.

## Not verified yet

The test show had only dimmers and no playback on the OSC faders, so these haven't been checked:

- `eos.channels[n].rgb()`, `.hs()`, `.xy()` and `.xyz()` (`/eos/color/rgb`, `/eos/color/hs`, `/eos/xy`, `/eos/xyz`);
- fader `fire()` and `stop()` (`/eos/fader/<bank>/<fader>/fire` and `/stop`);
- ports 3032 and UDP, and Eos versions before 3.3.

Reports from other Eos versions and consoles are welcome. Run `tools/nomad_check.py` and `tools/address_probe.py` against your setup.
