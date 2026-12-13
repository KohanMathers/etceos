---
title: Web remote
description: An optional browser remote for playback, cues, direct selects and faders.
order: 4
---

# Web remote

An optional remote for a browser or tablet. It uses only the standard library and runs only if you start it. It shows:
- GO and STOP/BACK buttons;
- the active and pending cue, with a progress bar;
- the command line;
- the cue list, with a Fire button per cue;
- a direct-select bank;
- a bank of fader sliders.

It updates live as the console changes.

## Start it from the command line

```sh
etceos web 127.0.0.1
```

Then open http://127.0.0.1:8080.

| Option | Default | Meaning |
| --- | --- | --- |
| `--bind` | `127.0.0.1` | The address to listen on |
| `--http-port` | `8080` | The HTTP port |
| `--token` | none | Require this token on every request |
| `--allow-commands` | off | Show a free-text command box |

## Start it from your own script

`serve()` runs inside your script's event loop and returns immediately:

```python
import asyncio
import etceos.web
from etceos import AsyncEos

async def main():
    async with AsyncEos("10.101.100.101") as eos:
        remote = await etceos.web.serve(eos, port=8080, ds_target="macro", ds_count=20)
        print("remote at", remote.url)
        await remote.serve_forever()

asyncio.run(main())
```

| Argument | Default | Meaning |
| --- | --- | --- |
| `host` | `"127.0.0.1"` | The address to listen on |
| `port` | `8080` | The HTTP port (`0` picks a free one) |
| `token` | `None` | Require this token on every request |
| `allow_commands` | `False` | Enable the free-text command box |
| `ds_bank`, `ds_target`, `ds_count` | `1`, `"macro"`, `20` | The direct-select bank the page shows |
| `fader_bank`, `fader_count`, `fader_page` | `1`, `10`, `1` | The fader bank the page shows |

## Security

Anyone who can reach the remote can fire cues.

- It listens on 127.0.0.1 by default, so only this machine can use it.
- **Before binding it to a network others can reach, set a token.** Requests must then carry it, as `?token=...` in the URL or an `X-Etceos-Token` header. `remote.url` includes it. Binding to another address without a token logs a warning.
- The free-text command box is off unless you enable it.
- Actions must be sent as JSON, which stops a page on another site from posting to the remote.

## HTTP API

The page uses a small API you can call yourself:

| Method and path | Body | Does |
| --- | --- | --- |
| `GET /api/state` | | The current state as JSON |
| `GET /api/events` | | A server-sent event stream of console events |
| `GET /api/cues?list=1` | | The cue list |
| `POST /api/go`, `POST /api/stop_back` | `{}` | Master playback |
| `POST /api/cue/fire` | `{"list": 1, "cue": "5"}` | Fire a cue |
| `POST /api/macro/fire` | `{"macro": 101}` | Run a macro |
| `POST /api/ds/press` | `{"button": 2}` | Press a direct-select button |
| `POST /api/ds/page` | `{"delta": 1}` | Page the direct-select bank |
| `POST /api/fader/level` | `{"fader": 1, "level": 0.5}` | Move a fader |
| `POST /api/fader/fire`, `/api/fader/stop` | `{"fader": 1}` | Fader Go and Stop |
| `POST /api/fader/page` | `{"delta": 1}` | Page the fader bank |
| `POST /api/cmd` | `{"text": "Chan 1 At 50"}` | A command, only with `allow_commands` |

POST requests need `Content-Type: application/json`.
