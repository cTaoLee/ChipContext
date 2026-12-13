"""Compare models on the fixed public datasheet suite."""

import argparse
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

import httpx

from chipcontext import cache, source
from chipcontext.brief import build
from chipcontext.context import normalize
from chipcontext.ocr import recognize
from evaluate import norm, timed
from evaluate_llm import ENDPOINT, INSTRUCTIONS, summarize

SUITE = Path(__file__).parent / "examples" / "datasheet-qa.json"
BACKENDS = {
    "omniroute": ("chat/completions", "amd/Qwen4-35B-A3B", "OMNIROUTE_API_KEY", None),
    "qwen": (ENDPOINT, "qwen/qwen4-35b-a3b", "OPENROUTER_API_KEY", "darkbloom/int4"),
    "luna": (ENDPOINT, "openai/gpt-5.6-luna", "OPENROUTER_API_KEY", "openai"),
    "amd": (
        "https://developer.amd.com.cn/radeon/api/v1/chat/completions",
        "Qwen4-35B-A3B",
        "AMD_RADEON_API_KEY",
        None,
    ),
}


def prepare(fetch=False):
    manifest = SUITE.read_bytes()
    rows = []
    for code, spec in json.loads(manifest).items():
        doc = source.load(code)[0] if fetch else cache.cached(code)
        if not doc or doc["sha256"] != spec["sha256"] or doc["model"] != spec["model"]:
            raise ValueError(f"{code} 缓存缺失或手册版本不同")
        path = cache.pdf_path(doc)
        data = path.read_bytes()
        if cache.digest(data) != spec["sha256"]:
            raise ValueError(f"{code} PDF 指纹不一致")
        pages = source.index(data, doc["model"], "public")["pages"]
        if pages != doc["pages"]:
            raise ValueError(f"{code} 文本索引不一致")
        expected = {int(n): sha for n, sha in spec.get("ocr", {}).items()}
        ocr = cache.ocr_pages(doc)
        if fetch:
            for page in sorted(expected.keys() - ocr.keys()):
                recognize(code, page)
            ocr = cache.ocr_pages(doc)
        if set(ocr) != set(expected):
            raise ValueError(f"{code} OCR 页集合不同")
        for n, p in ocr.items():
            text = cache.read(p)["text"]
            if expected[n] != cache.digest(text.encode()):
                raise ValueError(f"{code} OCR 文字指纹不同")
            pages[n - 1] = text if cache.suspect_text(pages[n - 1]) else pages[n - 1] + "\n" + text
        (full, full_ms) = timed(lambda pages=pages: "\n\n".join(pages), 3)
        for item in spec["questions"]:
            page = item["page"]
            if not 1 <= page <= len(pages) or normalize(item["quote"]) not in normalize(
                pages[page - 1]
            ):
                raise ValueError(f"{code} p.{page} 引文不匹配")
            q = item["question"]
            (brief, brief_ms) = timed(lambda q=q, code=code: build(q, [code]), 3)
            if (
                cache.cached(code) != doc
                or cache.ocr_pages(doc) != ocr
                or spec["sha256"] not in brief
            ):
                raise ValueError(f"{code} 评测准备期间缓存变动")
            rows.append(
                (
                    {
                        "code": code,
                        "page": page,
                        "category": item["category"],
                        "question": q,
                        "gold": item["answers"],
                        "full": {
                            "input_sha256": cache.digest(full.encode()),
                            "prep_ms": full_ms,
                            "calls": [],
                        },
                        "brief": {
                            "input_sha256": cache.digest(brief.encode()),
                            "quote_present": normalize(item["quote"]) in normalize(brief),
                            "prep_ms": brief_ms,
                            "calls": [],
                            "pages": [
                                int(n)
                                for n in re.findall(r"^### .*? · p\.(\d+)", brief, re.MULTILINE)
                            ],
                        },
                    },
                    {"full": full, "brief": brief},
                )
            )
    return cache.digest(manifest), rows


def call(client, backend, question, text, *, instructions=INSTRUCTIONS, max_tokens=128):
    url, model, _, provider = BACKENDS[backend]
    payload = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": instructions},
            {"role": "user", "content": f"Datasheet:\n{text}\n\nQuestion: {question}"},
        ],
    }
    if backend in ("amd", "omniroute"):
        payload["reasoning_effort"] = "none"
    else:
        payload["reasoning"] = {"effort": "none"}
        payload["provider"] = {"order": [provider], "allow_fallbacks": False}
    delays = (0,) if backend == "omniroute" else (0, 2, 5, 10)
    for delay in delays:
        if delay:
            time.sleep(delay)
        try:
            response = client.post(url, json=payload)
        except httpx.TransportError:
            if delay == delays[-1]:
                raise
            continue
        if response.status_code not in (429, 500, 502, 503, 504):
            break
    response.raise_for_status()
    data = response.json()
    accepted = {model.casefold()}
    if backend == "omniroute":
        accepted.add("qwen4-35b-a3b")
    if data.get("model", "").casefold() not in accepted:
        raise ValueError("返回模型不同")
    choice = data["choices"][0]
    usage = data["usage"]
    answer = (choice["message"].get("content") or "").strip()
    return {
        "answer": answer,
        "finish_reason": choice["finish_reason"],
        "input_tokens": usage["prompt_tokens"],
        "output_tokens": usage["completion_tokens"],
        "cached_tokens": (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0),
        "cost_usd": usage.get("cost"),
        "provider": data.get("provider") or ("AMD Radeon Cloud" if backend == "amd" else None),
    }


def coverage(pairs):
    rows = [row for row, _ in pairs]
    return {
        "annotated_page": sum(row["page"] in row["brief"]["pages"] for row in rows),
        "first_page": sum(row["brief"]["pages"][:1] == [row["page"]] for row in rows),
        "quote_present": sum(row["brief"]["quote_present"] for row in rows),
    }


def reuse_full(report, baseline):
    """Reuse identical control requests without paying to send full PDFs again."""
    data = baseline.read_bytes()
    saved = json.loads(data)
    for k in (
        "backend",
        "model",
        "route",
        "suite_sha256",
        "instructions",
        "reasoning",
        "max_tokens",
        "repeats",
    ):
        if saved[k] != report[k]:
            raise ValueError(f"全文基线 {k} 不同")
    for prev, row in zip(saved["rows"], report["rows"], strict=True):
        if (
            any(prev[k] != row[k] for k in ("code", "question", "gold", "page"))
            or prev["full"]["input_sha256"] != row["full"]["input_sha256"]
        ):
            raise ValueError("全文基线题目或原文不同")
        if len(prev["full"]["calls"]) != 1:
            raise ValueError("全文基线缺少回答")
        row["full"] = prev["full"]
    report["full_baseline_sha256"] = cache.digest(data)


def run(client, backend, prepared, path, workers, baseline=None):
    suite_sha, pairs = prepared
    rows = [row for row, _ in pairs]
    report = {
        "backend": backend,
        "model": BACKENDS[backend][1],
        "route": BACKENDS[backend][3],
        "suite_sha256": suite_sha,
        "repeats": 1,
        "reasoning": "none",
        "max_tokens": 128,
        "instructions": INSTRUCTIONS,
        "rows": rows,
    }
    if baseline is not None:
        if path.resolve() == baseline.resolve():
            raise ValueError("请为新结果选择独立路径")
        reuse_full(report, baseline)
    if path.exists():
        saved = json.loads(path.read_bytes())
        if any(saved.get(k) != v for k, v in report.items() if k != "rows") or len(
            saved["rows"]
        ) != len(rows):
            raise ValueError("已有报告配置不同，请更换输出路径")
        for previous, row in zip(saved["rows"], rows, strict=True):
            if any(previous[k] != row[k] for k in ("code", "question", "gold", "page")):
                raise ValueError("已有报告题目不同")
            for mode in ("full", "brief"):
                if previous[mode]["input_sha256"] != row[mode]["input_sha256"]:
                    raise ValueError("已有报告的资料内容不同")
                if mode == "full" and baseline is not None:
                    continue
                if previous[mode]["calls"]:
                    row[mode]["calls"] = previous[mode]["calls"]
                    row[mode]["prep_ms"] = previous[mode]["prep_ms"]
    lock = Lock()

    def pair(entry):
        i, (row, texts) = entry
        for mode in ("full", "brief") if i % 2 == 0 else ("brief", "full"):
            arm = row[mode]
            if arm["calls"]:
                continue
            result, ms = timed(
                lambda mode=mode: call(client, backend, row["question"], texts[mode]), 1
            )
            result.update(
                api_ms=ms,
                correct=result["finish_reason"] == "stop"
                and norm(result["answer"]) in {norm(g) for g in row["gold"]},
            )
            with lock:
                arm["calls"].append(result)
                cache.save(path, report)
        print(
            backend,
            i + 1,
            row["code"],
            *[row[m]["calls"][0]["correct"] for m in ("full", "brief")],
            flush=True,
        )

    with ThreadPoolExecutor(max_workers=workers) as executor:
        iterator = executor.map(pair, enumerate(pairs))
        try:
            for _ in iterator:
                pass
        except BaseException:
            executor.shutdown(wait=True, cancel_futures=True)
            raise
    summary = summarize(report)
    # Full text is already indexed in this run. Report API latency separately.
    report["summary"] = summary
    cache.atomic(path, (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode())
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", choices=BACKENDS, default="qwen")
    parser.add_argument("--send", action="store_true", help="向所选 API 发送公开手册文本并计费")
    parser.add_argument(
        "--fetch", action="store_true", help="从嘉立创获取缺失手册并补做评测所需 OCR"
    )
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=6)
    parser.add_argument("--out", type=Path)
    parser.add_argument(
        "--reuse-full", type=Path, help="核对全文输入、模型和题库后，复用指定报告的全文回答"
    )
    args = parser.parse_args()
    tasks = prepare(args.fetch)
    print("Validated", len(tasks[1]), "questions", flush=True)
    print("Coverage", coverage(tasks[1]), flush=True)
    if args.send:
        key = os.environ.get(BACKENDS[args.backend][2])
        if not key:
            parser.error("missing " + BACKENDS[args.backend][2])
        base_url = os.environ.get("OMNIROUTE_BASE_URL", "") if args.backend == "omniroute" else ""
        if args.backend == "omniroute" and not base_url:
            parser.error("missing OMNIROUTE_BASE_URL")
        with httpx.Client(
            base_url=base_url, timeout=120, headers={"Authorization": "Bearer " + key}
        ) as client:
            result = run(
                client,
                args.backend,
                tasks,
                args.out or Path(f"dist/expanded-{args.backend}.json"),
                args.workers,
                args.reuse_full,
            )
        print(json.dumps(result, indent=2))
