---
title: etceos
description: Script ETC Eos-family consoles and ETCnomad from Python, over Eos's OSC API.
order: 0
---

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

## What it does

- **Feels like Eos.** Every builder method is one Eos keyword, so if you can type it on the console you can guess the Python.
- **Two-way.** Read cues, patch, groups, palettes, macros and more, and react when cues fire or the command line changes.
- **Safe by default.** Labels travel as OSC arguments and are never pasted into command text. Destructive commands need `confirm=True`, errors Eos reports become exceptions, and there's a dry-run mode that sends nothing.
- **Sync and asyncio**, with the same method names.
- **Small.** Python 3.10+, one dependency (`python-osc`), fully typed.

It also comes with:
- a [command-line tool](/cli);
- an optional [web remote](/web-remote);
- a [fake console](/guide/testing-scripts) for testing your scripts;
- an [offline show writer](/guide/offline-shows) that produces USITT ASCII.

## Where to start

| If you want to | Read |
| --- | --- |
| Install it and run a first script | [Getting started](/getting-started) |
| Send commands | [The command builder](/guide/commands) |
| Fire cues, set levels, run macros | [Direct actions](/guide/actions) |
| Read cues, patch and groups | [Reading show data](/guide/reading) |
| React to the console | [Events and live state](/guide/events) |
| Look up a method | [API reference](/reference/api) |
| Know what's been tested on a real Eos | [Eos behaviour notes](/reference/eos-behaviour) |

## Status

**0.1, pre-release.** It's tested against ETCnomad 3.3.11 (see [Eos behaviour notes](/reference/eos-behaviour)) and isn't on PyPI yet.

etceos is an independent project. It is not affiliated with or endorsed by ETC. ETC and Eos are trademarks of Electronic Theatre Controls, Inc.
