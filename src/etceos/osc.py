from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pythonosc.osc_bundle import OscBundle
from pythonosc.osc_message import OscMessage as _PyOscMessage
from pythonosc.osc_message_builder import OscMessageBuilder

from .exceptions import ProtocolError

OscArg = int | float | str | bool | bytes | None


@dataclass(frozen=True)
class OscMessage:
    """One OSC message: an address and its arguments."""

    address: str
    args: tuple[Any, ...] = ()

    def __str__(self) -> str:
        if not self.args:
            return self.address
        return f"{self.address} " + ", ".join(repr(a) for a in self.args)

    def to_json(self) -> dict[str, Any]:
        """The message as a JSON-ready dict."""
        return {"address": self.address, "args": list(self.args)}


def encode(message: OscMessage) -> bytes:
    """Encode a message as an OSC packet."""
    builder = OscMessageBuilder(address=message.address)
    for arg in message.args:
        if isinstance(arg, bool):
            builder.add_arg(arg, OscMessageBuilder.ARG_TYPE_TRUE if arg else OscMessageBuilder.ARG_TYPE_FALSE)
        elif isinstance(arg, int):
            if -(2**31) <= arg < 2**31:
                builder.add_arg(arg, OscMessageBuilder.ARG_TYPE_INT)
            else:
                builder.add_arg(arg, OscMessageBuilder.ARG_TYPE_INT64)
        elif isinstance(arg, float):
            builder.add_arg(arg, OscMessageBuilder.ARG_TYPE_FLOAT)
        elif isinstance(arg, str):
            builder.add_arg(arg, OscMessageBuilder.ARG_TYPE_STRING)
        elif isinstance(arg, (bytes, bytearray)):
            builder.add_arg(bytes(arg), OscMessageBuilder.ARG_TYPE_BLOB)
        elif arg is None:
            builder.add_arg(None, OscMessageBuilder.ARG_TYPE_NIL)
        else:
            raise TypeError(f"cannot encode OSC argument {arg!r}")
    return bytes(builder.build().dgram)


def decode(packet: bytes) -> list[OscMessage]:
    """Decode an OSC packet (a message or a bundle) into messages."""
    try:
        if OscBundle.dgram_is_bundle(packet):
            out: list[OscMessage] = []
            for content in OscBundle(packet):
                if isinstance(content, OscBundle):
                    out.extend(decode(content.dgram))
                else:
                    out.append(OscMessage(content.address, tuple(content.params)))
            return out
        msg = _PyOscMessage(packet)
        return [OscMessage(msg.address, tuple(msg.params))]
    except Exception as exc:
        raise ProtocolError(f"cannot parse OSC packet: {exc}", [packet]) from exc
