---
title: Connecting
description: Ports, transports, Eos users, reconnects and every connection option.
order: 1
---

# Connecting

```python
from etceos import Eos

with Eos("10.101.100.101") as eos:
    print(eos.version, eos.user, eos.ping())
```

Using `Eos` as a context manager connects on entry and always closes the socket and the client's threads on exit. You can also call `eos.connect()` and `eos.close()` yourself.

## What happens when you connect

1. etceos opens TCP port 3037. If that fails, `EosConnectionError` names the host, the port and the likely cause.
2. It pings the console and waits for the reply. No reply within `timeout` raises `Timeout`.
3. It reads the Eos version into `eos.version`, an `EosVersion` that compares with tuples: `eos.version >= (3, 1)`.
4. It claims an unused Eos user (`/eos/user/auto`) and stores it in `eos.user`. Your script's commands then never land on the operator's command line.
5. It asks Eos to push show-data change notifications, and installs filters so the console only sends what your script needs.

## Options

| Option | Default | Meaning |
| --- | --- | --- |
| `transport` | `"tcp"` | `"tcp"` or `"udp"` |
| `port` | `3037` (tcp), `8000` (udp) | The console's port |
| `framing` | `"slip"` | `"slip"` or `"length"`; only matters on port 3032 |
| `listen_port` | `8001` | UDP only: where Eos's OSC TX is pointed. `None` makes the client send-only |
| `user` | `"auto"` | `"auto"`, `-1` (the console's current user), `0` (background) or a number |
| `timeout` | `2.0` | Seconds to wait for any reply |
| `dry_run` | `False` | Validate and log everything, send nothing |
| `auto_reconnect` | `True` | Retry a dropped link |
| `strict` | `True` | Check numbers and ranges before sending |
| `rate_limit` | `200` | Messages per second; bursts are queued in order, never dropped |
| `auto_filter` | `True` | Install `/eos/filter/add` patterns for what the script uses |
| `default_cue_list` | `1` | The list used when a call doesn't name one |

## Ports and transports

| Port | Transport | When to use it |
| --- | --- | --- |
| 3037 | TCP, SLIP framing | **The default.** Eos v3.1+, enabled by default, no console setup |
| 3032 | TCP, SLIP or length framing | Older setups. Needs OSC RX/TX enabled in Setup > System > Show Control |
| 8000 / 8001 | UDP | When TCP isn't an option. Eos receives on its RX port and sends to its TX port |
| 3036 | TCP | Never: it's reserved for the iRFR and aRFR remotes |

For port 3032, match the framing set on the console:

```python
Eos("10.101.100.101", port=3032, framing="length")
```

For UDP, point Eos's OSC TX at your computer on `listen_port`. Without a listen port the client is send-only, so reads, pings and command checks aren't available:

```python
Eos("10.101.100.101", transport="udp", port=8000, listen_port=8001)
Eos("10.101.100.101", transport="udp", listen_port=None)     # send-only
```

## Eos users

| `user=` | Commands go to |
| --- | --- |
| `"auto"` (default) | An unused user Eos picks; the operator never sees your commands |
| `-1` | The console's current user, so your commands appear on the operator's command line |
| `0` | The background user, whose commands appear on no command line |
| a number | That user |

To switch temporarily:

```python
with eos.as_user(1):
    eos.chan(1).at(50).enter()
```

## Reconnects

With `auto_reconnect=True`, a dropped TCP link is retried with backoff from 0.5 s to 8 s. When it's back, the whole connect sequence runs again, including the filters.

Calls made while disconnected raise `ConnectionLost` immediately and nothing is queued, because a cue fired late is worse than a cue not fired. To react, use the `connection.lost` and `connection.restored` events:

```python
@eos.on("connection.lost")
def lost(ev):
    print("link down:", ev.reason)
```

## Threads

- `Eos` runs its own event-loop thread, plus one thread for event handlers. Its methods are thread-safe. Create one `Eos` per console.
- Using `Eos` inside a running asyncio event loop raises an error that points you to [AsyncEos](/guide/asyncio).
