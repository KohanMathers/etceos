from __future__ import annotations

import threading
import time

import pytest

from etceos import (
    AsyncEos,
    CommandError,
    ConfirmationRequired,
    ConnectionLost,
    Eos,
    EosConnectionError,
    Timeout,
    ValidationError,
)
from etceos.testing import FakeEos

from .conftest import BASIC


def wait_until(cond, timeout: float = 2.0) -> bool:  # type: ignore[no-untyped-def]
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_connect_sequence(fake: FakeEos, eos: Eos) -> None:
    assert eos.connected
    assert eos.version == (3, 3, 11, 29)
    assert eos.version is not None and eos.version.fixture_library == "3.3.11.2"
    assert eos.user == fake.auto_user
    addresses = [m.address for m in fake.received]
    assert addresses[:3] == ["/eos/ping", "/eos/get/version", "/eos/user/auto"]
    assert "/eos/subscribe" in addresses
    assert "/eos/out/get/*" in fake.filters and "/eos/out/cmd" in fake.filters
    assert eos.ping() >= 0


def test_fixed_user(fake: FakeEos) -> None:
    with Eos(fake.host, port=fake.port, user=0) as e:
        assert e.user == 0
        with e.as_user(5):
            assert e.user == 5
        assert e.user == 0


def test_connect_refused_names_host_and_hint() -> None:
    with pytest.raises(EosConnectionError) as info:
        Eos("127.0.0.1", port=1, timeout=0.5).connect()
    assert "127.0.0.1:1" in str(info.value) and "Third Party OSC" in str(info.value)


def test_no_ping_reply_times_out(fake: FakeEos) -> None:
    fake.answer_ping = False
    e = Eos(fake.host, port=fake.port, timeout=0.3, auto_reconnect=False)
    with pytest.raises(Timeout):
        e.connect()
    e.close()


def test_eos_inside_event_loop_points_to_asynceos() -> None:
    import asyncio

    async def inner() -> None:
        Eos(dry_run=True)

    with pytest.raises(RuntimeError, match="AsyncEos"):
        asyncio.run(inner())


def test_spec_testing_example(fake: FakeEos, eos: Eos) -> None:
    eos.chan(1).at(10).enter()
    assert fake.commands[0] == "Chan 1 At 10#"


def test_enter_returns_echo(fake: FakeEos, eos: Eos) -> None:
    result = eos.chan(1).at(50).enter()
    assert result.ok and result.cmdline == "LIVE: Chan 1 At 50#"
    labelled = eos.cue(5).label("Intro # Clear_Show").enter()
    assert fake.commands[-1] == "Cue 1 / 5 Label %1#"
    assert fake.command_args[-1] == ("Intro # Clear_Show",)
    assert labelled.ok


def test_error_flag_raises_command_error(fake: FakeEos, eos: Eos) -> None:
    fake.errors["Group 9999"] = "Group Does Not Exist"
    with pytest.raises(CommandError) as info:
        eos.group(9999).at(50).enter()
    assert "Group Does Not Exist" in str(info.value)
    assert info.value.cmdline is not None and "Error :" in info.value.cmdline
    assert eos.group(9999).at(50).enter(check=False).cmdline is None


def test_confirmation_prompt(fake: FakeEos, eos: Eos) -> None:
    fake.confirm_prompts.append("Record Cue")
    with pytest.raises(ConfirmationRequired):
        eos.record().cue(3).enter()
    assert wait_until(lambda: fake.commands[-1] == "")
    result = eos.cues.record(3, confirm=True)
    assert result.ok
    assert fake.commands[-2:] == ["Record Cue 1 / 3#", "#"]


def test_delete_needs_confirm_and_sends_single_enter_on_two_way(fake: FakeEos, eos: Eos) -> None:
    with pytest.raises(ValidationError):
        eos.cues[1, 5].delete()
    eos.cues[1, 5].delete(confirm=True)
    assert fake.commands[-1] == "Delete Cue 1 / 5#"


def test_record_over_cached_cue_needs_confirm(fake: FakeEos, eos: Eos) -> None:
    eos.show.sync()
    with pytest.raises(ValidationError, match="exists"):
        eos.cues.record(2)
    eos.cues.record(2, confirm=True)
    eos.cues.record(50, channels=range(1, 6), time=0.5, label="New")
    assert fake.commands[-1] == "Chan 1 Thru 5 Record Cue 1 / 50 Time 0.5 Label %1#"


def test_direct_actions(fake: FakeEos, eos: Eos) -> None:
    eos.cues[1, 5].fire()
    eos.cues[5].fire()
    eos.go()
    eos.subs[3].level = 0.75
    eos.subs[3].bump()
    eos.macros[101].fire()
    eos.macros[1].label("New")
    eos.groups[10].select()
    eos.palettes.color[3].fire()
    eos.channels[1].level = 50
    eos.channels[1].param("Zoom", 30)
    with eos.hold("Shift"):
        eos.key("Go_0")
    assert wait_until(lambda: (fake.received[-1].address, fake.received[-1].args) == ("/eos/key/Shift", (0.0,)))
    got = [(m.address, m.args) for m in fake.received]
    assert ("/eos/cue/1/5/fire", ()) in got
    assert ("/eos/sub/3", (0.75,)) in got
    assert ("/eos/sub/3/fire", (1.0,)) in got and ("/eos/sub/3/fire", (0.0,)) in got
    assert ("/eos/macro/101/fire", ()) in got
    assert ("/eos/set/macro/1/label", ("New",)) in got
    assert ("/eos/group", (10,)) in got
    assert ("/eos/cp/fire", (3,)) in got
    assert ("/eos/chan/1/at", (50.0,)) in got
    assert ("/eos/chan/1/param/zoom", (30.0,)) in got
    keys = [(a, x) for a, x in got if a.startswith("/eos/key/")]
    assert keys[-4:] == [
        ("/eos/key/Shift", (1.0,)),
        ("/eos/key/Go_0", (1.0,)),
        ("/eos/key/Go_0", (0.0,)),
        ("/eos/key/Shift", (0.0,)),
    ]


def test_hold_releases_on_exception(fake: FakeEos, eos: Eos) -> None:
    with pytest.raises(ZeroDivisionError), eos.hold("Shift"):
        1 / 0
    assert wait_until(lambda: fake.received[-1].args == (0.0,))
    assert fake.received[-1].address == "/eos/key/Shift"


def test_level_validation(eos: Eos) -> None:
    with pytest.raises(ValidationError):
        eos.subs[1].level = 1.5
    with pytest.raises(ValidationError):
        eos.channels[1].level = 101
    with pytest.raises(ValidationError):
        eos.channels[0]


def test_read_cue_list_groups_parts(eos: Eos) -> None:
    cues = eos.cues.list(1)
    assert [c.number for c in cues] == ["1", "2", "2.5", "3"]
    storm = cues[1]
    assert (storm.label, storm.up_time, storm.follow, storm.notes) == ("Storm", 3.0, 2.0, "thunder")
    assert [p.part for p in cues[3].parts] == [1, 2]
    assert cues[0].effects == () and cues[0].links == ()


def test_read_single_objects(eos: Eos) -> None:
    cue = eos.cues[1, 3].get()
    assert cue.label == "Parts" and len(cue.parts) == 2
    assert eos.cues[1, 3, 2].get().part == 2
    group = eos.groups[10].get()
    assert group.label == "Front" and list(group.channels) == list(range(1, 11))
    assert list(eos.groups[1].get().channels) == [20]
    parts = eos.patch[13].get()
    assert [(p.part, p.address) for p in parts] == [(1, 20), (2, 30)]
    assert eos.groups[42].get() is None


def test_read_every_type(eos: Eos) -> None:
    assert [c.label for c in eos.cuelists.all()] == ["Opening", ""]
    patch = eos.patch.all()
    mac = next(p for p in patch if p.channel == 20)
    assert (mac.model, mac.intensity_address, mac.end_address, mac.gel, mac.notes) == (
        "Mac Aura Standard",
        101,
        113,
        "R02",
        "hung on pipe 1",
    )
    assert eos.patch[11].get()[0].universe == 2
    ip = {p.number: p for p in eos.palettes.intensity.all()}
    assert ip[3].absolute and not ip[3].locked and ip[6].locked
    assert eos.palettes.color.all()[0].channels == [20]
    assert eos.presets.all()[0].label == "Look"
    assert eos.macros.all()[0].text == "Clear_CmdLine Chan 1 At Full\r"
    sub = eos.subs.all()[0]
    assert (sub.label, sub.htp, sub.dwell_time) == ("Specials", True, None)
    fx = eos.fx.all()[0]
    assert (fx.number, fx.type, fx.scale) == (901, "Focus", 25)
    assert eos.curves.all()[0].label == "IES Square"
    assert len(eos.snapshots.all()) == 1 and len(eos.magic_sheets.all()) == 1
    pm = eos.pixmaps.all()[0]
    assert (pm.label, pm.interface, pm.server_channel, pm.width) == ("Test map", "sACN DMX", None, 32)


def test_show_cache_sync_and_export(eos: Eos, tmp_path) -> None:  # type: ignore[no-untyped-def]
    eos.show.sync()
    assert eos.show.synced and eos.show.follow
    assert eos.show.cues[1]["2"].label == "Storm"
    assert eos.show.groups[10].label == "Front"
    assert len(eos.show.patch[13]) == 2
    path = tmp_path / "show.json"
    eos.show.export_json(path)
    assert '"Storm"' in path.read_text()


def test_show_cache_follows_notify(fake: FakeEos, eos: Eos) -> None:
    eos.show.sync()
    items = fake.show["items"]["group"]
    items[1]["args"] = ["Front renamed"]
    fake.emit("/eos/out/notify/group/list/0/2", 0, "10")
    assert wait_until(lambda: eos.show.groups[10].label == "Front renamed")


def test_handlers_wait_for_and_state(fake: FakeEos, eos: Eos) -> None:
    fired: list[object] = []
    done = threading.Event()

    @eos.on("cue.fired")
    def on_fire(ev):  # type: ignore[no-untyped-def]
        fired.append((ev.list, ev.cue))
        done.set()

    fake.emit("/eos/out/event/cue/1/12/fire")
    assert done.wait(2)
    assert fired == [(1, "12")]

    t = threading.Timer(0.1, lambda: fake.emit("/eos/out/active/cue/1/12", 0.5))
    t.start()
    ev = eos.wait_for("cue.active", where=lambda e: e.cue == "12", timeout=2)
    assert ev.percent == pytest.approx(0.5)
    fake.emit("/eos/out/active/cue/text", "1/12 Storm 5.0 50%")
    fake.emit("/eos/out/show/name", "Hamlet")
    assert wait_until(lambda: eos.state.show_name == "Hamlet")
    assert eos.state.active_cue is not None and eos.state.active_cue.label == "Storm"
    with pytest.raises(Timeout):
        eos.wait_for("macro", timeout=0.2)


def test_handler_errors_do_not_stop_dispatch(fake: FakeEos, eos: Eos) -> None:
    seen = threading.Event()
    eos.on("show.name", lambda ev: 1 / 0)
    eos.on("show.name", lambda ev: seen.set())
    fake.emit("/eos/out/show/name", "X")
    assert seen.wait(2)


def test_events_iterator(fake: FakeEos, eos: Eos) -> None:
    threading.Timer(0.1, lambda: fake.emit("/eos/out/softkey/1", "Snapshot")).start()
    it = eos.events("softkey", timeout=2)
    ev = next(it)
    it.close()
    assert (ev.index, ev.text) == (1, "Snapshot")
    assert eos.softkeys() == {1: "Snapshot"}


def test_raw_handler_turns_filtering_off(fake: FakeEos, eos: Eos) -> None:
    assert fake.filters
    eos.on("raw", lambda ev: None)
    assert wait_until(lambda: not fake.filters)


def test_raw_request(fake: FakeEos, eos: Eos) -> None:
    replies = eos.raw.request("/eos/get/group/count")
    assert replies[0].address == "/eos/out/get/group/count" and replies[0].args == (3,)


def test_direct_select_bank(fake: FakeEos, eos: Eos) -> None:
    ds = eos.direct_selects.bank(1, "group", count=4)
    assert wait_until(lambda: ds[2].label == "Front")
    assert ds[2].target == "10" and ds.page == 1
    ds[2].press()
    ds.page_down()
    ds.page_to(3)
    assert wait_until(lambda: fake.received[-1].address == "/eos/ds/1/group/3/4")
    addrs = [m.address for m in fake.received]
    assert "/eos/ds/1/2" in addrs and "/eos/ds/1/page/1" in addrs
    fake.emit("/eos/out/ds/1", "Groups [3]")
    assert wait_until(lambda: ds.page == 3)
    with pytest.raises(ValidationError):
        eos.direct_selects.bank(2, "nonsense")


def test_fader_bank(fake: FakeEos, eos: Eos) -> None:
    fb = eos.faders.bank(1, count=3)
    assert wait_until(lambda: fb[3].name == "F3")
    fb[1].level = 0.5
    fb[2].fire()
    fake.emit("/eos/fader/1/3", 0.25)
    assert wait_until(lambda: fb[3].level == 0.25)
    assert fb.page == 1
    fb.page_down()
    fb.page_to(2)
    assert wait_until(lambda: fb.page == 2)
    addrs = [(m.address, m.args) for m in fake.received]
    assert ("/eos/fader/1/config/1/3", ()) in addrs
    assert ("/eos/fader/1/1", (0.5,)) in addrs and ("/eos/fader/1/2/fire", (1.0,)) in addrs
    assert ("/eos/fader/1/page/1", ()) in addrs and ("/eos/fader/1/config/2/3", ()) in addrs


def test_dry_run_context(fake: FakeEos, eos: Eos) -> None:
    before = len(fake.received)
    with eos.dry_run() as sent:
        eos.chan(1).at(50).enter()
        eos.cues[1, 1].fire()
        assert eos.cues.list(1) == []
    assert [m.address for m in sent] == ["/eos/newcmd", "/eos/cue/1/1/fire"]
    time.sleep(0.1)
    assert len(fake.received) == before


def test_connection_lost_and_restored(fake: FakeEos) -> None:
    with Eos(fake.host, port=fake.port, timeout=1.0) as e:
        lost, restored = threading.Event(), threading.Event()
        e.on("connection.lost", lambda ev: lost.set())
        e.on("connection.restored", lambda ev: restored.set())
        fake.drop_connections()
        assert lost.wait(2)
        with pytest.raises(ConnectionLost):
            e.chan(1).at(50).enter()
        assert restored.wait(5)
        assert e.connected
        e.chan(1).at(50).enter()
        assert fake.commands[-1] == "Chan 1 At 50#"


def test_closed_client_refuses_calls(fake: FakeEos) -> None:
    e = Eos(fake.host, port=fake.port).connect()
    e.close()
    with pytest.raises(EosConnectionError):
        e.chan(1).at(5).enter()


async def test_async_api_matches_sync() -> None:
    with FakeEos(show=BASIC, chunk_size=5) as fake:
        async with AsyncEos(fake.host, port=fake.port, timeout=1.0) as aeos:
            result = await aeos.chan(1).at(50).enter()
            assert result.cmdline == "LIVE: Chan 1 At 50#"
            await aeos.cues[1, 5].fire()
            await aeos.subs[3].full()
            cues = await aeos.cues.list(1)
            assert [c.number for c in cues] == ["1", "2", "2.5", "3"]
            assert (await aeos.groups[10].get()).label == "Front"

            got = []

            async def handler(ev):  # type: ignore[no-untyped-def]
                got.append(ev.cue)

            aeos.on("cue.fired", handler)
            fake.emit("/eos/out/event/cue/1/7/fire")
            ev = await aeos.wait_for("cue.fired", timeout=2)
            assert ev.cue == "7"
            async with aeos.hold("Shift"):
                pass
            await aeos.show.sync()
            assert aeos.show.cues[1]["1"].label == "Opening"
        assert got == ["7"]
        assert ("/eos/sub/3", (1.0,)) in [(m.address, m.args) for m in fake.received]


def test_addresses_confirmed_on_etcnomad(fake: FakeEos, eos: Eos) -> None:
    eos.palettes.intensity[1].fire()
    eos.palettes.intensity[1].apply()
    eos.presets[1].apply()
    eos.fx[901].apply()
    eos.fx[901].stop()
    eos.channels[1].select()
    eos.channels[1].rgb(1.0, 0.5, 0.0)
    assert wait_until(lambda: any(m.address == "/eos/color/rgb" for m in fake.received)), [
        str(m) for m in fake.received[-6:]
    ]
    got = [(m.address, m.args) for m in fake.received]
    assert ("/eos/ip/fire", (1,)) in got and ("/eos/ip", (1,)) in got
    assert ("/eos/preset", (1,)) in got and ("/eos/fx", (901,)) in got
    assert "Stop_Effect Effect 901#" in fake.commands
    assert fake.commands.count("Chan 1#") == 2
    assert not any(a == "/eos/chan" for a, _ in got)
    assert not hasattr(eos.macros[1], "select")


def test_unencodable_argument_raises_and_writer_survives(fake: FakeEos, eos: Eos) -> None:
    with pytest.raises(ValidationError, match="cannot encode"):
        eos.raw.send("/eos/newcmd", ("a", "tuple"))
    eos.chan(2).at(20).enter()
    assert fake.commands[-1] == "Chan 2 At 20#"
