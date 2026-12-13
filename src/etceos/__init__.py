"""Script ETC Eos-family consoles and ETCnomad over Eos's OSC API.

Not affiliated with or endorsed by ETC. ETC and Eos are trademarks of Electronic Theatre Controls, Inc.
"""

from .aio import AsyncEos
from .client import Eos
from .command import Command, CommandResult
from .events import Event
from .exceptions import (
    CommandError,
    ConfirmationRequired,
    ConnectionLost,
    EosConnectionError,
    EosError,
    NotSupported,
    ProtocolError,
    Timeout,
    ValidationError,
)
from .keys import Key
from .models import EosVersion
from .ranges import ChannelSet

__version__ = "0.1.0"

__all__ = [
    "AsyncEos",
    "ChannelSet",
    "Command",
    "CommandError",
    "CommandResult",
    "ConfirmationRequired",
    "ConnectionLost",
    "Eos",
    "EosConnectionError",
    "EosError",
    "EosVersion",
    "Event",
    "Key",
    "NotSupported",
    "ProtocolError",
    "Timeout",
    "ValidationError",
    "__version__",
]
