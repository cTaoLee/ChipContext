"""Resolve the read-only EDA bridge without changing PATH."""

import os
import shutil
from pathlib import Path


def windows_candidates():
    drive = os.environ.get("SystemDrive", "C:") + "\\"
    roots = [
        os.environ.get("ProgramFiles"),
        os.environ.get("ProgramFiles(x86)"),
        os.path.join(os.environ["LOCALAPPDATA"], "Programs") if os.environ.get("LOCALAPPDATA") else None,
        os.path.join(drive, "Programs"),
        os.path.join(drive, "Applications"),
    ]
    for root in roots:
        if root and Path(root).is_absolute():
            for folder in ("LcEdaPro", "lceda-pro"):
                yield Path(root) / folder / "lceda-pro.exe"


def eda_executable():
    override = os.environ.get("CHIPCONTEXT_LCEDA_PRO")
    if override:
        path = Path(override)
        if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
            raise ValueError("CHIPCONTEXT_LCEDA_PRO 必须指向可执行文件的有效绝对路径")
        if os.name == "nt" and path.suffix.lower() != ".exe":
            raise ValueError("CHIPCONTEXT_LCEDA_PRO 需要指定 .exe 文件")
        return str(path)
    if os.name == "nt":
        # Do not search the current working directory implicitly on Windows.
        for folder in os.get_exec_path():
            path = Path(folder.strip('"')) / "lceda-pro.exe"
            if path.is_absolute() and path.is_file():
                return str(path)
        for path in windows_candidates():
            if path.is_file():
                return str(path)
    else:
        found = shutil.which("lceda-pro")
        if found:
            return found
    raise ValueError(
        "未找到 lceda-pro。请安装嘉立创 EDA 专业版并将 CLI 加入 PATH，"
        "或将 CHIPCONTEXT_LCEDA_PRO 设为可执行文件的绝对路径，再重启客户端。"
    )
