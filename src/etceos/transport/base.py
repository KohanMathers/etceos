from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class Transport(Protocol):
    """A packet transport. Framing is the transport's job; it sends and receives whole OSC packets."""

    two_way: bool

    async def connect(self) -> None:
        """Open the connection."""

    async def send(self, packet: bytes) -> None:
        """Send one OSC packet."""

    async def receive(self) -> bytes:
        """Return the next packet. Raises `EOFError` when the link closes."""

    async def close(self) -> None:
        """Close the connection."""

    def describe(self) -> str:
        """A short description for logs and errors."""
