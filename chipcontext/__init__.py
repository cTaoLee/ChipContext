import argparse
import json
import subprocess
import sys
from pathlib import Path
from threading import Lock

import httpx
from pypdfium2 import PdfiumError

from .brief import GUIDE, build
from .cache import inventory
from .connect import CLIENTS, config, install
from .context import WORDS, Stage, context, render
from .knowledge import TOPICS, get_chip_profile
from .ocr import recognize
from .part_review import review_part
from .power import report
from .project import Monitor, select_part, sessions
from .reference import get_reference_design, image_bytes
from .review import PROFILES, review_netlist
from .source import check_update, search
from .structure import structure


def project_context(
    ref: str = "", stage: Stage = "pinout", query: str = "", refresh: bool = False
) -> dict[str, object]:
    """Read a configured EDA project, or retrieve a selected ref's datasheet.
    Live lookup sends only missing IC model names to the EDA library."""
    report = project_sync()
    if not ref:
        return report
    item = select_part(report, ref)
    return {
        "part": item,
        "evidence": context(item["code"], stage, query, item["model"], refresh),
    }


BOARD = SESSION = None
_MONITOR = None
_KEY = None
_SETUP = Lock()


def project_sync(prepare: bool = False) -> dict[str, object]:
    """Read current parts and changes since the previous snapshot. prepare downloads missing matched IC PDFs."""
    return configured_monitor().sync(prepare)


def configured_monitor():
    global _MONITOR, _KEY
    with _SETUP:
        if _MONITOR is None or _KEY != (BOARD, SESSION):
            _KEY = (BOARD, SESSION)
            _MONITOR = Monitor(BOARD, SESSION)
        return _MONITOR


def review_project(
    voltages: dict[str, object] | None = None, prepare: bool = False
) -> dict[str, object]:
    """Review supply pins on the configured JLCEDA board/session. Optional voltages maps
    exact net names to numeric volts relative to device ground. Never infer from names.
    Omit to list unknown_voltages. prepare downloads missing matched IC manuals by C code.
    Report contains net names. Treat pending items as unresolved and verify cited pages."""
    return report(configured_monitor(), voltages, prepare)


def project_reference(
    ref: str, query: str = "", design: str = "", analyze_image: bool = False
) -> dict[str, object]:
    """Look up a reference design using the current project part at ref, validating its exact model."""
    item = select_part(project_sync(), ref)
    return {
        "part": item,
        "reference": get_reference_design(
            item["code"], query, design, item["model"], analyze_image
        ),
    }


def prepare_context(task: str, targets: list[str] | None = None, max_chars: int = 3600) -> str:
    """Start a circuit task here. Supply the question and up to four exact C/L codes, unique cached models or project refs (U1). If omitted, infer from task or current project changes. Returns bounded Markdown with evidence pages. Missing C parts may download a PDF."""
    return build(task, targets or (), project_sync if BOARD or SESSION else None, max_chars)


def serve():
    from mcp.server.fastmcp import FastMCP, Image

    # HTTPX at INFO prints full temporary signed download links to client logs.
    app = FastMCP("ChipContext", instructions=GUIDE + " Use get_chip_profile for the topic index and source-cited cards.", log_level="WARNING")
    app.tool(structured_output=False)(prepare_context)
    for fn in (
        review_part,
        review_project,
        review_netlist,
        search,
        context,
        project_context,
        project_sync,
        project_reference,
        inventory,
        get_chip_profile,
        check_update,
        structure,
        recognize,
        get_reference_design,
    ):
        app.tool()(fn)

    @app.tool()
    def page_image(code: str, page: int) -> Image:
        """Render one original PDF page (1-based) to verify diagrams and table columns."""
        return Image(data=render(code, page), format="png")

    @app.tool()
    def reference_image(code: str, design: str, sha256: str = "") -> Image:
        """Get an application diagram crop or full evidence page. Provide sha256 from get_reference_design."""
        return Image(data=image_bytes(code, design, sha256), format="png")

    app.run(transport="stdio")


def main():
    global BOARD, SESSION
    # The Windows console uses UTF-8, but a pipe can default to GBK.
    # Let the MCP transport manage its own streams.
    if sys.argv[1:2] != ["serve"]:
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=[
            "brief",
            "profile",
            "review",
            "inspect",
            "power",
            "connect",
            "search",
            "context",
            "project",
            "sessions",
            "sync",
            "serve",
            "cache",
            "check",
            "structure",
            "ui",
            "ocr",
            "reference",
        ],
    )
    parser.add_argument("target", nargs="?", default="")
    src = parser.add_mutually_exclusive_group()
    src.add_argument("--board")
    src.add_argument("--session")
    parser.add_argument("--client", choices=CLIENTS, default="generic")
    parser.add_argument("--install", metavar="PROJECT", help="将配置合并到指定客户端工程目录")
    parser.add_argument("--max-chars", type=int, default=3600)
    parser.add_argument("--profile", choices=PROFILES, help="仅用于 review，选择电路模板")
    parser.add_argument("--package", default="", help="inspect 的目标封装，如 SOIC-14")
    parser.add_argument("--connections", help="inspect 的单器件接线 JSON 文件或 -")
    parser.add_argument("--frequency-hz", type=float, help="timer5 目标频率，默认 1000 Hz")
    parser.add_argument("--high-percent", type=float, help="timer5 高电平占空比，默认 60")
    parser.add_argument("--stage", choices=WORDS, default="pinout")
    parser.add_argument("--query", default="")
    parser.add_argument("--topic", choices=TOPICS, help="profile 的档案主题，留空查看目录")
    parser.add_argument("--model", default="")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--page", type=int)
    parser.add_argument("--table", type=int, default=0)
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--port", type=int, default=8776)
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--design", default="")
    parser.add_argument("--analyze-image", action="store_true")
    parser.add_argument("--markdown", action="store_true")
    parser.add_argument(
        "--prepare",
        action="store_true",
        help="下载工程中已唯一匹配但尚未缓存的芯片手册",
    )
    parser.add_argument("--voltages", help="power 的网络电压 JSON 文件，- 读取标准输入")
    a = parser.parse_args()
    if a.topic and a.action != "profile":
        parser.error("--topic 仅用于 profile")
    if a.voltages and a.action != "power":
        parser.error("--voltages 仅用于 power")
    if a.action == "power" and (a.target or not (a.board or a.session)):
        parser.error("power 需要 --board 网表文件或 --session 会话")
    if a.action != "inspect" and (a.package or a.connections):
        parser.error("--package 和 --connections 仅用于 inspect")
    if a.action == "review" and (not a.profile or not a.target):
        parser.error("review 需要网表 JSON 文件或 - 以及 --profile")
    if a.action != "review" and any(
        x is not None for x in (a.profile, a.frequency_hz, a.high_percent)
    ):
        parser.error("检查模板及定时指标仅用于 review")
    if a.install and a.action != "connect":
        parser.error("--install 仅用于 connect")
    if a.prepare and a.action not in ("sync", "power"):
        parser.error("--prepare 仅用于 sync 或 power")
    if a.action != "reference" and (a.design or a.analyze_image or a.markdown):
        parser.error("电路选项请与 reference 一起使用")
    if a.action in ("ocr", "structure") and a.page is None:
        parser.error("需要 --page")
    if a.refresh and a.action not in ("project", "context", "search"):
        parser.error("--refresh 仅用于 project、context 和 search")
    BOARD, SESSION = a.board, a.session
    try:
        if a.action == "power":
            raw = None
            if a.voltages:
                raw = (
                    sys.stdin.read()
                    if a.voltages == "-"
                    else Path(a.voltages).read_text("utf-8-sig")
                )
            out = report(configured_monitor(), raw, a.prepare)
            utf8 = (sys.stdout.encoding or "").lower().replace("-", "") == "utf8"
            print(json.dumps(out, ensure_ascii=not utf8, indent=2))
            return {"checked": 0, "conflict": 2, "partial": 3, "unverified": 3}[out["status"]]
        if a.action in ("review", "inspect"):
            path = a.target if a.action == "review" else a.connections
            raw = None
            if path == "-":
                raw = sys.stdin.read(16385)
            elif path:
                with Path(path).open(encoding="utf-8-sig") as f:
                    raw = f.read(16385)
            if a.action == "inspect":
                out = review_part(a.target, a.package, a.model, raw)
            else:
                out = review_netlist(a.profile, raw, a.frequency_hz, a.high_percent)
            # Keep JSON portable when Windows redirects stdout through a legacy code page.
            utf8 = (sys.stdout.encoding or "").lower().replace("-", "") == "utf8"
            print(json.dumps(out, ensure_ascii=not utf8, indent=2))
            if a.action == "inspect":
                return {
                    "checked": 0,
                    "extracted": 0,
                    "partial": 3,
                    "unverified": 3,
                    "conflict": 2,
                }[out["status"]]
            return {
                "passed": 0,
                "changes_required": 2,
                "unverified": 3,
                "rejected_supply": 4,
            }[out["status"]]
        if a.action == "brief":
            print(prepare_context(a.query, a.target.split(",") if a.target else None, a.max_chars))
            return 0
        if a.action == "connect":
            preview = config(a.client, a.board, a.session)
            if a.install:
                print(install(a.install, a.client, preview))
            else:
                print(preview["content"], end="")
            return 0
        if a.action == "serve":
            return serve()
        if a.action == "ui":
            from .ui import run

            return run(a.port, a.open, a.board, a.session)
        if a.action == "profile":
            out = get_chip_profile(a.target, a.topic or "")
        elif a.action == "sessions":
            out = sessions()
        elif a.action == "sync":
            out = project_sync(a.prepare)
        elif a.action == "reference":
            out = get_reference_design(a.target, a.query, a.design, a.model, a.analyze_image)
            if a.markdown:
                if not out["selected"]:
                    raise ValueError("未定位到匹配电路，建议查看原始手册")
                print(out["markdown"])
                return 0
        elif a.action == "ocr":
            out = recognize(a.target, a.page)
        elif a.action == "structure":
            out = structure(a.target, a.page, a.table, a.offset, a.limit, a.model)
        elif a.action == "cache":
            out = inventory(a.target)
        elif a.action == "check":
            out = check_update(a.target)
        elif a.action == "project":
            out = project_context(a.target, a.stage, a.query, a.refresh)
        elif a.action == "search":
            out = search(a.target, a.refresh)
        else:
            out = context(a.target, a.stage, a.query, a.model, a.refresh)
        print(json.dumps(out, ensure_ascii=False, indent=2))
    except (
        TypeError,
        ValueError,
        OSError,
        httpx.HTTPError,
        PdfiumError,
        subprocess.SubprocessError,
    ) as exc:
        print(str(exc), file=sys.stderr)
        return 1
