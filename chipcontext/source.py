"""Catalog lookup and signed PDF delivery. Never persist signed URLs."""

import html
import re
from contextlib import contextmanager
from datetime import UTC, datetime
from threading import RLock
from urllib.parse import urlsplit

import httpx
import pypdfium2 as pdf

from . import cache
from .download import MAX_BYTES, download

PDF_LOCK = RLock()


def search(model: str, refresh: bool = False) -> list[dict]:
    """Look up candidates in the community JLC index. Confirm package before selection."""
    if not 2 <= len(model.strip()) <= 100:
        raise ValueError("请提供具体型号")
    key = cache.digest(model.strip().casefold().encode())
    path = cache.ROOT / "search" / (key + ".json")
    with cache.lock(key):
        rows = cache.read(path)
        if not refresh and isinstance(rows, list) and rows:
            return rows
        r = httpx.get(
            "https://jlcsearch.tscircuit.com/api/search", params={"q": model.strip()}, timeout=15
        )
        r.raise_for_status()
        rows = [
            {"code": f"C{x['lcsc']}", "model": x["mfr"], "package": x.get("package")}
            for x in r.json()["components"][:12]
        ]
        if rows:
            cache.save(path, rows)
        return rows


def ti_manual(u):
    return (
        u.scheme == "https"
        and u.netloc == "www.ti.com"
        and re.fullmatch(r"/(?:cn/)?lit/(?:gpn|ds/symlink)/[a-zA-Z0-9_.-]+", u.path)
    )


def link(page, code):
    for url, label in re.findall(r'<a\b[^>]*href="([^"]+)"[^>]*>([^<]*)</a>', page, re.IGNORECASE):
        u = urlsplit(html.unescape(url))
        if ti_manual(u) and label.endswith(" Datasheet (PDF)"):
            return u.geturl(), html.unescape(label.split(" Datasheet")[0]).strip()
        if (
            u.scheme == "https"
            and u.netloc == "jlc-prod-smt.oss-eu-central-1.aliyuncs.com"
            and u.path.startswith("/smtDataManualFile/")
            and u.path.endswith("-" + code + ".pdf")
            and " Datasheet" in label
        ):
            return u.geturl(), html.unescape(label.split(" Datasheet")[0]).strip()
    raise ValueError("详情页无匹配的嘉立创 PDF，未猜测替代链接")


@contextmanager
def stream_manual(client, url):
    with client.stream("GET", url) as response:
        if not response.is_redirect or not ti_manual(urlsplit(url)):
            yield response
            return
        target = response.url.join(response.headers["location"])
        if not ti_manual(urlsplit(str(target))):
            raise ValueError("原厂手册重定向超出 TI 文档路径")
    with client.stream("GET", target) as redirected:
        yield redirected


def fetch(code):
    if not code.startswith("C"):
        raise ValueError("本地文档不支持联网更新")
    detail = "https://jlcpcb.com/partdetail/" + code
    with httpx.Client(timeout=15) as client:
        page = client.get(detail, follow_redirects=True).raise_for_status()
        url, model = link(page.text, code)
        if ti_manual(urlsplit(url)):
            # Resolve the manufacturer's endpoint, then apply the same size and retry limits.
            with stream_manual(client, url) as response:
                url = str(response.url)
            data = download(client, url, ranged=False)
        else:
            data = download(client, url)
    return bytes(data), model, detail


def index(data, model, source):
    doc = pdf.PdfDocument(data)
    pages = []
    try:
        if len(doc) > 800:
            raise ValueError("PDF 超过 800 页")
        for page in doc:
            try:
                text = page.get_textpage().get_text_bounded().replace("\r", "")
                pages.append(text.strip())
            finally:
                page.close()
    finally:
        doc.close()
    return {
        "model": model,
        "source": source,
        "sha256": cache.digest(data),
        "indexed": datetime.now(UTC).isoformat(),
        "pages": pages,
    }


def load(code, refresh=False):
    code = cache.part_code(code)
    with cache.lock(code):
        existing = cache.cached(code)
        if existing and not refresh:
            return existing, True
        if existing and existing["source"] == "local":
            raise ValueError("已导入的本地文件不会被联网覆盖")
        data, model, source = fetch(code)
        if existing and existing["model"].casefold() != model.casefold():
            raise ValueError("平台型号与缓存不一致，保留原文档")
        return store_document(code, data, model, source), False


def import_pdf(data, model, code=""):
    if len(data) > MAX_BYTES or not data.startswith(b"%PDF-"):
        raise ValueError("请选择不超过 96 MB 的 PDF")
    if not 1 <= len(model.strip()) <= 120:
        raise ValueError("请输入器件型号")
    code = cache.part_code(code) if code.strip() else "L" + cache.digest(data)[:12].upper()
    if code.startswith("L") and code != "L" + cache.digest(data)[:12].upper():
        raise ValueError("本地编号由文件自动生成")
    with cache.lock(code):
        if (cache.ROOT / (code + ".json")).exists():
            raise ValueError("编号已存在，未覆盖原文档。可留空 C 编号后重试。")
        store_document(code, data, model.strip(), "local")
    return {"code": code}


def store_document(code, data, model, source):
    with PDF_LOCK:
        info = index(data, model, source)
    if not info["pages"] or not model:
        raise ValueError("无有效页面或型号，未更新缓存")
    info["pdf_bytes"] = len(data)
    cache.atomic(cache.pdf_path(info), data)
    cache.save(cache.ROOT / (code + ".json"), info)
    return info


def check_update(code: str) -> dict[str, object]:
    """Download once to compare PDF fingerprints without overwriting the local document."""
    code = cache.part_code(code)
    with cache.lock(code):
        local = cache.cached(code)
        if not local:
            raise ValueError("没有可比较的本地文档")
        if local["source"] == "local":
            raise ValueError("本地导入的文件不支持联网更新")
        data, model, source = fetch(code)
        remote = cache.digest(data)
        status = "unchanged" if remote == local["sha256"] else "content_changed"
        if model.casefold() != local["model"].casefold():
            status = "model_changed"
        return {
            "code": code,
            "status": status,
            "source": source,
            "local_model": local["model"],
            "remote_model": model,
            "local_sha256": local["sha256"],
            "remote_sha256": remote,
            "checked": datetime.now(UTC).isoformat(),
        }
