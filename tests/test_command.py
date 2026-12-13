from __future__ import annotations

from datetime import timedelta

import pytest

from etceos import Eos, Key, ValidationError
from etceos.command import Command, format_cue_number, format_number, format_time, wire_text


def test_spec_examples(dry: Eos) -> None:
    front = dry.chan(1).thru(10)
    assert str(front.at(75)) == "Chan 1 Thru 10 At 75"
    assert str(front.at(0)) == "Chan 1 Thru 10 At 0"
    assert str(front) == "Chan 1 Thru 10"
    assert str(dry.chan([1, 2, 3, 4, 7, 9, 10]).full()) == "Chan 1 Thru 4 + 7 + 9 Thru 10 Full"
    assert str(dry.group(5).at(50).time(3)) == "Group 5 At 50 Time 3"


def test_label_travels_as_argument(dry: Eos) -> None:
    cmd = dry.record().cue(12, list=2).time(4).label("Blackout")
    assert cmd.command_text == "Record Cue 2 / 12 Time 4 Label %1"
    assert cmd.args == ("Blackout",)
    assert cmd.preview() == "Record Cue 2 / 12 Time 4 Label Blackout"


def test_hostile_label_cannot_run_a_command(dry: Eos) -> None:
    cmd = dry.chan(1).label("x# Clear_Show#")
    assert "#" not in cmd.command_text
    assert cmd.args == ("x# Clear_Show#",)


def test_raw_args_are_renumbered_after_existing_ones(dry: Eos) -> None:
    cmd = dry.chan(1).label("a").text("Label %1", "b")
    assert cmd.command_text == "Chan 1 Label %1 Label %2"
    assert cmd.args == ("a", "b")


def test_cue_always_carries_its_list(dry: Eos) -> None:
    assert str(dry.cue(5)) == "Cue 1 / 5"
    dry.default_cue_list = 3
    assert str(dry.cue(5)) == "Cue 3 / 5"
    assert str(dry.cue(2.5, list=7, part=2)) == "Cue 7 / 2.5 Part 2"


def test_selective_record_is_one_command(dry: Eos) -> None:
    assert str(dry.chan(1).thru(5).record().group(1)) == "Chan 1 Thru 5 Record Group 1"


def test_address_slash_has_spaces(dry: Eos) -> None:
    assert str(dry.addr(2, 1)) == "Address 2 / 1"
    assert str(dry.addr(513)) == "Address 513"


def test_go_to_cue(dry: Eos) -> None:
    assert str(dry.go_to_cue(5).time(2)) == "Go_To_Cue 1 / 5 Time 2"


@pytest.mark.parametrize(
    "build",
    [
        lambda e: e.chan(1).key("At").at(5),
        lambda e: e.chan(1).thru(5).thru(6),
        lambda e: e.cue(1).at(50),
        lambda e: e.chan(0),
        lambda e: e.chan(1).at(101),
        lambda e: e.chan(1).at(-1),
        lambda e: e.cue(1.2345),
        lambda e: e.cue(0),
        lambda e: e.chan(1).time(-1),
        lambda e: e.addr(1, 600),
        lambda e: e.chan([]),
    ],
)
def test_validation_errors(dry: Eos, build) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValidationError):
        build(dry)


def test_non_strict_allows_out_of_range() -> None:
    with Eos(dry_run=True, strict=False) as e:
        assert str(e.chan(1).at(120)) == "Chan 1 At 120"


def test_destructive_needs_confirm(dry: Eos) -> None:
    with pytest.raises(ValidationError):
        dry.cue(5).delete().enter()
    with pytest.raises(ValidationError):
        dry.cmd("Clear_Show").enter()
    with pytest.raises(ValidationError):
        dry.cmd("New Show").enter()
    dry.cmd("Clear_Show", confirm=True).enter()
    dry.cue(5).delete(confirm=True).enter()
    dry.cue(5).move_to(6, confirm=True).enter()


def test_wire_text_terminals(dry: Eos) -> None:
    cmd = dry.chan(1).at(50)
    assert wire_text(cmd, "enter") == "Chan 1 At 50#"
    assert wire_text(cmd, "send") == "Chan 1 At 50"
    assert wire_text(cmd, "append") == "Chan 1 At 50"
    delete = Command(strict=True).delete(confirm=True).cue(5)
    assert wire_text(delete, "enter") == "Delete Cue 1 / 5##"
    assert wire_text(delete, "enter", reactive_confirm=True) == "Delete Cue 1 / 5#"


def test_terminals_send_expected_osc(dry: Eos) -> None:
    dry.chan(1).at(50).enter()
    dry.chan(2).send()
    dry.chan(3).append()
    dry.chan(4).append(enter=False)
    assert [(m.address, m.args) for m in dry.sent] == [
        ("/eos/newcmd", ("Chan 1 At 50#",)),
        ("/eos/newcmd", ("Chan 2",)),
        ("/eos/cmd", ("Chan 3#",)),
        ("/eos/cmd", ("Chan 4",)),
    ]


def test_key_method(dry: Eos) -> None:
    assert str(dry.chan(1).key(Key.FULL)) == "Chan 1 Full"
    assert Key.GO_TO_CUE == "Go_To_Cue"


def test_unknown_key_warns(dry: Eos, caplog: pytest.LogCaptureFixture) -> None:
    dry.chan(1).key("Frobnicate")
    assert "unknown Eos key" in caplog.text


@pytest.mark.parametrize(
    ("value", "text"),
    [(1.50, "1.5"), (3.0, "3"), (75, "75"), ("2.10", "2.1"), (0.125, "0.125")],
)
def test_format_number(value: float, text: str) -> None:
    assert format_number(value) == text


def test_format_cue_and_time() -> None:
    assert format_cue_number("2.100") == "2.1"
    assert format_time(timedelta(seconds=90)) == "90"
    assert format_time(0.5) == "0.5"
    with pytest.raises(ValidationError):
        format_time("3")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        format_number(True)
