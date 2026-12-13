"""Build show content with no console attached, write it as USITT ASCII, or replay it live.

The file follows Eos's own USITT ASCII dialect, as ETCnomad 3.3.11 exports it.
"""

from __future__ import annotations

import inspect
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..command import NumberLike, TimeLike, format_cue_number, format_number, format_time
from ..exceptions import ValidationError
from ..ranges import ChannelSet, ChannelsLike

if TYPE_CHECKING:
    from ..command import Command

MAX_LINE = 80


@dataclass(frozen=True)
class AsciiGroup:
    """A group in an `AsciiShow`."""

    number: str
    label: str
    channels: ChannelSet


@dataclass(frozen=True)
class AsciiCue:
    """A cue in an `AsciiShow`. Times are seconds; levels map channel to 0-100."""

    list: int
    number: str
    label: str = ""
    up: float | None = None
    down: float | None = None
    up_delay: float | None = None
    down_delay: float | None = None
    follow: float | None = None
    link: str | None = None
    levels: dict[int, float] = field(default_factory=dict)


@dataclass(frozen=True)
class AsciiCueList:
    """A cue list in an `AsciiShow`."""

    number: int
    label: str = ""


def _seconds(value: TimeLike | None, what: str) -> float | None:
    if value is None:
        return None
    seconds = value.total_seconds() if isinstance(value, timedelta) else value
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        raise ValidationError(f"{what} must be seconds or a timedelta, got {value!r}")
    if seconds < 0:
        raise ValidationError(f"{what} cannot be negative, got {value!r}")
    return float(seconds)


def _level(value: NumberLike) -> float:
    try:
        level = float(Decimal(str(value)))
    except Exception:
        raise ValidationError(f"level must be a number, got {value!r}") from None
    if not 0 <= level <= 100:
        raise ValidationError(f"level must be 0-100, got {value!r}")
    return level


class AsciiShow:
    """Show content built in Python: groups, cue lists and cues with intensity levels.

    Write it as USITT ASCII with `write()`, or replay it live with `apply()`.
    """

    def __init__(self, console: str = "Eos", manufacturer: str = "ETC", title: str | None = None) -> None:
        self.console = console
        self.manufacturer = manufacturer
        self.title = title
        self.groups: dict[str, AsciiGroup] = {}
        self.cue_lists: dict[int, AsciiCueList] = {}
        self.cues: dict[tuple[int, str], AsciiCue] = {}

    def group(self, number: NumberLike, label: str = "", channels: ChannelsLike = ()) -> AsciiGroup:
        """Add a group with a label and channels."""
        key = format_number(number, max_decimals=3, what="group")
        cs = ChannelSet(channels)
        for c in cs:
            if c < 1:
                raise ValidationError(f"channel numbers start at 1, got {c}")
        group = AsciiGroup(key, str(label), cs)
        self.groups[key] = group
        return group

    def cue_list(self, number: int, label: str = "") -> AsciiCueList:
        """Add a cue list with a label. Lists are also created by `cue()`."""
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise ValidationError(f"cue list must be a positive int, got {number!r}")
        cl = AsciiCueList(number, str(label))
        self.cue_lists[number] = cl
        return cl

    def cue(
        self,
        number: NumberLike,
        list: int = 1,
        *,
        up: TimeLike | None = None,
        down: TimeLike | None = None,
        up_delay: TimeLike | None = None,
        down_delay: TimeLike | None = None,
        follow: TimeLike | None = None,
        link: NumberLike | None = None,
        label: str = "",
        levels: Mapping[int, NumberLike] | None = None,
    ) -> AsciiCue:
        """Add a cue: times in seconds, a label, and `levels` mapping channel to 0-100."""
        if isinstance(list, bool) or not isinstance(list, int) or list < 1:
            raise ValidationError(f"cue list must be a positive int, got {list!r}")
        num = format_cue_number(number)
        lv: dict[int, float] = {}
        for chan, level in (levels or {}).items():
            if isinstance(chan, bool) or not isinstance(chan, int) or chan < 1:
                raise ValidationError(f"channel numbers start at 1, got {chan!r}")
            lv[chan] = _level(level)
        cue = AsciiCue(
            list=list,
            number=num,
            label=str(label),
            up=_seconds(up, "up time"),
            down=_seconds(down, "down time"),
            up_delay=_seconds(up_delay, "up delay"),
            down_delay=_seconds(down_delay, "down delay"),
            follow=_seconds(follow, "follow time"),
            link=None if link is None else format_cue_number(link),
            levels=dict(sorted(lv.items())),
        )
        self.cue_lists.setdefault(list, AsciiCueList(list))
        self.cues[(list, num)] = cue
        return cue

    def sorted_cues(self) -> list[AsciiCue]:
        """Every cue, by list and then cue number."""
        return sorted(self.cues.values(), key=lambda c: (c.list, Decimal(c.number)))

    def to_text(self) -> str:
        """The show in Eos's USITT ASCII dialect. It has no `Clear` records, so Eos merges it into the open show."""
        lines: list[str] = [
            "Ident 3:0",
            f"Manufacturer {_text(self.manufacturer)}",
            f"Console {_text(self.console)}",
            "$$Format 3.20",
        ]
        if self.title:
            lines.append(f"$$Title {_text(self.title)}")
        lines.append(" ")
        cues_by_list: dict[int, list[AsciiCue]] = {}
        for cue in self.sorted_cues():
            cues_by_list.setdefault(cue.list, []).append(cue)
        for list_no in sorted(set(cues_by_list) | set(self.cue_lists)):
            lines.append(f"$CueList {list_no}")
            cl = self.cue_lists.get(list_no)
            if cl and cl.label:
                lines.append(f"   Text {_text(cl.label)}")
            lines.append(" ")
            tracked: dict[int, float] = {}
            for cue in cues_by_list.get(list_no, []):
                moves = {c: lv for c, lv in cue.levels.items() if tracked.get(c) != lv}
                tracked.update(cue.levels)
                lines.extend(_cue_lines(cue, moves, tracked))
                lines.append(" ")
        for group in sorted(self.groups.values(), key=lambda g: Decimal(g.number)):
            lines.append(f"$Group {group.number}")
            if group.label:
                lines.append(f"   Text {_text(group.label)}")
            lines.extend(_wrap("   $$ChanList ", [f"{c:>6}" for c in group.channels], sep=""))
            lines.append(" ")
        lines.append("EndData")
        return "\r\n".join(lines) + "\r\n"

    def write(self, path: str | Path) -> Path:
        """Write the show as a USITT ASCII `.asc` file and return its path."""
        p = Path(path)
        p.write_bytes(self.to_text().encode("ascii", errors="replace"))
        return p

    def commands(self, eos: Any) -> list[Command]:
        """The commands `apply()` sends, built on `eos`. Useful for previews and dry runs."""
        cmds: list[Command] = []
        for group in sorted(self.groups.values(), key=lambda g: Decimal(g.number)):
            if not group.channels:
                continue
            cmd = eos.chan(group.channels).record().group(group.number)
            cmds.append(cmd.label(group.label) if group.label else cmd)
        for cl in sorted(self.cue_lists.values(), key=lambda c: c.number):
            if cl.label:
                cmds.append(eos.cmd(f"Cue {cl.number} /").label(cl.label))
        for cue in self.sorted_cues():
            by_level: dict[float, list[int]] = {}
            for chan, level in cue.levels.items():
                by_level.setdefault(level, []).append(chan)
            for level, chans in sorted(by_level.items(), key=lambda kv: min(kv[1])):
                cmds.append(eos.chan(chans).at(_trim(level)))
            base = eos.chan(list(cue.levels)).record() if cue.levels else eos.record()
            cmd = base.cue(cue.number, list=cue.list)
            timing = _time_text(cue)
            if timing:
                cmd = cmd.text(timing)
            if cue.follow is not None:
                cmd = cmd.follow(cue.follow)
            if cue.link is not None:
                cmd = cmd.link(cue.link)
            if cue.label:
                cmd = cmd.label(cue.label)
            cmds.append(cmd.confirm())
        return cmds

    def apply(self, eos: Any) -> Any:
        """Replay the show through the command builder and return the results.

        It sets channel levels before recording each cue, so it changes live output: run it on ETCnomad or an
        offline console.
        """
        cmds = self.commands(eos)
        first = cmds[0].enter() if cmds else []
        if inspect.isawaitable(first):

            async def run_async() -> list[Any]:
                results = [await first]
                for c in cmds[1:]:
                    results.append(await c.enter())
                return results

            return run_async()
        return [first, *[c.enter() for c in cmds[1:]]] if cmds else []


def _time_text(cue: AsciiCue) -> str:
    up = format_time(cue.up) if cue.up is not None else None
    down = format_time(cue.down) if cue.down is not None else None
    if cue.up_delay is None and cue.down_delay is None:
        if up is not None and down is not None:
            return f"Time {up} / {down}"
        if down is not None:
            return f"Time / {down}"
        return f"Time {up}" if up is not None else ""
    parts: list[str] = []
    if up is not None:
        parts.append(f"Time {up}")
    if cue.up_delay is not None:
        parts.append(f"Delay {format_time(cue.up_delay)}")
    if down is not None:
        parts.append(f"Time / {down}")
    if cue.down_delay is not None:
        parts.append(f"Delay / {format_time(cue.down_delay)}")
    elif cue.up_delay is not None:
        parts.append("Delay / 0")
    return " ".join(parts)


def _text(value: str) -> str:
    out = "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in value.replace("\r", " ").replace("\n", " "))
    return out.strip()


def _trim(value: float) -> str:
    return format_number(round(value, 3))


def _format_time(seconds: float) -> str:
    return _trim(seconds)


def _format_level(level: float) -> str:
    value = int(Decimal(str(level)) * 255 / 100 + Decimal("0.5"))
    return f"H{max(0, min(255, value)):02x}"


def _time_record(kind: str, fade: float | None, delay: float | None) -> list[str]:
    if fade is None and delay is None:
        return []
    out = []
    if fade is not None:
        out.append(f"   {kind} {_format_time(fade)}")
    out.append(
        f"   $$Time{kind} {_format_time(fade or 0.0)} {_format_time(delay or 0.0)} "
        f"{0 if fade is not None else 1} {0 if delay is not None else 1}"
    )
    return out


def _cue_lines(cue: AsciiCue, moves: Mapping[int, float], tracked: Mapping[int, float]) -> list[str]:
    lines = [f"Cue {cue.number} {cue.list}"]
    if cue.label:
        lines.append(f"   Text {_text(cue.label)}")
    lines += _time_record("Up", cue.up, cue.up_delay)
    lines += _time_record("Down", cue.down, cue.down_delay)
    if cue.follow is not None:
        lines.append(f"   $$Follow {_format_time(cue.follow)}")
    if cue.link is not None:
        lines.append(f"   $$Link {cue.list}/{cue.link}")
    lines += _wrap("   $$ChanMove ", _levels(moves))
    lines += _wrap("   Chan ", _levels(tracked))
    return lines


def _levels(levels: Mapping[int, float]) -> list[str]:
    return [f"{chan}@{_format_level(level)}" for chan, level in sorted(levels.items())]


def _wrap(prefix: str, items: list[str], sep: str = " ") -> list[str]:
    lines: list[str] = []
    current = prefix
    for item in items:
        if current != prefix and len(current) + len(sep) + len(item) > MAX_LINE:
            lines.append(current)
            current = prefix
        current += sep + item
    if current != prefix:
        lines.append(current)
    return lines


__all__ = ["AsciiCue", "AsciiCueList", "AsciiGroup", "AsciiShow"]
