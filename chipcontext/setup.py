"""Install the ChipContext Skill and stdio MCP configuration in one project."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from .cache import atomic
from .connect import CLIENTS, config, install
from .executable import eda_executable

LOCATIONS = {
    "codex": ".agents",
    "claude": ".claude",
    "cursor": ".cursor",
    "vscode-local": ".github",
    "gemini": ".gemini",
    "opencode": ".opencode",
    "generic": ".agents",
    "vscode": ".github",
}
SKILL = Path(__file__).parent / "skills" / "chipcontext" / "SKILL.md"


async def probe(session=None):
    """Check our own launcher, without executing any command from the target project."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    body = config("generic", session=session)["content"]
    launcher = json.loads(body)["mcpServers"]["chipcontext"]
    params = StdioServerParameters(**launcher)
    async with asyncio.timeout(30):
        async with stdio_client(params) as streams, ClientSession(*streams) as server:
            await server.initialize()
            names = {tool.name for tool in (await server.list_tools()).tools}
    if not {"prepare_context", "structure", "review_part", "project_sync"} <= names:
        raise ValueError("MCP 缺少必要工具，请检查芯知版本")
    return len(names)


def setup(project, client, session=None):
    root = Path(project).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("请选择已有工程目录")
    preview = config(client, session=session)
    skill = root / LOCATIONS[client] / "skills" / "chipcontext" / "SKILL.md"
    if skill.is_symlink() or not skill.resolve().is_relative_to(root):
        raise ValueError("Skill 路径指向工程外部或符号链接")
    content = SKILL.read_bytes()
    existing = skill.exists()
    if existing:
        if skill.read_text("utf-8-sig") != SKILL.read_text("utf-8"):
            raise ValueError("已有不同的 chipcontext Skill，保留原文件，请先手动核对")
    else:
        if skill.parent.exists() and any(skill.parent.iterdir()):
            raise ValueError("已有非空的同名 Skill 目录，保留原内容")
        atomic(skill, content)
    try:
        path = install(root, client, preview)
    except Exception:
        if not existing and skill.is_file() and not skill.is_symlink() and skill.read_bytes() == content:
            skill.unlink()
        raise
    return {"skill": str(skill), "mcp": str(path)}


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="向指定工程安装 ChipContext Skill 和 MCP")
    parser.add_argument("--client", choices=CLIENTS)
    parser.add_argument("--project")
    parser.add_argument("--session", help="按需启用 EDA，填 auto 或明确的窗口 ID")
    a = parser.parse_args()
    if bool(a.client) != bool(a.project):
        parser.error("请同时指定 --client 和 --project")
    try:
        if not a.client:
            choices = [name for name in LOCATIONS if name != "vscode"]
            print("选择 AI 客户端，安装仅影响所选工程。")
            for i, name in enumerate(choices, 1):
                print(i, "VS Code" if name == "vscode-local" else name)
            answer = input("输入序号，回车取消 > ").strip()
            if not answer:
                return 0
            if answer not in map(str, range(1, len(choices) + 1)):
                raise ValueError("无效的客户端序号")
            a.client = choices[int(answer) - 1]
            a.project = input("粘贴项目文件夹路径，可拖入文件夹，回车取消 > ").strip().strip('"')
            if not a.project:
                return 0
            if not a.session and input("启用嘉立创 EDA 只读联动？[y/N] ").strip().lower() == "y":
                a.session = "auto"
        root = Path(a.project).resolve(strict=True)
        if not root.is_dir():
            raise ValueError("请选择已有工程目录")
        config(a.client, session=a.session)
        if a.session:
            try:
                eda_executable()
            except ValueError as exc:
                print(f"EDA 暂不可用，文档库仍可使用。{exc}", file=sys.stderr)
        print("正在检查 MCP 服务…", file=sys.stderr)
        try:
            count = asyncio.run(probe(a.session))
        except Exception as exc:
            raise ValueError("MCP 服务自检失败，未安装。请检查 Python 环境和依赖。") from exc
        output = setup(root, a.client, a.session)
        print(json.dumps({"tools": count, **output}, ensure_ascii=False, indent=2))
        print("安装完成。保留芯知目录，在客户端打开该工程，按提示信任并重新开启会话。", file=sys.stderr)
        if a.client == "generic":
            print("通用客户端请手动导入上面生成的 MCP 配置和 Skill。", file=sys.stderr)
        return 0
    except (EOFError, OSError, TypeError, ValueError) as exc:
        print(f"安装失败，请核对工程路径和配置。{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
