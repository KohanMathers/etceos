from __future__ import annotations

from pathlib import Path

import pytest

from etceos import AsyncEos, Eos, ValidationError
from etceos.export import AsciiShow
from etceos.testing import FakeEos

from .conftest import BASIC

GOLDEN = """\
Ident 3:0\r
Manufacturer ETC\r
Console Eos\r
$$Format 3.20\r
 \r
$CueList 1\r
 \r
Cue 1 1\r
   Text Step 1\r
   Up 0.5\r
   $$TimeUp 0.5 0 0 1\r
   Down 0.5\r
   $$TimeDown 0.5 0 0 1\r
   $$ChanMove  1@Hff 2@H00 3@H00\r
   Chan  1@Hff 2@H00 3@H00\r
 \r
Cue 2 1\r
   Up 3\r
   $$TimeUp 3 0 0 1\r
   $$ChanMove  2@H80 3@H4d\r
   Chan  1@Hff 2@H80 3@H4d\r
 \r
$CueList 2\r
 \r
Cue 2.5 2\r
   Up 3\r
   $$TimeUp 3 1 0 0\r
   Down 5\r
   $$TimeDown 5 0 0 1\r
   $$Follow 2\r
   $$Link 2/1\r
   $$ChanMove  2@H74\r
   Chan  2@H74\r
 \r
$Group 1\r
   Text Front\r
   $$ChanList      1     2     3\r
 \r
EndData\r
"""


def build() -> AsciiShow:
    show = AsciiShow(console="Eos")
    show.group(1, "Front", channels=range(1, 4))
    show.cue(2.5, list=2, up=3, up_delay=1, down=5, follow=2, link=1, levels={2: 45.5})
    show.cue(1, list=1, up=0.5, down=0.5, label="Step 1", levels={1: 100, 2: 0, 3: 0})
    show.cue(2, list=1, up=3, levels={1: 100, 2: 50, 3: 30})
    return show


def test_golden_text(tmp_path: Path) -> None:
    show = build()
    assert show.to_text() == GOLDEN
    path = show.write(tmp_path / "chase.asc")
    assert path.read_bytes() == GOLDEN.encode("ascii")


def test_long_chan_lines_wrap_at_80() -> None:
    show = AsciiShow()
    show.cue(1, levels={c: 100 for c in range(1, 200)})
    lines = show.to_text().split("\r\n")
    chan = [ln for ln in lines if ln.startswith("   Chan")]
    assert len(chan) > 1 and all(len(ln) <= 80 for ln in chan)
    assert sum(ln.count("@") for ln in chan) == 199


def test_text_is_one_ascii_line() -> None:
    show = AsciiShow()
    show.cue(1, label="Line one\nLine two — dash")
    assert "   Text Line one Line two ? dash" in show.to_text()


@pytest.mark.parametrize(
    ("pct", "hexed"), [(100, "Hff"), (50, "H80"), (30, "H4d"), (75, "Hbf"), (20, "H33"), (0, "H00")]
)
def test_levels_match_eos_hex(pct: float, hexed: str) -> None:
    from etceos.export.ascii import _format_level

    assert _format_level(pct) == hexed


def test_long_group_chanlist_wraps() -> None:
    show = AsciiShow()
    show.group(5, channels=range(1, 40))
    lines = [ln for ln in show.to_text().split("\r\n") if "$$ChanList" in ln]
    assert len(lines) > 1 and all(len(ln) <= 80 for ln in lines)


@pytest.mark.parametrize(
    "bad",
    [
        lambda s: s.cue(1, levels={1: 101}),
        lambda s: s.cue(1, levels={0: 50}),
        lambda s: s.cue(1.2345),
        lambda s: s.cue(1, up=-1),
        lambda s: s.cue(1, list=0),
        lambda s: s.group(1, channels=[0]),
    ],
)
def test_validation(bad) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises((ValidationError, TypeError)):
        bad(AsciiShow())


def test_commands_preview(dry: Eos) -> None:
    show = build()
    show.cue_list(2, "Side")
    texts = [c.preview() for c in show.commands(dry)]
    assert texts == [
        "Chan 1 Thru 3 Record Group 1 Label Front",
        "Cue 2 / Label Side",
        "Chan 1 At 100",
        "Chan 2 Thru 3 At 0",
        "Chan 1 Thru 3 Record Cue 1 / 1 Time 0.5 / 0.5 Label Step 1",
        "Chan 1 At 100",
        "Chan 2 At 50",
        "Chan 3 At 30",
        "Chan 1 Thru 3 Record Cue 1 / 2 Time 3",
        "Chan 2 At 45.5",
        "Chan 2 Record Cue 2 / 2.5 Time 3 Delay 1 Time / 5 Delay / 0 Follow 2 Link 1",
    ]


def test_apply_against_fake(fake: FakeEos, eos: Eos) -> None:
    results = build().apply(eos)
    assert all(r.ok for r in results)
    assert fake.commands[-1] == "Chan 2 Record Cue 2 / 2.5 Time 3 Delay 1 Time / 5 Delay / 0 Follow 2 Link 1#"
    assert fake.command_args[0] == ("Front",)


async def test_apply_async() -> None:
    with FakeEos(show=BASIC) as fake:
        async with AsyncEos(fake.host, port=fake.port, timeout=1.0) as aeos:
            results = await build().apply(aeos)
            assert len(results) == 10
        assert fake.commands[-1].startswith("Chan 2 Record Cue 2 / 2.5")


def test_writer_only_uses_keywords_eos_exports() -> None:
    from .conftest import FIXTURES

    eos_text = (FIXTURES / "etcnomad_3.3.11_export.asc").read_text(encoding="ascii")
    eos_keywords = {ln.split()[0] for ln in eos_text.splitlines() if ln.strip() and not ln.lstrip().startswith("!")}
    show = build()
    show.cue_list(1, "Chase")
    ours = {ln.split()[0] for ln in show.to_text().splitlines() if ln.strip()}
    assert ours - eos_keywords <= {"$$Follow", "$$Link"}
    assert "$$Follow" in eos_text and "$$Link list/cue" in eos_text


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"up": 3, "down": 5}, "Time 3 / 5"),
        ({"up": 2, "down": 2}, "Time 2 / 2"),
        ({"down": 4}, "Time / 4"),
        ({"up": 2}, "Time 2"),
        ({"up": 3, "down": 5, "up_delay": 1, "down_delay": 2}, "Time 3 Delay 1 Time / 5 Delay / 2"),
        ({"up": 3, "down": 5, "up_delay": 1}, "Time 3 Delay 1 Time / 5 Delay / 0"),
        ({"up": 3, "up_delay": 1}, "Time 3 Delay 1 Delay / 0"),
        ({"down": 5, "down_delay": 2}, "Time / 5 Delay / 2"),
    ],
)
def test_apply_time_syntax(dry: Eos, kwargs: dict[str, float], expected: str) -> None:
    show = AsciiShow()
    show.cue(1, list=97, **kwargs)
    (cmd,) = show.commands(dry)
    assert cmd.preview() == f"Record Cue 97 / 1 {expected}"
