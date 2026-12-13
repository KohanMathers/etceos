---
title: Getting started
description: Install etceos, connect to a console or ETCnomad, and run a first script.
order: 1
---

# Getting started

## Install

etceos needs Python 3.10 or later. It isn't on PyPI yet, so install it from a checkout:

```sh
pip install -e .
```

That gives you the library and the `etceos` command.

## Set up the console

There's usually nothing to set up. etceos talks to Eos's **Third Party OSC** port, TCP 3037. It's on by default in Eos v3.1 and later, on consoles and on ETCnomad.

- **ETCnomad on the same machine:** connect to `127.0.0.1`.
- **A console on the network:** connect to its IP address, which is shown in the console's network settings. Your computer must be on the same network.

Check the connection from a terminal:

```sh
etceos ping 127.0.0.1
```

```
Eos 3.3.11.29 (fixture library 3.3.11.2) at 127.0.0.1
round trip 0.8 ms, acting as user 4000
```

If it can't connect, the error names the host and port and suggests the likely cause. To use the older OSC port 3032 or UDP, see [Connecting](/guide/connecting).

**Note:** etceos claims an unused Eos user (here 4000), so your script's commands never land on the operator's command line.

## A first script

```python
from etceos import Eos

with Eos("127.0.0.1") as eos:
    print("Connected to Eos", eos.version)

    eos.chan(1).thru(5).at(50).enter()           # Chan 1 Thru 5 At 50#
    print(eos.state.cmdline)                     # what Eos echoed

    for cue in eos.cues.list(1):                 # read cue list 1
        print(cue.number, cue.label, cue.up_time)
```

The `with` block connects and always closes the connection, even if your script raises.

## Try it without a console

Dry-run mode validates and logs every command but sends nothing, so you can try the API anywhere:

```python
from etceos import Eos

with Eos(dry_run=True) as eos:
    eos.chan(1).thru(10).at(75).enter()
    eos.cues[1, 5].fire()
    for message in eos.sent:
        print(message)
```

```
/eos/newcmd 'Chan 1 Thru 10 At 75#'
/eos/cue/1/5/fire
```

## Next

- [The command builder](/guide/commands): how commands are built, sent and checked.
- [Direct actions](/guide/actions): firing cues, subs, macros and palettes without the command line.
- [Events and live state](/guide/events): reacting to the console.
