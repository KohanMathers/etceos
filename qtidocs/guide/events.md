---
title: Events and live state
description: React to cues firing and the command line changing, and read live playback state.
order: 5
---

# Events and live state

Eos pushes OSC as things happen. etceos turns each message into a typed event and keeps `eos.state` current.

## Handlers

```python
@eos.on("cue.fired")
def fired(ev):
    print(f"GO {ev.list}/{ev.cue} {ev.label}")

@eos.on("cue.*")                     # patterns accept *
def any_cue(ev):
    print(ev.name, ev.data)

eos.off(fired)
```

On `Eos`, handlers run on one dispatch thread, in the order events arrive. A handler that raises is logged and doesn't stop the others.

Handlers may call back into `eos`. A blocking read inside a handler is allowed, but it's logged as a warning because it holds up later events.

## Waiting for one event

```python
ev = eos.wait_for("cue.active", where=lambda e: e.cue == "12", timeout=30)
```

It raises `Timeout` if nothing matching arrives in time.

## Iterating

```python
for ev in eos.events("cue.*"):               # blocks; stop with break
    print(ev.name, ev.cue)

for ev in eos.events("softkey", timeout=5):  # stops after 5 s with no event
    ...
```

## Event types

| Event | Fields | From |
| --- | --- | --- |
| `cue.fired` | `list`, `cue`, `part`, `label` | `/eos/out/event/cue/<list>/<cue>/fire` |
| `cue.active` | `list`, `cue`, `percent`, `label` | `/eos/out/active/cue/...` |
| `cue.pending`, `cue.previous` | `list`, `cue`, `label` | `/eos/out/pending/cue/...`, `/eos/out/previous/cue/...` |
| `cmdline` | `text`, `error` | `/eos/out/cmd` |
| `chan.selected` | `channel` | `/eos/out/active/chan` |
| `show.name` | `name` | `/eos/out/show/name` |
| `show.event` | `state`, `file` | `/eos/out/event/show/<state>` |
| `mode` | `mode` (`"live"` or `"blind"`) | `/eos/out/event/state` |
| `locked` | `locked` | `/eos/out/event/locked` |
| `sub` | `number`, `on` | `/eos/out/event/sub/<n>` |
| `macro` | `number` | `/eos/out/event/macro/<n>` |
| `relay` | `address`, `level`, `on` | `/eos/out/event/relay/...` |
| `fader` | `bank`, `fader`, `level`, `name` | `/eos/fader/...`, `/eos/out/fader/...` |
| `ds` | `bank`, `button`, `label`, `target` | `/eos/out/ds/<bank>/<button>` |
| `softkey` | `index`, `text` | `/eos/out/softkey/<n>` |
| `user` | `user` | `/eos/out/user` |
| `notify.<type>` | `type`, `changed` | `/eos/out/notify/<type>/...` |
| `connection.lost`, `connection.restored` | `reason` | the transport |
| `raw` | `message` | every OSC message |

Fields are attributes (`ev.cue`). `ev.get("label", "")` returns a default when a field is missing, and `ev.message` is the original OSC message.

## Live state

`eos.state` is a `LiveState`, updated before handlers run:

```python
eos.state.active_cue      # ActiveCue(list=1, cue='12', percent=0.4, label='Storm', part=0)
eos.state.pending_cue
eos.state.previous_cue
eos.state.cmdline         # 'LIVE: Cue 12 : Chan 1 Thru 10 @ 75'
eos.state.cmdline_error   # True when Eos flagged the line
eos.state.show_name
eos.state.mode            # 'live' or 'blind'
eos.state.selected        # Eos's description of the selection
eos.state.softkeys        # {1: 'Snapshot', ...}
```

`eos.selection()` parses the selection into a `ChannelSet`.

## Traffic and filters

Port 3037 can send many updates a second. With `auto_filter=True` (the default), etceos installs Eos filters (`/eos/filter/add`), so the console sends only what `eos.state`, reads and your handlers need. The filters are re-installed after a reconnect.

Registering a `"raw"` or `"*"` handler turns filtering off.

For parameter updates on the selected channels, ask Eos to send them:

```python
eos.subscribe_params(["intens", "pan"])
```
