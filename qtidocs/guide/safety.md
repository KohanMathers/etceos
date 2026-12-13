---
title: Safety
description: Confirmation for destructive commands, dry runs, exceptions and logging.
order: 8
---

# Safety

A script talking to a live rig can black out a show. So etceos fails loudly, refuses destructive commands unless asked twice, and can run with nothing sent at all.

## The rules

1. **A clean line every time.** Commands go out with `/eos/newcmd`, so leftover operator input can't merge into them. Only `.append()` adds to the existing line.
2. **Text is never command text.** Labels and other strings travel as OSC arguments, so a label containing `#` can't run anything.
3. **Destructive commands need `confirm=True`.** See below.
4. **Values are checked before sending.** With `strict=True` (the default), bad numbers, ranges and orderings raise `ValidationError` before anything is sent.
5. **Nothing is queued while disconnected.** Calls raise `ConnectionLost` right away, because a cue fired late is worse than a cue not fired.
6. **Rate limited, never dropped.** Outgoing messages are capped at 200 a second by default (`rate_limit=`). Bursts beyond that are queued in order.
7. **Held keys always release.** `hold()` releases its key even if your code raises, and `close()` releases anything still held.

## Destructive commands

These raise `ValidationError` unless you pass `confirm=True`:

- `delete()`, on cues, groups, palettes and presets, and in the builder;
- `move_to()`;
- `eos.cues.record()` over a cue the [show cache](/guide/reading) knows exists;
- raw commands containing `New_Show`, `Reset_System` or `Clear_Show`.

```python
eos.cues[1, 5].delete(confirm=True)
eos.cmd("Clear_Show", confirm=True).enter()
```

If Eos itself asks for confirmation ("Please Confirm"):
- with `confirm=True`, etceos sends the second Enter;
- without it, `ConfirmationRequired` is raised and the waiting line is cleared.

## Dry run

```python
with Eos(dry_run=True) as eos:       # the whole session
    ...

with eos.dry_run() as sent:          # just this block, on a live connection
    eos.chan(1).at(50).enter()
    eos.cues[1, 1].fire()
print(sent)                          # what would have gone out
```

In a dry run every command is still validated and logged, reads return empty results, and `eos.sent` lists every message that would have been sent.

## Exceptions

| Exception | Base | Raised when |
| --- | --- | --- |
| `EosError` | `Exception` | Base for everything below |
| `EosConnectionError` | `EosError`, `ConnectionError` | Can't connect; the message names the host, port and likely cause |
| `ConnectionLost` | `EosConnectionError` | The link dropped; the call was not sent |
| `Timeout` | `EosError`, `TimeoutError` | No reply within `timeout` |
| `CommandError` | `EosError` | Eos flagged the command; carries `text` and `cmdline` |
| `ConfirmationRequired` | `CommandError` | Eos asked to confirm and `confirm=True` wasn't given |
| `ValidationError` | `EosError`, `ValueError` | A bad value, range or order, caught before sending |
| `ProtocolError` | `EosError` | A reply couldn't be parsed |
| `NotSupported` | `EosError` | Needs a two-way connection or a newer Eos |

Catch `EosError` to handle them all.

## Logging

etceos logs to the `etceos` logger:

| Level | What |
| --- | --- |
| INFO | Connects, reconnects |
| WARNING | Connection lost, unknown keys, blocking calls inside handlers |
| DEBUG | Every OSC message in and out |

```python
import logging
logging.basicConfig(level=logging.DEBUG)       # see all OSC traffic
```
