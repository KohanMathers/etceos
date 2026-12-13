"""FakeEos: a local server that behaves enough like Eos to test scripts against."""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .osc import OscMessage, decode, encode
from .transport.tcp import LengthDecoder, SlipDecoder, length_encode, slip_encode

DEFAULT_VERSION = ["3.3.11.29", "3.3.11.2", "Rosco"]


class FakeEos:
    """A fake console for tests.

    It answers ping, version, user and `/eos/get` from a fixture show, records every command, echoes the command
    line, and can emit events.

    ```python
    with FakeEos(show="fixtures/basic.json") as fake, Eos(fake.host, port=fake.port) as eos:
        run_chase(eos)
        assert fake.commands[0] == "Chan 1 At 10#"
    ```

    Set `fake.errors[prefix] = reason` to make it reject commands, and `fake.confirm_prompts` to make it ask for
    confirmation.
    """

    def __init__(
        self,
        show: str | Path | dict[str, Any] | None = None,
        host: str = "127.0.0.1",
        port: int = 0,
        framing: str = "slip",
        chunk_size: int = 20,
        auto_user: int = 2,
    ) -> None:
        loaded: dict[str, Any] = (
            json.loads(Path(show).read_text(encoding="utf-8")) if isinstance(show, (str, Path)) else dict(show or {})
        )
        self.show: dict[str, Any] = loaded
        self.host = host
        self.port = port
        self.framing = framing
        self.chunk_size = max(3, chunk_size)
        self.auto_user = auto_user
        self.commands: list[str] = []
        self.command_args: list[tuple[Any, ...]] = []
        self.received: list[OscMessage] = []
        self.sent: list[OscMessage] = []
        self.filters: list[str] = []
        self.user: int | None = None
        self.errors: dict[str, str] = {}
        self.confirm_prompts: list[str] = []
        self.answer_ping = True
        self.echo_commands = True
        self.handlers: list[Callable[[FakeEos, OscMessage], bool | None]] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._server: asyncio.AbstractServer | None = None
        self._writers: list[asyncio.StreamWriter] = []
        self._pending_confirm: dict[int, str] = {}
        self._lock = threading.Lock()
        self._started = threading.Event()

    def __enter__(self) -> FakeEos:
        self.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.stop()

    def start(self) -> FakeEos:
        """Start the server in a background thread. Returns `self`."""
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="fake-eos", daemon=True)
        self._thread.start()
        if not self._started.wait(5):
            raise RuntimeError("FakeEos did not start")
        return self

    def _run(self) -> None:
        assert self._loop is not None
        asyncio.set_event_loop(self._loop)
        self._server = self._loop.run_until_complete(asyncio.start_server(self._client, self.host, self.port))
        sock = self._server.sockets[0]
        self.port = sock.getsockname()[1]
        self._started.set()
        self._loop.run_forever()

    def stop(self) -> None:
        """Close every connection and stop the server."""
        if self._loop is None:
            return
        loop = self._loop

        async def shutdown() -> None:
            if self._server is not None:
                self._server.close()
            for w in list(self._writers):
                w.close()
            await asyncio.sleep(0)

        with contextlib.suppress(Exception):
            asyncio.run_coroutine_threadsafe(shutdown(), loop).result(2)
        loop.call_soon_threadsafe(loop.stop)
        if self._thread is not None:
            self._thread.join(2)
        with contextlib.suppress(Exception):
            loop.close()
        self._loop = None

    def emit(self, address: str, *args: Any) -> None:
        """Send a message to every connected client, as if the console had sent it."""
        assert self._loop is not None
        msg = OscMessage(address, tuple(args))
        asyncio.run_coroutine_threadsafe(self._broadcast(msg), self._loop).result(2)

    def drop_connections(self) -> None:
        """Close every client connection, as if the network dropped."""
        assert self._loop is not None

        async def drop() -> None:
            for w in list(self._writers):
                w.close()

        asyncio.run_coroutine_threadsafe(drop(), self._loop).result(2)

    @property
    def client_count(self) -> int:
        """How many clients are connected."""
        return len(self._writers)

    def messages_to(self, pattern: str) -> list[OscMessage]:
        """Received messages whose address matches a regular expression."""
        rx = re.compile(pattern)
        return [m for m in self.received if rx.search(m.address)]

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._writers.append(writer)
        decoder: SlipDecoder | LengthDecoder = SlipDecoder() if self.framing == "slip" else LengthDecoder()
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                for packet in decoder.feed(data):
                    for msg in decode(packet):
                        await self._handle(writer, msg)
        except (ConnectionError, OSError):
            pass
        finally:
            with contextlib.suppress(ValueError):
                self._writers.remove(writer)
            writer.close()

    async def _send(self, writer: asyncio.StreamWriter, msg: OscMessage) -> None:
        packet = encode(msg)
        frame = slip_encode(packet) if self.framing == "slip" else length_encode(packet)
        self.sent.append(msg)
        try:
            writer.write(frame)
            await writer.drain()
        except (ConnectionError, OSError):
            pass

    async def _broadcast(self, msg: OscMessage) -> None:
        for w in list(self._writers):
            await self._send(w, msg)

    async def _handle(self, writer: asyncio.StreamWriter, msg: OscMessage) -> None:
        with self._lock:
            self.received.append(msg)
        for h in self.handlers:
            if h(self, msg):
                return
        addr, args = msg.address, msg.args
        if addr == "/eos/ping":
            if self.answer_ping:
                await self._send(writer, OscMessage("/eos/out/ping", args))
        elif addr == "/eos/get/version":
            await self._send(
                writer, OscMessage("/eos/out/get/version", tuple(self.show.get("version", DEFAULT_VERSION)))
            )
        elif addr == "/eos/user/auto":
            self.user = self.auto_user
            await self._send(writer, OscMessage("/eos/out/user", (self.user,)))
        elif addr == "/eos/user":
            self.user = int(args[0]) if args else -1
            await self._send(writer, OscMessage("/eos/out/user", (self.user,)))
        elif addr == "/eos/filter/clear":
            self.filters.clear()
        elif addr == "/eos/filter/add":
            self.filters.extend(str(a) for a in args)
        elif addr in ("/eos/newcmd", "/eos/cmd"):
            await self._command(writer, addr, args)
        elif addr.startswith("/eos/get/"):
            await self._get(writer, addr[len("/eos/get/") :])
        elif addr.startswith("/eos/ds/"):
            await self._direct_select(writer, addr.split("/")[3:])
        elif addr.startswith("/eos/fader/"):
            await self._fader(writer, addr.split("/")[3:], args)

    async def _command(self, writer: asyncio.StreamWriter, addr: str, args: tuple[Any, ...]) -> None:
        text = str(args[0]) if args else ""
        extra = tuple(args[1:])
        self.commands.append(text)
        self.command_args.append(extra)
        if not self.echo_commands:
            return
        wid = id(writer)
        if addr == "/eos/cmd" and text == "#" and wid in self._pending_confirm:
            done = self._pending_confirm.pop(wid)
            await self._send(writer, OscMessage("/eos/out/cmd", (f"LIVE: {done} # #", 0)))
            return
        if addr == "/eos/newcmd":
            self._pending_confirm.pop(wid, None)
        filled = _fill(text, extra)
        body = filled.rstrip("#").rstrip()
        if not text:
            await self._send(writer, OscMessage("/eos/out/cmd", ("LIVE: ", 0)))
            return
        for prefix, reason in self.errors.items():
            if body.startswith(prefix):
                await self._send(writer, OscMessage("/eos/out/cmd", (f"LIVE: {body} Error : {reason}", 1)))
                return
        if text.endswith("#") and not text.endswith("##"):
            for prefix in self.confirm_prompts:
                if body.startswith(prefix):
                    self._pending_confirm[wid] = body
                    await self._send(writer, OscMessage("/eos/out/cmd", (f"LIVE: {body} # Please Confirm", 1)))
                    return
        await self._send(writer, OscMessage("/eos/out/cmd", (f"LIVE: {filled}", 0)))

    def _items(self) -> dict[str, list[dict[str, Any]]]:
        items: dict[str, list[dict[str, Any]]] = self.show.get("items", {})
        return items

    async def _get(self, writer: asyncio.StreamWriter, path: str) -> None:
        items = self._items()
        if path.endswith("/count"):
            prefix = path[: -len("/count")]
            await self._send(writer, OscMessage(f"/eos/out/get/{prefix}/count", (len(items.get(prefix, [])),)))
            return
        m = re.match(r"^(.*)/index/(\d+)$", path)
        if m:
            prefix, index = m.group(1), int(m.group(2))
            lst = items.get(prefix, [])
            if 0 <= index < len(lst):
                await self._send_item(writer, prefix, lst[index], index)
            return
        otype = path.split("/")[0]
        for prefix, lst in items.items():
            if prefix.split("/")[0] != otype:
                continue
            for i, item in enumerate(lst):
                if f"{otype}/" + "/".join(str(k) for k in item["key"]) == path:
                    await self._send_item(writer, prefix, item, i)
                    return

    async def _direct_select(self, writer: asyncio.StreamWriter, seg: list[str]) -> None:
        if len(seg) >= 3 and not seg[1].isdigit() and seg[1] != "page":
            bank, target = int(seg[0]), seg[1]
            nums = [x for x in seg[2:] if x != "flexi"]
            count = int(nums[-1])
            page = int(nums[0]) if len(nums) > 1 else 1
            prefix = "cue/1" if target == "cue" else target
            items = self._items().get(prefix, [])
            await self._send(writer, OscMessage(f"/eos/out/ds/{bank}", (f"{target} page {page}",)))
            start = (page - 1) * count
            for i in range(1, count + 1):
                j = start + i - 1
                if target == "chan":
                    entry: tuple[Any, ...] = (f"Chan {j + 1}", j + 1)
                elif j < len(items):
                    it = items[j]
                    label = str(it.get("args", [""])[0]) if it.get("args") else ""
                    entry = (label, str(it["key"][0]))
                else:
                    entry = ("", "")
                await self._send(writer, OscMessage(f"/eos/out/ds/{bank}/{i}", entry))

    async def _fader(self, writer: asyncio.StreamWriter, seg: list[str], args: tuple[Any, ...]) -> None:
        if len(seg) >= 3 and seg[1] == "config":
            bank, count = int(seg[0]), int(seg[-1])
            page = int(seg[2]) if len(seg) >= 4 else 1
            await self._send(writer, OscMessage(f"/eos/out/fader/{bank}", (str(page),)))
            for i in range(1, count + 1):
                await self._send(writer, OscMessage(f"/eos/out/fader/{bank}/{i}/name", (f"F{i}",)))
                await self._send(writer, OscMessage(f"/eos/fader/{bank}/{i}", (0.0,)))

    async def _send_item(self, writer: asyncio.StreamWriter, prefix: str, item: dict[str, Any], index: int) -> None:
        otype = prefix.split("/")[0]
        base = f"/eos/out/get/{otype}/" + "/".join(str(k) for k in item["key"])
        uid = item.get("uid", f"uid-{otype}-{index}")
        full = [index, uid, *item.get("args", [])]
        n = self.chunk_size
        for off in range(0, len(full), n):
            await self._send(writer, OscMessage(f"{base}/list/{off}/{len(full)}", tuple(full[off : off + n])))
        for sub, sub_args in item.get("subs", {}).items():
            sfull = [index, uid, *sub_args]
            for off in range(0, len(sfull), n):
                await self._send(
                    writer, OscMessage(f"{base}/{sub}/list/{off}/{len(sfull)}", tuple(sfull[off : off + n]))
                )


def _fill(text: str, args: tuple[Any, ...]) -> str:
    def rep(m: re.Match[str]) -> str:
        i = int(m.group(1)) - 1
        return str(args[i]) if 0 <= i < len(args) else m.group(0)

    return re.sub(r"%(\d+)", rep, text)


__all__ = ["FakeEos"]
