"""Permanent disk cache. Publish indexes only after their content is durable."""

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

from filelock import FileLock

ROOT = Path(os.getenv("CHIPCONTEXT_CACHE", Path.home() / ".chipcontext"))


CODE = re.compile(r"(?:C[0-9]{1,12}|L[A-F0-9]{12})")


def part_code(value):
    code = value.strip().upper()
    if not CODE.fullmatch(code):
        raise ValueError("需要立创 C 编号或本地 L 编号")
    return code


def lock(key):
    directory = ROOT / "locks"
    directory.mkdir(parents=True, exist_ok=True)
    return FileLock(directory / (key + ".lock"), timeout=240)


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def save(path, value):
    atomic(path, json.dumps(value, ensure_ascii=False).encode())


def read(path):
    try:
        return json.loads(path.read_bytes())
    except (FileNotFoundError, ValueError):
        return None


def pdf_path(info):
    digest = info["sha256"]
    if not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("索引中的 PDF 指纹无效")
    return ROOT / (digest + ".pdf")


def stamp(path):
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns, stat.st_ino]


def pdf_ok(info):
    try:
        path = pdf_path(info)
        if "pdf_bytes" in info and path.stat().st_size != info["pdf_bytes"]:
            return False
        with path.open("rb") as f:
            return f.read(5) == b"%PDF-"
    except (KeyError, TypeError, ValueError, FileNotFoundError):
        return False


def cached(code):
    info = read(ROOT / (part_code(code) + ".json"))
    if not isinstance(info, dict):
        return None
    try:
        if not all(isinstance(info[k], str) and info[k] for k in ("model", "source", "indexed")):
            return None
        pages = info["pages"]
        if not isinstance(pages, list) or not pages or not all(isinstance(p, str) for p in pages):
            return None
        if pdf_ok(info):
            return info
    except (KeyError, ValueError, FileNotFoundError):
        pass
    return None


def digest(data):
    return hashlib.sha256(data).hexdigest()


def metadata(code):
    """Keep model lookups and library listing independent of the full page texts."""
    code = part_code(code)
    index = ROOT / (code + ".json")
    path = ROOT / "metadata" / index.name
    try:
        version = stamp(index)
    except FileNotFoundError:
        return None
    info = read(path)
    if (
        isinstance(info, dict)
        and info.get("index_stamp") == version
        and all(isinstance(info.get(k), str) for k in ("model", "source", "indexed"))
        and isinstance(info.get("page_count"), int)
        and isinstance(info.get("sparse_pages"), list)
        and pdf_ok(info)
    ):
        return info
    doc = cached(code)
    if not doc:
        return None
    info = {k: doc[k] for k in ("model", "source", "indexed", "sha256")}
    info.update(
        index_stamp=version,
        page_count=len(doc["pages"]),
        sparse_pages=[i for i, t in enumerate(doc["pages"], 1) if len(t.strip()) < 32],
        pdf_bytes=pdf_path(doc).stat().st_size,
    )
    try:
        save(path, info)
    except OSError:
        pass  # Inventory also works with a read-only cache.
    return info


def inventory(code: str = "") -> dict[str, object]:
    """Read local cached document metadata and disk usage. Never contacts a remote server."""
    paths = [ROOT / (part_code(code) + ".json")] if code else sorted(ROOT.glob("[CL]*.json"))
    items = []
    for path in paths:
        if not CODE.fullmatch(path.stem):
            continue
        info = metadata(path.stem)
        if info is None:
            items.append(
                {"code": path.stem, "status": "incomplete" if path.exists() else "missing"}
            )
            continue
        items.append(
            {
                "code": path.stem,
                "status": "ready",
                "model": info["model"],
                "indexed": info["indexed"],
                "source": info["source"],
                "ocr_pages": sorted(ocr_pages(info)),
                "sparse_pages": info["sparse_pages"],
                "page_count": info["page_count"],
                "pdf_bytes": pdf_path(info).stat().st_size,
                "sha256": info["sha256"],
                "structure_pages": sorted(
                    int(f.stem)
                    for f in (ROOT / "structure" / info["sha256"]).glob("*.json")
                    if f.stem.isdecimal()
                ),
            }
        )
    return {"retention": "permanent", "documents": items}


def ocr_pages(info):
    return {
        int(p.stem): p for p in (ROOT / "ocr" / info["sha256"]).glob("*.json") if p.stem.isdecimal()
    }


def suspect_text(text):
    """Heuristic for broken CMaps, not a language or OCR quality classifier."""
    return (
        text.count("\ufffd") >= 5
        or text.count("(cid:") >= 5
        or len({ord(c) // 128 for c in text if 0x590 <= ord(c) <= 0x10FF}) >= 8
    )
