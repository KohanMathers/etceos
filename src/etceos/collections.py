from __future__ import annotations

import asyncio
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, Generic, TypeVar

from .command import Command, NumberLike, TimeLike, format_cue_number, format_number
from .exceptions import ValidationError
from .models import (
    Cue,
    CueList,
    Curve,
    Effect,
    Group,
    MagicSheet,
    Palette,
    PatchEntry,
    PixelMap,
    Preset,
    Snapshot,
    Sub,
)
from .models import Macro as MacroModel
from .ranges import ChannelSet, ChannelsLike

if TYPE_CHECKING:
    from ._api import Facade

R = TypeVar("R")


def _n(number: NumberLike) -> str:
    return format_number(number, max_decimals=3)


class _Ref:
    def __init__(self, eos: Facade) -> None:
        self._eos = eos

    @property
    def _core(self) -> Any:
        return self._eos._core

    def _run(self, coro: Any) -> Any:
        return self._eos._run(coro)

    def _send(self, address: str, *args: Any) -> Any:
        return self._run(self._core.send(address, *args))

    def _cmd(self) -> Command:
        return self._eos._command()


class _Numbered(_Ref, Generic[R]):
    otype: str = ""

    def __getitem__(self, number: NumberLike) -> R:
        return self._ref(_n(number))

    def _ref(self, number: str) -> R:
        raise NotImplementedError

    def all(self) -> Any:
        return self._run(self._core.read_collection(self.otype, self.otype))

    def get(self, number: NumberLike) -> Any:
        return self._run(self._core.read_object(self.otype, f"{self.otype}/{_n(number)}"))


class _NumberedRef(_Ref):
    otype: str = ""

    def __init__(self, eos: Facade, number: str) -> None:
        super().__init__(eos)
        self.number = number

    def get(self) -> Any:
        return self._run(self._core.read_object(self.otype, f"{self.otype}/{self.number}"))

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.number}>"


class CueRef(_Ref):
    """One cue: `eos.cues[5]`, `eos.cues[list, cue]` or `eos.cues[list, cue, part]`."""

    def __init__(self, eos: Facade, list_no: int, cue: str, part: int | None = None) -> None:
        super().__init__(eos)
        self.list = list_no
        self.cue = cue
        self.part = part

    def __repr__(self) -> str:
        part = f" part {self.part}" if self.part else ""
        return f"<CueRef {self.list}/{self.cue}{part}>"

    def _address(self) -> str:
        base = f"/eos/cue/{self.list}/{self.cue}"
        return f"{base}/{self.part}" if self.part else base

    def fire(self) -> Any:
        """Fire the cue directly (`/eos/cue/<list>/<cue>/fire`), without touching the command line."""
        return self._send(self._address() + "/fire")

    def go_to(self, time: TimeLike | None = None) -> Any:
        """Jump to the cue: `Go_To_Cue <list> / <cue> [Time <time>]#`."""
        cmd = self._eos.go_to_cue(self.cue, list=self.list)
        if time is not None:
            cmd = cmd.time(time)
        return cmd.enter()

    def record(
        self,
        *,
        channels: ChannelsLike | None = None,
        time: TimeLike | None = None,
        label: str | None = None,
        confirm: bool = False,
    ) -> Any:
        """Record this cue. See `eos.cues.record()` for the arguments."""
        return self._eos.cues.record(
            self.cue, list=self.list, part=self.part, channels=channels, time=time, label=label, confirm=confirm
        )

    def update(self) -> Any:
        """Update this cue with the current live changes: `Update Cue <list> / <cue>#`."""
        return self._cmd().update().cue(self.cue, list=self.list, part=self.part).enter()

    def label(self, text: str) -> Any:
        """Label the cue: `Cue <list> / <cue> Label %1#`.

        Eos also labels a cue list that has no label when you label its first cue. Call `eos.cuelists[n].label()`
        first to give the list its own label.
        """
        return self._cmd().cue(self.cue, list=self.list, part=self.part).label(text).enter()

    def delete(self, confirm: bool = False) -> Any:
        """Delete the cue. Needs `confirm=True`."""
        return self._cmd().delete(confirm=confirm).cue(self.cue, list=self.list, part=self.part).enter()

    def get(self) -> Any:
        """Read the cue. Returns a `Cue` with its parts, or `None` if it doesn't exist."""
        if self.part:
            return self._run(self._core.read_object("cue", f"cue/{self.list}/{self.cue}/{self.part}"))
        return self._run(self._core.read_object("cue", f"cue/{self.list}/{self.cue}"))


class Cues(_Ref):
    """`eos.cues`: index it to get one cue, or record and list cues."""

    def __getitem__(self, key: NumberLike | tuple[Any, ...]) -> CueRef:
        if isinstance(key, tuple):
            if len(key) == 2:
                lst, cue = key
                part = None
            elif len(key) == 3:
                lst, cue, part = key
            else:
                raise ValidationError("use cues[cue], cues[list, cue] or cues[list, cue, part]")
        else:
            lst, cue, part = self._eos.default_cue_list, key, None
        if isinstance(lst, bool) or not isinstance(lst, int) or lst < 1:
            raise ValidationError(f"cue list must be a positive int, got {lst!r}")
        return CueRef(self._eos, lst, format_cue_number(cue), int(part) if part else None)

    def record(
        self,
        cue: NumberLike,
        list: int | None = None,
        *,
        part: int | None = None,
        channels: ChannelsLike | None = None,
        time: TimeLike | None = None,
        label: str | None = None,
        confirm: bool = False,
    ) -> Any:
        """Record a cue in one command.

        With `channels`, this is a selective record (`Chan 1 Thru 5 Record Cue 1 / 3#`). Without, Eos records every
        channel with a non-home value. Recording over a cue the show cache knows exists needs `confirm=True`; if Eos
        asks to confirm, `ConfirmationRequired` is raised unless `confirm=True`.
        """
        lst = self._eos.default_cue_list if list is None else list
        number = format_cue_number(cue)
        cached = self._eos.show.cues.get(lst, {}) if self._eos.show.synced else {}
        if not confirm and number in cached and part is None:
            raise ValidationError(f"cue {lst}/{number} exists: pass confirm=True to record over it")
        cmd = self._cmd()
        cmd = cmd.chan(channels).record() if channels is not None else cmd.record()
        cmd = cmd.cue(number, list=lst, part=part)
        if time is not None:
            cmd = cmd.time(time)
        if label is not None:
            cmd = cmd.label(label)
        if confirm:
            cmd = cmd.confirm()
        return cmd.enter()

    def list(self, list_no: int | None = None) -> Any:
        """Read every cue in a list, in list order, with parts grouped into `Cue.parts`."""
        lst = self._eos.default_cue_list if list_no is None else list_no
        return self._run(self._core.read_collection("cue", f"cue/{lst}"))

    def get(self, cue: NumberLike, list: int | None = None) -> Any:
        """Read one cue. Same as `eos.cues[list, cue].get()`."""
        return self[(self._eos.default_cue_list if list is None else list, cue)].get()


class CueListRef(_NumberedRef):
    """One cue list: `eos.cuelists[n]`.

    Eos has no OSC address to Go a specific (non-master) list. Load it on an OSC fader with `eos.faders.bank(...)`
    and use `fader.fire()` / `fader.stop()`.
    """

    otype = "cuelist"

    def label(self, text: str) -> Any:
        """Label the cue list itself: `Cue <n> / Label %1#`."""
        return self._cmd().text(f"Cue {self.number} /").label(text).enter()


class CueLists(_Numbered[CueListRef]):
    """`eos.cuelists`: index it to get one cue list, or read them all with `.all()`."""

    otype = "cuelist"

    def _ref(self, number: str) -> CueListRef:
        return CueListRef(self._eos, number)


class SubRef(_NumberedRef):
    """One submaster: `eos.subs[n]`."""

    otype = "sub"

    def __init__(self, eos: Facade, number: str) -> None:
        super().__init__(eos, number)

    @property
    def level(self) -> float | None:
        """The last level set from this client, 0.0 to 1.0. Setting it moves the sub (`/eos/sub/<n>`)."""
        return self._eos._sub_levels.get(self.number)

    @level.setter
    def level(self, value: float) -> None:
        self._set_level(value)

    def _set_level(self, value: float) -> Any:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValidationError(f"sub level must be 0.0-1.0, got {value!r}")
        if self._eos.strict and not 0.0 <= value <= 1.0:
            raise ValidationError(f"sub level must be 0.0-1.0, got {value!r}")
        self._eos._sub_levels[self.number] = float(value)
        return self._eos._set(f"/eos/sub/{self.number}", float(value))

    def fire(self) -> Any:
        """Press and release the sub's bump button."""
        return self._run(self._core.press(f"/eos/sub/{self.number}/fire"))

    def bump(self, hold: float = 0.0) -> Any:
        """Press the bump button (`/eos/sub/<n>/fire` 1.0), wait `hold` seconds, then release it."""
        return self._run(self._core.press(f"/eos/sub/{self.number}/fire", hold=hold))

    def full(self) -> Any:
        """Set the sub to full."""
        return self._set_level(1.0)

    def out(self) -> Any:
        """Set the sub to zero."""
        return self._set_level(0.0)


class Subs(_Numbered[SubRef]):
    """`eos.subs`: index it to get one submaster, or read them all with `.all()`."""

    otype = "sub"

    def _ref(self, number: str) -> SubRef:
        return SubRef(self._eos, number)


class MacroRef(_NumberedRef):
    """One macro: `eos.macros[n]`."""

    otype = "macro"

    def fire(self) -> Any:
        """Run the macro (`/eos/macro/<n>/fire`)."""
        return self._send(f"/eos/macro/{self.number}/fire")

    def label(self, text: str) -> Any:
        """Label the macro (`/eos/set/macro/<n>/label`). Works only on a macro that already exists."""
        return self._send(f"/eos/set/macro/{self.number}/label", str(text))


class Macros(_Numbered[MacroRef]):
    """`eos.macros`: index it to get one macro, read them all, or record one with `learn()`."""

    otype = "macro"

    def _ref(self, number: str) -> MacroRef:
        return MacroRef(self._eos, number)

    def learn(self, n: NumberLike, commands: Iterable[str | Command], label: str | None = None) -> Any:
        """Record macro `n` with the Learn key: press Learn, Macro, the digits and Enter, send each command, then press
        Learn again.
        """
        return self._run(self._core.learn_macro(_n(n), list(commands), label))


class GroupRef(_NumberedRef):
    """One group: `eos.groups[n]`."""

    otype = "group"

    def select(self) -> Any:
        """Select the group's channels (`/eos/group=<n>`)."""
        return self._send("/eos/group", _num_arg(self.number))

    @property
    def level(self) -> None:
        """Write-only: setting it sends `Group <n> At <level>#`."""
        return None

    @level.setter
    def level(self, value: NumberLike) -> None:
        self._eos._run_void(self._cmd().group(self.number).at(value).enter(check=False))

    def at(self, value: NumberLike) -> Any:
        """Set the group's channels to a level: `Group <n> At <level>#`."""
        return self._cmd().group(self.number).at(value).enter()

    def record(self, channels: ChannelsLike, label: str | None = None, confirm: bool = False) -> Any:
        """Record the group from a list of channels: `Chan ... Record Group <n>#`."""
        cmd = self._cmd().chan(channels).record().group(self.number)
        if label is not None:
            cmd = cmd.label(label)
        return (cmd.confirm() if confirm else cmd).enter()

    def label(self, text: str) -> Any:
        """Label the group: `Group <n> Label %1#`."""
        return self._cmd().group(self.number).label(text).enter()

    def delete(self, confirm: bool = False) -> Any:
        """Delete the group. Needs `confirm=True`."""
        return self._cmd().delete(confirm=confirm).group(self.number).enter()


class Groups(_Numbered[GroupRef]):
    """`eos.groups`: index it to get one group, or read them all with `.all()`."""

    otype = "group"

    def _ref(self, number: str) -> GroupRef:
        return GroupRef(self._eos, number)


_PALETTE_WORD = {
    "ip": "Intensity_Palette",
    "fp": "Focus_Palette",
    "cp": "Color_Palette",
    "bp": "Beam_Palette",
    "preset": "Preset",
}


class PaletteRef(_NumberedRef):
    """One palette or preset: `eos.palettes.color[n]`, `eos.presets[n]`."""

    def __init__(self, eos: Facade, kind: str, number: str) -> None:
        super().__init__(eos, number)
        self.kind = kind
        self.otype = kind

    def __repr__(self) -> str:
        return f"<{_PALETTE_WORD[self.kind]} {self.number}>"

    @property
    def word(self) -> str:
        """The command-line word for this kind, e.g. `Color_Palette`."""
        return _PALETTE_WORD[self.kind]

    def fire(self) -> Any:
        """Recall From: select the channels stored in it and apply it (`/eos/<kind>/fire=<n>`)."""
        return self._send(f"/eos/{self.kind}/fire", _num_arg(self.number))

    def apply(self) -> Any:
        """Apply it to the current selection (`/eos/<kind>=<n>`)."""
        return self._send(f"/eos/{self.kind}", _num_arg(self.number))

    def record(
        self, channels: ChannelsLike, label: str | None = None, by_type: bool = False, confirm: bool = False
    ) -> Any:
        """Record it from a list of channels, optionally By Type."""
        cmd = self._cmd().chan(channels).record()._push(f"{self.word} {self.number}")
        if by_type:
            cmd = cmd.key("By_Type")
        if label is not None:
            cmd = cmd.label(label)
        return (cmd.confirm() if confirm else cmd).enter()

    def label(self, text: str) -> Any:
        """Label it: `<Kind> <n> Label %1#`."""
        return self._cmd()._push(f"{self.word} {self.number}").label(text).enter()

    def delete(self, confirm: bool = False) -> Any:
        """Delete it. Needs `confirm=True`."""
        return self._cmd().delete(confirm=confirm)._push(f"{self.word} {self.number}").enter()

    def set_absolute(self, on: bool = True) -> Any:
        """Turn the Absolute flag on or off. Reads the flag first and sends `Always_Absolute` only if it differs."""
        return self._run(self._core.set_palette_flag(self.kind, self.number, "absolute", bool(on)))

    def set_locked(self, on: bool = True) -> Any:
        """Turn the Locked flag on or off. Reads the flag first and sends `Lock` only if it differs."""
        return self._run(self._core.set_palette_flag(self.kind, self.number, "locked", bool(on)))


class PaletteCollection(_Numbered[PaletteRef]):
    """One kind of palette: `eos.palettes.intensity`, `.focus`, `.color` or `.beam`."""

    def __init__(self, eos: Facade, kind: str) -> None:
        super().__init__(eos)
        self.kind = kind
        self.otype = kind

    def _ref(self, number: str) -> PaletteRef:
        return PaletteRef(self._eos, self.kind, number)


class Palettes(_Ref):
    """`eos.palettes`: the four palette collections, as `.intensity`, `.focus`, `.color` and `.beam` (or `.ip`, `.fp`,
    `.cp`, `.bp`).
    """

    def __init__(self, eos: Facade) -> None:
        super().__init__(eos)
        self.intensity = PaletteCollection(eos, "ip")
        self.focus = PaletteCollection(eos, "fp")
        self.color = PaletteCollection(eos, "cp")
        self.beam = PaletteCollection(eos, "bp")

    ip = property(lambda self: self.intensity)
    fp = property(lambda self: self.focus)
    cp = property(lambda self: self.color)
    bp = property(lambda self: self.beam)

    def __getitem__(self, kind: str) -> PaletteCollection:
        return {"ip": self.intensity, "fp": self.focus, "cp": self.color, "bp": self.beam}[kind]


class Presets(PaletteCollection):
    """`eos.presets`: index it to get one preset, or read them all with `.all()`."""

    def __init__(self, eos: Facade) -> None:
        super().__init__(eos, "preset")


class EffectRef(_NumberedRef):
    """One effect: `eos.fx[n]`."""

    otype = "fx"

    def apply(self) -> Any:
        """Apply the effect to the current selection (`/eos/fx=<n>`)."""
        return self._send("/eos/fx", _num_arg(self.number))

    def stop(self) -> Any:
        """Stop the effect: `Stop_Effect Effect <n>#`."""
        return self._cmd().key("Stop_Effect").fx(self.number).enter()


class Effects(_Numbered[EffectRef]):
    """`eos.fx`: index it to get one effect, or read them all with `.all()`."""

    otype = "fx"

    def _ref(self, number: str) -> EffectRef:
        return EffectRef(self._eos, number)


class LabelledRef(_NumberedRef):
    """One curve, snapshot, magic sheet or pixel map."""

    def __init__(self, eos: Facade, otype: str, number: str) -> None:
        super().__init__(eos, number)
        self.otype = otype

    def label(self, text: str) -> Any:
        """Label it (`/eos/set/<type>/<n>/label`). Works only on an object that already exists."""
        return self._send(f"/eos/set/{self.otype}/{self.number}/label", str(text))


class Labelled(_Numbered[LabelledRef]):
    """`eos.curves`, `eos.snapshots`, `eos.magic_sheets` and `eos.pixmaps`."""

    def __init__(self, eos: Facade, otype: str) -> None:
        super().__init__(eos)
        self.otype = otype

    def _ref(self, number: str) -> LabelledRef:
        return LabelledRef(self._eos, self.otype, number)


class ChannelRef(_Ref):
    """One channel: `eos.channels[n]`."""

    def __init__(self, eos: Facade, number: int) -> None:
        super().__init__(eos)
        self.number = number

    def __repr__(self) -> str:
        return f"<ChannelRef {self.number}>"

    @property
    def level(self) -> float | None:
        """The last level set from this client, 0 to 100. Setting it sends `/eos/chan/<n>/at`."""
        return self._eos._chan_levels.get(self.number)

    @level.setter
    def level(self, value: NumberLike) -> None:
        self._set_level(value)

    def _set_level(self, value: NumberLike) -> Any:
        v = float(format_number(value, what="level"))
        if self._eos.strict and not 0 <= v <= 100:
            raise ValidationError(f"level must be 0-100, got {value!r}")
        self._eos._chan_levels[self.number] = v
        return self._eos._set(f"/eos/chan/{self.number}/at", v)

    def at(self, value: NumberLike) -> Any:
        """Set the channel's intensity, 0 to 100."""
        return self._set_level(value)

    def full(self) -> Any:
        """Set the channel to full."""
        return self._send(f"/eos/chan/{self.number}/full")

    def out(self) -> Any:
        """Set the channel to zero."""
        return self._send(f"/eos/chan/{self.number}/out")

    def home(self) -> Any:
        """Send the channel's parameters home."""
        return self._send(f"/eos/chan/{self.number}/home")

    def _select_msg(self) -> tuple[str, tuple[Any, ...]]:
        return ("/eos/newcmd", (f"Chan {self.number}#",))

    def select(self) -> Any:
        """Select only this channel (`Chan <n>#`)."""
        address, args = self._select_msg()
        return self._send(address, *args)

    def rgb(self, r: float, g: float, b: float) -> Any:
        """Select the channel and set its colour from red, green and blue values, 0.0 to 1.0."""
        for v in (r, g, b):
            if self._eos.strict and not 0.0 <= float(v) <= 1.0:
                raise ValidationError(f"rgb values must be 0.0-1.0, got {v!r}")
        return self._run(self._core.send_many([self._select_msg(), ("/eos/color/rgb", (float(r), float(g), float(b)))]))

    def hs(self, hue: float, saturation: float) -> Any:
        """Select the channel and set its colour from hue and saturation."""
        return self._run(self._core.send_many([self._select_msg(), ("/eos/color/hs", (float(hue), float(saturation)))]))

    def xy(self, x: float, y: float) -> Any:
        """Select the channel and set its focus position from X and Y."""
        return self._run(self._core.send_many([self._select_msg(), ("/eos/xy", (float(x), float(y)))]))

    def xyz(self, x: float, y: float, z: float) -> Any:
        """Select the channel and set its focus position from X, Y and Z."""
        return self._run(self._core.send_many([self._select_msg(), ("/eos/xyz", (float(x), float(y), float(z)))]))

    def param(self, name: str, value: float) -> Any:
        """Set one parameter by name: `eos.channels[1].param("zoom", 30)`."""
        if not name or "/" in name:
            raise ValidationError(f"bad parameter name {name!r}")
        return self._send(f"/eos/chan/{self.number}/param/{name.lower().replace(' ', '_')}", float(value))

    def params(self) -> Any:
        """Select the channel and return its parameters and their values, such as `{"Intens": 50.0, "Pan": 0.0}`."""
        return self._run(self._core.channel_params(self.number))

    def get(self) -> Any:
        """Read the channel's patch entries, one per part."""
        return self._run(self._core.read_object("patch", f"patch/{self.number}"))


class Channels(_Ref):
    """`eos.channels`: index it to get one channel. Numbers start at 1."""

    def __getitem__(self, number: int) -> ChannelRef:
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise ValidationError(f"channel numbers start at 1, got {number!r}")
        return ChannelRef(self._eos, number)


class PatchRef(_Ref):
    """One channel's patch: `eos.patch[chan]` or `eos.patch[chan, part]`."""

    def __init__(self, eos: Facade, channel: int, part: int | None) -> None:
        super().__init__(eos)
        self.channel = channel
        self.part = part

    def get(self) -> Any:
        """Read the patch entry for the part, or every part of the channel."""
        if self.part is not None:
            return self._run(self._core.read_object("patch", f"patch/{self.channel}/{self.part}"))
        return self._run(self._core.read_object("patch", f"patch/{self.channel}"))


class Patch(_Ref):
    """`eos.patch`: read the patch, or patch plain dimmers."""

    def __getitem__(self, key: int | tuple[int, int]) -> PatchRef:
        if isinstance(key, tuple):
            return PatchRef(self._eos, int(key[0]), int(key[1]))
        return PatchRef(self._eos, int(key), None)

    def all(self) -> Any:
        """Read every patch entry, one per part, in channel order."""
        return self._run(self._core.read_collection("patch", "patch"))

    def get(self, channel: int, part: int | None = None) -> Any:
        """Read one channel's patch. Same as `eos.patch[channel].get()`."""
        return self[(channel, part) if part is not None else channel].get()

    def set(self, channels: ChannelsLike, address: int | tuple[int, int]) -> Any:
        """Patch plain dimmers to an address: `eos.patch.set(range(1, 11), (2, 1))` patches channels 1-10 at universe
        2, address 1.

        Choosing a fixture type still needs the console screen.
        """
        cs = ChannelSet(channels)
        if not cs:
            raise ValidationError("no channels given")
        if isinstance(address, tuple):
            u, a = address
            if self._eos.strict and not (u >= 1 and 1 <= a <= 512):
                raise ValidationError(f"bad address {address!r}")
            addr = f"{int(u)} / {int(a)}"
        else:
            if self._eos.strict and address < 1:
                raise ValidationError(f"bad address {address!r}")
            addr = str(int(address))
        return self._run(self._core.patch_set(f"{cs.to_eos()} At {addr}"))


class Fader(_Ref):
    """One fader in an OSC fader bank."""

    def __init__(self, eos: Facade, bank: int, index: int) -> None:
        super().__init__(eos)
        self.bank = bank
        self.index = index

    def __repr__(self) -> str:
        return f"<Fader {self.bank}/{self.index} {self.name!r} {self.level}>"

    @property
    def name(self) -> str:
        """The fader's label, as Eos reports it."""
        return self._eos.state.fader_names.get((self.bank, self.index), "")

    @property
    def level(self) -> float | None:
        """The fader level, 0.0 to 1.0, as Eos last reported it. Setting it moves the fader."""
        return self._eos.state.faders.get((self.bank, self.index))

    @level.setter
    def level(self, value: float) -> None:
        if self._eos.strict and not 0.0 <= float(value) <= 1.0:
            raise ValidationError(f"fader level must be 0.0-1.0, got {value!r}")
        self._eos.state.faders[(self.bank, self.index)] = float(value)
        self._eos._set(f"/eos/fader/{self.bank}/{self.index}", float(value))

    def fire(self) -> Any:
        """Press and release the fader's Go button."""
        return self._run(self._core.press(f"/eos/fader/{self.bank}/{self.index}/fire"))

    def stop(self) -> Any:
        """Press and release the fader's Stop button."""
        return self._run(self._core.press(f"/eos/fader/{self.bank}/{self.index}/stop"))


class FaderBank(_Ref):
    """An OSC fader bank created with `eos.faders.bank()`. Index it from 1."""

    def __init__(self, eos: Facade, index: int, count: int, page: int) -> None:
        super().__init__(eos)
        self.index = index
        self.count = count
        self.page = page
        self.faders = [Fader(eos, index, i) for i in range(1, count + 1)]

    def __getitem__(self, i: int) -> Fader:
        if not 1 <= i <= self.count:
            raise IndexError(f"fader {i} not in bank of {self.count}")
        return self.faders[i - 1]

    def __iter__(self) -> Any:
        return iter(self.faders)

    def __len__(self) -> int:
        return self.count

    @property
    def page(self) -> int:
        """The page Eos is showing, as it reported it."""
        return self._eos.state.fader_bank_pages.get(self.index, self._requested_page)

    @page.setter
    def page(self, value: int) -> None:
        self._requested_page = value

    def page_to(self, page: int) -> Any:
        """Jump to a page."""
        if page < 1:
            raise ValidationError("pages start at 1")
        self._requested_page = page
        return self._send(f"/eos/fader/{self.index}/config/{page}/{self.count}")

    def page_down(self, delta: int = 1) -> Any:
        """Move `delta` pages on."""
        return self._send(f"/eos/fader/{self.index}/page/{int(delta)}")

    def page_up(self, delta: int = 1) -> Any:
        """Move `delta` pages back."""
        return self.page_down(-delta)

    def reset(self) -> Any:
        """Reset the bank (`/eos/fader/<bank>/reset`)."""
        return self._send(f"/eos/fader/{self.index}/reset")


class Faders(_Ref):
    """`eos.faders`: create OSC fader banks."""

    def bank(self, index: int, count: int = 10, page: int = 1) -> FaderBank:
        """Create OSC fader bank `index` with `count` faders on `page`. Bank 0 is the master fader.

        The faders' names and levels are kept current from what Eos sends.
        """
        if count < 1:
            raise ValidationError("fader bank needs at least one fader")
        fb = FaderBank(self._eos, index, count, page)
        addr = f"/eos/fader/{index}/config/{page}/{count}" if page >= 1 else f"/eos/fader/{index}/config/{count}"
        self._eos._run_void(self._core.send(addr))
        return fb


DS_TARGETS = (
    "chan",
    "group",
    "ip",
    "fp",
    "cp",
    "bp",
    "preset",
    "macro",
    "sub",
    "fx",
    "snap",
    "curve",
    "ms",
    "pixmap",
    "scene",
)


class DirectSelectButton(_Ref):
    """One button in a direct-select bank."""

    def __init__(self, eos: Facade, bank: int, index: int) -> None:
        super().__init__(eos)
        self.bank = bank
        self.index = index

    def __repr__(self) -> str:
        return f"<DirectSelectButton {self.bank}/{self.index} {self.label!r} -> {self.target}>"

    @property
    def label(self) -> str:
        """The button's label, as Eos reports it."""
        return self._eos.state.ds_buttons.get((self.bank, self.index), ("", None))[0]

    @property
    def target(self) -> str | None:
        """The target number on the button, or `None` if Eos reports none."""
        return self._eos.state.ds_buttons.get((self.bank, self.index), ("", None))[1]

    def press(self) -> Any:
        """Press the button (`/eos/ds/<bank>/<button>`)."""
        return self._send(f"/eos/ds/{self.bank}/{self.index}")


class DirectSelectBank(_Ref):
    """A direct-select bank created with `eos.direct_selects.bank()`. Index it from 1."""

    def __init__(self, eos: Facade, index: int, target: str, count: int, page: int, flexi: bool) -> None:
        super().__init__(eos)
        self.index = index
        self.target = target
        self.count = count
        self._requested_page = page
        self.flexi = flexi
        self.buttons = [DirectSelectButton(eos, index, i) for i in range(1, count + 1)]

    def __repr__(self) -> str:
        return f"<DirectSelectBank {self.index} {self.target} x{self.count} page {self.page}>"

    def __getitem__(self, i: int) -> DirectSelectButton:
        if not 1 <= i <= self.count:
            raise IndexError(f"button {i} not in bank of {self.count}")
        return self.buttons[i - 1]

    def __iter__(self) -> Any:
        return iter(self.buttons)

    def __len__(self) -> int:
        return self.count

    @property
    def label(self) -> str:
        """The bank's label, as Eos reports it (for example `Groups [2]`)."""
        return self._eos.state.ds_bank_labels.get(self.index, "")

    def press(self, i: int) -> Any:
        """Press button `i`."""
        return self[i].press()

    def _config_address(self, page: int) -> str:
        addr = f"/eos/ds/{self.index}/{self.target}"
        if self.flexi:
            addr += "/flexi"
        return f"{addr}/{page}/{self.count}"

    @property
    def page(self) -> int:
        """The page Eos is showing, as it reported it."""
        return self._eos.state.ds_bank_pages.get(self.index, self._requested_page)

    @page.setter
    def page(self, value: int) -> None:
        self._requested_page = value

    def page_to(self, page: int) -> Any:
        """Jump to a page. Eos stops at the last page that holds targets."""
        if page < 1:
            raise ValidationError("pages start at 1")
        self._requested_page = page
        return self._send(self._config_address(page))

    def page_down(self, delta: int = 1) -> Any:
        """Move `delta` pages on. Eos stops at the last page that holds targets."""
        return self._send(f"/eos/ds/{self.index}/page/{int(delta)}")

    def page_up(self, delta: int = 1) -> Any:
        """Move `delta` pages back."""
        return self.page_down(-delta)


class DirectSelects(_Ref):
    """`eos.direct_selects` (also `eos.ds`): create direct-select banks."""

    def bank(self, index: int, target: str, count: int = 10, page: int = 1, flexi: bool = False) -> DirectSelectBank:
        """Create direct-select bank `index` showing `target` objects.

        `target` is one of `chan`, `group`, `ip`, `fp`, `cp`, `bp`, `preset`, `macro`, `sub`, `fx`, `snap`, `curve`,
        `ms`, `pixmap` or `scene`. Eos then sends each button's label and target number.
        """
        if target not in DS_TARGETS:
            raise ValidationError(f"direct-select target must be one of {', '.join(DS_TARGETS)}; got {target!r}")
        if count < 1:
            raise ValidationError("direct-select bank needs at least one button")
        bank = DirectSelectBank(self._eos, index, target, count, max(page, 1), flexi)
        self._eos._run_void(self._core.send(bank._config_address(bank._requested_page)))
        return bank


def _num_arg(number: str) -> int | float:
    f = float(number)
    return int(f) if f.is_integer() else f


async def _sleep(seconds: float) -> None:
    if seconds > 0:
        await asyncio.sleep(seconds)


__all__ = [
    "ChannelRef",
    "Channels",
    "CueListRef",
    "CueLists",
    "CueRef",
    "Cues",
    "DirectSelectBank",
    "DirectSelectButton",
    "DirectSelects",
    "EffectRef",
    "Effects",
    "Fader",
    "FaderBank",
    "Faders",
    "GroupRef",
    "Groups",
    "MacroRef",
    "Macros",
    "PaletteRef",
    "Palettes",
    "Patch",
    "PatchRef",
    "Presets",
    "SubRef",
    "Subs",
]

_MODELS = (
    Cue,
    CueList,
    Curve,
    Effect,
    Group,
    MagicSheet,
    MacroModel,
    Palette,
    PatchEntry,
    PixelMap,
    Preset,
    Snapshot,
    Sub,
)
