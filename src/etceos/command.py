from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any, Protocol

from .exceptions import ValidationError
from .keys import Key, key_name
from .ranges import ChannelSet

if TYPE_CHECKING:
    pass

log = logging.getLogger("etceos")

TimeLike = int | float | timedelta
NumberLike = int | float | str | Decimal

DANGEROUS_WORDS = ("new_show", "reset_system", "clear_show")

_SEL = "selection"
_NUM = "number"
_THRU = "thru"
_AT = "at"
_LEVEL = "level"
_OTHER = "other"


class CommandExecutor(Protocol):
    """Anything that can run a `Command`: `Eos` and `AsyncEos`."""

    @property
    def strict(self) -> bool:
        """True when numbers and ranges are checked."""

    @property
    def default_cue_list(self) -> int:
        """The cue list used when a command doesn't name one."""

    def _execute_command(self, command: Command, mode: str, check: bool) -> Any: ...


@dataclass(frozen=True)
class CommandResult:
    """What a terminal method sent and what Eos echoed.

    `cmdline` is the line as Eos echoed it (`LIVE: Chan 1 @ 50 #`), or `None` when no echo arrived. `error` holds
    Eos's reason when it flagged the command.
    """

    text: str
    args: tuple[Any, ...] = ()
    cmdline: str | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        """True when Eos reported no error."""
        return self.error is None


def format_number(value: NumberLike, *, max_decimals: int | None = None, what: str = "number") -> str:
    """Format a number without trailing zeros: 1.50 becomes `1.5`, 3.0 becomes `3`."""
    if isinstance(value, bool):
        raise ValidationError(f"{what} must be a number, not a bool")
    try:
        d = Decimal(str(value).strip())
    except InvalidOperation:
        raise ValidationError(f"{what} must be a number, got {value!r}") from None
    if not d.is_finite():
        raise ValidationError(f"{what} must be finite, got {value!r}")
    if d == d.to_integral_value():
        return str(int(d))
    text = format(d.normalize(), "f")
    if max_decimals is not None:
        decimals = len(text.split(".", 1)[1])
        if decimals > max_decimals:
            raise ValidationError(f"{what} {value!r} has more than {max_decimals} decimal places")
    return text


def format_cue_number(value: NumberLike) -> str:
    """Format a cue number. More than three decimal places raises `ValidationError`."""
    text = format_number(value, max_decimals=3, what="cue number")
    if Decimal(text) <= 0:
        raise ValidationError(f"cue number must be positive, got {value!r}")
    return text


def format_time(value: TimeLike) -> str:
    """Format a time in seconds (an int, float or `timedelta`)."""
    seconds: float | int
    if isinstance(value, timedelta):
        seconds = value.total_seconds()
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        seconds = value
    else:
        raise ValidationError(f"time must be seconds or a timedelta, got {value!r}")
    if seconds < 0:
        raise ValidationError(f"time cannot be negative, got {value!r}")
    return format_number(round(float(seconds), 3), what="time")


def _positive_int(value: Any, what: str, strict: bool) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        else:
            raise ValidationError(f"{what} must be an int, got {value!r}")
    number = int(value)
    if strict and number < 1:
        raise ValidationError(f"{what} numbers start at 1, got {number}")
    return number


def _object_number(value: NumberLike, what: str) -> str:
    text = format_number(value, max_decimals=3, what=what)
    if Decimal(text) <= 0:
        raise ValidationError(f"{what} must be positive, got {value!r}")
    return text


@dataclass(frozen=True)
class Command:
    """An immutable Eos command line. Each method returns a new `Command`; nothing is sent until a terminal method
    runs.

    User-supplied strings travel as `%N` OSC arguments and are never pasted into the command text.
    """

    tokens: tuple[str, ...] = ()
    args: tuple[Any, ...] = ()
    executor: CommandExecutor | None = field(default=None, repr=False, compare=False)
    destructive: str | None = None
    confirmed: bool = False
    strict: bool = True
    _kinds: tuple[str, ...] = field(default=(), repr=False)
    _selected: bool = field(default=False, repr=False)
    _raw: bool = field(default=False, repr=False)

    def _push(self, text: str, kind: str = _OTHER, *, args: tuple[Any, ...] = (), **changes: Any) -> Command:
        return replace(
            self,
            tokens=(*self.tokens, text),
            _kinds=(*self._kinds, kind),
            args=self.args + args,
            **changes,
        )

    @property
    def _last(self) -> str | None:
        return self._kinds[-1] if self._kinds else None

    def _cue_list(self) -> int:
        return self.executor.default_cue_list if self.executor is not None else 1

    def _placeholder(self) -> str:
        return f"%{len(self.args) + 1}"

    def _need_selection(self, word: str) -> None:
        if self._raw:
            return
        if not self._selected:
            raise ValidationError(f"{word} needs a selection first (Chan, Group, Address, Sub...)")

    def _select(self, text: str) -> Command:
        return self._push(text, _SEL, _selected=True)

    def _cue_ref(self, number: NumberLike, list: int | None, part: int | None = None) -> str:
        list_no = self._cue_list() if list is None else _positive_int(list, "cue list", True)
        text = f"Cue {list_no} / {format_cue_number(number)}"
        if part is not None:
            text += f" Part {_positive_int(part, 'part', True)}"
        return text

    def chan(self, channels: int | Iterable[int] | ChannelSet | str) -> Command:
        """Select channels: `Chan 1 Thru 4 + 7`. Accepts an int, iterable, `range`, `ChannelSet` or range string."""
        cs = ChannelSet(channels)
        if not cs:
            raise ValidationError("no channels given")
        for c in cs:
            _positive_int(c, "channel", self.strict)
        return self._select(f"Chan {cs.to_eos()}")

    channel = chan

    def group(self, number: NumberLike) -> Command:
        """Select a group: `Group <n>`."""
        return self._select(f"Group {_object_number(number, 'group')}")

    def addr(self, universe_or_address: int, address: int | None = None) -> Command:
        """Select an address: `Address <n>` or `Address <universe> / <n>`."""
        if address is None:
            a = _positive_int(universe_or_address, "address", self.strict)
            return self._select(f"Address {a}")
        u = _positive_int(universe_or_address, "universe", self.strict)
        a = _positive_int(address, "address", self.strict)
        if self.strict and a > 512:
            raise ValidationError(f"address within a universe must be 1-512, got {a}")
        return self._select(f"Address {u} / {a}")

    address = addr

    def thru(self, n: int) -> Command:
        """`Thru <n>`. Must follow a number."""
        if self._last == _THRU or (len(self._kinds) >= 2 and self._kinds[-2] == _THRU):
            raise ValidationError("Thru cannot follow Thru")
        if self._last not in (_SEL, _NUM):
            raise ValidationError("Thru must follow a number")
        n = _positive_int(n, "channel", self.strict)
        return self._push("Thru", _THRU)._push(str(n), _NUM)

    def plus(self, n: int | Iterable[int] | ChannelSet) -> Command:
        """`+ <n>`: add channels to the selection."""
        if self._last in (_THRU, _AT):
            raise ValidationError("+ cannot follow Thru or At")
        cs = ChannelSet(n)
        return self._push("+", _OTHER)._push(cs.to_eos(), _NUM, _selected=True)

    def minus(self, n: int | Iterable[int] | ChannelSet) -> Command:
        """`- <n>`: remove channels from the selection."""
        if self._last in (_THRU, _AT):
            raise ValidationError("- cannot follow Thru or At")
        cs = ChannelSet(n)
        return self._push("-", _OTHER)._push(cs.to_eos(), _NUM)

    def next(self) -> Command:
        """`Next`."""
        return self._push("Next", _SEL, _selected=True)

    def last(self) -> Command:
        """`Last`."""
        return self._push("Last", _SEL, _selected=True)

    def _level(self, level: NumberLike) -> str:
        text = format_number(level, what="level")
        if self.strict and not (0 <= Decimal(text) <= 100):
            raise ValidationError(f"level must be 0-100, got {level!r}")
        return text

    def _at_check(self) -> None:
        self._need_selection("At")
        if self._last == _AT:
            raise ValidationError("At cannot follow At")

    def at(self, level: NumberLike) -> Command:
        """Set a level: `At <level>`, 0 to 100. Needs a selection."""
        self._at_check()
        return self._push("At", _AT)._push(self._level(level), _LEVEL)

    def at_plus(self, n: NumberLike) -> Command:
        """Raise the level: `At + <n>`."""
        self._at_check()
        return self._push("At", _AT)._push(f"+ {self._level(n)}", _LEVEL)

    def at_minus(self, n: NumberLike) -> Command:
        """Lower the level: `At - <n>`."""
        self._at_check()
        return self._push("At", _AT)._push(f"- {self._level(n)}", _LEVEL)

    def full(self) -> Command:
        """`Full`."""
        self._need_selection("Full")
        return self._push("Full", _LEVEL)

    def out(self) -> Command:
        """`Out`."""
        self._need_selection("Out")
        return self._push("Out", _LEVEL)

    def home(self) -> Command:
        """`Home`."""
        self._need_selection("Home")
        return self._push("Home", _LEVEL)

    def ip(self, n: NumberLike) -> Command:
        """`Intensity_Palette <n>`."""
        return self._push(f"Intensity_Palette {_object_number(n, 'palette')}")

    def fp(self, n: NumberLike) -> Command:
        """`Focus_Palette <n>`."""
        return self._push(f"Focus_Palette {_object_number(n, 'palette')}")

    def cp(self, n: NumberLike) -> Command:
        """`Color_Palette <n>`."""
        return self._push(f"Color_Palette {_object_number(n, 'palette')}")

    def bp(self, n: NumberLike) -> Command:
        """`Beam_Palette <n>`."""
        return self._push(f"Beam_Palette {_object_number(n, 'palette')}")

    intensity_palette = ip
    focus_palette = fp
    color_palette = cp
    beam_palette = bp

    def preset(self, n: NumberLike) -> Command:
        """`Preset <n>`."""
        return self._push(f"Preset {_object_number(n, 'preset')}")

    def cue(self, number: NumberLike, list: int | None = None, part: int | None = None) -> Command:
        """`Cue <list> / <number>`, with `Part <n>` if given. The list is always included."""
        return self._push(self._cue_ref(number, list, part))

    def part(self, n: int) -> Command:
        """`Part <n>`."""
        return self._push(f"Part {_positive_int(n, 'part', True)}")

    def sub(self, n: NumberLike) -> Command:
        """`Sub <n>`."""
        return self._select(f"Sub {_object_number(n, 'sub')}")

    def macro(self, n: NumberLike) -> Command:
        """`Macro <n>`."""
        return self._push(f"Macro {_object_number(n, 'macro')}")

    def fx(self, n: NumberLike) -> Command:
        """`Effect <n>`."""
        return self._push(f"Effect {_object_number(n, 'effect')}")

    effect = fx

    def record(self) -> Command:
        """`Record`."""
        return self._push("Record")

    def update(self) -> Command:
        """`Update`."""
        return self._push("Update")

    def time(self, seconds: TimeLike) -> Command:
        """`Time <seconds>`. On Eos this sets only the up time."""
        return self._push(f"Time {format_time(seconds)}")

    def delay(self, seconds: TimeLike) -> Command:
        """`Delay <seconds>`."""
        return self._push(f"Delay {format_time(seconds)}")

    def follow(self, seconds: TimeLike) -> Command:
        """`Follow <seconds>`."""
        return self._push(f"Follow {format_time(seconds)}")

    def hang(self, seconds: TimeLike) -> Command:
        """`Hang <seconds>`."""
        return self._push(f"Hang {format_time(seconds)}")

    def sneak(self, seconds: TimeLike | None = None) -> Command:
        """`Sneak`, or `Sneak <seconds>`."""
        return self._push("Sneak" if seconds is None else f"Sneak {format_time(seconds)}")

    def label(self, text: str) -> Command:
        """`Label %N`. The text travels as an OSC argument, so it can't run a command."""
        if not isinstance(text, str):
            raise ValidationError(f"label must be a string, got {text!r}")
        return self._push(f"Label {self._placeholder()}", args=(text,))

    def link(self, cue: NumberLike, list: int | None = None) -> Command:
        """`Link <cue>`, or `Link <list> / <cue>`."""
        if list is None:
            return self._push(f"Link {format_cue_number(cue)}")
        return self._push(f"Link {_positive_int(list, 'cue list', True)} / {format_cue_number(cue)}")

    def block(self) -> Command:
        """`Block`."""
        return self._push("Block")

    def assert_(self) -> Command:
        """`Assert`."""
        return self._push("Assert")

    def mark(self) -> Command:
        """`Mark`."""
        return self._push("Mark")

    def copy_to(self, n: NumberLike) -> Command:
        """`Copy_To <n>`."""
        return self._push(f"Copy_To {format_number(n, max_decimals=3)}")

    def move_to(self, n: NumberLike, confirm: bool = False) -> Command:
        """`Move_To <n>`. Needs `confirm=True`."""
        return self._push(
            f"Move_To {format_number(n, max_decimals=3)}", destructive="Move_To", confirmed=self.confirmed or confirm
        )

    def delete(self, confirm: bool = False) -> Command:
        """`Delete`. Needs `confirm=True`."""
        return self._push("Delete", destructive="Delete", confirmed=self.confirmed or confirm)

    def record_only(self) -> Command:
        """`Record_Only`."""
        return self._push("Record_Only")

    def trace(self) -> Command:
        """`Trace`."""
        return self._push("Trace")

    def cue_only(self) -> Command:
        """`Cue_Only`."""
        return self._push("Cue_Only")

    def confirm(self) -> Command:
        """Mark the command as confirmed, for destructive commands."""
        return replace(self, confirmed=True)

    def key(self, key: Key | str) -> Command:
        """Add any key by name: `.key(Key.FULL)` or `.key("Full")`."""
        name, known = key_name(key)
        if not known:
            log.warning("unknown Eos key %r", name)
        if name.lower() == "at":
            self._at_check()
            return self._push("At", _AT)
        return self._push(name)

    def text(self, text: str, *args: Any) -> Command:
        """Add raw command text. `%1`, `%2`... in it refer to `args`, renumbered after any existing arguments."""
        offset = len(self.args)
        if offset and args:
            text = re.sub(r"%(\d+)", lambda m: f"%{int(m.group(1)) + offset}", text)
        return self._push(text, args=tuple(args), _raw=True, _selected=True)

    @property
    def command_text(self) -> str:
        """The command text as sent, with `%N` placeholders."""
        return " ".join(t for t in self.tokens if t)

    def preview(self) -> str:
        """The command text with its arguments filled in, for display. Never sends."""
        args = self.args

        def fill(m: re.Match[str]) -> str:
            i = int(m.group(1)) - 1
            return str(args[i]) if 0 <= i < len(args) else m.group(0)

        return re.sub(r"%(\d+)", fill, self.command_text)

    def __str__(self) -> str:
        return self.preview()

    def check_safe(self) -> None:
        """Raise `ValidationError` if the command is destructive and not confirmed."""
        if self.destructive and not self.confirmed:
            raise ValidationError(f"{self.destructive} is destructive: pass confirm=True to send {self.preview()!r}")

    def _exec(self, mode: str, check: bool) -> Any:
        if not self.tokens:
            raise ValidationError("empty command")
        self.check_safe()
        if self.executor is None:
            raise ValidationError("this command is not bound to a connection; use eos.chan(...) etc.")
        return self.executor._execute_command(self, mode, check)

    def enter(self, check: bool = True) -> Any:
        """Send with Enter (`/eos/newcmd "<text>#"`) and return a `CommandResult`.

        With `check=True` on a two-way connection, waits up to 0.5 s for the echo and raises `CommandError` if Eos
        flags the command.
        """
        return self._exec("enter", check)

    def send(self) -> Any:
        """Send without Enter (`/eos/newcmd "<text>"`), leaving the line for the operator."""
        return self._exec("send", False)

    def append(self, enter: bool = True) -> Any:
        """Add to the current command line (`/eos/cmd`) instead of clearing it."""
        return self._exec("append_enter" if enter else "append", False)


def wire_text(command: Command, mode: str, reactive_confirm: bool = False) -> str:
    """The text a terminal method sends for `command`."""
    text = command.command_text
    if mode in ("enter", "append_enter"):
        text += "#"
        if command.destructive == "Delete" and command.confirmed and not reactive_confirm:
            text += "#"
    return text


def is_dangerous_raw(text: str) -> str | None:
    """Return the show-wiping word in raw text (`New_Show`, `Reset_System`, `Clear_Show`), if any."""
    low = text.lower().replace(" ", "_")
    for word in DANGEROUS_WORDS:
        if word in low:
            return word
    return None
