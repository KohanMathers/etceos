from __future__ import annotations

import asyncio
import contextlib
import fnmatch
import logging
import re
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable, Generator, Iterable, Iterator
from typing import Any

from ._api import Facade
from .command import Command, CommandResult, wire_text
from .events import Dispatcher, Event, Handler, parse_event, patterns_for
from .exceptions import (
    CommandError,
    ConfirmationRequired,
    ConnectionLost,
    EosConnectionError,
    NotSupported,
    Timeout,
    ValidationError,
)
from .keys import Key, key_name
from .models import (
    KEY_SEGMENTS,
    EosVersion,
    ItemReply,
    build_model,
    expected_subs,
    group_cue_parts,
)
from .osc import OscMessage, decode, encode
from .show import ShowCache
from .state import LiveState
from .transport import NullTransport, TcpTransport, Transport, UdpTransport

log = logging.getLogger("etceos")

BASE_FILTERS: tuple[str, ...] = (
    "/eos/out/ping",
    "/eos/out/get/*",
    "/eos/out/cmd",
    "/eos/out/user",
    "/eos/out/user/*",
    "/eos/out/active/cue*",
    "/eos/out/pending/cue*",
    "/eos/out/previous/cue*",
    "/eos/out/active/chan",
    "/eos/out/show/name",
    "/eos/out/event/*",
    "/eos/out/softkey/*",
    "/eos/out/fader/*",
    "/eos/fader/*",
    "/eos/out/ds/*",
    "/eos/out/notify/*",
)

READ_WINDOW = 32
ITEM_SETTLE = 0.15
CHECK_TIMEOUT = 0.5

_ERROR_RE = re.compile(r"Error\s*:\s*(.*)$", re.IGNORECASE)


class _Done:
    def __init__(self, value: Any = None) -> None:
        self.value = value

    def __await__(self) -> Generator[Any, None, Any]:
        return self.value
        yield


class _SubBuf:
    __slots__ = ("chunks", "count", "total")

    def __init__(self, total: int) -> None:
        self.total = total
        self.chunks: dict[int, tuple[Any, ...]] = {}
        self.count = 0

    def add(self, offset: int, args: tuple[Any, ...]) -> None:
        if offset not in self.chunks:
            self.chunks[offset] = args
            self.count += len(args)

    @property
    def complete(self) -> bool:
        return self.count >= self.total

    def args(self) -> tuple[Any, ...]:
        out: list[Any] = []
        for off in sorted(self.chunks):
            out.extend(self.chunks[off])
        return tuple(out)


class _ItemBuf:
    __slots__ = ("born", "index", "key", "otype", "subs", "timer")

    def __init__(self, otype: str, key: tuple[str, ...], born: float) -> None:
        self.otype = otype
        self.key = key
        self.subs: dict[str, _SubBuf] = {}
        self.index: int | None = None
        self.timer: asyncio.TimerHandle | None = None
        self.born = born


def _match(pattern: str, address: str) -> bool:
    return fnmatch.fnmatchcase(address, pattern)


def _cmd_error(text: str) -> str:
    m = _ERROR_RE.search(text)
    return m.group(1).strip() if m else text.strip()


class AsyncEos(Facade):
    """The asyncio client. Same API as `Eos`; terminal methods and reads are awaited.

    ```python
    async with AsyncEos("10.101.100.101") as eos:
        await eos.chan(1).at(50).enter()
    ```
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        transport: str = "tcp",
        port: int | None = None,
        framing: str = "slip",
        listen_port: int | None = 8001,
        user: int | str = "auto",
        timeout: float = 2.0,
        dry_run: bool = False,
        auto_reconnect: bool = True,
        strict: bool = True,
        rate_limit: float = 200.0,
        auto_filter: bool = True,
        default_cue_list: int = 1,
    ) -> None:
        if transport not in ("tcp", "udp"):
            raise ValueError("transport must be 'tcp' or 'udp'")
        if not (user == "auto" or (isinstance(user, int) and not isinstance(user, bool) and user >= -1)):
            raise ValueError("user must be 'auto', -1, 0 or a positive int")
        self.host = host
        self.transport_kind = transport
        self.port = port if port is not None else (3037 if transport == "tcp" else 8000)
        self.framing = framing
        self.listen_port = listen_port
        self.requested_user = user
        self.timeout = timeout
        self.auto_reconnect = auto_reconnect
        self._strict = strict
        self.rate_limit = rate_limit
        self.auto_filter = auto_filter
        self._default_cue_list = default_cue_list

        self._core = self
        self._transport: Transport = self._make_transport(dry_run)
        self._dry = 1 if dry_run else 0
        self._sent: list[OscMessage] = []
        self._connected = False
        self._closing = False
        self._version: EosVersion | None = None
        self._user: int | None = None
        self._state = LiveState()
        self._show = ShowCache(self)
        self._dispatcher = Dispatcher()

        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[tuple[OscMessage, bytes]] | None = None
        self._reader_task: asyncio.Task[Any] | None = None
        self._writer_task: asyncio.Task[Any] | None = None
        self._reconnect_task: asyncio.Task[Any] | None = None
        self._bg: set[asyncio.Future[Any]] = set()
        self._watchers: list[Callable[[OscMessage], None]] = []
        self._sinks: list[Callable[[Event], None]] = [self._dispatcher.dispatch_async, self._show.on_notify]
        self._filter_sources: list[Callable[[], Iterable[str]]] = [lambda: self._dispatcher.patterns]
        self._temp_patterns: list[str] = []
        self._installed_filters: tuple[str, ...] | None = None
        self._want_wheels = False
        self._want_params = False
        self._held: set[str] = set()
        self._bufs: dict[tuple[str, tuple[str, ...]], _ItemBuf] = {}
        self._index_waiters: dict[tuple[str, str, int], asyncio.Future[ItemReply]] = {}
        self._key_waiters: dict[tuple[str, tuple[str, ...]], list[asyncio.Future[ItemReply]]] = {}
        self._tokens = max(1.0, rate_limit / 10.0)
        self._last_refill = 0.0
        self._init_api()

    def _make_transport(self, dry_run: bool) -> Transport:
        if dry_run:
            return NullTransport()
        if self.transport_kind == "tcp":
            return TcpTransport(self.host, self.port, self.framing)
        return UdpTransport(self.host, self.port, self.listen_port)

    def __repr__(self) -> str:
        state = "connected" if self._connected else "closed"
        return f"<AsyncEos {self._transport.describe()} {state} user={self._user}>"

    def _run(self, awaitable: Any) -> Any:
        return awaitable

    def _run_void(self, value: Any) -> None:
        if asyncio.iscoroutine(value) or isinstance(value, asyncio.Future):
            fut = asyncio.ensure_future(value)
            self._bg.add(fut)
            fut.add_done_callback(self._bg_done)

    def _bg_done(self, fut: asyncio.Future[Any]) -> None:
        self._bg.discard(fut)
        if not fut.cancelled() and fut.exception() is not None:
            log.error("background etceos call failed", exc_info=fut.exception())

    def _set(self, address: str, *args: Any) -> Any:
        self._enqueue(OscMessage(address, tuple(args)))
        return _Done()

    @property
    def two_way(self) -> bool:
        """True when replies can be received (not dry run, not send-only UDP)."""
        return self._dry == 0 and self._transport.two_way

    async def __aenter__(self) -> AsyncEos:
        await self.connect()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.close()

    async def connect(self) -> AsyncEos:
        """Open the transport, ping, read the version, claim a user and install filters."""
        if self._connected:
            return self
        self._closing = False
        self._loop = asyncio.get_running_loop()
        if isinstance(self._transport, NullTransport):
            self._connected = True
            log.info("etceos: dry run, nothing will be sent")
            return self
        await self._open()
        log.info("etceos: connected to %s (Eos %s, user %s)", self._transport.describe(), self._version, self._user)
        return self

    async def _open(self) -> None:
        await self._transport.connect()
        self._connected = True
        self._queue = asyncio.Queue()
        self._reader_task = asyncio.ensure_future(self._reader())
        self._writer_task = asyncio.ensure_future(self._writer())
        if self._transport.two_way:
            try:
                await self._handshake()
            except BaseException:
                await self._teardown(ConnectionLost("handshake failed"))
                raise

    async def _handshake(self) -> None:
        await self.ping()
        reply = await self._expect_one("/eos/out/get/version", "/eos/get/version")
        args = [str(a) for a in reply.args] + ["", "", ""]
        self._version = EosVersion.parse(args[0], args[1], args[2])
        await self.set_user(self.requested_user)
        self._enqueue(OscMessage("/eos/subscribe", (1,)))
        await self._install_filters()

    async def close(self) -> None:
        """Release held keys, stop the reader and close the socket."""
        self._closing = True
        if self._reconnect_task is not None:
            self._reconnect_task.cancel()
            self._reconnect_task = None
        if self._connected and self._held:
            for name in list(self._held):
                with contextlib.suppress(Exception):
                    self._enqueue(OscMessage(f"/eos/key/{name}", (0.0,)))
            self._held.clear()
            await self._drain()
        await self._teardown(ConnectionLost("connection closed"))
        for fut in list(self._bg):
            fut.cancel()

    async def _drain(self, limit: float = 1.0) -> None:
        if self._queue is None:
            return
        end = asyncio.get_running_loop().time() + limit
        while not self._queue.empty() and asyncio.get_running_loop().time() < end:
            await asyncio.sleep(0.005)
        await asyncio.sleep(0.01)

    async def _teardown(self, exc: Exception) -> None:
        self._connected = False
        current = asyncio.current_task()
        for task in (self._reader_task, self._writer_task):
            if task is not None and task is not current:
                task.cancel()
                with contextlib.suppress(BaseException):
                    await task
        self._reader_task = self._writer_task = None
        with contextlib.suppress(Exception):
            await self._transport.close()
        self._fail_waiters(exc)

    def _fail_waiters(self, exc: Exception) -> None:
        for fut in list(self._index_waiters.values()):
            if not fut.done():
                fut.set_exception(exc)
        for futs in self._key_waiters.values():
            for fut in futs:
                if not fut.done():
                    fut.set_exception(exc)
        self._index_waiters.clear()
        self._key_waiters.clear()
        for buf in self._bufs.values():
            if buf.timer:
                buf.timer.cancel()
        self._bufs.clear()
        for w in list(self._watchers):
            fail = getattr(w, "fail", None)
            if fail:
                fail(exc)
        self._watchers.clear()

    def _lost(self, reason: str) -> None:
        if self._closing or not self._connected:
            return
        log.warning("etceos: connection lost: %s", reason)
        self._connected = False
        if self._writer_task is not None:
            self._writer_task.cancel()
        self._fail_waiters(ConnectionLost(f"connection lost: {reason}"))
        self._emit(Event("connection.lost", {"reason": reason}))
        if self.auto_reconnect:
            self._reconnect_task = asyncio.ensure_future(self._reconnect())

    async def _reconnect(self) -> None:
        delay = 0.5
        while not self._closing:
            await asyncio.sleep(delay)
            try:
                with contextlib.suppress(Exception):
                    await self._transport.close()
                await self._open()
            except Exception as exc:
                log.info("etceos: reconnect failed (%s); retrying in %.1fs", exc, min(delay * 2, 8.0))
                delay = min(delay * 2, 8.0)
                continue
            log.info("etceos: connection restored")
            self._emit(Event("connection.restored", {"reason": "reconnected"}))
            self._reconnect_task = None
            return

    async def _reader(self) -> None:
        transport = self._transport
        while True:
            try:
                packet = await transport.receive()
            except asyncio.CancelledError:
                raise
            except (EOFError, OSError) as exc:
                if transport is self._transport:
                    self._lost(str(exc) or type(exc).__name__)
                return
            try:
                messages = decode(packet)
            except Exception as exc:
                log.warning("etceos: dropping unparseable packet: %s", exc)
                continue
            for msg in messages:
                try:
                    self._handle(msg)
                except Exception:
                    log.exception("etceos: error handling %s", msg)

    async def _writer(self) -> None:
        assert self._queue is not None
        queue = self._queue
        loop = asyncio.get_running_loop()
        self._last_refill = loop.time()
        cap = max(1.0, self.rate_limit / 10.0)
        while True:
            msg, packet = await queue.get()
            if self.rate_limit > 0:
                while True:
                    now = loop.time()
                    self._tokens = min(cap, self._tokens + (now - self._last_refill) * self.rate_limit)
                    self._last_refill = now
                    if self._tokens >= 1.0:
                        self._tokens -= 1.0
                        break
                    await asyncio.sleep((1.0 - self._tokens) / self.rate_limit)
            try:
                await self._transport.send(packet)
                log.debug("etceos > %s", msg)
            except (EOFError, OSError) as exc:
                self._lost(str(exc) or type(exc).__name__)
                return
            except Exception:
                log.exception("etceos: failed to send %s", msg)

    def _enqueue(self, msg: OscMessage) -> None:
        try:
            packet = encode(msg)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"cannot encode {msg.address} {msg.args!r}: {exc}") from exc
        if self._dry:
            self._sent.append(msg)
            if isinstance(self._transport, NullTransport):
                self._transport.packets.append(packet)
            log.debug("etceos (dry run) > %s", msg)
            return
        if not self._connected or self._queue is None:
            raise ConnectionLost(f"not connected to {self._transport.describe()}; nothing was sent")
        self._queue.put_nowait((msg, packet))

    def _handle(self, msg: OscMessage) -> None:
        log.debug("etceos < %s", msg)
        for w in list(self._watchers):
            w(msg)
        if msg.address.startswith("/eos/out/get/"):
            self._on_get(msg)
        for ev in parse_event(msg):
            if ev.name == "user" and ev.data.get("user") is not None:
                self._user = ev.data["user"]
            self._emit(ev)

    def _emit(self, ev: Event) -> None:
        self._state.apply(ev)
        for sink in list(self._sinks):
            try:
                sink(ev)
            except Exception:
                log.exception("etceos: event sink failed")

    def add_sink(self, sink: Callable[[Event], None]) -> None:
        """Call `sink` with every event, on the event loop. For advanced use."""
        self._sinks.append(sink)

    def remove_sink(self, sink: Callable[[Event], None]) -> None:
        """Stop calling a sink added with `add_sink`."""
        with contextlib.suppress(ValueError):
            self._sinks.remove(sink)

    def _on_get(self, msg: OscMessage) -> None:
        seg = msg.address.split("/")[4:]
        if not seg or "list" not in seg:
            return
        otype = seg[0]
        li = len(seg) - 1 - seg[::-1].index("list")
        if li + 2 >= len(seg):
            return
        try:
            offset, total = int(seg[li + 1]), int(seg[li + 2])
        except ValueError:
            return
        k = KEY_SEGMENTS.get(otype, 1)
        if li < 1 + k:
            return
        key = tuple(seg[1 : 1 + k])
        sub = "/".join(seg[1 + k : li])
        loop = asyncio.get_running_loop()
        bkey = (otype, key)
        buf = self._bufs.get(bkey)
        if buf is None:
            self._gc_bufs(loop.time())
            buf = self._bufs[bkey] = _ItemBuf(otype, key, loop.time())
        sb = buf.subs.get(sub)
        if sb is None:
            sb = buf.subs[sub] = _SubBuf(total)
        sb.add(offset, tuple(msg.args))
        if offset == 0 and msg.args and buf.index is None:
            with contextlib.suppress(TypeError, ValueError):
                buf.index = int(msg.args[0])
        main = buf.subs.get("")
        if main is None or not main.complete:
            return
        if buf.timer is not None:
            buf.timer.cancel()
            buf.timer = None
        expected = expected_subs(otype)
        if all(e in buf.subs and buf.subs[e].complete for e in expected) and all(s.complete for s in buf.subs.values()):
            self._finish_item(bkey)
        else:
            buf.timer = loop.call_later(ITEM_SETTLE, self._finish_item, bkey)

    def _gc_bufs(self, now: float) -> None:
        stale = [k for k, b in self._bufs.items() if now - b.born > 30]
        for k in stale:
            b = self._bufs.pop(k)
            if b.timer:
                b.timer.cancel()

    def _finish_item(self, bkey: tuple[str, tuple[str, ...]]) -> None:
        buf = self._bufs.pop(bkey, None)
        if buf is None:
            return
        if buf.timer is not None:
            buf.timer.cancel()
        main = buf.subs.get("")
        if main is None:
            return
        reply = ItemReply(
            type=buf.otype,
            key=buf.key,
            args=main.args(),
            subs={name: sb.args() for name, sb in buf.subs.items() if name},
        )
        for fut in self._key_waiters.pop(bkey, []):
            if not fut.done():
                fut.set_result(reply)
        index = reply.index
        if index is not None:
            scope = buf.key[0] if buf.otype == "cue" else ""
            fut2 = self._index_waiters.pop((buf.otype, scope, index), None)
            if fut2 is not None and not fut2.done():
                fut2.set_result(reply)

    def _require_two_way(self, what: str) -> None:
        if not self._connected:
            raise ConnectionLost(f"not connected; cannot {what}")
        if not self._transport.two_way:
            raise NotSupported(f"{what} needs a two-way connection (TCP, or UDP with listen_port)")

    def _watch(self, pattern: str) -> _Watcher:
        w = _Watcher(pattern)
        self._watchers.append(w)
        return w

    def _unwatch(self, w: Callable[[OscMessage], None]) -> None:
        with contextlib.suppress(ValueError):
            self._watchers.remove(w)

    async def _expect_one(self, reply: str, address: str, *args: Any, timeout: float | None = None) -> OscMessage:
        w = self._watch(reply)
        try:
            self._enqueue(OscMessage(address, tuple(args)))
            return await w.next(self.timeout if timeout is None else timeout, f"{address} (waiting for {reply})")
        finally:
            self._unwatch(w)

    async def send(self, address: str, *args: Any) -> None:
        """Send one OSC message unchanged."""
        self._enqueue(OscMessage(address, tuple(args)))

    async def send_many(self, messages: Iterable[tuple[str, tuple[Any, ...]]]) -> None:
        """Send several `(address, args)` messages in order."""
        for address, args in messages:
            self._enqueue(OscMessage(address, tuple(args)))

    async def press(self, address: str, hold: float = 0.0) -> None:
        """Send 1.0 then 0.0 to a key or button address, holding for `hold` seconds in between."""
        self._enqueue(OscMessage(address, (1.0,)))
        if hold > 0:
            await asyncio.sleep(hold)
        self._enqueue(OscMessage(address, (0.0,)))

    async def request(
        self, address: str, *args: Any, reply: str | None = None, quiet: float = 0.1, timeout: float | None = None
    ) -> list[OscMessage]:
        """Send, then collect replies matching `reply` until `quiet` seconds pass with none."""
        if self._dry:
            self._enqueue(OscMessage(address, tuple(args)))
            return []
        self._require_two_way("request")
        pattern = reply or address.replace("/eos/", "/eos/out/", 1) + "*"
        w = self._watch(pattern)
        try:
            self._enqueue(OscMessage(address, tuple(args)))
            return await w.collect(self.timeout if timeout is None else timeout, quiet)
        finally:
            self._unwatch(w)

    async def ping(self) -> float:
        """Ping the console. Returns the round-trip time in seconds."""
        if self._dry:
            return 0.0
        self._require_two_way("ping")
        token = f"etceos-{secrets.token_hex(4)}"
        loop = asyncio.get_running_loop()
        w = _Watcher("/eos/out/ping", lambda m: token in [str(a) for a in m.args])
        self._watchers.append(w)
        try:
            t0 = loop.time()
            self._enqueue(OscMessage("/eos/ping", (token,)))
            await w.next(self.timeout, "/eos/ping")
            return loop.time() - t0
        finally:
            self._unwatch(w)

    async def set_user(self, user: int | str) -> int | None:
        """Act as another Eos user: `"auto"`, `-1` (the console's current user), `0` (background) or a number."""
        if self._dry or not self._transport.two_way:
            if user != "auto":
                self._enqueue(OscMessage("/eos/user", (int(user),)))
                self._user = int(user)
            return self._user
        if user == "auto":
            reply = await self._expect_one("/eos/out/user", "/eos/user/auto")
            self._user = int(reply.args[0]) if reply.args else None
            return self._user
        try:
            reply = await self._expect_one("/eos/out/user", "/eos/user", int(user), timeout=min(self.timeout, 1.0))
            self._user = int(reply.args[0]) if reply.args else int(user)
        except Timeout:
            self._user = int(user)
        return self._user

    def _filter_patterns(self) -> list[str] | None:
        pats = set(BASE_FILTERS)
        if self._want_wheels:
            pats.add("/eos/out/active/wheel/*")
        if self._want_params:
            pats.add("/eos/out/param/*")
        event_patterns: list[str] = list(self._temp_patterns)
        for source in self._filter_sources:
            event_patterns.extend(source())
        for ep in event_patterns:
            osc = patterns_for(ep)
            if osc is None:
                return None
            pats.update(osc)
        return sorted(pats)

    async def _install_filters(self) -> None:
        if not self.auto_filter or not self.two_way or not self._connected:
            return
        pats = self._filter_patterns()
        key = tuple(pats) if pats is not None else ("*",)
        if key == self._installed_filters:
            return
        self._enqueue(OscMessage("/eos/filter/clear", ()))
        if pats is not None:
            self._enqueue(OscMessage("/eos/filter/add", tuple(pats)))
        self._installed_filters = key

    def _refresh_filters(self) -> None:
        if self._connected and self.two_way and self.auto_filter and self._loop is not None:
            try:
                running = asyncio.get_running_loop()
            except RuntimeError:
                running = None
            if running is self._loop:
                self._run_void(self._install_filters())
            else:
                asyncio.run_coroutine_threadsafe(self._install_filters(), self._loop)

    def add_filter_source(self, source: Callable[[], Iterable[str]]) -> None:
        """Add a source of event patterns that the auto filters must let through."""
        self._filter_sources.append(source)
        self._refresh_filters()

    async def run_command(self, command: Command, mode: str, check: bool) -> CommandResult:
        """Send a built command. Used by the terminal methods; call those instead."""
        command.check_safe()
        reactive = mode == "enter" and check and self.two_way
        text = wire_text(command, mode, reactive_confirm=reactive)
        address = "/eos/newcmd" if mode in ("enter", "send") else "/eos/cmd"
        args = tuple(command.args)
        msg = OscMessage(address, (text, *args))
        result = CommandResult(text=text, args=args)
        if not reactive:
            self._enqueue(msg)
            return result
        w = self._watch("/eos/out/cmd")
        try:
            self._enqueue(msg)
            echo = await self._await_echo(w)
            if echo is None:
                return result
            line, flagged = echo
            confirm = "please confirm" in line.lower()
            if confirm and command.confirmed:
                self._enqueue(OscMessage("/eos/cmd", ("#",)))
                echo2 = await self._await_echo(w)
                if echo2 is not None:
                    line, flagged = echo2
                    confirm = False
            if confirm:
                self._enqueue(OscMessage("/eos/newcmd", ("",)))
                raise ConfirmationRequired(
                    f"Eos asked to confirm {command.preview()!r}; pass confirm=True",
                    text=command.preview(),
                    cmdline=line,
                )
            if flagged:
                reason = _cmd_error(line)
                raise CommandError(f"{command.preview()!r}: {reason}", text=command.preview(), cmdline=line)
            return CommandResult(text=text, args=args, cmdline=line, error=None)
        finally:
            self._unwatch(w)

    async def _await_echo(self, w: _Watcher) -> tuple[str, bool] | None:
        loop = asyncio.get_running_loop()
        end = loop.time() + CHECK_TIMEOUT
        last: tuple[str, bool] | None = None
        while True:
            remaining = end - loop.time()
            if remaining <= 0:
                return last
            try:
                m = await w.next(remaining, "command echo")
            except Timeout:
                return last
            line = str(m.args[0]) if m.args else ""
            flagged = bool(len(m.args) > 1 and _truthy(m.args[1]))
            last = (line, flagged)
            if flagged or "please confirm" in line.lower() or line.rstrip().endswith("#"):
                return last

    async def read_count(self, prefix: str) -> int:
        """Read how many items of a type Eos holds. Used by the read methods."""
        reply = await self._expect_one(f"/eos/out/get/{prefix}/count", f"/eos/get/{prefix}/count")
        return int(reply.args[0]) if reply.args else 0

    async def read_index(self, otype: str, prefix: str, index: int) -> ItemReply:
        """Read one item by its index. Used by the read methods."""
        scope = prefix.split("/")[1] if otype == "cue" and "/" in prefix else ""
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[ItemReply] = loop.create_future()
        wkey = (otype, scope, index)
        self._index_waiters[wkey] = fut
        try:
            self._enqueue(OscMessage(f"/eos/get/{prefix}/index/{index}", ()))
            return await asyncio.wait_for(fut, self.timeout + ITEM_SETTLE)
        except asyncio.TimeoutError:
            raise Timeout(f"no reply to /eos/get/{prefix}/index/{index} within {self.timeout}s") from None
        finally:
            self._index_waiters.pop(wkey, None)

    async def read_number(self, otype: str, path: str) -> ItemReply | None:
        """Read one item by its number, or `None` if Eos doesn't answer. Used by the read methods."""
        key = tuple(path.split("/")[1:])
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[ItemReply] = loop.create_future()
        bkey = (otype, key)
        self._key_waiters.setdefault(bkey, []).append(fut)
        try:
            self._enqueue(OscMessage(f"/eos/get/{path}", ()))
            return await asyncio.wait_for(fut, self.timeout + ITEM_SETTLE)
        except asyncio.TimeoutError:
            return None
        finally:
            waiters = self._key_waiters.get(bkey)
            if waiters and fut in waiters:
                waiters.remove(fut)
                if not waiters:
                    self._key_waiters.pop(bkey, None)

    async def read_collection(self, otype: str, prefix: str) -> list[Any]:
        """Read every item of a type, with up to 32 requests in flight. Used by `.all()` and `.list()`."""
        if self._dry:
            return []
        self._require_two_way("read show data")
        count = await self.read_count(prefix)
        sem = asyncio.Semaphore(READ_WINDOW)

        async def one(i: int) -> ItemReply:
            async with sem:
                return await self.read_index(otype, prefix, i)

        replies = await asyncio.gather(*(one(i) for i in range(count)))
        models = [build_model(r) for r in replies]
        if otype == "cue":
            return group_cue_parts(models)
        if otype == "patch":
            return sorted(models, key=lambda p: (p.channel, p.part))
        return models

    async def read_object(self, otype: str, path: str) -> Any:
        """Read one object by number. Used by `.get()`."""
        if self._dry:
            return [] if otype == "patch" and path.count("/") == 1 else None
        self._require_two_way("read show data")
        parts = path.split("/")
        if otype == "cue" and len(parts) == 3:
            base = await self.read_number("cue", f"{path}/0")
            if base is None:
                return None
            cue = build_model(base)
            if cue.part_count:
                found = [await self.read_number("cue", f"{path}/{p}") for p in range(1, cue.part_count + 1)]
                cues = [cue] + [build_model(r) for r in found if r is not None]
                return group_cue_parts(cues)[0]
            return cue
        if otype == "patch" and len(parts) == 2:
            first = await self.read_number("patch", f"{path}/1")
            if first is None:
                return []
            entries = [build_model(first)]
            for p in range(2, entries[0].part_count + 1):
                r = await self.read_number("patch", f"{path}/{p}")
                if r is not None:
                    entries.append(build_model(r))
            return entries
        reply = await self.read_number(otype, path)
        return None if reply is None else build_model(reply)

    async def learn_macro(self, number: str, commands: list[Any], label: str | None) -> None:
        """Record a macro with the Learn key. Used by `eos.macros.learn()`."""
        keys = ["Learn", "Macro", *list(number), "Enter"]
        for k in keys:
            await self.press(f"/eos/key/{k}")
        try:
            for c in commands:
                cmd = c if isinstance(c, Command) else Command(strict=self.strict).text(str(c))
                await self.run_command(cmd, "enter", False)
        finally:
            await self.press("/eos/key/Learn")
        if label is not None:
            self._enqueue(OscMessage(f"/eos/set/macro/{number}/label", (str(label),)))

    async def set_palette_flag(self, kind: str, number: str, flag: str, on: bool) -> CommandResult | None:
        """Set a palette's Absolute or Locked flag if it differs. Used by `set_absolute()` and `set_locked()`."""
        word = {
            "ip": "Intensity_Palette",
            "fp": "Focus_Palette",
            "cp": "Color_Palette",
            "bp": "Beam_Palette",
            "preset": "Preset",
        }[kind]
        if not self._dry:
            item = await self.read_object(kind, f"{kind}/{number}")
            if item is None:
                raise ValidationError(f"{word} {number} does not exist")
            if bool(getattr(item, flag)) == on:
                return None
        key = "Always_Absolute" if flag == "absolute" else "Lock"
        cmd = Command(strict=self.strict).text(f"{word} {number} {key}")
        return await self.run_command(cmd, "enter", True)

    async def channel_params(self, channel: int) -> dict[str, float | None]:
        """Select a channel and read its parameters. Used by `eos.channels[n].params()`."""
        self._require_two_way("read parameters")
        if not self._want_wheels:
            self._want_wheels = True
            await self._install_filters()
        w = self._watch("/eos/out/active/wheel/*")
        try:
            self._enqueue(OscMessage("/eos/newcmd", (f"Chan {channel}#",)))
            msgs = await w.collect(min(self.timeout, 0.5), 0.3)
            if not msgs:
                self._enqueue(OscMessage("/eos/newcmd", (f"Chan {channel} - {channel}#",)))
                await asyncio.sleep(0.3)
                while not w.queue.empty():
                    w.queue.get_nowait()
                self._enqueue(OscMessage("/eos/newcmd", (f"Chan {channel}#",)))
                msgs = await w.collect(self.timeout, 0.3)
        finally:
            self._unwatch(w)
        out: dict[str, float | None] = {}
        for m in sorted(msgs, key=lambda m: int(m.address.rsplit("/", 1)[1] or 0)):
            label = str(m.args[0]) if m.args else ""
            name, value = _wheel_label(label)
            if len(m.args) > 2 and isinstance(m.args[2], (int, float)):
                value = float(m.args[2])
            if name:
                out[name] = value
        return out

    async def patch_set(self, text: str) -> CommandResult:
        """Patch from the DMX patch display. Used by `eos.patch.set()`."""
        await self.press("/eos/key/open_dmx_patch")
        try:
            cmd = Command(strict=self.strict).text(text)
            return await self.run_command(cmd, "enter", True)
        finally:
            await self.press("/eos/key/Live")

    async def subscribe_params(self, names: list[str], on: bool = True) -> None:
        """Ask Eos to send parameter updates for the selected channels."""
        if not names:
            return
        self._want_params = True
        await self._install_filters()
        path = "/".join(n.strip().lower().replace(" ", "_") for n in names)
        self._enqueue(OscMessage(f"/eos/subscribe/param/{path}", (1 if on else 0,)))

    async def _wait_for(self, pattern: str, where: Callable[[Event], bool] | None, timeout: float | None) -> Event:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Event] = loop.create_future()

        def sink(ev: Event) -> None:
            if fut.done() or not fnmatch.fnmatchcase(ev.name, pattern):
                return
            try:
                if where is None or where(ev):
                    fut.set_result(ev)
            except Exception as exc:
                fut.set_exception(exc)

        self._temp_patterns.append(pattern)
        self._sinks.append(sink)
        await self._install_filters()
        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise Timeout(f"no {pattern!r} event within {timeout}s") from None
        finally:
            self.remove_sink(sink)
            with contextlib.suppress(ValueError):
                self._temp_patterns.remove(pattern)

    def on(self, pattern: str, handler: Handler | None = None) -> Any:
        """Register an event handler, as a decorator or directly. Handlers can be plain functions or coroutines.

        ```python
        @eos.on("cue.fired")
        async def fired(ev):
            print(ev.cue)
        ```
        """

        def register(fn: Handler) -> Handler:
            self._dispatcher.add(pattern, fn)
            self._refresh_filters()
            return fn

        return register(handler) if handler is not None else register

    def off(self, handler: Handler) -> None:
        """Remove a handler registered with `on`."""
        self._dispatcher.remove(handler)
        self._refresh_filters()

    async def events(self, pattern: str = "*") -> AsyncIterator[Event]:
        """Iterate over events matching `pattern`: `async for ev in eos.events("cue.*")`."""
        queue: asyncio.Queue[Event] = asyncio.Queue()

        def sink(ev: Event) -> None:
            if fnmatch.fnmatchcase(ev.name, pattern):
                queue.put_nowait(ev)

        self._sinks.append(sink)
        self._temp_patterns.append(pattern)
        await self._install_filters()
        try:
            while True:
                yield await queue.get()
        finally:
            self.remove_sink(sink)
            with contextlib.suppress(ValueError):
                self._temp_patterns.remove(pattern)

    @contextlib.asynccontextmanager
    async def hold(self, key: Key | str) -> AsyncIterator[None]:
        """Hold a key down for the duration of an `async with` block. It's released even if the block raises."""
        name, _ = key_name(key)
        self._enqueue(OscMessage(f"/eos/key/{name}", (1.0,)))
        self._held.add(name)
        try:
            yield
        finally:
            self._held.discard(name)
            with contextlib.suppress(EosConnectionError):
                self._enqueue(OscMessage(f"/eos/key/{name}", (0.0,)))

    @contextlib.asynccontextmanager
    async def as_user(self, user: int) -> AsyncIterator[None]:
        """Act as another Eos user for the duration of an `async with` block, then restore the previous user."""
        old = self._user
        await self.set_user(user)
        try:
            yield
        finally:
            with contextlib.suppress(EosConnectionError, Timeout):
                await self.set_user(old if old is not None else self.requested_user)

    @contextlib.contextmanager
    def dry_run(self) -> Iterator[list[OscMessage]]:
        """Send nothing inside this `with` block. Yields the list of messages that would have gone out."""
        self._sent.clear()
        self._dry += 1
        try:
            yield self._sent
        finally:
            self._dry -= 1


class _Watcher:
    def __init__(self, pattern: str, where: Callable[[OscMessage], bool] | None = None) -> None:
        self.pattern = pattern
        self.where = where
        self.queue: asyncio.Queue[OscMessage | BaseException] = asyncio.Queue()

    def __call__(self, msg: OscMessage) -> None:
        if _match(self.pattern, msg.address) and (self.where is None or self.where(msg)):
            self.queue.put_nowait(msg)

    def fail(self, exc: BaseException) -> None:
        self.queue.put_nowait(exc)

    async def next(self, timeout: float, what: str) -> OscMessage:
        try:
            item = await asyncio.wait_for(self.queue.get(), timeout)
        except asyncio.TimeoutError:
            raise Timeout(f"no reply to {what} within {timeout:.2f}s") from None
        if isinstance(item, BaseException):
            raise item
        return item

    async def collect(self, timeout: float, quiet: float) -> list[OscMessage]:
        out: list[OscMessage] = []
        try:
            out.append(await self.next(timeout, self.pattern))
        except Timeout:
            return out
        while True:
            try:
                out.append(await self.next(quiet, self.pattern))
            except Timeout:
                return out


def _truthy(v: Any) -> bool:
    if isinstance(v, str):
        return v.strip() not in ("", "0", "false", "False")
    return bool(v)


_WHEEL_RE = re.compile(r"^(.*?)\s*\[\s*([-+0-9.]+)\s*\]\s*$")


def _wheel_label(label: str) -> tuple[str, float | None]:
    m = _WHEEL_RE.match(label)
    if not m:
        return label.strip(), None
    try:
        return m.group(1).strip(), float(m.group(2))
    except ValueError:
        return m.group(1).strip(), None


__all__ = ["AsyncEos"]

_unused: tuple[Any, ...] = (Awaitable,)
