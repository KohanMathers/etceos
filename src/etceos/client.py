from __future__ import annotations

import asyncio
import contextlib
import fnmatch
import logging
import queue
import threading
from collections.abc import Callable, Iterator
from typing import Any

from ._api import Facade
from .aio import AsyncEos
from .events import Dispatcher, Event, Handler
from .exceptions import EosConnectionError, Timeout
from .keys import Key, key_name
from .osc import OscMessage

log = logging.getLogger("etceos")

_STOP = object()


class Eos(Facade):
    """The blocking client.

    ```python
    with Eos("10.101.100.101") as eos:
        eos.chan(1).at(50).enter()
    ```

    Methods are thread-safe. Each `Eos` runs its own event-loop thread; create one per console. Handlers registered
    with `on` run on one dispatch thread, in arrival order.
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
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise RuntimeError("Eos is the blocking client and cannot run inside an event loop; use AsyncEos")
        self._core = AsyncEos(
            host=host,
            transport=transport,
            port=port,
            framing=framing,
            listen_port=listen_port,
            user=user,
            timeout=timeout,
            dry_run=dry_run,
            auto_reconnect=auto_reconnect,
            strict=strict,
            rate_limit=rate_limit,
            auto_filter=auto_filter,
            default_cue_list=default_cue_list,
        )
        self._loop = asyncio.new_event_loop()
        self._loop_thread = threading.Thread(target=self._loop.run_forever, name="etceos-loop", daemon=True)
        self._loop_thread.start()
        self._dispatcher = Dispatcher()
        self._events: queue.Queue[Any] = queue.Queue()
        self._dispatch_thread = threading.Thread(target=self._dispatch_loop, name="etceos-dispatch", daemon=True)
        self._dispatch_thread.start()
        self._closed = False
        self._core.add_sink(self._sink)
        self._core._filter_sources.append(lambda: self._dispatcher.patterns)
        self._init_api()

    def __repr__(self) -> str:
        return repr(self._core).replace("<AsyncEos", "<Eos", 1)

    def _run(self, awaitable: Any) -> Any:
        if self._closed:
            if asyncio.iscoroutine(awaitable):
                awaitable.close()
            raise EosConnectionError("this Eos client is closed")
        current = threading.current_thread()
        if current is self._loop_thread:
            raise RuntimeError("blocking Eos call from the etceos loop thread would deadlock")
        if current is self._dispatch_thread:
            log.warning("blocking Eos call inside an event handler stalls later events")
        if not asyncio.iscoroutine(awaitable):

            async def wrap() -> Any:
                return await awaitable

            awaitable = wrap()
        return asyncio.run_coroutine_threadsafe(awaitable, self._loop).result()

    def _run_void(self, value: Any) -> None:
        if asyncio.iscoroutine(value):
            self._run(value)

    def _set(self, address: str, *args: Any) -> Any:
        return self._run(self._core.send(address, *args))

    def _sink(self, ev: Event) -> None:
        if self._dispatcher.matching(ev):
            self._events.put(ev)

    def _dispatch_loop(self) -> None:
        while True:
            ev = self._events.get()
            if ev is _STOP:
                return
            self._dispatcher.dispatch_sync(ev)

    def __enter__(self) -> Eos:
        if not self.connected:
            try:
                self.connect()
            except BaseException:
                self.close()
                raise
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def connect(self) -> Eos:
        """Connect over TCP 3037 (by default), ping, read the version and claim a user. Returns `self`."""
        self._run(self._core.connect())
        return self

    def close(self) -> None:
        """Release held keys, close the socket and stop the client's threads."""
        if self._closed:
            return
        with contextlib.suppress(Exception):
            self._run(self._core.close())
        self._closed = True
        self._events.put(_STOP)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._loop_thread.join(timeout=2)
        if threading.current_thread() is not self._dispatch_thread:
            self._dispatch_thread.join(timeout=2)
        with contextlib.suppress(RuntimeError):
            self._loop.close()

    def on(self, pattern: str, handler: Handler | None = None) -> Any:
        """Register an event handler, as a decorator or directly.

        ```python
        @eos.on("cue.fired")
        def fired(ev):
            print(ev.list, ev.cue, ev.label)
        ```
        """

        def register(fn: Handler) -> Handler:
            self._dispatcher.add(pattern, fn)
            self._loop.call_soon_threadsafe(self._core._refresh_filters)
            return fn

        return register(handler) if handler is not None else register

    def off(self, handler: Handler) -> None:
        """Remove a handler registered with `on`."""
        self._dispatcher.remove(handler)
        self._loop.call_soon_threadsafe(self._core._refresh_filters)

    def events(self, pattern: str = "*", timeout: float | None = None) -> Iterator[Event]:
        """A blocking iterator over events matching `pattern`. With `timeout`, it stops after that many seconds with no
        event.
        """
        q: queue.Queue[Event] = queue.Queue()

        def sink(ev: Event) -> None:
            if fnmatch.fnmatchcase(ev.name, pattern):
                q.put(ev)

        def add() -> None:
            self._core._sinks.append(sink)
            self._core._temp_patterns.append(pattern)
            self._core._refresh_filters()

        def remove() -> None:
            self._core.remove_sink(sink)
            with contextlib.suppress(ValueError):
                self._core._temp_patterns.remove(pattern)

        self._loop.call_soon_threadsafe(add)
        try:
            while True:
                try:
                    yield q.get(timeout=timeout)
                except queue.Empty:
                    return
        finally:
            if not self._closed:
                self._loop.call_soon_threadsafe(remove)

    @contextlib.contextmanager
    def hold(self, key: Key | str) -> Iterator[None]:
        """Hold a key down for the duration of a `with` block. It's released even if the block raises."""
        name, _ = key_name(key)
        self._run(self._core.send(f"/eos/key/{name}", 1.0))
        self._core._held.add(name)
        try:
            yield
        finally:
            self._core._held.discard(name)
            with contextlib.suppress(EosConnectionError):
                self._run(self._core.send(f"/eos/key/{name}", 0.0))

    @contextlib.contextmanager
    def as_user(self, user: int) -> Iterator[None]:
        """Act as another Eos user for the duration of a `with` block, then restore the previous user."""
        old = self._core._user
        self._run(self._core.set_user(user))
        try:
            yield
        finally:
            with contextlib.suppress(EosConnectionError, Timeout):
                self._run(self._core.set_user(old if old is not None else self._core.requested_user))

    @contextlib.contextmanager
    def dry_run(self) -> Iterator[list[OscMessage]]:
        """Send nothing inside this `with` block. Yields the list of messages that would have gone out."""
        with self._core.dry_run() as sent:
            yield sent

    def call_soon(self, fn: Callable[[], Any]) -> None:
        """Run `fn` on the client's event-loop thread. For advanced use."""
        self._loop.call_soon_threadsafe(fn)


__all__ = ["Eos"]
