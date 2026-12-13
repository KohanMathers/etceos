from __future__ import annotations

import asyncio
import fnmatch
import inspect
import logging
import re
from collections.abc import Callable
from typing import Any

from .osc import OscMessage

log = logging.getLogger("etceos")


class Event:
    """An event from the console. Payload fields are attributes: `ev.list`, `ev.cue`, `ev.label`."""

    __slots__ = ("data", "message", "name")

    def __init__(self, name: str, data: dict[str, Any] | None = None, message: OscMessage | None = None) -> None:
        self.name = name
        self.data = data or {}
        self.message = message

    def __getattr__(self, item: str) -> Any:
        try:
            return self.data[item]
        except KeyError:
            raise AttributeError(f"event {self.name!r} has no field {item!r}") from None

    def get(self, item: str, default: Any = None) -> Any:
        """A payload field, or `default` if the event doesn't have it."""
        return self.data.get(item, default)

    def __repr__(self) -> str:
        fields = ", ".join(f"{k}={v!r}" for k, v in self.data.items())
        return f"Event({self.name!r}, {fields})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Event) and (self.name, self.data) == (other.name, other.data)

    __hash__ = None  # type: ignore[assignment]


EVENT_PATTERNS: dict[str, tuple[str, ...]] = {
    "cue.fired": ("/eos/out/event/cue/*",),
    "cue.active": ("/eos/out/active/cue*",),
    "cue.pending": ("/eos/out/pending/cue*",),
    "cue.previous": ("/eos/out/previous/cue*",),
    "cmdline": ("/eos/out/cmd", "/eos/out/user/*/cmd"),
    "chan.selected": ("/eos/out/active/chan",),
    "show.name": ("/eos/out/show/name",),
    "show.event": ("/eos/out/event/show/*",),
    "mode": ("/eos/out/event/state",),
    "locked": ("/eos/out/event/locked",),
    "sub": ("/eos/out/event/sub/*",),
    "macro": ("/eos/out/event/macro/*",),
    "relay": ("/eos/out/event/relay/*",),
    "fader": ("/eos/fader/*", "/eos/out/fader/*"),
    "ds": ("/eos/out/ds/*",),
    "ds.bank": ("/eos/out/ds/*",),
    "softkey": ("/eos/out/softkey/*",),
    "notify.*": ("/eos/out/notify/*",),
    "user": ("/eos/out/user",),
    "wheel": ("/eos/out/active/wheel/*",),
    "param": ("/eos/out/param/*",),
}


def patterns_for(event_pattern: str) -> tuple[str, ...] | None:
    """The OSC output patterns an event pattern needs, or `None` when it needs everything."""
    if event_pattern in ("*", "raw") or event_pattern.startswith("raw"):
        return None
    if event_pattern.startswith("connection."):
        return ()
    out: list[str] = []
    for name, pats in EVENT_PATTERNS.items():
        if fnmatch.fnmatchcase(name, event_pattern) or fnmatch.fnmatchcase(event_pattern, name):
            out.extend(pats)
    return tuple(out) if out else None


def _num(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _cue_text(text: str) -> dict[str, Any]:
    out: dict[str, Any] = {"text": text}
    parts = text.strip().split(" ", 1)
    if parts and "/" in parts[0]:
        lst, cue = parts[0].split("/", 1)
        out["list"] = int(_num(lst)) if lst.strip().isdigit() else lst
        out["cue"] = cue
        rest = parts[1] if len(parts) > 1 else ""
        words = rest.split(" ")
        if words and words[-1].endswith("%"):
            out["percent"] = _num(words[-1][:-1]) / 100.0
            words = words[:-1]
            if words and _is_time(words[-1]):
                words = words[:-1]
        out["label"] = " ".join(words).strip()
    return out


def _is_time(word: str) -> bool:
    try:
        for p in word.split(":"):
            float(p)
        return True
    except ValueError:
        return False


def parse_event(msg: OscMessage) -> list[Event]:
    """Turn one OSC message from Eos into events. Every message also produces a `raw` event."""
    addr = msg.address
    a = msg.args
    seg = addr.strip("/").split("/")
    events: list[Event] = []

    def ev(event_name: str, /, **data: Any) -> None:
        events.append(Event(event_name, data, msg))

    if addr.startswith("/eos/out/"):
        rest = seg[2:]
        head = rest[0] if rest else ""
        if head == "event" and len(rest) >= 2:
            kind = rest[1]
            if kind == "cue" and len(rest) >= 5 and rest[-1] == "fire":
                ev(
                    "cue.fired",
                    list=int(_num(rest[2])),
                    cue=rest[3],
                    part=int(_num(rest[4])) if len(rest) > 5 else 0,
                    label=str(a[0]) if a else "",
                )
            elif kind == "show" and len(rest) >= 3:
                ev("show.event", state=rest[2], file=str(a[0]) if a else "")
            elif kind == "state":
                ev("mode", mode="live" if a and _num(a[0]) == 1 else "blind")
            elif kind == "locked":
                ev("locked", locked=bool(a and _num(a[0])))
            elif kind == "sub" and len(rest) >= 3:
                ev("sub", number=rest[2], on=bool(a and _num(a[0])))
            elif kind == "macro" and len(rest) >= 3:
                ev("macro", number=rest[2])
            elif kind == "relay":
                ev("relay", address="/".join(rest[2:]), level=_num(a[0]) if a else 0.0, on=bool(a and _num(a[0])))
        elif head in ("active", "pending", "previous") and len(rest) >= 2 and rest[1] == "cue":
            name = f"cue.{head}"
            if len(rest) >= 3 and rest[2] == "text":
                data = _cue_text(str(a[0]) if a else "")
                data.setdefault("list", None)
                data.setdefault("cue", None)
                data.setdefault("label", "")
                ev(name, **data)
            elif len(rest) >= 4:
                data = {"list": int(_num(rest[2])), "cue": rest[3]}
                data["part"] = int(_num(rest[4])) if len(rest) > 4 else 0
                if head == "active":
                    data["percent"] = _num(a[0]) if a else 0.0
                ev(name, **data)
            else:
                ev(name, list=None, cue=None, label="")
        elif head == "active" and len(rest) >= 2 and rest[1] == "chan":
            ev("chan.selected", channel=str(a[0]) if a else "", info=str(a[0]) if a else "")
        elif head == "active" and len(rest) >= 3 and rest[1] == "wheel":
            ev(
                "wheel",
                index=int(_num(rest[2])),
                label=str(a[0]) if a else "",
                category=int(_num(a[1])) if len(a) > 1 else 0,
                value=_num(a[2]) if len(a) > 2 else None,
            )
        elif head == "cmd":
            ev("cmdline", text=str(a[0]) if a else "", error=bool(len(a) > 1 and _num(a[1])))
        elif head == "user" and len(rest) == 1:
            ev("user", user=int(_num(a[0])) if a else None)
        elif head == "show" and len(rest) >= 2 and rest[1] == "name":
            ev("show.name", name=str(a[0]) if a else "")
        elif head == "fader" and len(rest) >= 2:
            if rest[1] == "range" and len(rest) >= 4:
                ev(
                    "fader.range",
                    bank=int(_num(rest[2])),
                    fader=int(_num(rest[3])),
                    min=_num(a[0]) if a else 0.0,
                    max=_num(a[1]) if len(a) > 1 else 0.0,
                )
            elif len(rest) == 2:
                label = str(a[0]) if a else ""
                ev("fader.bank", bank=int(_num(rest[1])), label=label, page=int(label) if label.isdigit() else None)
            elif len(rest) >= 4 and rest[3] == "name":
                ev("fader", bank=int(_num(rest[1])), fader=int(_num(rest[2])), level=None, name=str(a[0]) if a else "")
        elif head == "ds" and len(rest) >= 2:
            bank = int(_num(rest[1]))
            if len(rest) == 2:
                label = str(a[0]) if a else ""
                m = re.search(r"\[(\d+)\]\s*$", label)
                ev("ds.bank", bank=bank, label=label, page=int(m.group(1)) if m else None)
            else:
                target = a[1] if len(a) > 1 else None
                ev(
                    "ds",
                    bank=bank,
                    button=int(_num(rest[2])),
                    label=str(a[0]) if a else "",
                    target=None if target in (None, "", 0) else str(target),
                )
        elif head == "softkey" and len(rest) >= 2:
            ev("softkey", index=int(_num(rest[1])), text=str(a[0]) if a else "")
        elif head == "notify" and len(rest) >= 2:
            if "list" in rest:
                li = rest.index("list")
                path = rest[1:li]
            else:
                path = rest[1:]
            otype = path[0]
            changed = [str(x) for x in a[1:]] if a else []
            ev(f"notify.{otype}", type=otype, path=tuple(path[1:]), changed=changed)
        elif head == "param" and len(rest) >= 2:
            ev("param", name="/".join(rest[1:]), values=tuple(a))
    elif addr.startswith("/eos/fader/") and len(seg) == 4 and a:
        ev("fader", bank=int(_num(seg[2])), fader=int(_num(seg[3])), level=_num(a[0]), name=None)
    events.append(Event("raw", {"message": msg}, msg))
    return events


Handler = Callable[[Event], Any]


class Dispatcher:
    """Calls handlers whose pattern matches an event's name."""

    def __init__(self) -> None:
        self._handlers: list[tuple[str, Handler]] = []

    def add(self, pattern: str, handler: Handler) -> None:
        """Call `handler` for events matching `pattern`."""
        self._handlers.append((pattern, handler))

    def remove(self, handler: Handler) -> None:
        """Stop calling `handler`."""
        self._handlers = [(p, h) for p, h in self._handlers if h is not handler]

    @property
    def patterns(self) -> list[str]:
        """The patterns of every registered handler."""
        return [p for p, _ in self._handlers]

    def matching(self, event: Event) -> list[Handler]:
        """The handlers whose pattern matches the event."""
        return [h for p, h in self._handlers if fnmatch.fnmatchcase(event.name, p)]

    def dispatch_async(self, event: Event) -> None:
        """Call matching handlers inside the event loop; coroutines are scheduled as tasks."""
        for h in self.matching(event):
            try:
                result = h(event)
                if inspect.isawaitable(result):
                    task = asyncio.ensure_future(result)
                    task.add_done_callback(_log_task_error)
            except Exception:
                log.exception("event handler %r failed on %s", h, event.name)

    def dispatch_sync(self, event: Event) -> None:
        """Call matching handlers in this thread. A handler that raises is logged and doesn't stop the others."""
        for h in self.matching(event):
            try:
                result = h(event)
                if inspect.isawaitable(result):
                    log.warning("coroutine handler %r on a sync Eos is not awaited; use AsyncEos", h)
                    close = getattr(result, "close", None)
                    if close:
                        close()
            except Exception:
                log.exception("event handler %r failed on %s", h, event.name)


def _log_task_error(task: asyncio.Future[Any]) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("async event handler failed", exc_info=task.exception())
