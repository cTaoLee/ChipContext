"""A/B evaluation on original PDF text and the public prepare_context output."""

import argparse
import json
import re
import unicodedata
from pathlib import Path
from statistics import median
from time import perf_counter

import httpx

from chipcontext import cache, source
from chipcontext.brief import build

REV = "bdbb0a5e9c617c3c7ea9f3cbaf2be3ad871bcd7d"
MODEL = "Xenova/distilbert-base-cased-distilled-squad"
FILES = {
    "tokenizer.json": "343989712a36cd8b253efeaf8baf6a08b9d2583f78e395e83832e8ee9f8d8ee1",
    "onnx/model_quantized.onnx": "fb134f63a53c22ce070ccaedd3a299b57ed546e71ab391579e418e8d0bd69ee6",
}
SUITE = {
    "C16581": (
        "10cf357f93b118dfc2154080f76f2440516f7b1881821dbbebfaf6b70338e4bf",
        [
            (2, "What is the charge voltage fixed at?", ["4.2V"]),
            (
                2,
                "What is the battery drain current when input power is removed?",
                ["less than 2uA", "<2uA"],
            ),
            (
                8,
                "Above approximately what die temperature does the thermal regulation circuit reduce the programmed charge current?",
                ["145 ℃", "approximately 145 ℃"],
            ),
            (8, "What is the final float voltage accuracy?", ["±1%"]),
        ],
    ),
    "C695838": (
        "29b2fc3e0cffd4c5d4983a1ad3695ff48c62960cd87b94f3fd743f7dc0d06ebd",
        [
            (
                1,
                "How many external resistors control frequency and duty cycle in a-stable mode?",
                ["two", "two external resistors", "2"],
            ),
            (
                1,
                "How much current can the TTL-compatible output sink or source?",
                ["200 mA", "up to 200 mA"],
            ),
            (
                2,
                "What is the input supply voltage range for the NE555?",
                ["4.5V to 16V", "4.5V–16V", "4.5 V and 16 V"],
            ),
            (
                10,
                "What is the upper frequency limit for general purpose timing applications?",
                ["100 kHz"],
            ),
        ],
    ),
    "C6067465": (
        "b01a230e2b0d4e3c5f91daeb6041684d64571938ee553d3e240388789cacea54",
        [
            (1, "What is the absolute maximum input voltage?", ["18V"]),
            (1, "What is the maximum load regulation?", ["0.5%", "0.5% Max", "0.50%"]),
            (1, "What is the maximum power dissipation for the TO-252 package?", ["900 mW"]),
            (2, "What is the typical dropout voltage at IOUT=1A?", ["1.30 V", "1.3 V"]),
        ],
    ),
}


def assets(download):
    for name, sha in FILES.items():
        path = Path("dist/qa") / Path(name).name
        if not path.exists() and download:
            r = httpx.get(
                f"https://huggingface.co/{MODEL}/resolve/{REV}/{name}",
                follow_redirects=True,
                timeout=120,
            )
            r.raise_for_status()
            if cache.digest(r.content) != sha:
                raise ValueError("模型下载校验失败")
            cache.atomic(path, r.content)
        if not path.exists() or cache.digest(path.read_bytes()) != sha:
            raise ValueError(f"缺失或损坏 {path}，首次运行请加 --download")


class Reader:
    def __init__(self):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.tokens = Tokenizer.from_file("dist/qa/tokenizer.json")
        self.tokens.enable_truncation(max_length=384, stride=96, strategy="only_second")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self.model = ort.InferenceSession(
            "dist/qa/model_quantized.onnx", options, providers=["CPUExecutionProvider"]
        )

    def answer(self, q, text):
        import numpy as np

        encoded = self.tokens.encode(q, text)
        score, answer = float("-inf"), ""
        # Same sliding windows and maximum answer length for both arms.
        for window in [encoded, *encoded.overflowing]:
            start, end = self.model.run(
                None,
                {
                    "input_ids": np.array([window.ids], dtype=np.int64),
                    "attention_mask": np.array([window.attention_mask], dtype=np.int64),
                },
            )
            ids = np.flatnonzero(np.array(window.sequence_ids) == 1)
            if not ids.size:
                continue
            spans = start[0, ids, None] + end[0, ids][None, :]
            delta = ids[None, :] - ids[:, None]
            spans[(delta < 0) | (delta >= 16)] = -np.inf
            i, j = np.unravel_index(spans.argmax(), spans.shape)
            if spans[i, j] > score:
                score = spans[i, j]
                answer = text[window.offsets[ids[i]][0] : window.offsets[ids[j]][1]]
        return answer, sum(len(w.ids) for w in [encoded, *encoded.overflowing])


def norm(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s).casefold()).strip(".,")


def timed(fn, repeats):
    times = []
    for _ in range(repeats):
        start = perf_counter()
        result = fn()
        times.append((perf_counter() - start) * 1000)
    return result, round(median(times), 2)


def evaluate(download, repeats):
    import tiktoken

    assets(download)
    tokenizer = tiktoken.get_encoding("o200k_base")
    reader = Reader()
    reader.answer("What is this?", "This is a warmup.")
    rows = []
    for code, (sha, questions) in SUITE.items():
        doc = source.load(code)[0] if download else cache.cached(code)
        if not doc or doc["sha256"] != sha or cache.digest(cache.pdf_path(doc).read_bytes()) != sha:
            raise ValueError(f"{code} 缺失或版本不符，不能混用评测标注")
        if cache.ocr_pages(doc):
            raise ValueError(f"{code} 含额外 OCR，请使用独立缓存目录")

        def full(doc=doc):
            return "\n\n".join(
                source.index(cache.pdf_path(doc).read_bytes(), doc["model"], doc["source"])["pages"]
            )

        for page, q, gold in questions:
            row = {"code": code, "page": page, "question": q, "gold": gold}
            for mode, prepare in [
                ("full", full),
                ("brief", lambda q=q, code=code: build(q, [code])),
            ]:
                text, prep = timed(prepare, repeats)
                (pred, processed), qa = timed(
                    lambda q=q, text=text: reader.answer(q, text), repeats
                )
                row[mode] = {
                    "tokens": len(tokenizer.encode_ordinary(q + "\n" + text)),
                    "model_tokens": processed,
                    "pages": [
                        int(n) for n in re.findall(r"^### .*? · p\.(\d+)", text, re.MULTILINE)
                    ]
                    if mode == "brief"
                    else list(range(1, len(doc["pages"]) + 1)),
                    "prep_ms": prep,
                    "qa_ms": qa,
                    "prediction": pred,
                    "correct": norm(pred) in {norm(x) for x in gold},
                }
            rows.append(row)
            print(
                code,
                q,
                repr(row["full"]["prediction"]),
                repr(row["brief"]["prediction"]),
                flush=True,
            )
    result = {
        "model": MODEL,
        "revision": REV,
        "repeats": repeats,
        "tokenizer": "o200k_base",
        "sha256": {c: x[0] for c, x in SUITE.items()},
        "rows": rows,
    }
    for mode in ("full", "brief"):
        cases = [r[mode] for r in rows]
        result[mode] = {
            "tokens": sum(r["tokens"] for r in cases),
            "model_tokens": sum(r["model_tokens"] for r in cases),
            "page_hits": sum(r["page"] in r[mode]["pages"] for r in rows),
            "correct": sum(r["correct"] for r in cases),
            "prep_ms": round(median(r["prep_ms"] for r in cases), 2),
            "qa_ms": round(median(r["qa_ms"] for r in cases), 2),
            "total_ms": round(median(r["prep_ms"] + r["qa_ms"] for r in cases), 2),
        }
    result["saved_percent"] = round(
        100 * (1 - result["brief"]["tokens"] / result["full"]["tokens"]), 2
    )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--repeats", type=int, choices=range(1, 11), default=3)
    args = parser.parse_args()
    report = evaluate(args.download, args.repeats)
    cache.atomic(
        Path("dist/evaluation.json"),
        (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode(),
    )
    print({k: v for k, v in report.items() if k not in ("rows", "sha256")})
