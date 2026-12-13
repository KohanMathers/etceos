---
title: asyncio
description: AsyncEos, the asyncio client with the same API as Eos.
order: 7
---

# asyncio

`AsyncEos` has the same methods as `Eos`.

- **Awaited:** terminal methods, reads and actions.
- **Plain calls:** builder methods, so commands are built the same way in both.

```python
import asyncio
from etceos import AsyncEos

async def main():
    async with AsyncEos("10.101.100.101") as eos:
        await eos.chan(1).at(50).enter()
        await eos.cues[1, 5].fire()
        cues = await eos.cues.list(1)

        @eos.on("cue.fired")
        async def fired(ev):              # plain functions work too
            print("GO", ev.cue)

        ev = await eos.wait_for("cue.active", timeout=30)

        async for ev in eos.events("cue.*"):
            print(ev.name, ev.cue)

asyncio.run(main())
```

## Differences from Eos

| | `Eos` | `AsyncEos` |
| --- | --- | --- |
| Connect | `with Eos(...)` | `async with AsyncEos(...)` |
| Handlers | run on a dispatch thread, in order | run in the event loop; coroutines become tasks, so a slow handler never blocks reading |
| `events()` | blocking iterator | `async for` |
| `hold()`, `as_user()` | `with` | `async with` |
| `dry_run()` | `with` | `with` (it only toggles a flag) |

Property setters such as `eos.subs[3].level = 0.75` send immediately on both.

## When to use which

- **`Eos`:** plain scripts, notebooks and the REPL. It runs its own event loop on a thread.
- **`AsyncEos`:** code that's already asyncio, such as a web server, or one process that talks to several consoles and other services. `Eos` can't be used inside a running event loop.

The [web remote](/web-remote) is an example: `etceos.web.serve()` takes an `AsyncEos`.
