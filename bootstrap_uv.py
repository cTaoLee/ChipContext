"""Standalone Windows bootstrap for hosts that cannot execute CMD/PowerShell."""

import hashlib
import io
import json
import os
from pathlib import Path
import platform
import shutil
import sys
import tempfile
from urllib.request import urlopen
import zipfile

ROOT = Path(__file__).resolve().parent
NAME = "uv-0.12.14.exe"


def extract(payload, expected, dest):
    if hashlib.sha256(payload).hexdigest() != expected:
        raise ValueError("uv SHA-256 mismatch")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        with archive.open("uv-0.12.14.data/scripts/uv.exe") as src:
            with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
                path = Path(temp) / dest.name
                with path.open("wb") as out:
                    shutil.copyfileobj(src, out)
                if dest.exists():
                    if dest.read_bytes() != path.read_bytes():
                        raise ValueError("Existing uv differs; use a clean project directory")
                else:
                    path.rename(dest)


def main():
    if sys.platform != "win32":
        raise ValueError("Windows only. On other systems install uv directly.")
    arch = os.getenv("PROCESSOR_ARCHITEW6432") or platform.machine()
    pins = json.loads((ROOT / "uv-bootstrap.json").read_bytes())
    if arch.upper() not in pins:
        raise ValueError("Unsupported CPU: " + arch)
    pin = pins[arch.upper()]
    with urlopen("https://files.pythonhosted.org/packages/" + pin["file"], timeout=90) as response:
        payload = response.read(64 * 1024 * 1024)
    extract(payload, pin["sha"], ROOT / ".tools" / NAME)
    print("Verified .tools/" + NAME)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        print(f"uv bootstrap failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
