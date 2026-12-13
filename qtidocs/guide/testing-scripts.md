---
title: Testing your scripts
description: Test your own scripts against FakeEos, a fake console, with no Eos running.
order: 10
---

# Testing your scripts

`etceos.testing.FakeEos` is a local TCP server that behaves enough like Eos to test against. It:
- answers ping, version and user requests;
- answers reads from a fixture show;
- records every command it receives;
- echoes the command line;
- can be told to reject commands, ask for confirmation, emit events, or drop the connection.

```python
from etceos import Eos
from etceos.testing import FakeEos

def test_chase():
    with FakeEos(show="tests/fixtures/basic.json") as fake, Eos(fake.host, port=fake.port) as eos:
        run_chase(eos)
        assert fake.commands[0] == "Chan 1 At 10#"
```

## What you can check

| Attribute | Holds |
| --- | --- |
| `fake.commands` | Every command-line text received, as sent (`"Cue 1 / 5 Label %1#"`) |
| `fake.command_args` | The `%N` arguments sent with each command |
| `fake.received` | Every OSC message received |
| `fake.sent` | Every OSC message sent back |
| `fake.filters` | The filter patterns the client installed |
| `fake.messages_to(regex)` | Received messages whose address matches |

## Making it misbehave

```python
fake.errors["Group 9999"] = "Group Does Not Exist"    # reject commands starting with this
fake.confirm_prompts.append("Record Cue")              # ask "Please Confirm"
fake.answer_ping = False                               # test connect timeouts
fake.emit("/eos/out/event/cue/1/5/fire")               # send an event to every client
fake.emit("/eos/out/show/name", "Hamlet")
fake.drop_connections()                                # test reconnects
```

Messages arrive on another thread, so wait for them before asserting:

```python
import time

def wait_until(cond, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False

fake.emit("/eos/out/show/name", "Hamlet")
assert wait_until(lambda: eos.state.show_name == "Hamlet")
```

## Fixture shows

A fixture is a JSON file, or a dict. `args` and each sub-list leave out the index and UID (arguments 0 and 1); `FakeEos` adds them.

```json
{
  "version": ["3.3.11.29", "3.3.11.2", "Rosco"],
  "items": {
    "cuelist": [{"key": ["1"], "args": ["Opening", "Master (U1)", "Proportional",
                 false, false, false, false, true, false, -1, false], "subs": {"links": []}}],
    "group": [{"key": ["10"], "args": ["Front"], "subs": {"channels": ["1-10"]}}]
  }
}
```

`items` is keyed by the read prefix: `cuelist`, `cue/<list>`, `patch`, `group`, `ip`, `cp`, `macro` and so on. The argument order for each type is in [Reply formats](/reference/reply-formats). The project's own `tests/fixtures/basic.json` is a complete example covering every type.

Replies are split into packets of `chunk_size` arguments (20 by default), as Eos does for long replies. Pass a small value, such as `FakeEos(show=..., chunk_size=7)`, to exercise reassembly.

## asyncio tests

`FakeEos` runs on its own thread, so it works the same with `AsyncEos`:

```python
async def test_async():
    with FakeEos(show="tests/fixtures/basic.json") as fake:
        async with AsyncEos(fake.host, port=fake.port) as eos:
            await eos.chan(1).at(50).enter()
```

## Without a server

For tests that only check what would be sent, a dry run is enough:

```python
with Eos(dry_run=True) as eos:
    run_chase(eos)
    assert eos.sent[0].args == ("Chan 1 At 10#",)
```
