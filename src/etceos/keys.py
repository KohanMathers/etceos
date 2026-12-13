from __future__ import annotations

import sys
from enum import Enum

if sys.version_info >= (3, 11):
    from enum import StrEnum
else:

    class StrEnum(str, Enum):
        def __str__(self) -> str:
            return str(self.value)


class Key(StrEnum):
    """Eos key names, as used after `/eos/key/`. `Key.GO_TO_CUE == "Go_To_Cue"`.

    Unknown names are still accepted, with a warning.
    """

    GO_0 = "Go_0"
    STOP_BACK_0 = "Stop_Back_0"
    GO = "Go"
    STOP_BACK = "Stop_Back"
    GO_TO_CUE = "Go_To_Cue"
    RELEASE = "Release"
    ASSERT = "Assert"
    SNEAK = "Sneak"
    LOAD = "Load"
    CHAN = "Chan"
    GROUP = "Group"
    ADDRESS = "Address"
    CUE = "Cue"
    PART = "Part"
    SUB = "Sub"
    MACRO = "Macro"
    EFFECT = "Effect"
    PRESET = "Preset"
    INTENSITY_PALETTE = "Intensity_Palette"
    FOCUS_PALETTE = "Focus_Palette"
    COLOR_PALETTE = "Color_Palette"
    BEAM_PALETTE = "Beam_Palette"
    CURVE = "Curve"
    SNAPSHOT = "Snapshot"
    THRU = "Thru"
    PLUS = "+"
    MINUS = "-"
    AT = "At"
    FULL = "Full"
    OUT = "Out"
    HOME = "Home"
    LEVEL = "Level"
    NEXT = "Next"
    LAST = "Last"
    SELECT_LAST = "Select_Last"
    SELECT_ACTIVE = "Select_Active"
    REM_DIM = "Rem_Dim"
    TIME = "Time"
    DELAY = "Delay"
    FOLLOW = "Follow"
    HANG = "Hang"
    LABEL = "Label"
    LINK = "Link"
    BLOCK = "Block"
    MARK = "Mark"
    RECORD = "Record"
    RECORD_ONLY = "Record_Only"
    UPDATE = "Update"
    TRACE = "Trace"
    CUE_ONLY = "Cue_Only"
    COPY_TO = "Copy_To"
    MOVE_TO = "Move_To"
    DELETE = "Delete"
    BY_TYPE = "By_Type"
    ALWAYS_ABSOLUTE = "Always_Absolute"
    LOCK = "Lock"
    STOP_EFFECT = "Stop_Effect"
    ENTER = "Enter"
    CLEAR_CMDLINE = "Clear_CmdLine"
    CLEAR = "Clear"
    SHIFT = "Shift"
    LIVE = "Live"
    BLIND = "Blind"
    LEARN = "Learn"
    OPEN_DMX_PATCH = "open_dmx_patch"
    UNDO = "Undo"
    SOFTKEY_1 = "softkey_1"
    SOFTKEY_2 = "softkey_2"
    SOFTKEY_3 = "softkey_3"
    SOFTKEY_4 = "softkey_4"
    SOFTKEY_5 = "softkey_5"
    SOFTKEY_6 = "softkey_6"
    SOFTKEY_7 = "softkey_7"
    SOFTKEY_8 = "softkey_8"
    SOFTKEY_9 = "softkey_9"
    SOFTKEY_10 = "softkey_10"
    SOFTKEY_11 = "softkey_11"
    SOFTKEY_12 = "softkey_12"


_KNOWN = {k.value.lower() for k in Key}


def key_name(key: Key | str) -> tuple[str, bool]:
    """The key's name, and whether it's a known Eos key."""
    name = str(key.value if isinstance(key, Key) else key)
    return name, name.lower() in _KNOWN
