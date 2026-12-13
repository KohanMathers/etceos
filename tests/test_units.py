from __future__ import annotations

import pytest

from etceos import ChannelSet
from etceos.events import parse_event, patterns_for
from etceos.models import EosVersion, ItemReply, PatchEntry, build_model, group_cue_parts
from etceos.osc import OscMessage, decode, encode
from etceos.state import LiveState
from etceos.transport.tcp import LengthDecoder, SlipDecoder, length_encode, slip_encode


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("1-5", [1, 2, 3, 4, 5]),
        ("1-4,7,9-10", [1, 2, 3, 4, 7, 9, 10]),
        ("1 Thru 5 + 8", [1, 2, 3, 4, 5, 8]),
        ("1 thru 10 - 5", [1, 2, 3, 4, 6, 7, 8, 9, 10]),
        (20, [20]),
        (range(3, 6), [3, 4, 5]),
        ([5, 1, 1, 3], [1, 3, 5]),
        ("", []),
    ],
)
def test_channelset_parse(given: object, expected: list[int]) -> None:
    assert list(ChannelSet(given)) == expected  # type: ignore[arg-type]


def test_channelset_format_and_ops() -> None:
    cs = ChannelSet([1, 2, 3, 4, 7, 9, 10])
    assert str(cs) == "1 Thru 4 + 7 + 9 Thru 10"
    assert cs.to_range() == "1-4,7,9-10"
    assert 7 in cs and 8 not in cs and len(cs) == 7
    assert cs == [1, 2, 3, 4, 7, 9, 10]
    assert ChannelSet("1-3") | 5 == [1, 2, 3, 5]
    assert ChannelSet("1-5") - [2, 3] == [1, 4, 5]
    assert repr(ChannelSet(1)) == "ChannelSet('1')"


@pytest.mark.parametrize("bad", ["1-", "abc", "1 Thru Thru 2"])
def test_channelset_rejects_garbage(bad: str) -> None:
    with pytest.raises(ValueError):
        ChannelSet(bad)


def test_slip_roundtrip_with_escapes() -> None:
    packets = [b"\xc0abc\xdb", b"plain", b"\xdb\xdc\xc0\xc0"]
    stream = b"".join(slip_encode(p) for p in packets)
    dec = SlipDecoder()
    out = []
    for i in range(len(stream)):
        out += dec.feed(stream[i : i + 1])
    assert out == packets


def test_length_framing_roundtrip() -> None:
    packets = [b"one", b"", b"three!!"]
    stream = b"".join(length_encode(p) for p in packets)
    dec = LengthDecoder()
    got = dec.feed(stream[:6]) + dec.feed(stream[6:])
    assert got == [b"one", b"", b"three!!"]


def test_osc_codec_types() -> None:
    msg = OscMessage("/eos/newcmd", ("Cue %1 Label %2#", 5, "Intro", 1.5, True, False))
    (back,) = decode(encode(msg))
    assert back.address == "/eos/newcmd"
    assert back.args[:3] == ("Cue %1 Label %2#", 5, "Intro")
    assert back.args[3] == pytest.approx(1.5)
    assert back.args[4:] == (True, False)


def names(msg: OscMessage) -> dict[str, dict[str, object]]:
    return {e.name: e.data for e in parse_event(msg) if e.name != "raw"}


def test_parse_cue_events() -> None:
    assert names(OscMessage("/eos/out/event/cue/1/12/fire")) == {
        "cue.fired": {"list": 1, "cue": "12", "part": 0, "label": ""}
    }
    ev = names(OscMessage("/eos/out/active/cue/1/12", (0.4,)))["cue.active"]
    assert ev["list"] == 1 and ev["cue"] == "12" and ev["percent"] == pytest.approx(0.4)
    text = names(OscMessage("/eos/out/active/cue/text", ("99/1 etceos test 1.9 3%",)))["cue.active"]
    assert text["list"] == 99 and text["cue"] == "1" and text["label"] == "etceos test"
    assert text["percent"] == pytest.approx(0.03)


def test_parse_cmdline_and_misc() -> None:
    assert names(OscMessage("/eos/out/cmd", ("LIVE: Group 9999 Error : Group Does Not Exist", 1)))["cmdline"] == {
        "text": "LIVE: Group 9999 Error : Group Does Not Exist",
        "error": True,
    }
    assert names(OscMessage("/eos/out/show/name", ("Hamlet",)))["show.name"] == {"name": "Hamlet"}
    assert names(OscMessage("/eos/out/user", (4000,)))["user"] == {"user": 4000}
    assert names(OscMessage("/eos/out/softkey/3", ("Snapshot",)))["softkey"] == {"index": 3, "text": "Snapshot"}
    assert names(OscMessage("/eos/out/event/state", (1,)))["mode"] == {"mode": "live"}
    n = names(OscMessage("/eos/out/notify/cue/1/list/0/2", (7, "2-3")))
    assert n["notify.cue"] == {"type": "cue", "path": ("1",), "changed": ["2-3"]}


def test_parse_banks() -> None:
    assert names(OscMessage("/eos/out/ds/1", ("Groups [2]",)))["ds.bank"] == {
        "bank": 1,
        "label": "Groups [2]",
        "page": 2,
    }
    assert names(OscMessage("/eos/out/ds/1/5", ("15", "15")))["ds"] == {
        "bank": 1,
        "button": 5,
        "label": "15",
        "target": "15",
    }
    assert names(OscMessage("/eos/fader/1/2", (0.5,)))["fader"]["level"] == 0.5
    assert names(OscMessage("/eos/out/fader/1/1/name", ("L2 (1)",)))["fader"]["name"] == "L2 (1)"
    assert names(OscMessage("/eos/out/fader/1", ("2",)))["fader.bank"] == {"bank": 1, "label": "2", "page": 2}


def test_live_state_tracks_events() -> None:
    st = LiveState()
    for msg in [
        OscMessage("/eos/out/active/cue/1/12", (0.4,)),
        OscMessage("/eos/out/active/cue/text", ("1/12 Storm 5.0 40%",)),
        OscMessage("/eos/out/cmd", ("LIVE: Chan 1 #", 0)),
        OscMessage("/eos/out/ds/1", ("Groups [2]",)),
    ]:
        for ev in parse_event(msg):
            st.apply(ev)
    assert st.active_cue is not None
    assert (st.active_cue.list, st.active_cue.cue, st.active_cue.label) == (1, "12", "Storm")
    assert st.active_cue.percent == pytest.approx(0.4)
    assert st.cmdline == "LIVE: Chan 1 #"
    assert st.ds_bank_pages == {1: 2}


def test_filter_patterns() -> None:
    assert patterns_for("*") is None
    assert patterns_for("raw") is None
    assert "/eos/out/event/cue/*" in (patterns_for("cue.*") or ())
    assert patterns_for("connection.lost") == ()


def test_cue_model_and_parts() -> None:
    base_args = (
        0,
        "uid",
        "Opening",
        5000,
        0,
        -1,
        -1,
        -1,
        -1,
        -1,
        -1,
        -1,
        -1,
        False,
        "0",
        100,
        "",
        "",
        "",
        0,
        -1,
        -1,
        False,
        -1,
        False,
        "",
        2,
        "",
        "",
        False,
        -1,
    )
    base = build_model(ItemReply("cue", ("1", "3", "0"), base_args))
    assert base.label == "Opening" and base.up_time == 5.0 and base.down_time is None
    assert base.curve is None and base.link is None and base.part_count == 2
    p1 = build_model(ItemReply("cue", ("1", "3", "1"), (*base_args[:30], 0)))
    p2 = build_model(ItemReply("cue", ("1", "3", "2"), (*base_args[:30], 1)))
    (grouped,) = group_cue_parts([p2, base, p1])
    assert [p.part for p in grouped.parts] == [1, 2]


def test_patch_universe_offset() -> None:
    args = (0, "uid", "", "Generic", "Dimmer", 1124, 1124, 0, "", *[""] * 10, 1, 1124)
    p: PatchEntry = build_model(ItemReply("patch", ("12", "1"), args))
    assert (p.universe, p.offset, p.end_address) == (3, 100, 1124)
    assert PatchEntry(channel=1, part=1).universe is None


def test_empty_sublist_means_empty() -> None:
    g = build_model(ItemReply("group", ("11",), (0, "uid", "Empty"), {"channels": (0, "uid")}))
    assert list(g.channels) == []
    single = build_model(ItemReply("group", ("1",), (0, "uid", "One"), {"channels": (0, "uid", 20)}))
    assert list(single.channels) == [20]


def test_sub_times_and_unknown_args_kept_raw() -> None:
    s = build_model(
        ItemReply(
            "sub",
            ("1",),
            (
                0,
                "u",
                "Specials",
                "Additive",
                "Proportional",
                True,
                False,
                True,
                False,
                "",
                "0",
                "Man",
                "1:30",
                "future",
            ),
        )
    )
    assert s.up_time == 0.0 and s.dwell_time is None and s.down_time == 90.0
    assert s.raw == ("future",)


def test_eos_version_compares_with_tuples() -> None:
    v = EosVersion.parse("3.3.11.29")
    assert v >= (3, 1) and v < (3, 4) and v == (3, 3, 11, 29)
    assert str(v) == "3.3.11.29"
