---
title: The command builder
description: Build Eos commands in Python, send them, and get Eos's verdict back.
order: 2
---

# The command builder

A command is built from chained methods, one per Eos keyword, and sent only by a terminal method. Each method returns a **new** command, so partial commands are safe to keep and reuse:

```python
front = eos.chan(1).thru(10)       # nothing sent yet
front.at(75).enter()               # Chan 1 Thru 10 At 75#
front.at(0).enter()                # front itself is unchanged

print(eos.group(5).at(50))         # "Group 5 At 50": a preview, never sent
```

## Starting a command

| Method | Eos text |
| --- | --- |
| `eos.chan(x)` / `eos.channel(x)` | `Chan …`. `x` can be an int, a list, a `range`, a `ChannelSet` or a range string |
| `eos.group(n)` | `Group n` |
| `eos.addr(n)` / `eos.addr(universe, n)` | `Address n` / `Address universe / n` |
| `eos.cue(n, list=None, part=None)` | `Cue list / n` |
| `eos.sub(n)` | `Sub n` |
| `eos.record()` / `eos.update()` | `Record` / `Update`, followed by a target |
| `eos.go_to_cue(n, list=None)` | `Go_To_Cue list / n` |
| `eos.cmd(text, *args)` | Raw text; `%1`, `%2`… are filled from `args` |

Lists of channels are compacted for you:

```python
eos.chan([1, 2, 3, 4, 7, 9, 10]).full().enter()
# Chan 1 Thru 4 + 7 + 9 Thru 10 Full#
```

## Chain methods

| Group | Methods |
| --- | --- |
| Selection | `thru`, `plus`, `minus`, `next`, `last` |
| Levels | `at`, `at_plus`, `at_minus`, `full`, `out`, `home` |
| Recall and targets | `ip`, `fp`, `cp`, `bp`, `preset`, `cue`, `part`, `group`, `sub`, `macro`, `fx` |
| Timing | `time`, `delay`, `follow`, `hang`, `sneak` |
| Cue attributes | `label`, `link`, `block`, `assert_`, `mark` |
| Editing | `copy_to`, `move_to`, `delete`, `record_only`, `trace`, `cue_only` |
| Anything else | `key(Key.X)` or `key("Name")` |

```python
eos.chan(1).thru(5).record().group(1).enter()
# Chan 1 Thru 5 Record Group 1#

eos.record().cue(12, list=2).time(4).label("Blackout").enter()
# /eos/newcmd "Record Cue 2 / 12 Time 4 Label %1#", "Blackout"
```

The full list, with signatures, is in the [Command reference](/reference/api/command).

## Sending: terminal methods

| Terminal | Sends | Notes |
| --- | --- | --- |
| `.enter(check=True)` | `/eos/newcmd "<text>#"` | Clears the line, types the command, presses Enter |
| `.send()` | `/eos/newcmd "<text>"` | Leaves the command on the line for the operator; no Enter |
| `.append(enter=True)` | `/eos/cmd "<text>#"` | Adds to the current line instead of clearing it |
| `.preview()` / `str()` | nothing | The text with its arguments filled in |

`.enter()` returns a `CommandResult`:

```python
result = eos.chan(1).at(50).enter()
result.text       # 'Chan 1 At 50#'          what was sent
result.cmdline    # 'LIVE: Chan 1 @ 50 #'    what Eos echoed
result.error      # None                     Eos's reason, when it flags the command
result.ok         # True
```

**Note:** Eos reformats the echo. `At` becomes `@`, `Time 3` becomes `Time 0:03`, and the active cue is prefixed (`LIVE: Cue 2 / 1 : ...`). etceos never compares the echo with what it sent; it reads only Eos's error flag and reason.

## When Eos rejects a command

With `check=True` (the default) on a two-way connection, `.enter()` waits up to 0.5 s for the echo. If Eos flags the command, it raises `CommandError`:

```python
from etceos import CommandError

try:
    eos.group(9999).at(50).enter()
except CommandError as err:
    print(err)            # 'Group 9999 At 50': Group Does Not Exist
    print(err.cmdline)    # LIVE: Group 9999 Error : Group Does Not Exist
```

If Eos asks for confirmation ("Please Confirm"), `ConfirmationRequired` is raised and the waiting line is cleared, unless the command was built with `confirm=True`. See [Safety](/guide/safety).

## Raw commands

For anything the builder doesn't cover:

```python
eos.cmd("Chan %1 Label %2", 5, "Key light").enter()
```

`%1`, `%2`… are filled by Eos from the OSC arguments, so the values are never part of the command text.

## Rules the builder enforces

These come from testing on ETCnomad, where Eos accepted bad input without flagging it:

- **Labels and other text are always OSC arguments.** A label containing `#` or `Enter` can't run a command.
- **Cues always carry their list** (`Cue 1 / 5`). A bare `Cue 5` on Eos means cue 5 of whatever list is current: on ETCnomad, right after recording 6/1, `Cue 1 Label Epsilon#` labelled 6/1.
- **`/` always has spaces around it.** `11 At 2/1#` lost the address and asked for confirmation; `11 At 2 / 1#` patched universe 2, address 1.
- **A selective record is one command.** A `Record` on its own records every channel with a non-home value, so `eos.chan(1).thru(5).record().group(1)` sends `Chan 1 Thru 5 Record Group 1#`, never two commands.
- **Bad orderings raise `ValidationError` before anything is sent:**
  - `.at()` with nothing selected;
  - two `At`s in a row;
  - `Thru` twice in a row;
  - channel 0;
  - levels outside 0–100;
  - cue numbers with more than three decimal places.

  Eos doesn't flag all of these: `Chan 0 At 50#` became `Chan 50`, and `Chan 1 At At#` became `Chan 1 Level`.
- **Numbers print without trailing zeros** (`1.50` is sent as `1.5`), and times are seconds: an int, a float or a `timedelta`.

With `strict=False`, out-of-range values are sent as given.

## Timing on Eos

| You write | Eos records |
| --- | --- |
| `.time(2)` | Up time 2. The down time is left at the default |
| `.text("Time 3 / 5")` | Up 3, down 5 |
| `.text("Time / 4")` | Down 4 only |

These were confirmed on ETCnomad 3.3.11; the details are in [Eos behaviour notes](/reference/eos-behaviour). The offline show writer's `apply()` handles split times and delays for you.
