from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .events import Event
from .models import (
    Cue,
    CueList,
    Curve,
    Effect,
    Group,
    Macro,
    MagicSheet,
    Palette,
    PatchEntry,
    PixelMap,
    Preset,
    Snapshot,
    Sub,
    parse_number,
)
from .ranges import ChannelSet

if TYPE_CHECKING:
    from .aio import AsyncEos

log = logging.getLogger("etceos")

SIMPLE_TYPES: dict[str, str] = {
    "groups": "group",
    "macros": "macro",
    "subs": "sub",
    "presets": "preset",
    "fx": "fx",
    "curves": "curve",
    "snapshots": "snap",
    "pixmaps": "pixmap",
    "magic_sheets": "ms",
}
PALETTE_TYPES = ("ip", "fp", "cp", "bp")


class ShowCache:
    """Cached show data. Fill it with `sync()`; it then re-reads whatever Eos reports as changed."""

    def __init__(self, core: AsyncEos) -> None:
        self._core = core
        self.synced = False
        self.follow = False
        self.cuelists: dict[str, CueList] = {}
        self.cues: dict[int, dict[str, Cue]] = {}
        self.patch: dict[int, list[PatchEntry]] = {}
        self.groups: dict[Any, Group] = {}
        self.macros: dict[Any, Macro] = {}
        self.subs: dict[Any, Sub] = {}
        self.presets: dict[Any, Preset] = {}
        self.fx: dict[Any, Effect] = {}
        self.curves: dict[Any, Curve] = {}
        self.snapshots: dict[Any, Snapshot] = {}
        self.pixmaps: dict[Any, PixelMap] = {}
        self.magic_sheets: dict[Any, MagicSheet] = {}
        self.palettes: dict[str, dict[Any, Palette]] = {k: {} for k in PALETTE_TYPES}
        self._refresh_tasks: set[asyncio.Task[Any]] = set()

    def sync(self) -> Any:
        """Read every supported type into the cache and turn on following."""
        return self._sync()

    def clear(self) -> None:
        """Empty the cache."""
        self.synced = False
        self.cuelists.clear()
        self.cues.clear()
        self.patch.clear()
        for attr in SIMPLE_TYPES:
            getattr(self, attr).clear()
        for d in self.palettes.values():
            d.clear()

    def to_dict(self) -> dict[str, Any]:
        """The cache as plain data."""
        return {
            "cuelists": {k: _plain(v) for k, v in self.cuelists.items()},
            "cues": {str(lst): {n: _plain(c) for n, c in cues.items()} for lst, cues in self.cues.items()},
            "patch": {str(ch): [_plain(p) for p in parts] for ch, parts in self.patch.items()},
            **{attr: {str(k): _plain(v) for k, v in getattr(self, attr).items()} for attr in SIMPLE_TYPES},
            "palettes": {kind: {str(k): _plain(v) for k, v in d.items()} for kind, d in self.palettes.items()},
        }

    def export_json(self, path: str | Path) -> None:
        """Write the cache as sorted JSON, for diffing or version control."""
        Path(path).write_text(json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")

    async def _sync(self) -> ShowCache:
        core = self._core
        self.clear()
        lists = await core.read_collection("cuelist", "cuelist")
        for cl in lists:
            self.cuelists[cl.number] = cl
        for number in list(self.cuelists):
            cues = await core.read_collection("cue", f"cue/{number}")
            self.cues[int(float(number))] = {c.number: c for c in cues}
        for p in await core.read_collection("patch", "patch"):
            self.patch.setdefault(p.channel, []).append(p)
        for attr, otype in SIMPLE_TYPES.items():
            items = await core.read_collection(otype, otype)
            getattr(self, attr).update({i.number: i for i in items})
        for kind in PALETTE_TYPES:
            items = await core.read_collection(kind, kind)
            self.palettes[kind].update({i.number: i for i in items})
        self.synced = True
        self.follow = True
        return self

    def on_notify(self, ev: Event) -> None:
        """Re-read the items a change notification names. Called by the client."""
        if not (self.follow and self.synced) or not ev.name.startswith("notify."):
            return
        task = asyncio.ensure_future(self._refresh(ev.type, ev.path, ev.changed))
        self._refresh_tasks.add(task)
        task.add_done_callback(self._refresh_tasks.discard)

    async def _refresh(self, otype: str, path: tuple[str, ...], changed: list[str]) -> None:
        core = self._core
        try:
            if otype == "cue":
                lst = path[0] if path else str(core.default_cue_list)
                numbers = _expand(changed)
                lst_no = int(float(lst))
                if numbers is None:
                    cues = await core.read_collection("cue", f"cue/{lst}")
                    self.cues[lst_no] = {c.number: c for c in cues}
                    return
                for n in numbers:
                    cue = await core.read_object("cue", f"cue/{lst}/{n}")
                    if cue is None:
                        self.cues.get(lst_no, {}).pop(n, None)
                    else:
                        self.cues.setdefault(lst_no, {})[cue.number] = cue
                return
            if otype == "cuelist":
                lists = await core.read_collection("cuelist", "cuelist")
                self.cuelists = {cl.number: cl for cl in lists}
                return
            if otype == "patch":
                numbers = _expand(changed)
                if numbers is None:
                    self.patch.clear()
                    for p in await core.read_collection("patch", "patch"):
                        self.patch.setdefault(p.channel, []).append(p)
                    return
                for n in numbers:
                    parts = await core.read_object("patch", f"patch/{n}")
                    if parts:
                        self.patch[int(float(n))] = list(parts)
                    else:
                        self.patch.pop(int(float(n)), None)
                return
            target: dict[Any, Any] | None = None
            for attr, t in SIMPLE_TYPES.items():
                if t == otype:
                    target = getattr(self, attr)
            if otype in self.palettes:
                target = self.palettes[otype]
            if target is None:
                return
            numbers = _expand(changed)
            if numbers is None:
                target.clear()
                target.update({i.number: i for i in await core.read_collection(otype, otype)})
                return
            for n in numbers:
                item = await core.read_object(otype, f"{otype}/{n}")
                key = parse_number(n)
                if item is None:
                    target.pop(key, None)
                else:
                    target[item.number] = item
        except Exception:
            log.warning("show cache refresh of %s %s failed", otype, changed, exc_info=True)


def _expand(changed: list[str]) -> list[str] | None:
    out: list[str] = []
    for token in changed:
        for piece in str(token).split(","):
            piece = piece.strip()
            if not piece:
                continue
            if "-" in piece:
                lo, _, hi = piece.partition("-")
                try:
                    a, b = int(lo), int(hi)
                except ValueError:
                    return None
                if b - a > 200:
                    return None
                out.extend(str(i) for i in range(a, b + 1))
            else:
                out.append(piece)
    return out or None


def _plain(obj: Any) -> Any:
    if isinstance(obj, ChannelSet):
        return obj.to_range()
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: _plain(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if isinstance(obj, (list, tuple)):
        return [_plain(x) for x in obj]
    if isinstance(obj, dict):
        return {str(k): _plain(v) for k, v in obj.items()}
    if isinstance(obj, bytes):
        return obj.hex()
    return obj


class ShowView:
    """`eos.show`: the show cache, with `sync()` run the way its client runs calls."""

    def __init__(self, cache: ShowCache, runner: Any) -> None:
        object.__setattr__(self, "_cache", cache)
        object.__setattr__(self, "_runner", runner)

    def sync(self) -> Any:
        """Read every supported type into the cache and turn on following."""
        return self._runner(self._cache._sync())

    def __getattr__(self, name: str) -> Any:
        return getattr(self._cache, name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self._cache, name, value)

    def __repr__(self) -> str:
        c = self._cache
        return f"<ShowCache synced={c.synced} cuelists={len(c.cuelists)} patch={len(c.patch)}>"
