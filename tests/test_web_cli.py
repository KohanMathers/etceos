from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request
from typing import Any

import pytest

import etceos.web as web
from etceos import AsyncEos
from etceos.cli import main
from etceos.testing import FakeEos

from .conftest import BASIC


def http(url: str, body: Any = None, ctype: str = "application/json") -> tuple[int, Any]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": ctype} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            raw = r.read()
            return r.status, json.loads(raw) if r.headers.get_content_type() == "application/json" else raw
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


async def test_web_remote_endpoints() -> None:
    with FakeEos(show=BASIC) as fake:
        async with AsyncEos(fake.host, port=fake.port, timeout=1.0) as eos:
            remote = await web.serve(eos, port=0, token="s3cret", ds_target="group", ds_count=4, fader_count=3)
            try:
                base = f"http://127.0.0.1:{remote.port}"
                tok = "?token=s3cret"

                async def call(path: str, body: Any = None, ctype: str = "application/json") -> tuple[int, Any]:
                    return await asyncio.get_running_loop().run_in_executor(None, http, base + path, body, ctype)

                assert (await call("/api/state"))[0] == 401
                status, page = await call("/" + tok)
                assert status == 200 and b"etceos remote" in page
                await asyncio.sleep(0.3)
                status, state = await call("/api/state" + tok)
                assert state["ds"]["buttons"][1]["label"] == "Front"
                assert state["faders"]["faders"][0]["name"] == "F1"
                status, cues = await call("/api/cues" + tok)
                assert [c["number"] for c in cues] == ["1", "2", "2.5", "3"]
                for path, body in [
                    ("go", {}),
                    ("ds/press", {"button": 2}),
                    ("cue/fire", {"list": 1, "cue": "2"}),
                    ("fader/level", {"fader": 1, "level": 0.5}),
                    ("ds/page", {"delta": 1}),
                ]:
                    assert (await call(f"/api/{path}{tok}", body))[1] == {"ok": True}
                assert (await call("/api/cmd" + tok, {"text": "Chan 1 At 50"}))[0] == 403
                assert (await call("/api/go" + tok, {}, ctype="text/plain"))[0] == 415
                assert (await call("/api/nope" + tok, {}))[0] == 400
                await asyncio.sleep(0.1)
                got = [(m.address, m.args) for m in fake.received]
                assert ("/eos/key/Go_0", (1.0,)) in got
                assert ("/eos/ds/1/2", ()) in got
                assert ("/eos/cue/1/2/fire", ()) in got
                assert ("/eos/fader/1/1", (0.5,)) in got
                assert ("/eos/ds/1/page/1", ()) in got
            finally:
                await remote.close()


async def test_web_command_box_when_allowed() -> None:
    with FakeEos(show=BASIC) as fake:
        async with AsyncEos(fake.host, port=fake.port, timeout=1.0) as eos:
            remote = await web.serve(eos, port=0, allow_commands=True)
            try:
                url = f"http://127.0.0.1:{remote.port}/api/cmd"
                status, body = await asyncio.get_running_loop().run_in_executor(
                    None, http, url, {"text": "Chan 1 At 50"}
                )
                assert status == 200 and body["cmdline"] == "LIVE: Chan 1 At 50#"
            finally:
                await remote.close()


def test_cli(capsys: pytest.CaptureFixture[str]) -> None:
    with FakeEos(show=BASIC) as fake:
        port = str(fake.port)
        assert main(["ping", "127.0.0.1", "--port", port]) == 0
        assert "Eos 3.3.11.29" in capsys.readouterr().out
        assert main(["cmd", "127.0.0.1", "--port", port, "Chan 1 Label %1", "Key light"]) == 0
        assert fake.commands[-1] == "Chan 1 Label %1#" and fake.command_args[-1] == ("Key light",)
        assert main(["cmd", "127.0.0.1", "--port", port, "Clear_Show"]) == 1
        assert "destructive" in capsys.readouterr().err
        assert main(["dump", "127.0.0.1", "--port", port, "groups", "--json"]) == 0
        groups = json.loads(capsys.readouterr().out)
        assert [g["label"] for g in groups] == ["Single", "Front", "Empty"]
        assert main(["dump", "127.0.0.1", "--port", port, "cues"]) == 0
        assert "label='Storm'" in capsys.readouterr().out


def test_cli_connection_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["ping", "127.0.0.1", "--port", "1", "--timeout", "0.5"]) == 1
    assert "cannot connect" in capsys.readouterr().err
