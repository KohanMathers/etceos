"""Optional web remote, standard library only. Nothing runs unless you start it."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import logging
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .aio import AsyncEos
from .collections import DS_TARGETS, DirectSelectBank, FaderBank
from .events import Event
from .exceptions import EosError
from .show import _plain

log = logging.getLogger("etceos.web")

MAX_BODY = 16 * 1024


@dataclass
class WebRemote:
    """A running web remote, returned by `serve()`."""

    eos: AsyncEos
    host: str
    port: int
    server: asyncio.AbstractServer
    ds: DirectSelectBank
    faders: FaderBank
    token: str | None = None
    allow_commands: bool = False
    _streams: set[asyncio.Queue[str]] = field(default_factory=set)

    @property
    def url(self) -> str:
        """The remote's URL, including the token if one is set."""
        q = f"?token={self.token}" if self.token else ""
        return f"http://{self.host}:{self.port}/{q}"

    async def serve_forever(self) -> None:
        """Serve until cancelled."""
        await self.server.serve_forever()

    async def close(self) -> None:
        """Stop serving and close open event streams."""
        self.eos.remove_sink(self._sink)
        self.server.close()
        for q in list(self._streams):
            q.put_nowait("")
        with contextlib.suppress(Exception):
            await self.server.wait_closed()

    def _sink(self, ev: Event) -> None:
        if ev.name == "raw" or ev.name.startswith(("wheel", "param", "notify")):
            return
        data = json.dumps({"event": ev.name, **_plain({k: v for k, v in ev.data.items() if k != "message"})})
        for q in list(self._streams):
            if q.qsize() < 500:
                q.put_nowait(data)

    def snapshot(self) -> dict[str, Any]:
        """The state the page shows, as plain data."""
        st = self.eos.state
        return {
            "connected": self.eos.connected,
            "version": str(self.eos.version) if self.eos.version else None,
            "user": self.eos.user,
            "show_name": st.show_name,
            "cmdline": st.cmdline,
            "cmdline_error": st.cmdline_error,
            "active_cue": _plain(st.active_cue),
            "pending_cue": _plain(st.pending_cue),
            "previous_cue": _plain(st.previous_cue),
            "ds": {
                "bank": self.ds.index,
                "target": self.ds.target,
                "page": self.ds.page,
                "buttons": [{"index": b.index, "label": b.label, "target": b.target} for b in self.ds],
            },
            "faders": {
                "bank": self.faders.index,
                "page": self.faders.page,
                "faders": [{"index": f.index, "name": f.name, "level": f.level} for f in self.faders],
            },
            "allow_commands": self.allow_commands,
        }

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError, ConnectionError):
            writer.close()
            return
        try:
            lines = head.decode("latin-1").split("\r\n")
            method, target, _ = lines[0].split(" ", 2)
            headers = {k.strip().lower(): v.strip() for k, v in (ln.split(":", 1) for ln in lines[1:] if ":" in ln)}
            length = int(headers.get("content-length", "0") or 0)
            if length > MAX_BODY:
                await _respond(writer, 413, {"error": "body too large"})
                return
            body = await reader.readexactly(length) if length else b""
            url = urlsplit(target)
            query = {k: v[-1] for k, v in parse_qs(url.query).items()}
            if not self._authorized(headers, query):
                await _respond(writer, 401, {"error": "missing or wrong token"})
                return
            if method == "GET" and url.path == "/":
                await _respond(writer, 200, PAGE, content_type="text/html; charset=utf-8")
            elif method == "GET" and url.path == "/api/state":
                await _respond(writer, 200, self.snapshot())
            elif method == "GET" and url.path == "/api/events":
                await self._stream(writer)
                return
            elif method == "GET" and url.path == "/api/cues":
                lst = int(query.get("list", self.eos.default_cue_list))
                cues = await self.eos.cues.list(lst)
                await _respond(
                    writer,
                    200,
                    [
                        {
                            "list": c.list,
                            "number": c.number,
                            "label": c.label,
                            "up_time": c.up_time,
                            "parts": len(c.parts),
                        }
                        for c in cues
                    ],
                )
            elif method == "POST" and url.path.startswith("/api/"):
                if "application/json" not in headers.get("content-type", ""):
                    await _respond(writer, 415, {"error": "send application/json"})
                    return
                payload = json.loads(body or b"{}")
                result = await self._action(url.path[len("/api/") :], payload)
                await _respond(writer, 200, {"ok": True, **result})
            else:
                await _respond(writer, 404, {"error": "not found"})
        except PermissionError as exc:
            await _respond(writer, 403, {"ok": False, "error": str(exc)})
        except EosError as exc:
            await _respond(writer, 409, {"ok": False, "error": str(exc)})
        except (ValueError, KeyError, TypeError) as exc:
            await _respond(writer, 400, {"ok": False, "error": f"bad request: {exc}"})
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        except Exception as exc:
            log.exception("web remote request failed")
            with contextlib.suppress(Exception):
                await _respond(writer, 500, {"ok": False, "error": str(exc)})
        finally:
            with contextlib.suppress(Exception):
                writer.close()

    def _authorized(self, headers: dict[str, str], query: dict[str, str]) -> bool:
        if not self.token:
            return True
        given = headers.get("x-etceos-token") or query.get("token") or ""
        return hmac.compare_digest(given, self.token)

    async def _stream(self, writer: asyncio.StreamWriter) -> None:
        q: asyncio.Queue[str] = asyncio.Queue()
        self._streams.add(q)
        try:
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-cache\r\n"
                b"Connection: keep-alive\r\n\r\n"
            )
            writer.write(f"event: state\ndata: {json.dumps(self.snapshot())}\n\n".encode())
            await writer.drain()
            while True:
                try:
                    data = await asyncio.wait_for(q.get(), 15)
                except asyncio.TimeoutError:
                    writer.write(b": keepalive\n\n")
                    await writer.drain()
                    continue
                if not data:
                    return
                writer.write(f"data: {data}\n\n".encode())
                await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            self._streams.discard(q)

    async def _action(self, name: str, p: dict[str, Any]) -> dict[str, Any]:
        eos = self.eos
        if name == "go":
            await eos.go()
        elif name == "stop_back":
            await eos.stop_back()
        elif name == "cue/fire":
            await eos.cues[int(p.get("list", eos.default_cue_list)), str(p["cue"])].fire()
        elif name == "macro/fire":
            await eos.macros[p["macro"]].fire()
        elif name == "ds/press":
            await self.ds[int(p["button"])].press()
        elif name == "ds/page":
            await self.ds.page_down(int(p.get("delta", 1)))
        elif name == "fader/level":
            self.faders[int(p["fader"])].level = float(p["level"])
        elif name == "fader/fire":
            await self.faders[int(p["fader"])].fire()
        elif name == "fader/stop":
            await self.faders[int(p["fader"])].stop()
        elif name == "fader/page":
            await self.faders.page_down(int(p.get("delta", 1)))
        elif name == "cmd":
            if not self.allow_commands:
                raise PermissionError("the command box is off; start with allow_commands=True")
            result = await eos.cmd(str(p["text"])).enter()
            return {"cmdline": result.cmdline}
        else:
            raise KeyError(name)
        return {}


async def serve(
    eos: AsyncEos,
    host: str = "127.0.0.1",
    port: int = 8080,
    *,
    token: str | None = None,
    allow_commands: bool = False,
    ds_bank: int = 1,
    ds_target: str = "macro",
    ds_count: int = 20,
    fader_bank: int = 1,
    fader_count: int = 10,
    fader_page: int = 1,
) -> WebRemote:
    """Start the web remote on `eos`'s event loop and return it. Doesn't block.

    It listens on 127.0.0.1 by default; pass `token` before binding it to a network others can reach. The free-text
    command box is off unless `allow_commands=True`.
    """
    if not isinstance(eos, AsyncEos):
        raise TypeError("serve() needs an AsyncEos; use etceos.web.run() for a standalone remote")
    if ds_target not in DS_TARGETS:
        raise ValueError(f"ds_target must be one of {DS_TARGETS}")
    if host not in ("127.0.0.1", "localhost", "::1") and not token:
        log.warning("etceos web remote on %s has no token: anyone who can reach it can fire cues", host)
    ds = eos.direct_selects.bank(ds_bank, ds_target, count=ds_count)
    faders = eos.faders.bank(fader_bank, count=fader_count, page=fader_page)
    remote: WebRemote

    async def handler(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        await remote._client(r, w)

    server = await asyncio.start_server(handler, host, port)
    actual_port = server.sockets[0].getsockname()[1]
    remote = WebRemote(
        eos=eos,
        host=host,
        port=actual_port,
        server=server,
        ds=ds,
        faders=faders,
        token=token,
        allow_commands=allow_commands,
    )
    eos.add_sink(remote._sink)
    log.info("etceos web remote at %s", remote.url)
    return remote


def run(
    console_host: str,
    *,
    http_host: str = "127.0.0.1",
    http_port: int = 8080,
    token: str | None = None,
    allow_commands: bool = False,
    **eos_options: Any,
) -> None:
    """Connect to `console_host` and serve the web remote until Ctrl+C. Blocks."""

    async def main() -> None:
        async with AsyncEos(console_host, **eos_options) as eos:
            remote = await serve(eos, http_host, http_port, token=token, allow_commands=allow_commands)
            print(f"etceos web remote at {remote.url}  (Ctrl+C to stop)", flush=True)
            try:
                await remote.serve_forever()
            finally:
                await remote.close()

    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())


_STATUS = {
    200: "OK",
    400: "Bad Request",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not Found",
    409: "Conflict",
    413: "Payload Too Large",
    415: "Unsupported Media Type",
    500: "Internal Server Error",
}


async def _respond(
    writer: asyncio.StreamWriter, status: int, body: Any, content_type: str = "application/json"
) -> None:
    data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
    writer.write(
        f"HTTP/1.1 {status} {_STATUS.get(status, 'OK')}\r\nContent-Type: {content_type}\r\n"
        f"Content-Length: {len(data)}\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\n"
        f"Connection: close\r\n\r\n".encode()
        + data
    )
    await writer.drain()


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>etceos remote</title>
<style>
:root{color-scheme:dark;--bg:#111;--panel:#1c1c1e;--line:#333;--fg:#eee;--dim:#999;--go:#1f8a3b;--stop:#a8321e;--acc:#d9a400}
*{box-sizing:border-box}body{margin:0;font:15px/1.4 system-ui,sans-serif;background:var(--bg);color:var(--fg)}
header{display:flex;gap:1rem;align-items:center;padding:.6rem 1rem;border-bottom:1px solid var(--line)}
header h1{font-size:1rem;margin:0}#conn{font-size:.8rem;color:var(--dim)}
main{display:grid;gap:1rem;padding:1rem;grid-template-columns:repeat(auto-fit,minmax(300px,1fr))}
section{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:.8rem}
h2{font-size:.8rem;text-transform:uppercase;letter-spacing:.08em;color:var(--dim);margin:0 0 .6rem}
.big{display:flex;gap:.6rem}.big button{flex:1;font-size:1.6rem;padding:1.2rem;border:0;border-radius:8px;color:#fff;font-weight:700}
#go{background:var(--go)}#back{background:var(--stop)}
.cue{font-size:1.2rem}.bar{height:6px;background:#333;border-radius:3px;margin:.3rem 0 .6rem}.bar i{display:block;height:100%;background:var(--acc);border-radius:3px;width:0}
#cmd{font-family:ui-monospace,monospace;background:#000;padding:.5rem;border-radius:4px;min-height:2.2em;white-space:pre-wrap}
#cmd.err{color:#ff7b6b}
table{width:100%;border-collapse:collapse}td{padding:.3rem .2rem;border-bottom:1px solid var(--line)}
td button,.grid button,.row button{background:#2c2c2e;color:var(--fg);border:1px solid var(--line);border-radius:6px;padding:.4rem .6rem}
tr.active td{color:var(--acc)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(84px,1fr));gap:.4rem}.grid button{min-height:3.2rem;font-size:.85rem}
.grid button:empty{opacity:.3}
.fader{display:flex;align-items:center;gap:.5rem;margin:.25rem 0}.fader span{width:5rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.fader input{flex:1}.row{display:flex;gap:.4rem;margin-top:.5rem}
form{display:flex;gap:.4rem}form input{flex:1;background:#000;color:var(--fg);border:1px solid var(--line);border-radius:4px;padding:.4rem}
</style></head><body>
<header><h1 id="show">etceos</h1><span id="conn">connecting…</span></header>
<main>
<section><h2>Playback</h2>
<div class="cue">Active: <b id="active">—</b></div><div class="bar"><i id="pct"></i></div>
<div>Pending: <span id="pending">—</span></div>
<div class="big" style="margin-top:.8rem"><button id="back">STOP/BACK</button><button id="go">GO</button></div>
</section>
<section><h2>Command line</h2><div id="cmd"></div>
<form id="cmdform" hidden><input id="cmdtext" placeholder="Chan 1 At 50" autocomplete="off"><button>Enter</button></form>
</section>
<section><h2>Cue list <span id="listno">1</span></h2><table id="cues"></table></section>
<section><h2>Direct selects <span id="dstarget"></span></h2><div class="grid" id="ds"></div>
<div class="row"><button data-dspage="-1">◀ page</button><button data-dspage="1">page ▶</button></div></section>
<section><h2>Faders</h2><div id="faders"></div>
<div class="row"><button data-fpage="-1">◀ page</button><button data-fpage="1">page ▶</button></div></section>
</main>
<script>
const token=new URLSearchParams(location.search).get("token");
const q=p=>token?p+(p.includes("?")?"&":"?")+"token="+encodeURIComponent(token):p;
const $=id=>document.getElementById(id);
async function post(path,body={}){const r=await fetch(q("/api/"+path),{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
 const j=await r.json().catch(()=>({}));if(!r.ok||j.ok===false){$("conn").textContent=j.error||("error "+r.status)}return j}
const cueText=c=>c?`${c.list}/${c.cue}${c.label?" "+c.label:""}`:"—";
let S={};
function render(){ $("show").textContent=S.show_name||"etceos";
 $("active").textContent=cueText(S.active_cue);$("pending").textContent=cueText(S.pending_cue);
 $("pct").style.width=((S.active_cue&&S.active_cue.percent)||0)*100+"%";
 $("cmd").textContent=S.cmdline||"";$("cmd").className=S.cmdline_error?"err":"";
 $("cmdform").hidden=!S.allow_commands;
 document.querySelectorAll("#cues tr").forEach(tr=>tr.classList.toggle("active",S.active_cue&&tr.dataset.cue===S.active_cue.cue));
 if(S.ds){$("dstarget").textContent=S.ds.target+" · page "+S.ds.page;const g=$("ds");
  if(g.children.length!==S.ds.buttons.length){g.innerHTML="";S.ds.buttons.forEach(b=>{const e=document.createElement("button");e.dataset.btn=b.index;g.appendChild(e)})}
  S.ds.buttons.forEach((b,i)=>{g.children[i].textContent=b.label||(b.target?b.target:"")})}
 if(S.faders){const f=$("faders");if(f.children.length!==S.faders.faders.length){f.innerHTML="";S.faders.faders.forEach(x=>{
  const d=document.createElement("div");d.className="fader";d.innerHTML=`<span></span><input type="range" min="0" max="1" step="0.01" data-f="${x.index}"><button data-ffire="${x.index}">Go</button><button data-fstop="${x.index}">Stop</button>`;f.appendChild(d)})}
  S.faders.faders.forEach((x,i)=>{const d=f.children[i];d.querySelector("span").textContent=x.name||("Fader "+x.index);
   const r=d.querySelector("input");if(document.activeElement!==r&&x.level!=null)r.value=x.level})}
}
function apply(ev){switch(ev.event){
 case "cue.active":S.active_cue=ev.cue==null?null:{...(S.active_cue||{}),...ev};break;
 case "cue.pending":S.pending_cue=ev.cue==null?null:{...(S.pending_cue||{}),...ev};break;
 case "cue.previous":S.previous_cue=ev.cue==null?null:ev;break;
 case "cmdline":S.cmdline=ev.text;S.cmdline_error=ev.error;break;
 case "show.name":S.show_name=ev.name;loadCues();break;
 case "ds":if(S.ds&&ev.bank===S.ds.bank){const b=S.ds.buttons[ev.button-1];if(b){b.label=ev.label;b.target=ev.target}}break;
 case "fader":if(S.faders&&ev.bank===S.faders.bank){const x=S.faders.faders[ev.fader-1];if(x){if(ev.level!=null)x.level=ev.level;if(ev.name!=null)x.name=ev.name}}break;
 case "connection.lost":$("conn").textContent="console link lost";break;
 case "connection.restored":$("conn").textContent="connected";break;}
 render()}
async function loadCues(){try{const r=await fetch(q("/api/cues"));const cues=await r.json();const t=$("cues");t.innerHTML="";
 cues.forEach(c=>{const tr=document.createElement("tr");tr.dataset.cue=c.number;tr.innerHTML=`<td>${c.list}/${c.number}</td><td></td><td>${c.up_time??""}</td><td><button>Fire</button></td>`;
 tr.children[1].textContent=c.label;tr.querySelector("button").onclick=()=>post("cue/fire",{list:c.list,cue:c.number});t.appendChild(tr)});render()}catch(e){}}
function connect(){const es=new EventSource(q("/api/events"));
 es.addEventListener("state",e=>{S=JSON.parse(e.data);$("conn").textContent=S.connected?`Eos ${S.version} · user ${S.user}`:"console offline";render()});
 es.onmessage=e=>apply(JSON.parse(e.data));es.onerror=()=>{$("conn").textContent="remote offline, retrying…"}}
$("go").onclick=()=>post("go");$("back").onclick=()=>post("stop_back");
document.addEventListener("click",e=>{const t=e.target;
 if(t.dataset.btn)post("ds/press",{button:+t.dataset.btn});
 if(t.dataset.dspage)post("ds/page",{delta:+t.dataset.dspage});
 if(t.dataset.fpage)post("fader/page",{delta:+t.dataset.fpage});
 if(t.dataset.ffire)post("fader/fire",{fader:+t.dataset.ffire});
 if(t.dataset.fstop)post("fader/stop",{fader:+t.dataset.fstop})});
document.addEventListener("input",e=>{if(e.target.dataset.f)post("fader/level",{fader:+e.target.dataset.f,level:+e.target.value})});
$("cmdform").onsubmit=async e=>{e.preventDefault();const t=$("cmdtext");await post("cmd",{text:t.value});t.value=""};
connect();loadCues();
</script></body></html>
"""

__all__ = ["WebRemote", "run", "serve"]
