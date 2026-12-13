from __future__ import annotations

import asyncio


class NullTransport:
    """The dry-run transport: records every packet and sends nothing."""

    two_way = False

    def __init__(self) -> None:
        self.packets: list[bytes] = []

    def describe(self) -> str:
        """A short description for logs and errors."""
        return "dry run (nothing is sent)"

    async def connect(self) -> None:
        """Does nothing."""
        return None

    async def send(self, packet: bytes) -> None:
        """Record the packet."""
        self.packets.append(packet)

    async def receive(self) -> bytes:
        """Wait forever: nothing is ever received."""
        await asyncio.Event().wait()
        raise EOFError

    async def close(self) -> None:
        """Does nothing."""
        return None
