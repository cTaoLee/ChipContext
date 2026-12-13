"""Bounded HTTP downloads. Resume only with a strong ETag."""

import re
import time

import httpx

MAX_BYTES = 96_000_000
BLOCK = 4_000_000


def download(client, url, ranged=True):
    end_time = time.monotonic() + 180
    data = bytearray()
    total = None
    tag = None
    failures = 0
    while True:
        headers = {"Accept-Encoding": "identity"}
        if ranged:
            headers["Range"] = f"bytes={len(data)}-{len(data) + BLOCK - 1}"
            if tag:
                headers["If-Range"] = tag
        try:
            with client.stream("GET", url, headers=headers) as r:
                if r.status_code in (429, 500, 502, 503, 504):
                    raise httpx.ReadError(f"临时错误 HTTP {r.status_code}")
                if r.status_code == 206 and ranged:
                    match = re.fullmatch(
                        r"bytes (\d+)-(\d+)/(\d+)", r.headers.get("content-range", "")
                    )
                    if not match:
                        raise ValueError("缺少分段范围")
                    start, end, size = map(int, match.groups())
                    current = r.headers.get("etag")
                    if (
                        start != len(data)
                        or not start <= end < size
                        or total not in (None, size)
                        or (tag and tag != current)
                    ):
                        raise ValueError("PDF 分段不连续或文件已变更")
                    if end + 1 < size and (not current or current.startswith("W/")):
                        ranged = False
                        data.clear()
                        continue
                    tag = current
                    total = size
                    expected = end + 1
                elif r.status_code == 200:
                    data.clear()
                    total = int(r.headers.get("content-length", 0)) or None
                    expected = total
                    ranged = False
                elif ranged and r.status_code == 416:
                    ranged = False
                    data.clear()
                    continue
                else:
                    raise ValueError(f"PDF 暂不可用 HTTP {r.status_code}，可手动导入")
                if total and total > MAX_BYTES:
                    raise ValueError("PDF 超过 96 MB")
                for chunk in r.iter_bytes():
                    if time.monotonic() > end_time:
                        raise TimeoutError("PDF 下载总时长超过 180 秒")
                    data.extend(chunk)
                    if len(data) > MAX_BYTES or (expected and len(data) > expected):
                        raise ValueError("文件超出声明范围或 96 MB 限制")
                    if len(data) >= 5 and not data.startswith(b"%PDF-"):
                        raise ValueError("平台未返回 PDF，请手动导入")
                if expected and len(data) != expected:
                    raise httpx.ReadError("分段不完整")
                if not ranged or len(data) == total:
                    if not data.startswith(b"%PDF-"):
                        raise ValueError("无效 PDF")
                    return bytes(data)
        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
            failures += 1
            if failures > 2 or time.monotonic() > end_time:
                raise ValueError("下载中断，重试失败。可在知识库中导入 PDF") from None
            if not ranged or not tag:
                data.clear()
            time.sleep(0.35 * failures)
