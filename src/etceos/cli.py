from __future__ import annotations

import argparse
import code
import json
import sys
import time
from collections.abc import Sequence
from typing import Any

from . import __version__
from .client import Eos
from .exceptions import EosError
from .show import _plain

DUMP_TYPES = {
    "cues": "cue",
    "cuelists": "cuelist",
    "patch": "patch",
    "groups": "group",
    "macros": "macro",
    "subs": "sub",
    "presets": "preset",
    "ip": "ip",
    "fp": "fp",
    "cp": "cp",
    "bp": "bp",
    "fx": "fx",
    "curves": "curve",
    "snapshots": "snap",
    "pixmaps": "pixmap",
    "magic_sheets": "ms",
}


def _connect(args: argparse.Namespace, **extra: Any) -> Eos:
    user: int | str = args.user
    if isinstance(user, str) and user != "auto":
        user = int(user)
    return Eos(
        args.host,
        transport=args.transport,
        port=args.port,
        framing=args.framing,
        user=user,
        timeout=args.timeout,
        **extra,
    )


def _summary(obj: Any) -> str:
    d = _plain(obj)
    if not isinstance(d, dict):
        return str(d)
    keys = [
        k
        for k in (
            "list",
            "number",
            "channel",
            "part",
            "label",
            "manufacturer",
            "model",
            "address",
            "channels",
            "up_time",
            "follow",
            "text",
        )
        if k in d and d[k] not in ("", None, (), []) and not (isinstance(d[k], list) and not any(d[k]))
    ]
    if d.get("parts"):
        keys.append("parts")
    out = []
    for k in keys:
        v = d[k]
        if k == "parts":
            v = len(v)
        out.append(f"{k}={v!r}" if isinstance(v, str) else f"{k}={v}")
    return "  ".join(out)


def cmd_ping(args: argparse.Namespace) -> int:
    """`etceos ping HOST`: print the console's version and round-trip time."""
    with _connect(args) as eos:
        rtt = eos.ping()
        v = eos.version
        print(f"Eos {v} (fixture library {v.fixture_library if v else '?'}) at {args.host}")
        print(f"round trip {rtt * 1000:.1f} ms, acting as user {eos.user}")
    return 0


def cmd_cmd(args: argparse.Namespace) -> int:
    """`etceos cmd HOST TEXT [ARGS...]`: send one command with Enter and print the echoed line."""
    with _connect(args) as eos:
        result = eos.cmd(args.text, *args.args, confirm=args.confirm).enter()
        print(result.cmdline if result.cmdline is not None else result.text)
    return 0


def cmd_dump(args: argparse.Namespace) -> int:
    """`etceos dump HOST TYPE`: print show data, as text or `--json`."""
    with _connect(args) as eos:
        if args.type == "all":
            eos.show.sync()
            data: Any = eos.show.to_dict()
            print(json.dumps(data, indent=2, sort_keys=True))
            return 0
        otype = DUMP_TYPES[args.type]
        items = eos.cues.list(args.list) if otype == "cue" else eos._run(eos._core.read_collection(otype, otype))
        if args.json:
            print(json.dumps([_plain(i) for i in items], indent=2))
        else:
            for i in items:
                print(_summary(i))
            print(f"({len(items)} {args.type})", file=sys.stderr)
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    """`etceos watch HOST [PATTERN]`: print events as they arrive."""
    with _connect(args) as eos:
        print(f"watching {args.pattern!r} on {args.host} (Ctrl+C to stop)", file=sys.stderr)
        try:
            for ev in eos.events(args.pattern):
                if ev.name == "raw" and args.pattern != "raw":
                    continue
                stamp = time.strftime("%H:%M:%S")
                if args.json:
                    print(
                        json.dumps(
                            {
                                "time": stamp,
                                "event": ev.name,
                                **_plain({k: v for k, v in ev.data.items() if k != "message"}),
                            }
                        ),
                        flush=True,
                    )
                elif ev.name == "raw":
                    print(f"{stamp} {ev.message}", flush=True)
                else:
                    fields = " ".join(f"{k}={v!r}" for k, v in ev.data.items())
                    print(f"{stamp} {ev.name:<14} {fields}", flush=True)
        except KeyboardInterrupt:
            pass
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    """`etceos record HOST FILE`: append every incoming OSC message to a JSON-lines file."""
    with _connect(args, auto_filter=False) as eos, open(args.out, "a", encoding="utf-8") as fh:
        core = eos._core
        t0 = time.time()

        def log_in(msg: Any) -> None:
            fh.write(json.dumps({"t": round(time.time() - t0, 4), "dir": "in", **_plain(msg.to_json())}) + "\n")
            fh.flush()

        eos.call_soon(lambda: core._watchers.append(log_in))
        print(f"recording to {args.out} (Ctrl+C to stop)", file=sys.stderr)
        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
    return 0


def cmd_shell(args: argparse.Namespace) -> int:
    """`etceos shell HOST`: a Python REPL with `eos` connected."""
    from . import ChannelSet, Key
    from .models import Cue, Group, PatchEntry

    with _connect(args) as eos:
        banner = (
            f"etceos {__version__} shell: `eos` is connected to {args.host} "
            f"(Eos {eos.version}, user {eos.user}).\n"
            "Try: eos.chan(1).at(50).enter()   eos.cues.list(1)   eos.state"
        )
        local = {"eos": eos, "Key": Key, "ChannelSet": ChannelSet, "Cue": Cue, "Group": Group, "PatchEntry": PatchEntry}
        code.interact(banner=banner, local=local, exitmsg="closing connection")
    return 0


def cmd_web(args: argparse.Namespace) -> int:
    """`etceos web HOST`: serve the web remote."""
    from .web import run

    run(
        args.host,
        http_host=args.bind,
        http_port=args.http_port,
        port=args.port,
        transport=args.transport,
        framing=args.framing,
        user=args.user if args.user == "auto" else int(args.user),
        timeout=args.timeout,
        token=args.token,
        allow_commands=args.allow_commands,
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the `etceos` argument parser."""
    p = argparse.ArgumentParser(prog="etceos", description="Script ETC Eos consoles and ETCnomad over OSC.")
    p.add_argument("--version", action="version", version=f"etceos {__version__}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("host", help="console or ETCnomad address")
    common.add_argument("--port", type=int, default=None, help="default 3037 (tcp) / 8000 (udp)")
    common.add_argument("--transport", choices=("tcp", "udp"), default="tcp")
    common.add_argument("--framing", choices=("slip", "length"), default="slip")
    common.add_argument("--user", default="auto", help="'auto' (default), -1 for current, 0 background, or a number")
    common.add_argument("--timeout", type=float, default=2.0)
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("ping", parents=[common], help="connect, print version and round-trip time")
    s.set_defaults(func=cmd_ping)

    s = sub.add_parser("cmd", parents=[common], help="send one command with Enter, print the echoed line")
    s.add_argument("text", help='command text, e.g. "Chan 1 At 50"; %%1.. are filled from extra args')
    s.add_argument("args", nargs="*", help="values for %%1, %%2... (sent as OSC arguments)")
    s.add_argument("--confirm", action="store_true", help="allow destructive commands")
    s.set_defaults(func=cmd_cmd)

    s = sub.add_parser("dump", parents=[common], help="print show data")
    s.add_argument("type", choices=[*DUMP_TYPES, "all"])
    s.add_argument("--list", type=int, default=None, help="cue list for 'cues' (default 1)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_dump)

    s = sub.add_parser("watch", parents=[common], help="print events as they arrive")
    s.add_argument("pattern", nargs="?", default="*", help="event pattern, e.g. 'cue.*' (default: all)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_watch)

    s = sub.add_parser("shell", parents=[common], help="Python REPL with `eos` connected")
    s.set_defaults(func=cmd_shell)

    s = sub.add_parser("record", parents=[common], help="capture all incoming OSC traffic as JSON lines")
    s.add_argument("out", help="output .jsonl file (appended)")
    s.set_defaults(func=cmd_record)

    s = sub.add_parser("web", parents=[common], help="serve the optional web remote")
    s.add_argument("--bind", default="127.0.0.1", help="HTTP address to listen on (default 127.0.0.1)")
    s.add_argument("--http-port", type=int, default=8080)
    s.add_argument("--token", default=None, help="require ?token=... (or X-Etceos-Token) on every request")
    s.add_argument("--allow-commands", action="store_true", help="enable the free-text command box")
    s.set_defaults(func=cmd_web)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the `etceos` command. Returns the exit code."""
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except EosError as exc:
        print(f"etceos: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
