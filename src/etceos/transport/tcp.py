from __future__ import annotations

import asyncio
import struct

from ..exceptions import EosConnectionError

SLIP_END = 0xC0
SLIP_ESC = 0xDB
SLIP_ESC_END = 0xDC
SLIP_ESC_ESC = 0xDD


def slip_encode(packet: bytes) -> bytes:
    """Frame one packet with SLIP, double-END style as OSC 1.1 recommends."""
    out = bytearray([SLIP_END])
    for b in packet:
        if b == SLIP_END:
            out += bytes([SLIP_ESC, SLIP_ESC_END])
        elif b == SLIP_ESC:
            out += bytes([SLIP_ESC, SLIP_ESC_ESC])
        else:
            out.append(b)
    out.append(SLIP_END)
    return bytes(out)


class SlipDecoder:
    """Incremental SLIP decoder: feed it bytes, get whole packets back."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self._escape = False

    def feed(self, data: bytes) -> list[bytes]:
        """Add bytes and return any packets they complete."""
        packets: list[bytes] = []
        for b in data:
            if self._escape:
                self._escape = False
                if b == SLIP_ESC_END:
                    self._buf.append(SLIP_END)
                elif b == SLIP_ESC_ESC:
                    self._buf.append(SLIP_ESC)
                else:
                    self._buf.append(b)
            elif b == SLIP_ESC:
                self._escape = True
            elif b == SLIP_END:
                if self._buf:
                    packets.append(bytes(self._buf))
                    self._buf.clear()
            else:
                self._buf.append(b)
        return packets


def length_encode(packet: bytes) -> bytes:
    """Frame one packet with an int32 length prefix (OSC 1.0)."""
    return struct.pack(">i", len(packet)) + packet


class LengthDecoder:
    """Incremental decoder for int32 length-prefixed packets."""

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, data: bytes) -> list[bytes]:
        """Add bytes and return any packets they complete."""
        self._buf += data
        packets: list[bytes] = []
        while len(self._buf) >= 4:
            (size,) = struct.unpack(">i", self._buf[:4])
            if size < 0:
                self._buf.clear()
                break
            if len(self._buf) < 4 + size:
                break
            packets.append(bytes(self._buf[4 : 4 + size]))
            del self._buf[: 4 + size]
        return packets


class TcpTransport:
    """TCP with SLIP (OSC 1.1) or packet-length (OSC 1.0) framing."""

    two_way = True

    def __init__(self, host: str, port: int, framing: str = "slip", connect_timeout: float = 5.0) -> None:
        if framing not in ("slip", "length"):
            raise ValueError("framing must be 'slip' or 'length'")
        self.host = host
        self.port = port
        self.framing = framing
        self.connect_timeout = connect_timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._decoder: SlipDecoder | LengthDecoder = SlipDecoder() if framing == "slip" else LengthDecoder()
        self._pending: list[bytes] = []

    def describe(self) -> str:
        """A short description for logs and errors."""
        return f"tcp://{self.host}:{self.port} ({self.framing})"

    async def connect(self) -> None:
        """Connect. Raises `EosConnectionError` with a hint about the likely cause."""
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), self.connect_timeout
            )
        except (OSError, asyncio.TimeoutError) as exc:
            hint = "Is Third Party OSC enabled? Is this Eos v3.1+?"
            if self.port == 3032:
                hint = "Is OSC RX/TX enabled in Setup > System > Show Control?"
            raise EosConnectionError(
                f"cannot connect to Eos at {self.host}:{self.port}: {exc or type(exc).__name__}. {hint}"
            ) from exc
        self._decoder = SlipDecoder() if self.framing == "slip" else LengthDecoder()
        self._pending.clear()

    async def send(self, packet: bytes) -> None:
        """Frame and send one packet."""
        if self._writer is None:
            raise EOFError("not connected")
        frame = slip_encode(packet) if self.framing == "slip" else length_encode(packet)
        self._writer.write(frame)
        await self._writer.drain()

    async def receive(self) -> bytes:
        """Return the next packet. Raises `EOFError` when the console closes the connection."""
        if self._reader is None:
            raise EOFError("not connected")
        while not self._pending:
            data = await self._reader.read(65536)
            if not data:
                raise EOFError("connection closed by Eos")
            self._pending.extend(self._decoder.feed(data))
        return self._pending.pop(0)

    async def close(self) -> None:
        """Close the connection."""
        writer, self._writer, self._reader = self._writer, None, None
        if writer is not None:
            writer.close()
            try:
                await writer.wait_closed()
            except (OSError, asyncio.CancelledError):
                pass
