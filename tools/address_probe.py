from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from etceos import Eos

INTERESTING = (
    "/eos/out/cmd",
    "/eos/out/active/chan",
    "/eos/out/event",
    "/eos/out/fader",
    "/eos/fader/",
    "/eos/out/active/fx",
    "/eos/out/sub",
    "/eos/out/active/wheel",
)


def main() -> int:
    host = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
    with Eos(host, auto_filter=False) as eos:
        seen: list[str] = []

        def grab(ev: Any) -> None:
            m = ev.message
            if m.address.startswith(INTERESTING) and not m.address.startswith("/eos/out/active/wheel"):
                seen.append(str(m))

        eos.on("raw", grab)

        def probe(
            name: str, *messages: tuple[str, tuple[Any, ...]], command: str | None = None, wait: float = 1.0
        ) -> None:
            seen.clear()
            if command is not None:
                eos.raw.send("/eos/newcmd", command)
            for addr, args in messages:
                eos.raw.send(addr, *args)
            time.sleep(wait)
            sent = command if command is not None else ", ".join(f"{a} {list(x)}" for a, x in messages)
            print(f"\n== {name}: {sent}")
            for line in dict.fromkeys(seen):
                print("  ", line[:150])
            if not seen:
                print("   (nothing back)")

        print(f"Eos {eos.version}, user {eos.user}")
        eos.raw.send("/eos/newcmd", "Chan 1 Thru 10 Out#")
        time.sleep(0.5)

        probe("group select /eos/group=1", ("/eos/group", (1,)))
        probe("macro select /eos/macro/select=1", ("/eos/macro/select", (1,)))
        probe("macro select alt /eos/macro/1/select", ("/eos/macro/1/select", ()))
        probe("intensity palette select /eos/ip=1", ("/eos/ip", (1,)))
        probe("preset select /eos/preset=1", ("/eos/preset", (1,)))
        probe("effect select /eos/fx=901", ("/eos/fx", (901,)))
        probe("select chan 1 for palette fire", ("/eos/chan", (1,)))
        probe("IP fire /eos/ip/fire=1 (Warm)", ("/eos/ip/fire", (1,)))
        probe("chan 1 full /eos/chan/1/full", ("/eos/chan/1/full", ()))
        probe("chan 1 out /eos/chan/1/out", ("/eos/chan/1/out", ()))
        probe("chan 1 home /eos/chan/1/home", ("/eos/chan/1/home", ()))
        probe("preset fire /eos/preset/fire=1", ("/eos/chan", (5,)), ("/eos/preset/fire", (1,)))
        probe("run effect: Chan 1 Effect 901#", command="Chan 1 Effect 901#")
        probe("Stop_Effect Effect 901#", command="Stop_Effect Effect 901#")
        probe("Effect 901 Stop_Effect#", command="Effect 901 Stop_Effect#")
        probe("sub 1 bump press /eos/sub/1/fire 1.0", ("/eos/sub/1/fire", (1.0,)))
        probe("sub 1 bump release /eos/sub/1/fire 0.0", ("/eos/sub/1/fire", (0.0,)))
        probe("sub 1 level /eos/sub/1=0.5", ("/eos/sub/1", (0.5,)))
        probe("sub 1 level /eos/sub/1=0", ("/eos/sub/1", (0.0,)))
        probe("fader bank 1 config page 1", ("/eos/fader/1/config/1/10", ()))
        probe("fader bank 1 config page 2", ("/eos/fader/1/config/2/10", ()))
        probe("fader bank 1 relative page/-1", ("/eos/fader/1/page/-1", ()))
        probe("fader bank 1 relative page/1", ("/eos/fader/1/page/1", ()))
        probe("fader bank 1 reset", ("/eos/fader/1/reset", ()))
        probe("fader 1/1 stop (press)", ("/eos/fader/1/1/stop", (1.0,)), ("/eos/fader/1/1/stop", (0.0,)))

        eos.raw.send("/eos/newcmd", "Stop_Effect Effect 901#")
        eos.raw.send("/eos/newcmd", "Chan 1 Thru 10 Out#")
        eos.raw.send("/eos/sub/1", 0.0)
        time.sleep(0.5)
        print("\ncleaned up: Stop_Effect, Chan 1 Thru 10 Out, sub 1 at 0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
