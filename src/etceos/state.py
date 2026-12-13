from __future__ import annotations

from dataclasses import dataclass, field

from .events import Event
from .models import ActiveCue


@dataclass
class LiveState:
    """`eos.state`: live playback and command-line state, kept current by the console."""

    active_cue: ActiveCue | None = None
    pending_cue: ActiveCue | None = None
    previous_cue: ActiveCue | None = None
    cmdline: str = ""
    cmdline_error: bool = False
    show_name: str = ""
    user: int | None = None
    mode: str | None = None
    locked: bool = False
    selected: str = ""
    softkeys: dict[int, str] = field(default_factory=dict)
    wheels: dict[int, tuple[str, float | None]] = field(default_factory=dict)
    faders: dict[tuple[int, int], float] = field(default_factory=dict)
    fader_names: dict[tuple[int, int], str] = field(default_factory=dict)
    fader_bank_labels: dict[int, str] = field(default_factory=dict)
    fader_bank_pages: dict[int, int] = field(default_factory=dict)
    ds_buttons: dict[tuple[int, int], tuple[str, str | None]] = field(default_factory=dict)
    ds_bank_labels: dict[int, str] = field(default_factory=dict)
    ds_bank_pages: dict[int, int] = field(default_factory=dict)

    def apply(self, ev: Event) -> None:
        """Update the state from an event. Called by the client."""
        n = ev.name
        d = ev.data
        if n in ("cue.active", "cue.pending", "cue.previous"):
            attr = n.split(".")[1] + "_cue"
            cur: ActiveCue | None = getattr(self, attr)
            if d.get("cue") is None and d.get("list") is None:
                if ("text" in d and not d["text"]) or "text" not in d:
                    setattr(self, attr, None)
                return
            lst = d.get("list")
            cue = str(d.get("cue"))
            same = cur is not None and cur.list == lst and cur.cue == cue
            label = d.get("label") if "label" in d else (cur.label if same and cur else "")
            pct = d.get("percent", cur.percent if same and cur else 0.0)
            part = d.get("part", cur.part if same and cur else 0)
            setattr(
                self,
                attr,
                ActiveCue(
                    list=int(lst) if isinstance(lst, (int, float)) else 0,
                    cue=cue,
                    percent=float(pct or 0.0),
                    label=label or "",
                    part=int(part or 0),
                ),
            )
        elif n == "cmdline":
            self.cmdline = d["text"]
            self.cmdline_error = d["error"]
        elif n == "show.name":
            self.show_name = d["name"]
        elif n == "user":
            self.user = d["user"]
        elif n == "mode":
            self.mode = d["mode"]
        elif n == "locked":
            self.locked = d["locked"]
        elif n == "chan.selected":
            self.selected = d["channel"]
        elif n == "softkey":
            self.softkeys[d["index"]] = d["text"]
        elif n == "wheel":
            self.wheels[d["index"]] = (d["label"], d["value"])
        elif n == "fader":
            k = (d["bank"], d["fader"])
            if d.get("level") is not None:
                self.faders[k] = d["level"]
            if d.get("name") is not None:
                self.fader_names[k] = d["name"]
        elif n == "fader.bank":
            self.fader_bank_labels[d["bank"]] = d["label"]
            if d.get("page") is not None:
                self.fader_bank_pages[d["bank"]] = d["page"]
        elif n == "ds":
            self.ds_buttons[(d["bank"], d["button"])] = (d["label"], d["target"])
        elif n == "ds.bank":
            self.ds_bank_labels[d["bank"]] = d["label"]
            if d.get("page") is not None:
                self.ds_bank_pages[d["bank"]] = d["page"]
