# etceos

Script ETC Eos-family consoles and ETCnomad from Python, over Eos's OSC API.

```python
from etceos import Eos

with Eos("10.101.100.101") as eos:
    front = eos.chan(1).thru(10)          # builders are immutable and reusable
    front.at(75).enter()                  # Chan 1 Thru 10 At 75#

    for i in range(1, 11):                # Python logic drives the console
        eos.chan(i).at(i * 10).enter()
        eos.cues.record(i, time=0.5, label=f"Step {i}", confirm=True)

    eos.cues[1, 5].fire()                 # direct OSC, no command line
    print(eos.state.active_cue)           # live state pushed by the console
```

- Feels like Eos
  - Every builder method is one Eos keyword, so if you can type it on the console you can guess the Python.
- Two-way
  - Read cues, patch, groups, palettes, macros and more; react to cues firing and the command line changing.
- Safe by default
  - Labels travel as OSC arguments, never pasted into command text. Destructive commands need `confirm=True`, Eos's errors raise exceptions, and there's a dry-run mode that sends nothing.
- Sync and asyncio, with the same method names.

It also comes with a CLI, an optional web remote, a fake console for testing your scripts, and an offline USITT ASCII show writer.

## Install

From a checkout:

```sh
pip install etceos
```

## Connecting

```python
from etceos import Eos

with Eos("10.101.100.101") as eos:      # or "127.0.0.1" for ETCnomad on this machine
    print(eos.version, eos.user, eos.ping())
```

By default etceos uses TCP port 3037, Eos's Third Party OSC port. It's on by default in Eos v3.1 and later and needs no setup on the console. Connecting pings the console, reads its version and claims an unused Eos user (`user="auto"`), so your script's commands never land on the operator's command line.

| Option             | Default                    | Meaning                                                                    |
| ------------------ | -------------------------- | -------------------------------------------------------------------------- |
| `transport`        | `"tcp"`                    | `"tcp"` or `"udp"`                                                         |
| `port`             | `3037` (tcp), `8000` (udp) | Use `3032` with `framing=` for older setups                                |
| `framing`          | `"slip"`                   | `"slip"` or `"length"`; only matters on port 3032                          |
| `listen_port`      | `8001`                     | UDP only: where Eos's OSC TX is pointed. `None` makes the client send-only |
| `user`             | `"auto"`                   | `"auto"`, `-1` (the console's current user), `0` (background) or a number  |
| `timeout`          | `2.0`                      | Seconds to wait for any reply                                              |
| `dry_run`          | `False`                    | Validate and log everything, send nothing                                  |
| `auto_reconnect`   | `True`                     | Retry a dropped link with backoff (0.5 s to 8 s)                           |
| `strict`           | `True`                     | Check numbers and ranges before sending                                    |
| `rate_limit`       | `200`                      | Messages per second; bursts are queued, never dropped                      |
| `default_cue_list` | `1`                        | The list used when you don't name one                                      |

Use `Eos` as a context manager so the socket and its threads always close, or call `eos.connect()` and `eos.close()` yourself.

## The command builder

A command is built from chained methods and sent only by a terminal method. Each method returns a new command, so partial commands are safe to store and reuse.

```python
eos.chan([1, 2, 3, 4, 7, 9, 10]).full().enter()
# Chan 1 Thru 4 + 7 + 9 Thru 10 Full#

eos.group(5).at(50).time(3).enter()             # Group 5 At 50 Time 3#
eos.chan(1).thru(5).record().group(1).enter()   # Chan 1 Thru 5 Record Group 1#
eos.record().cue(12, list=2).time(4).label("Blackout").enter()
# /eos/newcmd "Record Cue 2 / 12 Time 4 Label %1#", "Blackout"

print(eos.chan(1).at(75))                       # "Chan 1 At 75": a preview, never sent
```

| Terminal               | Sends                   | Notes                                                                          |
| ---------------------- | ----------------------- | ------------------------------------------------------------------------------ |
| `.enter()`             | `/eos/newcmd "<text>#"` | Waits up to 0.5 s for the echo and raises `CommandError` if Eos flags an error |
| `.send()`              | `/eos/newcmd "<text>"`  | Leaves the line for the operator, no Enter                                     |
| `.append()`            | `/eos/cmd`              | Adds to the current line instead of clearing it                                |
| `.preview()` / `str()` | nothing                 | The text with `%N` arguments filled in                                         |

`.enter()` returns a `CommandResult` with `.text`, `.args`, `.cmdline` and `.error`. `.cmdline` is the line as Eos echoed it (`LIVE: Chan 1 @ 50 #`).

**Entry points:** `chan` / `channel`, `group`, `addr`, `cue`, `sub`, `record`, `update`,
`go_to_cue`, and `cmd(text, *args)` for anything else.

**Chain methods:**
- **Selection:** `thru`, `plus`, `minus`, `next`, `last`
- **Levels:** `at`, `at_plus`, `at_minus`, `full`, `out`, `home`
- **Targets:** `ip`, `fp`, `cp`, `bp`, `preset`, `cue`, `part`, `group`, `sub`, `macro`, `fx`
- **Timing:** `time`, `delay`, `follow`, `hang`, `sneak`
- **Cue attributes:** `label`, `link`, `block`, `assert_`, `mark`
- **Editing:** `copy_to`, `move_to`, `delete`, `record_only`, `trace`, `cue_only`
- **Any other key:** `key(Key.X)` or `key("Name")`

**Rules the builder enforces:**
- Cues always go out with their list (`Cue 1 / 5`). A bare `Cue 5` on Eos means cue 5 of whatever list is current.
- `/` always has spaces around it. On ETCnomad, `11 At 2/1#` lost the address.
- A selective record is always one command, because a `Record` typed on its own records every channel with a non-home value.
- Bad orderings raise `ValidationError` when the command is built, before anything is sent: `.at()` with nothing selected, two `At`s, or `Thru` twice. Eos doesn't flag all of these: `Chan 1 At At#` silently became `Chan 1 Level`.

```python
eos.cmd("Chan %1 Label %2", 5, "Key light").enter()    # raw text; %N filled from the arguments
```

## Direct actions

Playback and live control use Eos's dedicated OSC addresses: they're faster, need no Enter, and leave the command line alone. Where Eos has no address (recording, labelling, deleting), the collection builds a command instead, so the same checks apply.

```python
eos.go()                                # Go on the master playback
eos.cues[1, 5].fire()                   # /eos/cue/1/5/fire
eos.cues[5].go_to(time=2)               # Go_To_Cue 1 / 5 Time 2#
eos.cues.record(6, channels=range(1, 6), time=3, label="Warm")   # selective record
eos.cues[1, 6].label("Warm wash")

eos.subs[3].level = 0.75                # /eos/sub/3 0.75
eos.subs[3].bump()                      # press and release
eos.macros[101].fire()
eos.groups[10].select()                 # /eos/group 10
eos.palettes.color[3].fire()            # Recall From Color_Palette 3
eos.palettes.color[3].apply()           # apply to the current selection
eos.fx[901].stop()                      # Stop_Effect Effect 901#

eos.channels[1].level = 50              # /eos/chan/1/at 50
eos.channels[1].params()                # {'Intens': 50.0, 'Pan': ..., ...}
eos.channels[1].param("zoom", 30)

eos.key("Stop_Back")                    # any key, pressed and released
with eos.hold(Key.SHIFT):               # held, and always released, even on errors
    eos.key(Key.GO_0)
```

Patch plain dimmers with `eos.patch.set(range(1, 11), (2, 1))`, which patches channels 1–10 at universe 2, address 1. Picking a fixture type still needs the console screen.

## Reading show data

Reads return frozen dataclasses (`etceos.models`). A single object costs one round trip. A whole collection costs a count request plus one request per item, with 32 in flight at a time.

```python
cue = eos.cues[1, 5].get()           # Cue(list=1, number='5', label='Intro', up_time=3.0, ...)
cues = eos.cues.list(1)              # in list order; parts are grouped into cue.parts
patch = eos.patch.all()              # PatchEntry(..., address=513, universe=2, offset=1, ...)
front = eos.groups[10].get().channels    # ChannelSet('1-10')
```

| Collection                                                      | Model                                         |
| --------------------------------------------------------------- | --------------------------------------------- |
| `cuelists`, `cues`                                              | `CueList`, `Cue`                              |
| `patch`                                                         | `PatchEntry` (one per part)                   |
| `groups`                                                        | `Group`                                       |
| `palettes.intensity` / `.focus` / `.color` / `.beam`, `presets` | `Palette`, `Preset`                           |
| `macros`, `subs`, `fx`                                          | `Macro`, `Sub`, `Effect`                      |
| `curves`, `snapshots`, `magic_sheets`, `pixmaps`                | `Curve`, `Snapshot`, `MagicSheet`, `PixelMap` |

**How values come back:**
- Cue numbers are strings (`"2.1"`), so `2.10` and `2.1` can't be confused.
- Times are in seconds, and `None` means "not set".
- Channel lists are `ChannelSet`s, which support `in`, iteration, `len()`, and `str()` back to Eos syntax.
- Arguments a newer Eos adds are kept in `.raw`.

Cache the whole show with `eos.show.sync()`. It then stays fresh by re-reading whatever Eos reports as changed:

```python
eos.show.sync()
eos.show.cues[1]["5"].label
eos.show.export_json("show.json")    # for diffing or version control
```

## Events and live state

```python
@eos.on("cue.fired")
def fired(ev):
    print(f"GO {ev.list}/{ev.cue} {ev.label}")

ev = eos.wait_for("cue.active", where=lambda e: e.cue == "12", timeout=30)

for ev in eos.events("cue.*"):      # a blocking iterator
    ...

eos.state.active_cue                 # ActiveCue(list=1, cue='12', percent=0.4, label='Storm')
eos.state.cmdline                    # 'LIVE: Cue 12 : Chan 1 Thru 10 @ 75'
```

| Event                                                        | Fields                            |
| ------------------------------------------------------------ | --------------------------------- |
| `cue.fired`, `cue.active`, `cue.pending`, `cue.previous`     | `list`, `cue`, `percent`, `label` |
| `cmdline`                                                    | `text`, `error`                   |
| `chan.selected`, `show.name`, `show.event`, `mode`, `locked` |                                   |
| `sub`, `macro`, `relay`, `fader`, `ds`, `softkey`, `user`    |                                   |
| `notify.<type>`                                              | `type`, `changed`                 |
| `connection.lost`, `connection.restored`                     | `reason`                          |
| `raw`                                                        | `message` (every OSC message)     |

Patterns accept `*`: `"cue.*"`, `"notify.*"`, `"*"`.

**How handlers run:**
- On `Eos`, they run on one dispatch thread in arrival order. A handler that raises is logged and doesn't stop the others.
- etceos installs Eos filters (`/eos/filter/add`) so the console only sends what your handlers need. Registering a `"raw"` or `"*"` handler turns filtering off.

## Fader and direct-select banks

```python
faders = eos.faders.bank(1, count=10)          # /eos/fader/1/config/1/10
faders[1].level = 0.5
faders[1].fire()
print([(f.name, f.level) for f in faders])     # kept current by the console
faders.page_down()

ds = eos.direct_selects.bank(1, "group", count=20)   # or "chan", "ip", "macro", "preset", ...
ds[2].press()
print(ds[2].label, ds[2].target, ds.page)
ds.page_down()
```

Eos stops paging at the last page that has targets. `bank.page` is the page Eos reports, not the page you asked for.

## asyncio

`AsyncEos` has the same API. Terminal methods and reads are awaited; builder methods stay plain calls.

```python
import asyncio
from etceos import AsyncEos

async def main():
    async with AsyncEos("10.101.100.101") as eos:
        await eos.chan(1).at(50).enter()
        cues = await eos.cues.list(1)

        @eos.on("cue.fired")
        async def fired(ev):          # handlers can be plain functions or coroutines
            print(ev.cue)

        async for ev in eos.events("cue.*"):
            ...

asyncio.run(main())
```

Create one `Eos` per console. `Eos` methods are thread-safe. Using `Eos` inside a running event loop raises an error that points you to `AsyncEos`.

## Safety

A script talking to a live rig can black out a show, so etceos fails loudly and can run with nothing sent at all.

- A clean line every time.
  - Commands go out with `/eos/newcmd`, so leftover operator input can't merge into them.
- Destructive commands need `confirm=True`.
  - That covers `delete`, `move_to`, recording over a cue known to exist, and raw `New_Show`, `Reset_System` or `Clear_Show`. Without it they raise `ValidationError`. If Eos asks "Please Confirm", you get `ConfirmationRequired` and the waiting line is cleared.
- Dry run.
  - `Eos(dry_run=True)` or `with eos.dry_run():` sends nothing, and `eos.sent` lists what would have gone out.
- Nothing is queued while disconnected.
  - Calls raise `ConnectionLost` right away, because a cue fired late is worse than a cue not fired.
- Held keys always release. That includes when your code raises, and on `close()`.

| Exception                               | When                                                             |
| --------------------------------------- | ---------------------------------------------------------------- |
| `EosError`                              | Base class for everything below                                  |
| `EosConnectionError`                    | Can't connect; the message names the host, port and likely cause |
| `ConnectionLost`                        | The link dropped; the call was not sent                          |
| `Timeout`                               | No reply in time                                                 |
| `CommandError` / `ConfirmationRequired` | Eos flagged the command; carries `.cmdline`                      |
| `ValidationError`                       | A bad value or order, caught before sending                      |
| `NotSupported`                          | Needs a two-way connection or a newer Eos                        |

Logging goes to the `etceos` logger: connects and errors at INFO and WARNING, every OSC message at DEBUG.

## Command-line tool

```sh
etceos ping 127.0.0.1                          # version and round-trip time
etceos cmd 127.0.0.1 "Chan 1 At 50"            # one command with Enter; prints the echo
etceos cmd 127.0.0.1 "Chan 1 Label %1" "Key light"
etceos dump 127.0.0.1 cues --list 1            # or patch, groups, macros, ..., all
etceos dump 127.0.0.1 patch --json
etceos watch 127.0.0.1 "cue.*"                 # events as they arrive
etceos shell 127.0.0.1                         # Python REPL with `eos` connected
etceos record 127.0.0.1 traffic.jsonl          # capture OSC traffic
etceos web 127.0.0.1                           # the web remote below
```

Every command takes `--port`, `--transport`, `--user` and `--timeout`. Destructive commands need `--confirm`.

## Web remote

An optional browser remote. It's standard library only and runs only if you start it:

- GO and STOP/BACK buttons
- the active and pending cue with a progress bar
- the command line
- the cue list, with Fire buttons
- a direct-select bank and fader sliders

```sh
etceos web 127.0.0.1 --http-port 8080          # then open http://127.0.0.1:8080
```

```python
import etceos.web

async with AsyncEos("10.101.100.101") as eos:
    remote = await etceos.web.serve(eos, port=8080, ds_target="macro")
    await remote.serve_forever()
```

**Security:**
- It listens on 127.0.0.1 only. Before binding it to a network others can reach, set `--token` (or `token=`); every request must then carry it.
- The free-text command box is off unless you pass `--allow-commands`.

## Building shows offline (USITT ASCII)

Build groups and cues in Python with no console attached. You can then write a file to import into Eos, or replay it live.

```python
from etceos.export import AsciiShow

show = AsciiShow()
show.group(1, "Front", channels=range(1, 11))
show.cue_list(1, "Chase")
for i in range(1, 11):
    show.cue(i, list=1, up=0.5, down=0.5, label=f"Step {i}",
             levels={c: 100 if c == i else 0 for c in range(1, 11)})

show.write("chase.asc")    # File > Import > USITT ASCII, and choose merge
show.apply(eos)            # or replay it through the command builder
```

**Scope:** cue lists, cues (label, up and down time and delay, follow, link), channel intensity levels, and groups.

**About the file:**
- It's written in Eos's own ASCII dialect, matched against a real ETCnomad export.
- It has no `Clear` records, so Eos merges it into the open show.

**About `apply`:**
- It sets channel levels before recording each cue, so it changes live output. Run it on ETCnomad or an offline console.

## Testing your scripts

`FakeEos` is a local server that behaves enough like Eos to test against. It answers pings and reads from a fixture show, records every command, echoes the command line, and can emit events.

```python
from etceos import Eos
from etceos.testing import FakeEos

def test_chase():
    with FakeEos(show="fixtures/basic.json") as fake, Eos(fake.host, port=fake.port) as eos:
        run_chase(eos)
        assert fake.commands[0] == "Chan 1 At 10#"

        fake.errors["Group 9999"] = "Group Does Not Exist"     # make Eos reject a command
        fake.emit("/eos/out/event/cue/1/5/fire")              # make Eos fire an event
```

The fixture format is documented in `etceos/testing.py`. `tests/fixtures/basic.json` is a complete example.

## Development

```sh
pip install -e ".[dev]"
pytest                     # about 120 tests, around 7 s, no console needed
ruff check src tests tools && ruff format --check src tests tools
mypy                       # strict
```

- The full documentation is at [etceos.qtidocs.dev](https://etceos.qtidocs.dev).
- `qtidocs/reference/api/` is generated from the docstrings: run `python tools/gen_api_docs.py` after changing them.
- `tools/` holds the ETCnomad probes used to settle each assumption.

## License and trademarks

MIT.

etceos is an independent project. It is not affiliated with or endorsed by ETC. ETC and Eos are trademarks of Electronic Theatre Controls, Inc.
