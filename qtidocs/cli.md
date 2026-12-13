---
title: Command-line tool
description: The etceos command, for pinging, sending commands, dumping show data and watching events.
order: 3
---

# Command-line tool

Installing etceos installs the `etceos` command. It uses only the standard library.

| Command | Does |
| --- | --- |
| `etceos ping HOST` | Connect and print the version and round-trip time |
| `etceos cmd HOST TEXT [ARGS...]` | Send one command with Enter and print the echoed line |
| `etceos dump HOST TYPE` | Print show data |
| `etceos watch HOST [PATTERN]` | Print events as they arrive |
| `etceos shell HOST` | A Python REPL with `eos` connected |
| `etceos record HOST FILE` | Append every incoming OSC message to a JSON-lines file |
| `etceos web HOST` | Serve the [web remote](/web-remote) |

## Options for every command

| Option | Default | Meaning |
| --- | --- | --- |
| `--port` | 3037 (tcp), 8000 (udp) | The console's port |
| `--transport` | `tcp` | `tcp` or `udp` |
| `--framing` | `slip` | `slip` or `length` |
| `--user` | `auto` | `auto`, `-1`, `0` or a user number |
| `--timeout` | `2.0` | Seconds to wait for a reply |

## ping

```sh
$ etceos ping 127.0.0.1
Eos 3.3.11.29 (fixture library 3.3.11.2) at 127.0.0.1
round trip 0.8 ms, acting as user 4000
```

## cmd

```sh
$ etceos cmd 127.0.0.1 "Chan 1 At 50"
LIVE: Chan 1 @ 50 #

$ etceos cmd 127.0.0.1 "Chan 1 Label %1" "Key light"
LIVE: Chan 1 Label Key light #
```

Values for `%1`, `%2`… go after the command and are sent as OSC arguments. Destructive commands need `--confirm`. If Eos rejects the command, it prints the reason and exits with status 1.

## dump

```sh
etceos dump 127.0.0.1 cues --list 1
etceos dump 127.0.0.1 patch --json
etceos dump 127.0.0.1 all > show.json
```

**Types:**
- `cues` (with `--list`) and `cuelists`
- `patch`, `groups`, `macros`, `subs`, `presets`
- `ip`, `fp`, `cp`, `bp`
- `fx`, `curves`, `snapshots`, `pixmaps`, `magic_sheets`
- `all`, the whole show cache as JSON

Without `--json`, it prints one line per item.

## watch

```sh
$ etceos watch 127.0.0.1 "cue.*"
14:02:11 cue.fired      list=1 cue='5' part=0 label='Intro'
14:02:11 cue.active     list=1 cue='5' percent=0.0 label='Intro'
```

The pattern defaults to every event. `--json` prints one JSON object per line, and the pattern `raw` prints every OSC message.

## shell

```sh
$ etceos shell 127.0.0.1
etceos 0.1.0 shell: `eos` is connected to 127.0.0.1 (Eos 3.3.11.29, user 4000).
>>> eos.cues.list(1)
```

`Key`, `ChannelSet` and the main models are already imported.

## record

```sh
etceos record 127.0.0.1 traffic.jsonl
```

This captures every incoming OSC message, unfiltered, with a timestamp, until Ctrl+C. It's useful for bug reports and for building test fixtures.

## web

```sh
etceos web 127.0.0.1 --http-port 8080 --token s3cret
```

See [Web remote](/web-remote).
