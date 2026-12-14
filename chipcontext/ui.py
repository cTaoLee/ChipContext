"""Local-only library. No arbitrary filesystem paths or external document URLs."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
from pypdfium2 import PdfiumError

from . import cache
from .brief import build
from .connect import config
from .context import render
from .download import MAX_BYTES
from .knowledge import profile
from .ocr import recognize
from .part_review import review_part
from .power import report
from .project import Monitor, sessions
from .reference import get_reference_design, image_bytes
from .review import review_netlist
from .source import check_update, import_pdf, load
from .structure import structure

ASSETS = Path(__file__).with_name("web")


def action(name, code, opts):
    if name == "inspect":
        return review_part(
            code, opts.get("package", ""), opts.get("model", ""), opts.get("connections")
        )
    if name == "review":
        return review_netlist(
            opts["profile"], opts["netlist"], opts.get("frequency_hz"), opts.get("high_percent")
        )
    if name == "connect":
        return config(opts["client"], session="auto" if opts.get("live") is True else None)
    if name == "library":
        return dict(cache.inventory(), ocr_enabled=find_spec("rapidocr_onnxruntime") is not None)
    code = cache.part_code(code)
    if name == "fetch":
        load(code, bool(opts.get("refresh")))
        return {"code": code}
    if name == "brief":
        return {"text": build(opts["task"], [code], local_only=True)}
    if name == "profile":
        return profile(code, opts.get("topic", ""), local_only=True)
    doc = cache.cached(code)
    if not doc:
        raise ValueError("本地文件不完整，请重新获取")
    if name == "reference":
        return get_reference_design(
            code,
            query=opts.get("query", ""),
            design=opts.get("design", ""),
            analyze_image=bool(opts.get("analyze_image")),
        )
    if name == "check":
        return check_update(code)
    if name == "find":
        q = opts.get("query", "").casefold().strip()
        pages = cache.ocr_pages(doc)
        return {
            "pages": [
                n
                for n, t in enumerate(doc["pages"], 1)
                if q in t.casefold()
                or (n in pages and q in (cache.read(pages[n]) or {}).get("text", "").casefold())
            ]
        }
    page = int(opts.get("page", 1))
    if not 1 <= page <= len(doc["pages"]):
        raise ValueError("页码越界")
    if name == "text":
        path = cache.ocr_pages(doc).get(page)
        return {
            "text": doc["pages"][page - 1],
            "suspect": cache.suspect_text(doc["pages"][page - 1]),
            "ocr": cache.read(path) if path else None,
        }
    if name == "structure":
        return structure(
            code, page, table=int(opts.get("table", 0)), offset=int(opts.get("offset", 0))
        )
    if name == "ocr":
        return recognize(code, page)
    raise ValueError("未知操作")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def allowed(self):
        host = f"127.0.0.1:{self.server.server_port}"
        return (
            self.headers.get("Host") == host
            and self.headers.get("Origin", f"http://{host}") == f"http://{host}"
            and self.headers.get("Sec-Fetch-Site", "none") in ("none", "same-origin")
        )

    def send(self, body, kind, status=200):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
        )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except ConnectionError:
            # Navigating to a different tab can cancel an in-flight image.
            return

    def do_GET(self):
        if not self.allowed():
            return self.send_error(403)
        u = urlsplit(self.path)
        types = {
            "/": "text/html",
            "/app.css": "text/css",
            "/app.js": "text/javascript",
            "/reference.js": "text/javascript",
            "/connect.js": "text/javascript",
            "/project.js": "text/javascript",
        }
        if u.path in types:
            return self.send(
                (ASSETS / (u.path[1:] or "index.html")).read_bytes(),
                types[u.path] + "; charset=utf-8",
            )
        if u.path in ("/page", "/reference"):
            try:
                opts = parse_qs(u.query)
                code = opts["code"][0]
                if cache.cached(code):
                    if u.path == "/reference":
                        return self.send(
                            image_bytes(code, opts["design"][0], opts["sha256"][0]), "image/png"
                        )
                    return self.send(render(code, int(opts["page"][0])), "image/png")
            except (KeyError, ValueError, PdfiumError):
                pass
        self.send_error(404)

    def do_POST(self):
        if not self.allowed() or self.headers.get("X-ChipContext") != "1":
            return self.send_error(403)
        try:
            u = urlsplit(self.path)
            name = u.path.removeprefix("/api/")
            size = int(self.headers["Content-Length"])
            limit = {"import": MAX_BYTES, "review": 98304, "inspect": 98304}.get(name, 8192)
            if size < 0 or size > limit:
                raise ValueError("上传内容过大")
            body = self.rfile.read(size)
            if name == "import":
                args = parse_qs(u.query)
                out = import_pdf(body, args["model"][0], args.get("code", [""])[0])
            else:
                opts = json.loads(body)
                if name == "sessions":
                    out = (
                        {"sessions": sessions()}
                        if not self.server.fixed
                        else {"sessions": [], "fixed": True}
                    )
                elif name in ("sync", "power"):
                    if self.server.fixed:
                        monitor = self.server.fixed
                    else:
                        sid = opts.get("session")
                        if not isinstance(sid, str) or not sid:
                            raise ValueError("请选择 EDA 窗口")
                        if sid not in self.server.monitors and not any(
                            s["id"] == sid for s in sessions()
                        ):
                            raise ValueError("窗口已关闭，请刷新窗口列表")
                        if opts.get("reset") or sid not in self.server.monitors:
                            self.server.monitors[sid] = Monitor(session=sid)
                        monitor = self.server.monitors[sid]
                    if name == "power":
                        out = report(monitor, opts.get("voltages"))
                    else:
                        out = monitor.sync(prepare=opts.get("prepare") is True)
                else:
                    out = action(name, opts.get("code", ""), opts)
            status = 200
        except (ValueError, KeyError, TypeError, OSError) as exc:
            out, status = {"error": str(exc)}, 400
        except httpx.HTTPError:
            out, status = {"error": "下载失败，请检查网络或导入本地 PDF"}, 502
        except Exception:  # noqa: BLE001 - avoid exposing paths and signed links to the browser
            out, status = {"error": "处理失败，请检查 PDF 是否加密或损坏，或查看原页核对"}, 422
        self.send(json.dumps(out).encode(), "application/json", status)


def run(port, open_browser=False, board=None, session=None):
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        server.monitors = {}
        server.fixed = Monitor(board, session) if board or session else None
        url = f"http://127.0.0.1:{server.server_port}/"
        print("ChipContext", url, flush=True)
        if open_browser:
            import webbrowser

            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
