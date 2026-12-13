from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import Union

ChannelsLike = Union[int, str, range, Iterable[int], "ChannelSet"]

_TOKEN = re.compile(r"\s*(thru|\+|-|,|\d+)\s*", re.IGNORECASE)


class ChannelSet:
    """An immutable, sorted set of channel numbers.

    Accepts an int, a `range`, an iterable of ints, another `ChannelSet`, or a string in reply syntax (`"1-5,8"`) or
    command syntax (`"1 Thru 5 + 8"`). Supports `in`, iteration, `len()`, `|` and `-`.
    """

    __slots__ = ("_channels",)

    def __init__(self, channels: ChannelsLike | None = None) -> None:
        if channels is None:
            values: Iterable[int] = ()
        elif isinstance(channels, ChannelSet):
            values = channels._channels
        elif isinstance(channels, bool):
            raise TypeError("channels cannot be a bool")
        elif isinstance(channels, int):
            values = (channels,)
        elif isinstance(channels, str):
            values = _parse(channels)
        else:
            values = channels
        out = set()
        for item in values:
            v: object = item
            if isinstance(v, float) and v.is_integer():
                v = int(v)
            if isinstance(v, bool) or not isinstance(v, int):
                raise TypeError(f"channel numbers must be ints, got {item!r}")
            out.add(v)
        self._channels: tuple[int, ...] = tuple(sorted(out))

    @classmethod
    def parse(cls, text: str) -> ChannelSet:
        """Parse a range string."""
        return cls(text)

    def runs(self) -> list[tuple[int, int]]:
        """Consecutive runs as `(first, last)` pairs."""
        runs: list[tuple[int, int]] = []
        for c in self._channels:
            if runs and c == runs[-1][1] + 1:
                runs[-1] = (runs[-1][0], c)
            else:
                runs.append((c, c))
        return runs

    def to_eos(self) -> str:
        """Command-line syntax: `1 Thru 4 + 7`."""
        return " + ".join(str(a) if a == b else f"{a} Thru {b}" for a, b in self.runs())

    def to_range(self) -> str:
        """Reply syntax: `1-4,7`."""
        return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in self.runs())

    def __str__(self) -> str:
        return self.to_eos()

    def __repr__(self) -> str:
        return f"ChannelSet({self.to_range()!r})"

    def __contains__(self, item: object) -> bool:
        return item in self._channels

    def __iter__(self) -> Iterator[int]:
        return iter(self._channels)

    def __len__(self) -> int:
        return len(self._channels)

    def __bool__(self) -> bool:
        return bool(self._channels)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, ChannelSet):
            return self._channels == other._channels
        if isinstance(other, (range, list, tuple, set, frozenset)):
            return self._channels == tuple(sorted(other))
        return NotImplemented

    def __hash__(self) -> int:
        return hash(self._channels)

    def __or__(self, other: ChannelsLike) -> ChannelSet:
        return ChannelSet([*self._channels, *ChannelSet(other)])

    def __sub__(self, other: ChannelsLike) -> ChannelSet:
        drop = set(ChannelSet(other))
        return ChannelSet(c for c in self._channels if c not in drop)


def _parse(text: str) -> list[int]:
    text = text.strip()
    if not text:
        return []
    pos = 0
    tokens: list[str] = []
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise ValueError(f"cannot parse channel range {text!r}")
        tokens.append(m.group(1).lower())
        pos = m.end()
    out: list[int] = []
    i = 0
    sign = 1
    removed: set[int] = set()
    while i < len(tokens):
        tok = tokens[i]
        if tok in ("+", ","):
            sign = 1
            i += 1
            continue
        if tok == "-" and ((not out and not removed) or i + 1 >= len(tokens)):
            raise ValueError(f"cannot parse channel range {text!r}")
        if not tok.isdigit():
            if tok == "-":
                sign = -1
                i += 1
                continue
            raise ValueError(f"cannot parse channel range {text!r}")
        start = int(tok)
        end = start
        if i + 2 < len(tokens) and tokens[i + 1] in ("thru", "-") and tokens[i + 2].isdigit():
            end = int(tokens[i + 2])
            i += 3
        else:
            i += 1
        lo, hi = min(start, end), max(start, end)
        if sign > 0:
            out.extend(range(lo, hi + 1))
        else:
            removed.update(range(lo, hi + 1))
    return [c for c in out if c not in removed]


def channels_from_reply(args: Iterable[object]) -> ChannelSet:
    """Build a `ChannelSet` from reply arguments: ints or range strings. Missing arguments mean empty."""
    out: list[int] = []
    for a in args:
        if isinstance(a, bool):
            continue
        if isinstance(a, int):
            out.append(a)
        elif isinstance(a, float) and a.is_integer():
            out.append(int(a))
        elif isinstance(a, str) and a.strip():
            out.extend(ChannelSet(a))
    return ChannelSet(out)
