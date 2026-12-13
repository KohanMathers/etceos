from __future__ import annotations

import argparse
import sys
import time
import traceback
from collections.abc import Callable
from typing import Any

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1] / "src"))

from etceos import CommandError, Eos

results: list[tuple[str, bool, str]] = []


def check(name: str, fn: Callable[[], Any]) -> Any:
    try:
        detail = fn()
        results.append((name, True, "" if detail is None else str(detail)[:150]))
        print(f"  PASS  {name}  {'' if detail is None else str(detail)[:150]}")
        return detail
    except Exception as exc:
        results.append((name, False, f"{type(exc).__name__}: {exc}"))
        print(f"  FAIL  {name}  {type(exc).__name__}: {exc}")
        if "-v" in sys.argv:
            traceback.print_exc()
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("host")
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--no-filter", action="store_true")
    ap.add_argument("-v", action="store_true")
    args = ap.parse_args()

    print(f"connecting to {args.host} ...")
    with Eos(args.host, port=args.port, auto_filter=not args.no_filter) as eos:
        print(f"  Eos {eos.version}, user {eos.user}")
        check("ping", lambda: f"{eos.ping() * 1000:.1f} ms")
        check("user/auto gave a user number", lambda: eos.user if eos.user not in (None, -1) else 1 / 0)
        check("show name pushed", lambda: eos.state.show_name or "(empty — may need a show event)")

        print("reads")
        check("cue lists", lambda: [(c.number, c.label) for c in eos.cuelists.all()])
        check("cues in list 1", lambda: [(c.number, c.label, len(c.parts)) for c in eos.cues.list(1)])
        check("patch", lambda: [(p.channel, p.part, p.address, p.model) for p in eos.patch.all()][:8])
        check("groups", lambda: [(g.number, g.label, str(g.channels)) for g in eos.groups.all()])
        for kind in ("intensity", "focus", "color", "beam"):
            check(f"{kind} palettes", lambda k=kind: [(p.number, p.label) for p in getattr(eos.palettes, k).all()])
        check("presets", lambda: [(p.number, p.label) for p in eos.presets.all()])
        check("macros", lambda: [(m.number, m.label, m.text[:30]) for m in eos.macros.all()])
        check("subs", lambda: [(s.number, s.label) for s in eos.subs.all()])
        check("effects", lambda: len(eos.fx.all()))
        check("curves", lambda: len(eos.curves.all()))
        check("snapshots", lambda: len(eos.snapshots.all()))
        check("magic sheets", lambda: len(eos.magic_sheets.all()))
        check("pixel maps", lambda: len(eos.pixmaps.all()))
        check("group 1 by number", lambda: eos.groups[1].get())
        check("channel 1 patch by number", lambda: eos.patch[1].get())

        print("banks (read back what Eos sends)")
        ds = eos.direct_selects.bank(1, "group", count=10)
        fb = eos.faders.bank(1, count=10)
        time.sleep(1.0)
        check(
            "direct-select labels arrived",
            lambda: [(b.index, b.label, b.target) for b in ds if b.label or b.target] or 1 / 0,
        )

        def ds_paging() -> Any:
            ds.page_to(1)
            time.sleep(0.8)
            ds.page_down()
            time.sleep(1.0)
            after = (ds.page, [b.target for b in ds][:3])
            ds.page_up()
            time.sleep(1.0)
            back = (ds.page, [b.target for b in ds][:3])
            if back[0] != 1:
                raise AssertionError(f"page_up did not return to page 1: {back}")
            note = "" if after[0] > 1 else " (no page 2: Eos clamps to pages with targets)"
            return f"down -> page {after[0]} {after[1]}, up -> page {back[0]} {back[1]}{note}"

        check("direct-select page down changes targets", ds_paging)
        check(
            "fader names/levels arrived",
            lambda: (
                [(f.index, f.name, f.level) for f in fb][:5]
                if any(f.name or f.level is not None for f in fb)
                else 1 / 0
            ),
        )
        check("softkeys", lambda: eos.softkeys() or "(none yet)")

        print("command line")
        check("echo of a harmless command (no Enter)", lambda: eos.chan(1).send())
        check("echo for Chan 1 (Enter)", lambda: eos.chan(1).enter().cmdline or 1 / 0)

        def bad_group() -> str:
            try:
                eos.group(9999).at(50).enter()
            except CommandError as exc:
                return f"CommandError: {exc} | cmdline={exc.cmdline!r}"
            raise AssertionError("no CommandError for Group 9999")

        check("error flag -> CommandError", bad_group)

        if args.write:
            print("writes (test show!)")
            check("Chan 1 At 50", lambda: eos.chan(1).at(50).enter().cmdline)
            check("direct channel level /eos/chan/2/at", lambda: setattr(eos.channels[2], "level", 30))
            check(
                "record cue 99/1 (selective)",
                lambda: eos.cues.record(1, list=99, channels=[1, 2], time=2, label="etceos test", confirm=True).cmdline,
            )
            check("read back cue 99/1", lambda: eos.cues[99, 1].get() or 1 / 0)
            check("cue list 99 label", lambda: eos.cuelists[99].label("etceos list").cmdline)

            def fire_and_wait() -> Any:
                seen: list[Any] = []
                handler = eos.on("cue.fired", seen.append)
                try:
                    eos.cues[99, 1].fire()
                    active = eos.wait_for("cue.active", where=lambda e: e.get("cue") == "1", timeout=5)
                    deadline = time.time() + 2
                    while not seen and time.time() < deadline:
                        time.sleep(0.05)
                finally:
                    eos.off(handler)
                return {"active": active, "fired": seen[0] if seen else None}

            fired = check("fire cue 99/1 -> cue.active event", fire_and_wait)
            check("state.active_cue", lambda: eos.state.active_cue)
            check("cue.fired event seen", lambda: (fired or {}).get("fired") or 1 / 0)
            check("fader 1 level 0.5", lambda: setattr(fb[1], "level", 0.5))
            check("press direct select 1", lambda: ds[1].press())
            check("channel 1 params", lambda: eos.channels[1].params())
            check("delete cue 99/1", lambda: eos.cues[99, 1].delete(confirm=True).cmdline)
            time.sleep(0.5)
            check("echo after delete (pending confirm?)", lambda: repr(eos.state.cmdline))
            check(
                "cue 99/1 really gone",
                lambda: (
                    "gone"
                    if eos.cues[99, 1].get() is None
                    else (_ for _ in ()).throw(AssertionError("cue 99/1 still exists after delete"))
                ),
            )
            check("Chan 1 Thru 2 Out", lambda: eos.chan(1).thru(2).out().enter().cmdline)

    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    for name, _, detail in failed:
        print(f"  FAILED {name}: {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
