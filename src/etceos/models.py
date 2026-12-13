from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from .ranges import ChannelSet, channels_from_reply

Number = int | float


@dataclass(frozen=True)
class ItemReply:
    """One item from an `/eos/get` reply, reassembled: the main argument list plus named sub-lists."""

    type: str
    key: tuple[str, ...]
    args: tuple[Any, ...]
    subs: dict[str, tuple[Any, ...]] = field(default_factory=dict)

    @property
    def index(self) -> int | None:
        """The item's index in its list (argument 0)."""
        return _int(self.args[0]) if self.args else None

    @property
    def uid(self) -> str:
        """The item's UID (argument 1)."""
        return str(self.args[1]) if len(self.args) > 1 else ""

    def arg(self, i: int, default: Any = None) -> Any:
        """Argument `i` of the main list, or `default` if it's missing."""
        return self.args[i] if len(self.args) > i else default

    def sub(self, name: str) -> tuple[Any, ...]:
        """A sub-list's arguments after the index and UID. Empty if Eos sent none."""
        return tuple(self.subs.get(name, ())[2:])


def _int(v: Any, default: int = 0) -> int:
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, int):
        return v
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _bool(v: Any) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    return bool(v)


def _str(v: Any) -> str:
    return "" if v is None else str(v)


def _ms(v: Any) -> float | None:
    if v is None:
        return None
    n = _int(v, -1)
    return None if n < 0 else n / 1000.0


def _sub_time(v: Any) -> float | None:
    s = _str(v).strip()
    if not s or s.lower() in ("man", "manual"):
        return None
    try:
        if ":" in s:
            total = 0.0
            for part in s.split(":"):
                total = total * 60 + float(part)
            return total
        return float(s)
    except ValueError:
        return None


def parse_number(v: Any) -> Number:
    """An object number as an int when it's whole, otherwise a float."""
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        return 0
    return int(d) if d == d.to_integral_value() else float(d)


def cue_number_float(number: str) -> float:
    """A cue number as a float, for sorting."""
    try:
        return float(number)
    except ValueError:
        return float("inf")


@dataclass(frozen=True)
class CueList:
    """A cue list, from `eos.cuelists`."""

    number: str
    uid: str
    label: str = ""
    playback: str = ""
    fader_mode: str = ""
    independent: bool = False
    htp: bool = False
    assert_: bool = False
    block: bool = False
    background: bool = False
    solo_mode: bool = False
    timecode_list: int | None = None
    oos_sync: bool = False
    links: tuple[Any, ...] = ()
    raw: tuple[Any, ...] = ()

    @classmethod
    def from_reply(cls, r: ItemReply) -> CueList:
        """Build from an `/eos/get/cuelist` reply."""
        tc = _int(r.arg(11), -1)
        return cls(
            number=r.key[0],
            uid=r.uid,
            label=_str(r.arg(2)),
            playback=_str(r.arg(3)),
            fader_mode=_str(r.arg(4)),
            independent=_bool(r.arg(5)),
            htp=_bool(r.arg(6)),
            assert_=_bool(r.arg(7)),
            block=_bool(r.arg(8)),
            background=_bool(r.arg(9)),
            solo_mode=_bool(r.arg(10)),
            timecode_list=None if tc < 0 else tc,
            oos_sync=_bool(r.arg(12)),
            links=r.sub("links"),
            raw=r.args[13:],
        )


@dataclass(frozen=True)
class Cue:
    """A cue, from `eos.cues`. Times are seconds, `None` when not set. Parts are in `parts`."""

    list: int
    number: str
    part: int = 0
    uid: str = ""
    label: str = ""
    up_time: float | None = None
    up_delay: float | None = None
    down_time: float | None = None
    down_delay: float | None = None
    focus_time: float | None = None
    focus_delay: float | None = None
    color_time: float | None = None
    color_delay: float | None = None
    beam_time: float | None = None
    beam_delay: float | None = None
    preheat: bool = False
    curve: str | None = None
    rate: int = 100
    mark: str = ""
    block: str = ""
    assert_: str = ""
    link: int | str | None = None
    follow: float | None = None
    hang: float | None = None
    all_fade: bool = False
    loop: int = -1
    solo: bool = False
    timecode: str = ""
    part_count: int = 0
    notes: str = ""
    scene: str = ""
    scene_end: bool = False
    part_index: int = -1
    effects: tuple[Any, ...] = ()
    links: tuple[Any, ...] = ()
    actions: tuple[Any, ...] = ()
    parts: tuple[Cue, ...] = ()
    raw: tuple[Any, ...] = ()

    @property
    def number_float(self) -> float:
        """The cue number as a float, for sorting."""
        return cue_number_float(self.number)

    @classmethod
    def from_reply(cls, r: ItemReply) -> Cue:
        """Build from an `/eos/get/cue` reply."""
        list_no, number, part = r.key[0], r.key[1], r.key[2] if len(r.key) > 2 else "0"
        curve = _str(r.arg(14))
        link = r.arg(19)
        if isinstance(link, str):
            link_val: int | str | None = link if link.strip() not in ("", "0") else None
        else:
            link_val = _int(link) or None
        return cls(
            list=_int(list_no),
            number=number,
            part=_int(part),
            uid=r.uid,
            label=_str(r.arg(2)),
            up_time=_ms(r.arg(3)),
            up_delay=_ms(r.arg(4)),
            down_time=_ms(r.arg(5)),
            down_delay=_ms(r.arg(6)),
            focus_time=_ms(r.arg(7)),
            focus_delay=_ms(r.arg(8)),
            color_time=_ms(r.arg(9)),
            color_delay=_ms(r.arg(10)),
            beam_time=_ms(r.arg(11)),
            beam_delay=_ms(r.arg(12)),
            preheat=_bool(r.arg(13)),
            curve=None if curve in ("", "0") else curve,
            rate=_int(r.arg(15), 100),
            mark=_str(r.arg(16)),
            block=_str(r.arg(17)),
            assert_=_str(r.arg(18)),
            link=link_val,
            follow=_ms(r.arg(20)),
            hang=_ms(r.arg(21)),
            all_fade=_bool(r.arg(22)),
            loop=_int(r.arg(23), -1),
            solo=_bool(r.arg(24)),
            timecode=_str(r.arg(25)),
            part_count=_int(r.arg(26)),
            notes=_str(r.arg(27)),
            scene=_str(r.arg(28)),
            scene_end=_bool(r.arg(29)),
            part_index=_int(r.arg(30), -1),
            effects=r.sub("fx"),
            links=r.sub("links"),
            actions=r.sub("actions"),
            raw=r.args[31:],
        )


def group_cue_parts(items: list[Cue]) -> list[Cue]:
    """Fold part replies into their base cue's `parts`, and sort by list and number."""
    from dataclasses import replace

    bases: dict[tuple[int, str], Cue] = {}
    parts: dict[tuple[int, str], list[Cue]] = {}
    order: list[tuple[int, str]] = []
    for c in items:
        k = (c.list, c.number)
        if c.part == 0:
            bases[k] = c
            if k not in order:
                order.append(k)
        else:
            parts.setdefault(k, []).append(c)
            if k not in order:
                order.append(k)
    out: list[Cue] = []
    for k in order:
        ps = tuple(sorted(parts.get(k, []), key=lambda c: c.part))
        base = bases.get(k)
        if base is None:
            out.extend(ps)
            continue
        out.append(replace(base, parts=ps) if ps else base)
    out.sort(key=lambda c: (c.list, c.number_float))
    return out


@dataclass(frozen=True)
class PatchEntry:
    """One patched part of a channel, from `eos.patch`."""

    channel: int
    part: int
    uid: str = ""
    label: str = ""
    manufacturer: str = ""
    model: str = ""
    address: int = 0
    intensity_address: int = 0
    level: int = 0
    gel: str = ""
    text: tuple[str, ...] = ("",) * 10
    part_count: int = 1
    end_address: int = 0
    notes: str = ""
    augment3d: dict[str, tuple[Any, ...]] = field(default_factory=dict)
    raw: tuple[Any, ...] = ()

    @property
    def universe(self) -> int | None:
        """The DMX universe, or `None` if unpatched."""
        return None if self.address <= 0 else (self.address - 1) // 512 + 1

    @property
    def offset(self) -> int | None:
        """The address within the universe, 1-512, or `None` if unpatched."""
        return None if self.address <= 0 else (self.address - 1) % 512 + 1

    @classmethod
    def from_reply(cls, r: ItemReply) -> PatchEntry:
        """Build from an `/eos/get/patch` reply."""
        notes = r.sub("notes")
        return cls(
            channel=_int(r.key[0]),
            part=_int(r.key[1]) if len(r.key) > 1 else 1,
            uid=r.uid,
            label=_str(r.arg(2)),
            manufacturer=_str(r.arg(3)),
            model=_str(r.arg(4)),
            address=_int(r.arg(5)),
            intensity_address=_int(r.arg(6)),
            level=_int(r.arg(7)),
            gel=_str(r.arg(8)),
            text=tuple(_str(r.arg(i, "")) for i in range(9, 19)),
            part_count=_int(r.arg(19), 1),
            end_address=_int(r.arg(20)),
            notes=_str(notes[0]) if notes else "",
            augment3d={k.split("/", 1)[1]: r.sub(k) for k in r.subs if k.startswith("augment3d/")},
            raw=r.args[21:],
        )


@dataclass(frozen=True)
class Group:
    """A group, from `eos.groups`."""

    number: Number
    uid: str = ""
    label: str = ""
    channels: ChannelSet = field(default_factory=ChannelSet)
    raw: tuple[Any, ...] = ()

    @classmethod
    def from_reply(cls, r: ItemReply) -> Group:
        """Build from an `/eos/get/group` reply."""
        return cls(
            number=parse_number(r.key[0]),
            uid=r.uid,
            label=_str(r.arg(2)),
            channels=channels_from_reply(r.sub("channels")),
            raw=r.args[3:],
        )


PALETTE_KINDS = ("ip", "fp", "cp", "bp")


@dataclass(frozen=True)
class Palette:
    """A palette, from `eos.palettes`. `kind` is `ip`, `fp`, `cp` or `bp`."""

    kind: str
    number: Number
    uid: str = ""
    label: str = ""
    absolute: bool = False
    locked: bool = False
    channels: ChannelSet = field(default_factory=ChannelSet)
    by_type_channels: ChannelSet = field(default_factory=ChannelSet)
    raw: tuple[Any, ...] = ()

    @classmethod
    def from_reply(cls, r: ItemReply) -> Palette:
        """Build from an `/eos/get/<kind>` reply."""
        return cls(
            kind=r.type,
            number=parse_number(r.key[0]),
            uid=r.uid,
            label=_str(r.arg(2)),
            absolute=_bool(r.arg(3)),
            locked=_bool(r.arg(4)),
            channels=channels_from_reply(r.sub("channels")),
            by_type_channels=channels_from_reply(r.sub("byType")),
            raw=r.args[5:],
        )


@dataclass(frozen=True)
class Preset:
    """A preset, from `eos.presets`."""

    number: Number
    uid: str = ""
    label: str = ""
    absolute: bool = False
    locked: bool = False
    channels: ChannelSet = field(default_factory=ChannelSet)
    by_type_channels: ChannelSet = field(default_factory=ChannelSet)
    effects: tuple[Any, ...] = ()
    raw: tuple[Any, ...] = ()

    @classmethod
    def from_reply(cls, r: ItemReply) -> Preset:
        """Build from an `/eos/get/preset` reply."""
        return cls(
            number=parse_number(r.key[0]),
            uid=r.uid,
            label=_str(r.arg(2)),
            absolute=_bool(r.arg(3)),
            locked=_bool(r.arg(4)),
            channels=channels_from_reply(r.sub("channels")),
            by_type_channels=channels_from_reply(r.sub("byType")),
            effects=r.sub("fx"),
            raw=r.args[5:],
        )


@dataclass(frozen=True)
class Macro:
    """A macro, from `eos.macros`. `text` holds key names, with `\\r` for Enter."""

    number: Number
    uid: str = ""
    label: str = ""
    mode: str = ""
    text: str = ""
    raw: tuple[Any, ...] = ()

    @classmethod
    def from_reply(cls, r: ItemReply) -> Macro:
        """Build from an `/eos/get/macro` reply."""
        text = r.sub("text")
        return cls(
            number=parse_number(r.key[0]),
            uid=r.uid,
            label=_str(r.arg(2)),
            mode=_str(r.arg(3)),
            text="".join(_str(t) for t in text),
            raw=r.args[4:],
        )


@dataclass(frozen=True)
class Sub:
    """A submaster, from `eos.subs`. Times are seconds; a manual dwell is `None`."""

    number: Number
    uid: str = ""
    label: str = ""
    mode: str = ""
    fader_mode: str = ""
    htp: bool = False
    exclusive: bool = False
    background: bool = False
    restore: bool = False
    priority: str = ""
    up_time: float | None = None
    dwell_time: float | None = None
    down_time: float | None = None
    effects: tuple[Any, ...] = ()
    raw: tuple[Any, ...] = ()

    @classmethod
    def from_reply(cls, r: ItemReply) -> Sub:
        """Build from an `/eos/get/sub` reply."""
        return cls(
            number=parse_number(r.key[0]),
            uid=r.uid,
            label=_str(r.arg(2)),
            mode=_str(r.arg(3)),
            fader_mode=_str(r.arg(4)),
            htp=_bool(r.arg(5)),
            exclusive=_bool(r.arg(6)),
            background=_bool(r.arg(7)),
            restore=_bool(r.arg(8)),
            priority=_str(r.arg(9)),
            up_time=_sub_time(r.arg(10)),
            dwell_time=_sub_time(r.arg(11)),
            down_time=_sub_time(r.arg(12)),
            effects=r.sub("fx"),
            raw=r.args[13:],
        )


@dataclass(frozen=True)
class Effect:
    """An effect, from `eos.fx`."""

    number: Number
    uid: str = ""
    label: str = ""
    type: str = ""
    entry: str = ""
    exit: str = ""
    duration: str = ""
    scale: int = 0
    raw: tuple[Any, ...] = ()

    @classmethod
    def from_reply(cls, r: ItemReply) -> Effect:
        """Build from an `/eos/get/fx` reply."""
        return cls(
            number=parse_number(r.key[0]),
            uid=r.uid,
            label=_str(r.arg(2)),
            type=_str(r.arg(3)),
            entry=_str(r.arg(4)),
            exit=_str(r.arg(5)),
            duration=_str(r.arg(6)),
            scale=_int(r.arg(7)),
            raw=r.args[8:],
        )


@dataclass(frozen=True)
class Curve:
    """A curve, from `eos.curves`."""

    number: Number
    uid: str = ""
    label: str = ""
    raw: tuple[Any, ...] = ()

    @classmethod
    def from_reply(cls, r: ItemReply) -> Curve:
        """Build from an `/eos/get/curve` reply."""
        return cls(number=parse_number(r.key[0]), uid=r.uid, label=_str(r.arg(2)), raw=r.args[3:])


@dataclass(frozen=True)
class Snapshot(Curve):
    """A snapshot, from `eos.snapshots`."""

    @classmethod
    def from_reply(cls, r: ItemReply) -> Snapshot:
        """Build from an `/eos/get/snap` reply."""
        return cls(number=parse_number(r.key[0]), uid=r.uid, label=_str(r.arg(2)), raw=r.args[3:])


@dataclass(frozen=True)
class MagicSheet(Curve):
    """A magic sheet, from `eos.magic_sheets`."""

    @classmethod
    def from_reply(cls, r: ItemReply) -> MagicSheet:
        """Build from an `/eos/get/ms` reply."""
        return cls(number=parse_number(r.key[0]), uid=r.uid, label=_str(r.arg(2)), raw=r.args[3:])


@dataclass(frozen=True)
class PixelMap:
    """A pixel map, from `eos.pixmaps`."""

    number: Number
    uid: str = ""
    label: str = ""
    server_channel: int | None = None
    interface: str = ""
    width: int = 0
    height: int = 0
    pixel_count: int = 0
    fixture_count: int = 0
    channels: ChannelSet = field(default_factory=ChannelSet)
    raw: tuple[Any, ...] = ()

    @classmethod
    def from_reply(cls, r: ItemReply) -> PixelMap:
        """Build from an `/eos/get/pixmap` reply."""
        server = _int(r.arg(3))
        return cls(
            number=parse_number(r.key[0]),
            uid=r.uid,
            label=_str(r.arg(2)),
            server_channel=server or None,
            interface=_str(r.arg(4)).strip(),
            width=_int(r.arg(5)),
            height=_int(r.arg(6)),
            pixel_count=_int(r.arg(7)),
            fixture_count=_int(r.arg(8)),
            channels=channels_from_reply(r.sub("channels")),
            raw=r.args[9:],
        )


@dataclass(frozen=True, eq=False)
class EosVersion:
    """The console's software version. Compares with tuples: `eos.version >= (3, 1)`."""

    major: int
    minor: int
    patch: int
    build: int = 0
    fixture_library: str = field(default="", compare=False)
    gel_swatch: str = field(default="", compare=False)

    @classmethod
    def parse(cls, text: str, fixture_library: str = "", gel_swatch: str = "") -> EosVersion:
        """Parse a version string such as `3.3.11.29`."""
        nums = [_int(p) for p in str(text).strip().split(".")[:4] if p.strip()]
        nums += [0] * (4 - len(nums))
        return cls(nums[0], nums[1], nums[2], nums[3], fixture_library, gel_swatch)

    def _cmp(self, other: object) -> tuple[tuple[int, ...], tuple[int, ...]] | None:
        if isinstance(other, EosVersion):
            return (self.major, self.minor, self.patch, self.build), (
                other.major,
                other.minor,
                other.patch,
                other.build,
            )
        if isinstance(other, tuple):
            mine = (self.major, self.minor, self.patch, self.build)[: len(other)]
            return mine, tuple(other)
        return None

    def __eq__(self, other: object) -> bool:
        c = self._cmp(other)
        return NotImplemented if c is None else c[0] == c[1]

    def __lt__(self, other: object) -> bool:
        c = self._cmp(other)
        return NotImplemented if c is None else c[0] < c[1]

    def __le__(self, other: object) -> bool:
        c = self._cmp(other)
        return NotImplemented if c is None else c[0] <= c[1]

    def __gt__(self, other: object) -> bool:
        c = self._cmp(other)
        return NotImplemented if c is None else c[0] > c[1]

    def __ge__(self, other: object) -> bool:
        c = self._cmp(other)
        return NotImplemented if c is None else c[0] >= c[1]

    def __hash__(self) -> int:
        return hash((self.major, self.minor, self.patch, self.build))

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}.{self.build}"


@dataclass(frozen=True)
class ActiveCue:
    """A cue in `eos.state`: the active, pending or previous cue."""

    list: int
    cue: str
    percent: float = 0.0
    label: str = ""
    part: int = 0


MODELS: dict[str, Any] = {
    "cuelist": CueList,
    "cue": Cue,
    "patch": PatchEntry,
    "group": Group,
    "ip": Palette,
    "fp": Palette,
    "cp": Palette,
    "bp": Palette,
    "preset": Preset,
    "macro": Macro,
    "sub": Sub,
    "fx": Effect,
    "curve": Curve,
    "snap": Snapshot,
    "ms": MagicSheet,
    "pixmap": PixelMap,
}

KEY_SEGMENTS: dict[str, int] = {"cue": 3, "patch": 2}

EXPECTED_SUBS: dict[str, frozenset[str]] = {
    "cue": frozenset({"", "fx", "links", "actions"}),
    "cuelist": frozenset({"", "links"}),
    "patch": frozenset({"", "notes", "augment3d/position", "augment3d/beam"}),
    "ip": frozenset({"", "channels", "byType"}),
    "fp": frozenset({"", "channels", "byType"}),
    "cp": frozenset({"", "channels", "byType"}),
    "bp": frozenset({"", "channels", "byType"}),
    "preset": frozenset({"", "channels", "byType", "fx"}),
    "sub": frozenset({"", "fx"}),
    "group": frozenset({"", "channels"}),
    "macro": frozenset({"", "text"}),
    "pixmap": frozenset({"", "channels"}),
}


def expected_subs(otype: str) -> frozenset[str]:
    """The sub-lists Eos sends for a type, besides the main list."""
    return EXPECTED_SUBS.get(otype, frozenset({""}))


def build_model(reply: ItemReply) -> Any:
    """Build the model for a reply's type."""
    cls = MODELS.get(reply.type)
    if cls is None:
        return reply
    return cls.from_reply(reply)


__all__ = [
    "ActiveCue",
    "Cue",
    "CueList",
    "Curve",
    "Effect",
    "EosVersion",
    "Group",
    "ItemReply",
    "Macro",
    "MagicSheet",
    "Palette",
    "PatchEntry",
    "PixelMap",
    "Preset",
    "Snapshot",
    "Sub",
]
