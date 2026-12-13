---
title: Direct actions
description: Fire cues, set subs and channels, run macros and apply palettes without the command line.
order: 3
---

# Direct actions

Playback and live control use Eos's dedicated OSC addresses. They're faster, need no Enter, and leave the command line alone. Each collection is indexed by number and returns an object whose methods act on that item.

Where Eos has no address (recording, labelling, deleting), the collection builds a command instead, so the [command builder's](/guide/commands) checks still apply.

## Playback and keys

```python
eos.go()                         # Go on the master playback
eos.stop_back()                  # Stop/Back on the master playback

eos.key("Stop_Back")             # any key, pressed and released
eos.key(Key.GO_0)

with eos.hold(Key.SHIFT):        # held for the block, and always released
    eos.key(Key.GO_0)

print(eos.softkeys())            # {1: 'Snapshot', 2: 'Color Path', ...}
```

`Key` lists Eos's key names (`Key.GO_TO_CUE == "Go_To_Cue"`). Unknown names are still sent, with a warning. You can also press a softkey by position: `eos.key("softkey_4")`.

## Cues

```python
eos.cues[1, 5].fire()            # /eos/cue/1/5/fire
eos.cues[5].fire()               # list = eos.default_cue_list
eos.cues[1, 5, 2].fire()         # part 2
eos.cues[5].go_to(time=2)        # Go_To_Cue 1 / 5 Time 2#

eos.cues.record(6, time=3, label="Warm")                 # records every non-home channel
eos.cues.record(7, channels=range(1, 6), time=3)          # selective: only channels 1-5
eos.cues.record(6, time=3, confirm=True)                  # over an existing cue
eos.cues[1, 6].label("Warm wash")
eos.cues[1, 6].update()
eos.cues[1, 6].delete(confirm=True)
```

**Note:** labelling the first cue of a cue list that has no label also gives the *list* that label. That's Eos's own behaviour. Label the list itself first: `eos.cuelists[4].label("Act 2")`.

Eos has no OSC address to Go a specific (non-master) cue list. Load the list on an OSC fader and use `fire()` / `stop()`; see [Fader and direct-select banks](/guide/banks).

## Submasters

```python
eos.subs[3].level = 0.75         # /eos/sub/3 0.75, from 0.0 to 1.0
eos.subs[3].full()
eos.subs[3].out()
eos.subs[3].fire()               # press and release the bump button
eos.subs[3].bump(hold=2)         # press, hold for 2 seconds, release
```

## Macros

```python
eos.macros[101].fire()
eos.macros[101].label("Preshow")             # the macro must already exist
eos.macros.learn(5, ["Chan 1 At Full", "Chan 2 At 50"], label="Two lights")
```

`learn()` records a macro with the Learn key: it presses Learn, Macro, the digits and Enter, sends each command, then presses Learn again.

## Groups

```python
eos.groups[10].select()                          # select the group's channels
eos.groups[10].at(50)                            # Group 10 At 50#
eos.groups[10].record(range(1, 11), label="Front")
eos.groups[10].label("Front wash")
```

## Palettes and presets

```python
eos.palettes.color[3].fire()     # Recall From: select the palette's channels and apply it
eos.palettes.color[3].apply()    # apply it to the current selection
eos.palettes.intensity[1].record([1, 2, 3], label="Warm", by_type=False)
eos.palettes.intensity[3].set_absolute(True)
eos.palettes.intensity[6].set_locked(True)

eos.presets[1].fire()
eos.presets[1].apply()
```

| Method | Eos does |
| --- | --- |
| `fire()` | Recall From: selects the channels stored in the palette and applies it |
| `apply()` | Applies the palette to whatever is selected now |

`set_absolute()` and `set_locked()` read the current flag first and send a command only when it differs, because sending the flag twice toggles it back.

The collections are `eos.palettes.intensity`, `.focus`, `.color` and `.beam`, with the short names `.ip`, `.fp`, `.cp` and `.bp`.

## Effects

```python
eos.chan(1).thru(5).enter()
eos.fx[901].apply()              # apply to the current selection
eos.fx[901].stop()               # Stop_Effect Effect 901#
```

## Channels

```python
eos.channels[1].level = 50       # /eos/chan/1/at 50
eos.channels[1].full()
eos.channels[1].out()
eos.channels[1].home()
eos.channels[1].select()         # select only this channel

eos.channels[1].params()         # {'Intens': 50.0, 'Pan': 0.0, ...}
eos.channels[1].param("zoom", 30)
eos.channels[1].rgb(1.0, 0.25, 0.63)
eos.channels[1].hs(120, 80)
eos.channels[1].xy(0.5, 0.5)
```

`params()` selects the channel and reads the parameter wheels Eos reports for it.

**Note:** `rgb()`, `hs()`, `xy()` and `xyz()` haven't been checked on a real Eos yet; see [Eos behaviour notes](/reference/eos-behaviour).

## Patch

```python
eos.patch.set(range(1, 11), (2, 1))   # channels 1-10 at universe 2, address 1
eos.patch.set(11, 513)                # an absolute address
```

This patches plain dimmers. Choosing a fixture type still needs the console screen. To read the patch, see [Reading show data](/guide/reading).

## Curves, snapshots, magic sheets and pixel maps

```python
eos.magic_sheets[1].label("Overview")    # the object must already exist
eos.pixmaps[1].label("Wall")
```

They can also be read; see [Reading show data](/guide/reading).

## Anything else

Send any OSC message unchanged with `eos.raw.send()`. To collect the replies, use `eos.raw.request()`:

```python
eos.raw.send("/eos/key/Blind", 1.0)
replies = eos.raw.request("/eos/get/group/count")
```
