from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from .collections import (
    Channels,
    CueLists,
    Cues,
    DirectSelects,
    Effects,
    Faders,
    Groups,
    Labelled,
    Macros,
    Palettes,
    Patch,
    Presets,
    Subs,
)
from .command import Command, NumberLike, is_dangerous_raw
from .exceptions import ValidationError
from .keys import Key, key_name
from .ranges import ChannelSet
from .show import ShowView

if TYPE_CHECKING:
    from .aio import AsyncEos
    from .models import EosVersion
    from .state import LiveState

log = logging.getLogger("etceos")


class RawApi:
    """`eos.raw`: send any OSC message unchanged."""

    def __init__(self, eos: Facade) -> None:
        self._eos = eos

    def send(self, address: str, *args: Any) -> Any:
        """Send one OSC message to Eos exactly as given."""
        return self._eos._run(self._eos._core.send(address, *args))

    def request(
        self, address: str, *args: Any, reply: str | None = None, quiet: float = 0.1, timeout: float | None = None
    ) -> Any:
        """Send a message, then collect replies whose address matches `reply` until `quiet` seconds pass with none.

        `reply` accepts `*` wildcards and defaults to the matching `/eos/out/...` address. Returns a list of
        `OscMessage`.
        """
        return self._eos._run(self._eos._core.request(address, *args, reply=reply, quiet=quiet, timeout=timeout))


class Facade:
    """The API shared by `Eos` and `AsyncEos`."""

    _core: AsyncEos

    def _run(self, awaitable: Any) -> Any:
        raise NotImplementedError

    def _run_void(self, value: Any) -> None:
        raise NotImplementedError

    def _set(self, address: str, *args: Any) -> Any:
        raise NotImplementedError

    def _init_api(self) -> None:
        self._sub_levels: dict[str, float] = {}
        self._chan_levels: dict[int, float] = {}
        self.cues = Cues(self)
        self.cuelists = CueLists(self)
        self.subs = Subs(self)
        self.macros = Macros(self)
        self.groups = Groups(self)
        self.palettes = Palettes(self)
        self.presets = Presets(self)
        self.fx = Effects(self)
        self.channels = Channels(self)
        self.patch = Patch(self)
        self.faders = Faders(self)
        self.direct_selects = DirectSelects(self)
        self.ds = self.direct_selects
        self.curves = Labelled(self, "curve")
        self.snapshots = Labelled(self, "snap")
        self.pixmaps = Labelled(self, "pixmap")
        self.magic_sheets = Labelled(self, "ms")
        self.raw = RawApi(self)

    @property
    def connected(self) -> bool:
        """True while the transport is open and the console is answering."""
        return self._core._connected

    @property
    def version(self) -> EosVersion | None:
        """The console's `EosVersion`, read when connecting."""
        return self._core._version

    @property
    def user(self) -> int | None:
        """The Eos user number this connection acts as."""
        return self._core._user

    @property
    def state(self) -> LiveState:
        """Live playback and command-line state (`LiveState`), kept current by the console."""
        return self._core._state

    @property
    def show(self) -> ShowView:
        """The show-data cache. Call `eos.show.sync()` to fill it."""
        return ShowView(self._core._show, self._run)

    @property
    def strict(self) -> bool:
        """True when numbers and ranges are checked before sending."""
        return self._core._strict

    @property
    def default_cue_list(self) -> int:
        """The cue list used when a call doesn't name one."""
        return self._core._default_cue_list

    @default_cue_list.setter
    def default_cue_list(self, value: int) -> None:
        self._core._default_cue_list = value

    @property
    def sent(self) -> list[Any]:
        """Messages recorded in dry-run mode."""
        return self._core._sent

    @property
    def is_dry_run(self) -> bool:
        """True while nothing is being sent."""
        return self._core._dry > 0

    def _command(self) -> Command:
        return Command(executor=self, strict=self.strict)

    def _execute_command(self, command: Command, mode: str, check: bool) -> Any:
        return self._run(self._core.run_command(command, mode, check))

    def chan(self, channels: int | Any) -> Command:
        """Start a channel command: `eos.chan(1).thru(10).at(75).enter()`.

        `channels` can be an int, an iterable of ints, a `range`, a `ChannelSet` or a range string. Lists are
        compacted into `Thru` and `+` runs.
        """
        return self._command().chan(channels)

    channel = chan

    def group(self, number: NumberLike) -> Command:
        """Start a group command: `Group <n>`."""
        return self._command().group(number)

    def addr(self, universe_or_address: int, address: int | None = None) -> Command:
        """Start an address command: `Address <n>`, or `Address <universe> / <n>` with two arguments."""
        return self._command().addr(universe_or_address, address)

    def cue(self, number: NumberLike, list: int | None = None, part: int | None = None) -> Command:
        """Start a cue command. The list is always included: `Cue <list> / <number>`."""
        return self._command().cue(number, list=list, part=part)

    def sub(self, number: NumberLike) -> Command:
        """Start a submaster command: `Sub <n>`."""
        return self._command().sub(number)

    def record(self) -> Command:
        """Start a `Record` command; follow it with a target such as `.cue(5)`."""
        return self._command().record()

    def update(self) -> Command:
        """Start an `Update` command; follow it with a target."""
        return self._command().update()

    def go_to_cue(self, number: NumberLike, list: int | None = None) -> Command:
        """Start a `Go_To_Cue <list> / <number>` command. Chain `.time()` for a timed jump."""
        cmd = self._command()
        return cmd._push("Go_To_Cue")._push(cmd._cue_ref(number, list).removeprefix("Cue "))

    def cmd(self, text: str, *args: Any, confirm: bool = False) -> Command:
        """Raw command text, for anything the builder doesn't cover: `eos.cmd("Chan %1 Label %2", 5, "Key light")`.

        `%1`, `%2`... are filled from `args`, which travel as OSC arguments. `New_Show`, `Reset_System` and
        `Clear_Show` need `confirm=True`.
        """
        if not isinstance(text, str):
            raise ValidationError("command text must be a string")
        cmd = self._command().text(text, *args)
        word = is_dangerous_raw(text)
        if word:
            from dataclasses import replace

            cmd = replace(cmd, destructive=word, confirmed=confirm)
        elif confirm:
            cmd = cmd.confirm()
        return cmd

    def key(self, key: Key | str) -> Any:
        """Press and release an Eos key (`/eos/key/<name>` 1.0, then 0.0). Unknown names are sent with a warning."""
        name, known = key_name(key)
        if not known:
            log.warning("unknown Eos key %r", name)
        return self._run(self._core.press(f"/eos/key/{name}"))

    def go(self) -> Any:
        """Go on the master playback (`/eos/key/Go_0`)."""
        return self.key(Key.GO_0)

    def stop_back(self) -> Any:
        """Stop/Back on the master playback (`/eos/key/Stop_Back_0`)."""
        return self.key(Key.STOP_BACK_0)

    def softkeys(self) -> dict[int, str]:
        """The current softkey labels, by position, as Eos last reported them."""
        return dict(sorted(self.state.softkeys.items()))

    def ping(self) -> Any:
        """Ping the console. Returns the round-trip time in seconds."""
        return self._run(self._core.ping())

    def subscribe_params(self, names: list[str], on: bool = True) -> Any:
        """Ask Eos to send parameter updates (`/eos/out/param/...`) for the selected channels."""
        return self._run(self._core.subscribe_params(names, on))

    def wait_for(self, pattern: str, where: Any = None, timeout: float | None = None) -> Any:
        """Wait for the next event matching `pattern` (and `where`, if given) and return it.

        Raises `Timeout` if none arrives within `timeout` seconds.
        """
        return self._run(self._core._wait_for(pattern, where, timeout))

    def selection(self) -> ChannelSet:
        """The currently selected channels, parsed from Eos's selection report."""
        text = self.state.selected.split("[", 1)[0].strip()
        try:
            return ChannelSet(text)
        except (ValueError, TypeError):
            return ChannelSet()
