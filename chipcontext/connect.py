"""Portable stdio launchers. Generate by default. Only write to an explicit project."""

import json
import sys
import tomllib
from pathlib import Path

from .cache import atomic
from .project import SESSION_ID

CLIENTS = {
    "claude": (".mcp.json", "mcpServers"),
    "cursor": (".cursor/mcp.json", "mcpServers"),
    "gemini": (".gemini/settings.json", "mcpServers"),
    "vscode": (".mcp.json", "mcpServers"),
    "vscode-local": (".vscode/mcp.json", "servers"),
    "opencode": ("opencode.json", "mcp"),
    "codex": (".codex/config.toml", "mcp_servers"),
    "generic": ("chipcontext-mcp.json", "mcpServers"),
}


def config(client, board=None, session=None):
    if client not in CLIENTS:
        raise ValueError("未知客户端")
    filename, group = CLIENTS[client]
    cmd = sys.executable
    args = ["-P", "-m", "chipcontext", "serve"]
    if board:
        path = Path(board).resolve(strict=True)
        if not path.is_file() or session:
            raise ValueError("请选择单个网表文件")
        args += ["--board", str(path)]
    elif session:
        if not SESSION_ID.fullmatch(session):
            raise ValueError("无效的窗口编号")
        args += ["--session", session]
    item = {"command": cmd, "args": args}
    if client in ("claude", "vscode", "vscode-local"):
        item["type"] = "stdio"
    if client == "opencode":
        item = {"type": "local", "command": [cmd, *args]}
    if client == "codex":
        content = f"[{group}.chipcontext]\n" + "\n".join(
            f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in item.items()
        )
    else:
        servers = {"chipcontext": item}
        content = json.dumps(
            {group: {"servers": servers} if client == "opencode" else servers},
            ensure_ascii=False,
            indent=2,
        )
    return {"file": filename, "content": content + "\n"}


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("原配置有重复字段，请手动合并")
    return dict(pairs)


def install(project, client, preview):
    root = Path(project).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("请指定已有工程目录")
    filename, group = CLIENTS[client]
    path = root / filename
    if path.is_symlink() or not path.resolve().is_relative_to(root):
        raise ValueError("配置路径指向工程外部或符号链接")
    if client == "opencode" and (root / "opencode.jsonc").exists():
        raise ValueError("已有 opencode.jsonc，请将预览手动合并")
    body = preview["content"]
    if path.exists():
        old = path.read_text("utf-8-sig")
        parse = (
            tomllib.loads
            if client == "codex"
            else lambda s: json.loads(s, object_pairs_hook=unique)
        )
        try:
            obj = parse(old)
            if not isinstance(obj, dict) or not isinstance(obj.get(group, {}), dict):
                raise TypeError("配置结构不兼容，请手动合并")
            servers = obj.setdefault(group, {})
            source = parse(body)[group]
            if client == "opencode":
                if not isinstance(servers.get("servers", {}), dict) or "chipcontext" in servers:
                    raise ValueError("已有不兼容的 OpenCode 配置，请手动合并")
                servers = servers.setdefault("servers", {})
                source = source["servers"]
            item = source["chipcontext"]
            if "chipcontext" in servers:
                if servers["chipcontext"] == item:
                    return path
                raise ValueError("已有不同的 chipcontext 配置，保留原文件，请手动合并")
            if client == "codex":
                body = old.rstrip() + "\n\n" + body
                parse(body)
            else:
                servers["chipcontext"] = item
                body = json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
        except (tomllib.TOMLDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("原配置含注释或语法不兼容，请手动合并预览") from exc
    atomic(path, body.encode())
    return path
