---
title: Reply formats
description: The argument order of every /eos/get reply, as captured from ETCnomad 3.3.11.
order: 3
---

# Reply formats

This is the argument order of each `/eos/get` reply etceos parses, captured from ETCnomad 3.3.11.29. Field names follow ETC's OSC reference in the Ion and Element manuals. Arguments that newer Eos versions add are kept in each model's `.raw`.

## Rules for every type

- Argument 0 is the item's index and argument 1 is its UID. The item number is only in the address.
- A reply can be split across packets: `/list/<offset>/<total>` at the end of the address says where each chunk starts and how many arguments there are in all.
- An empty sub-list (a cue with no effects, links or actions) arrives with only the index and UID.
- Channel lists are range strings (`"1-10"`); a single channel arrives as an int (`20`).
- Cue times are milliseconds, with `-1` for "not set". Sub times are strings (`"0"`, `"Man"`).
- A new show already holds Eos's curves 901–911 and effects 901–918.

## Cue

`/eos/out/get/cue/<list>/<cue>/<part>/list/<index>/31`. Part 0 is the base cue. Also sent: `/fx`, `/links` and `/actions` sub-lists.

| # | Field | Type | `Cue` field |
| --- | --- | --- | --- |
| 2 | label | string | `label` |
| 3 | up time (ms) | int | `up_time` |
| 4 | up delay (ms) | int | `up_delay` |
| 5 | down time (ms) | int | `down_time` |
| 6 | down delay (ms) | int | `down_delay` |
| 7 | focus time (ms) | int | `focus_time` |
| 8 | focus delay (ms) | int | `focus_delay` |
| 9 | colour time (ms) | int | `color_time` |
| 10 | colour delay (ms) | int | `color_delay` |
| 11 | beam time (ms) | int | `beam_time` |
| 12 | beam delay (ms) | int | `beam_delay` |
| 13 | preheat | bool | `preheat` |
| 14 | curve | string | `curve` (`None` for `"0"`) |
| 15 | rate (%) | int | `rate` |
| 16 | mark | string | `mark` |
| 17 | block | string | `block` |
| 18 | assert | string | `assert_` |
| 19 | link | int, or string for another list | `link` (`None` for 0) |
| 20 | follow time (ms) | int | `follow` |
| 21 | hang time (ms) | int | `hang` |
| 22 | all fade | bool | `all_fade` |
| 23 | loop | int | `loop` |
| 24 | solo | bool | `solo` |
| 25 | timecode | string | `timecode` |
| 26 | part count (not counting the base cue) | int | `part_count` |
| 27 | notes | string | `notes` |
| 28 | scene | string | `scene` |
| 29 | scene end | bool | `scene_end` |
| 30 | part index | int | `part_index` |

Each part is its own item in `/eos/get/cue/<list>/count`. A list holding cues 1, 2 and a two-part cue 3 counts 5 items; etceos groups the parts into `Cue.parts`.

## Cue list

`/eos/out/get/cuelist/<list>/list/<index>/13`, plus a `/links` sub-list.

| # | Field | Type | `CueList` field |
| --- | --- | --- | --- |
| 2 | label | string | `label` |
| 3 | playback mode | string | `playback` |
| 4 | fader mode | string | `fader_mode` |
| 5 | independent | bool | `independent` |
| 6 | HTP | bool | `htp` |
| 7 | assert | bool | `assert_` |
| 8 | block | bool | `block` |
| 9 | background | bool | `background` |
| 10 | solo mode | bool | `solo_mode` |
| 11 | timecode list | int | `timecode_list` |
| 12 | OOS sync | bool | `oos_sync` |

## Patch

`/eos/out/get/patch/<channel>/<part>/list/<index>/21`, one reply per part. Also sent per part: `/notes`, plus `/augment3d/position` and `/augment3d/beam`, which etceos keeps raw.

| # | Field | Type | `PatchEntry` field |
| --- | --- | --- | --- |
| 2 | label | string | `label` |
| 3 | manufacturer | string | `manufacturer` |
| 4 | model | string | `model` |
| 5 | address (absolute) | int | `address` |
| 6 | intensity parameter address | int | `intensity_address` |
| 7 | current level | int | `level` |
| 8 | gel | string | `gel` |
| 9–18 | text 1 to text 10 | string | `text` (a tuple of 10) |
| 19 | part count | int | `part_count` |
| 20 | last address the part uses | int | `end_address` |

**How the address fields read:**
- The address is absolute, (universe − 1) × 512 + offset, so `PatchEntry` also has `universe` and `offset`.
- A channel patched to two addresses has two parts, and `/eos/get/patch/count` counts each part.
- A Generic RGB fixture at address 50 reported an end address of 52. A Martin Mac Aura at 100 reported an intensity address of 101 and an end address of 113.

## Palettes and presets

`/eos/out/get/<ip|fp|cp|bp|preset>/<n>/list/<index>/6`, plus `/channels` and `/byType` sub-lists, and `/fx` for presets.

| # | Field | Type | Field |
| --- | --- | --- | --- |
| 2 | label | string | `label` |
| 3 | absolute | bool | `absolute` |
| 4 | locked | bool | `locked` |
| 5 | unknown | int | in `.raw` |

Argument 5 stayed 0 whichever flags were set.

## Sub

`/eos/out/get/sub/<n>/list/<index>/13`, plus an `/fx` sub-list.

| # | Field | Type | `Sub` field |
| --- | --- | --- | --- |
| 2 | label | string | `label` |
| 3 | mode | string | `mode` |
| 4 | fader mode | string | `fader_mode` |
| 5 | HTP | bool | `htp` |
| 6 | exclusive | bool | `exclusive` |
| 7 | background | bool | `background` |
| 8 | restore | bool | `restore` |
| 9 | priority | string | `priority` |
| 10 | up time | string | `up_time` |
| 11 | dwell time | string | `dwell_time` (`None` for `"Man"`) |
| 12 | down time | string | `down_time` |

## Macro

`/eos/out/get/macro/<n>/list/<index>/4`, plus a `/text` sub-list.

| Reply | # | Field | `Macro` field |
| --- | --- | --- | --- |
| list | 2 | label | `label` |
| list | 3 | mode | `mode` |
| text | 2 | command text | `text` |

The text holds key names separated by spaces, with `\r` for Enter: `Clear_CmdLine Chan 1 At Full\r`.

## Pixel map

`/eos/out/get/pixmap/<n>/list/<index>/9`, plus a `/channels` sub-list of layer channels.

| # | Field | Type | `PixelMap` field |
| --- | --- | --- | --- |
| 2 | label | string | `label` |
| 3 | server channel | int | `server_channel` (`None` for 0) |
| 4 | interface | string | `interface` (stripped) |
| 5 | width | int | `width` |
| 6 | height | int | `height` |
| 7 | pixel count | int | `pixel_count` |
| 8 | fixture count | int | `fixture_count` |

## Group, effect, curve, snapshot, magic sheet

| Type | Address | Arguments after the index and UID |
| --- | --- | --- |
| Group | `group/<n>/list/<i>/3`, plus `group/<n>/channels/list/<i>/3` | label; channel range |
| Effect | `fx/<n>/list/<i>/8` | label, type, entry, exit, duration, scale (int) |
| Curve | `curve/<n>/list/<i>/3` | label |
| Snapshot | `snap/<n>/list/<i>/3` | label |
| Magic sheet | `ms/<n>/list/<i>/3` | label |
