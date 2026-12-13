---
title: Reading show data
description: Read cues, patch, groups, palettes and more, and keep a live cache of the show.
order: 4
---

# Reading show data

Reads return frozen dataclasses from `etceos.models`. Reading one object costs one round trip. Reading a whole collection costs a count request plus one request per item, with up to 32 in flight at a time.

```python
cue = eos.cues[1, 5].get()           # Cue(list=1, number='5', label='Intro', up_time=3.0, ...)
cues = eos.cues.list(1)              # every cue in list 1, in order
patch = eos.patch.all()              # every patch entry, one per part
group = eos.groups[10].get()         # Group(number=10, label='Front', channels=ChannelSet('1-10'))
print(10 in group.channels)          # True
```

`get()` returns `None` when Eos doesn't answer, which means the object doesn't exist.

## What you can read

| Collection | Read with | Returns |
| --- | --- | --- |
| `eos.cuelists` | `.all()`, `[n].get()` | `CueList` |
| `eos.cues` | `.list(list_no)`, `[list, n].get()` | `Cue` |
| `eos.patch` | `.all()`, `[chan].get()`, `[chan, part].get()` | `PatchEntry` (one per part) |
| `eos.groups` | `.all()`, `[n].get()` | `Group` |
| `eos.palettes.intensity` / `.focus` / `.color` / `.beam` | `.all()`, `[n].get()` | `Palette` |
| `eos.presets` | `.all()`, `[n].get()` | `Preset` |
| `eos.macros` | `.all()`, `[n].get()` | `Macro` |
| `eos.subs` | `.all()`, `[n].get()` | `Sub` |
| `eos.fx` | `.all()`, `[n].get()` | `Effect` |
| `eos.curves`, `eos.snapshots`, `eos.magic_sheets`, `eos.pixmaps` | `.all()`, `[n].get()` | `Curve`, `Snapshot`, `MagicSheet`, `PixelMap` |

Every field is listed in the [Models reference](/reference/api/models).

## How values come back

- **Cue numbers are strings** (`"2.1"`), so `2.10` and `2.1` can't be confused. Use `cue.number_float` to sort.
- **Times are seconds** as floats. Eos's "not set" becomes `None`.
- **Channel lists are `ChannelSet`s.** They support `in`, iteration, `len()`, `|` and `-`, and `str()` gives Eos syntax (`1 Thru 4 + 7`).
- **Cue parts are grouped.** Eos returns each part as a separate item; etceos folds them into `cue.parts`, so `len(eos.cues.list(1))` is the number of cues.
- **Patch addresses are absolute.** `PatchEntry` also has `universe` and `offset`: address 513 is universe 2, offset 1. `end_address` is the last address the part uses.
- **Arguments a newer Eos adds** are kept in `.raw`, so they don't break parsing.

```python
for p in eos.patch.all():
    print(p.channel, p.part, p.model, f"{p.universe}/{p.offset}", p.end_address)
```

## The show cache

`eos.show.sync()` reads every supported type and keeps it. After a sync, the cache follows the console: when Eos reports that something changed, etceos re-reads just that.

```python
eos.show.sync()
eos.show.cues[1]["5"].label          # cached
eos.show.groups[10].channels
eos.show.patch[13]                   # a list: one entry per part
eos.show.palettes["cp"][3]

eos.show.export_json("show.json")    # sorted JSON, for diffing or version control
```

**Note:** once the cache knows a cue exists, `eos.cues.record()` refuses to record over it without `confirm=True`.

## From the command line

```sh
etceos dump 127.0.0.1 cues --list 1
etceos dump 127.0.0.1 patch --json
etceos dump 127.0.0.1 all > show.json
```

See [Command-line tool](/cli).
