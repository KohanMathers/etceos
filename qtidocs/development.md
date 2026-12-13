---
title: Development
description: Running the tests and checks, the project layout, regenerating the API docs, and testing on ETCnomad.
order: 6
---

# Development

## Setup

```sh
pip install -e ".[dev]"      # pytest, pytest-asyncio, mypy, ruff
```

## Checks

```sh
pytest                                         # about 120 tests, around 7 s, no console needed
ruff check src tests tools
ruff format --check src tests tools
mypy                                           # strict
python tools/gen_api_docs.py --check           # API reference pages are up to date
```

CI runs ruff and mypy, then the tests on Linux, macOS and Windows with Python 3.10 to 3.13.

## Test layers

| Layer | Runs against | Covers |
| --- | --- | --- |
| Unit | nothing | Builder text and arguments, value formatting, `ChannelSet`, framing, event parsing, models |
| Fake console | `FakeEos` | Connecting, commands and echoes, reads with split replies, events, banks, dry run, reconnects, asyncio, CLI, web remote |
| Export | `FakeEos` and a real ETCnomad export | The USITT ASCII writer and `apply()` |
| Live | ETCnomad | `pytest -m nomad` with `ETCEOS_NOMAD_HOST` set; read-only |

## Project layout

```text
src/etceos/
  __init__.py      public imports
  client.py        Eos, the blocking client
  aio.py           AsyncEos, the core: connecting, sending, replies, events, reconnects
  _api.py          the API shared by Eos and AsyncEos
  command.py       the command builder
  collections.py   cues, subs, macros, groups, palettes, channels, patch, banks
  models.py        the dataclasses reads return
  ranges.py        ChannelSet
  show.py          the show cache
  state.py         LiveState
  events.py        event parsing and dispatch
  keys.py          Key
  osc.py           OSC encoding on top of python-osc
  transport/       TCP, UDP and the dry-run transport
  export/ascii.py  AsciiShow
  testing.py       FakeEos
  web.py           the web remote
  cli.py           the etceos command
qtidocs/           these docs
tools/             doc generator and ETCnomad probes
tests/             the test suite and fixtures
```

## The API reference

`qtidocs/reference/api/` is generated from the docstrings. Don't edit it by hand. After changing a docstring or a public signature, run:

```sh
python tools/gen_api_docs.py
```

## Testing on ETCnomad

The probe scripts in `tools/` check etceos against a real Eos. Use a test show.

| Script | Does |
| --- | --- |
| `tools/nomad_check.py HOST` | Read-only checks: connecting, every read, banks, command echo and errors |
| `tools/nomad_check.py HOST --write` | Also records, fires and deletes cue 99/1 |
| `tools/address_probe.py HOST` | Sends each direct-action address and prints what Eos reports back |
| `tools/ds_probe.py HOST` | Direct-select paging variants |

What they found is in [Eos behaviour notes](/reference/eos-behaviour).

## Previewing these docs

The docs are built by [QTIDocs](https://docs.qtidocs.dev) on every push. To preview locally, clone the QTIDocs repository and run its renderer:

```sh
go run ./cmd/render -src /path/to/etceos/qtidocs -out /tmp/etceos-docs -title etceos
cd /tmp/etceos-docs && python3 -m http.server 8000
```
