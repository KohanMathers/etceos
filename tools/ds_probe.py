from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from etceos import Eos

VARIANTS: list[tuple[str, list[tuple[str, tuple[object, ...]]]]] = [
    ("config bank 1, page 1", [("/eos/ds/1/group/1/10", ())]),
    ("re-config bank 1 to page 2", [("/eos/ds/1/group/2/10", ())]),
    ("new bank 2 at page 2", [("/eos/ds/2/group/2/10", ())]),
    ("new bank 3, no page (count only)", [("/eos/ds/3/group/10", ())]),
    ("bank 1 page/1, no arg", [("/eos/ds/1/page/1", ())]),
    ("bank 1 page/1 with 1.0 then 0.0", [("/eos/ds/1/page/1", (1.0,)), ("/eos/ds/1/page/1", (0.0,))]),
    ("bank 1 page/1 with int 1", [("/eos/ds/1/page/1", (1,))]),
    ("bank 1 page=1 (arg form)", [("/eos/ds/1/page", (1,))]),
    ("bank 1 page/-1", [("/eos/ds/1/page/-1", ())]),
]


def main() -> int:
    host = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
    port = int(sys.argv[2]) if len(sys.argv) > 2 else None
    with Eos(host, port=port, auto_filter=False) as eos:
        seen: list[str] = []
        eos.on("raw", lambda ev: seen.append(str(ev.message)) if "/ds" in ev.message.address else None)
        print(f"Eos {eos.version}, user {eos.user}")
        for name, messages in VARIANTS:
            seen.clear()
            for addr, args in messages:
                eos.raw.send(addr, *args)
            time.sleep(1.5)
            print(f"\n== {name}: sent {[m[0] for m in messages]}")
            if not seen:
                print("   (no /ds output)")
            for line in seen[:12]:
                print("  ", line)
            if len(seen) > 12:
                print(f"   ... {len(seen) - 12} more")
    return 0


if __name__ == "__main__":
    sys.exit(main())
