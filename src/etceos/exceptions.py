from __future__ import annotations

from typing import Any


class EosError(Exception):
    """Base class for every etceos error."""


class EosConnectionError(EosError, ConnectionError):
    """Could not connect. The message names the host, port and likely cause."""


class ConnectionLost(EosConnectionError):
    """The link dropped. The call that raised this was not sent."""


class Timeout(EosError, TimeoutError):
    """No reply arrived in time."""


class CommandError(EosError):
    """Eos flagged the command. `text` is what was sent and `cmdline` is Eos's echo."""

    def __init__(self, message: str, *, text: str = "", cmdline: str | None = None) -> None:
        super().__init__(message)
        self.text = text
        self.cmdline = cmdline


class ConfirmationRequired(CommandError):
    """Eos asked to confirm ("Please Confirm") and the call didn't pass `confirm=True`. The waiting line is cleared."""


class ValidationError(EosError, ValueError):
    """A bad value, range or order, caught before anything was sent."""


class ProtocolError(EosError):
    """A reply couldn't be parsed. `messages` holds the raw messages."""

    def __init__(self, message: str, messages: Any = ()) -> None:
        super().__init__(message)
        self.messages = tuple(messages)


class NotSupported(EosError):
    """Needs a two-way connection or a newer Eos."""


__all__ = [
    "CommandError",
    "ConfirmationRequired",
    "ConnectionLost",
    "EosConnectionError",
    "EosError",
    "NotSupported",
    "ProtocolError",
    "Timeout",
    "ValidationError",
]
