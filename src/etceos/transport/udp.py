from __future__ import annotations

import asyncio

from ..exceptions import EosConnectionError


class _Listener(asyncio.DatagramProtocol):
    def __init__(self, queue: asyncio.Queue[bytes | None]) -> None:
        self.queue = queue

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self.queue.put_nowait(data)

    def connection_lost(self, exc: Exception | None) -> None:
        self.queue.put_nowait(None)


class UdpTransport:
    """UDP: send to Eos's RX port and, with `listen_port`, listen on the port Eos's TX points at."""

    def __init__(
        self, host: str, port: int = 8000, listen_port: int | None = 8001, listen_host: str = "0.0.0.0"
    ) -> None:
        self.host = host
        self.port = port
        self.listen_port = listen_port
        self.listen_host = listen_host
        self.two_way = listen_port is not None
        self._send: asyncio.DatagramTransport | None = None
        self._recv: asyncio.DatagramTransport | None = None
        self._queue: asyncio.Queue[bytes | None] = asyncio.Queue()

    def describe(self) -> str:
        """A short description for logs and errors."""
        listen = f", listening on {self.listen_port}" if self.listen_port else ", send-only"
        return f"udp://{self.host}:{self.port}{listen}"

    async def connect(self) -> None:
        """Open the sending socket and, if two-way, the listener."""
        loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue()
        try:
            self._send, _ = await loop.create_datagram_endpoint(
                asyncio.DatagramProtocol, remote_addr=(self.host, self.port)
            )
            if self.listen_port is not None:
                self._recv, _ = await loop.create_datagram_endpoint(
                    lambda: _Listener(self._queue), local_addr=(self.listen_host, self.listen_port)
                )
        except OSError as exc:
            await self.close()
            raise EosConnectionError(
                f"cannot open UDP to {self.host}:{self.port} / listen {self.listen_port}: {exc}. "
                "Is OSC RX/TX enabled in Setup > System > Show Control?"
            ) from exc

    async def send(self, packet: bytes) -> None:
        """Send one packet."""
        if self._send is None:
            raise EOFError("not connected")
        self._send.sendto(packet)

    async def receive(self) -> bytes:
        """Return the next packet. Send-only transports wait forever."""
        if not self.two_way:
            await asyncio.Event().wait()
        data = await self._queue.get()
        if data is None:
            raise EOFError("listener closed")
        return data

    async def close(self) -> None:
        """Close both sockets."""
        for t in (self._send, self._recv):
            if t is not None:
                t.close()
        self._send = self._recv = None
