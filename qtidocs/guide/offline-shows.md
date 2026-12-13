---
title: Building shows offline
description: Build groups and cues in Python, write USITT ASCII for Eos to import, or replay them live.
order: 9
---

# Building shows offline

`etceos.export.AsciiShow` builds show content with no console attached. You can then:
- write it as a USITT ASCII file, which Eos imports and merges into the open show; or
- replay it live through the command builder.

```python
from etceos.export import AsciiShow

show = AsciiShow()
show.group(1, "Front", channels=range(1, 11))
show.cue_list(1, "Chase")
for i in range(1, 11):
    show.cue(i, list=1, up=0.5, down=0.5, label=f"Step {i}",
             levels={c: 100 if c == i else 0 for c in range(1, 11)})

show.write("chase.asc")
```

## What it covers

- Cue lists, with labels.
- Cues: number, label, up and down time, up and down delay, follow, link, and channel intensity levels (0–100).
- Groups and their channels.

Non-intensity parameters, palettes and effects aren't covered yet.

## Importing into Eos

In Eos or ETCnomad, use File > Import > USITT ASCII. Choose **library fixtures** if asked; it makes no difference here, because the file has no patch. Choose **merge**.

**About the file:**
- It has no `Clear` records, so it adds to the open show rather than replacing it.
- It follows Eos's own ASCII dialect, matched against a real ETCnomad export.

| Eos writes | What it means |
| --- | --- |
| `$CueList 1` | the cues that follow are in list 1 |
| `$Group 1` + `$$ChanList` | a channel group |
| `1@Hff` | channel 1 at full (hex 0-255; `H80` is 50%) |
| `$$TimeUp 3 1 0 0` | up time 3 with a 1 second delay |
| `$$ChanMove` / `Chan` | the channels that changed / the full tracked state |

**Note:** in Eos's ASCII, a plain `Group` record is a *preset*, not a group. The writer uses `$Group`.

A round trip on ETCnomad 3.3.11 confirmed each of these:
- groups with wrapped channel lists;
- cue lists with labels;
- cue labels;
- up and down times, delays, follow and link.

## Replaying live

```python
show.apply(eos)               # returns a list of CommandResult
```

For each cue, `apply()` sets the cue's channel levels, then records exactly those channels in one command, with the times and label.

**Note:** this changes live output. Run it on ETCnomad or an offline console.

To see the commands first:

```python
for cmd in show.commands(eos):
    print(cmd.preview())
```

```
Chan 1 Thru 10 Record Group 1 Label Front
Cue 1 / Label Chase
Chan 1 At 100
Chan 2 Thru 10 At 0
Chan 1 Thru 10 Record Cue 1 / 1 Time 0.5 / 0.5 Label Step 1
...
```

Eos's timing syntax has traps, and `apply()` handles them. Each row was confirmed on ETCnomad:

| Cue | Sent as |
| --- | --- |
| `up=2` | `Time 2` (up only) |
| `up=3, down=5` | `Time 3 / 5` |
| `up=2, down=2` | `Time 2 / 2`, because a plain `Time 2` leaves the down time unset |
| `down=4` | `Time / 4` |
| `up=3, up_delay=1, down=5, down_delay=2` | `Time 3 Delay 1 Time / 5 Delay / 2` |
