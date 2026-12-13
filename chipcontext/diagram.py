"""Per-diagram OCR is opt-in and never used as a source of verified connections."""

import re

from . import cache
from .structure import pin_candidates


def target_pins(doc):
    candidates = [
        item
        for n, page in enumerate(doc["pages"], 1)
        if "订货型号" in page
        for item in pin_candidates(doc["pages"], n)
        if item["model"].casefold() == doc["model"].casefold()
    ]
    if len(candidates) != 1:
        return None
    item = candidates[0]
    return {
        "package": item["package"],
        "pins": [{k: v for k, v in pin.items() if k != "line"} for pin in item["pins"]],
    }


def read_labels(doc, entry, version, perform, render):
    path = cache.ROOT / "references" / doc["sha256"] / f"{entry['id']}-ocr-{version}.json"
    with cache.lock(f"{doc['sha256']}-{entry['id']}-ocr"):
        labels = cache.read(path)
        if labels is None and perform:
            from .ocr import predict

            labels = predict(render())
            if labels:
                cache.save(path, labels)
    if not labels:
        return None
    return analyze_labels(labels, doc["model"])


def analyze_labels(labels, model):
    tokens = [x["text"].strip().upper() for x in labels if x["score"] >= 0.85]
    family = re.fullmatch(r"([A-Z]{1,8}\d{2,6})[A-Z0-9-]*", model.upper())
    variants = []
    if family:
        variants = sorted(
            {t for t in tokens if re.fullmatch(re.escape(family[1]) + r"[A-Z0-9-]*", t)}
        )
    other = [v for v in variants if v != model.upper()]
    refs = sorted({t for t in tokens if re.fullmatch(r"(?:LED|[CRLDQXUJPFT])\d{1,4}", t)})
    return {
        "model_labels": variants,
        "other_labels": other,
        "reference_labels": refs,
        "warning": (
            "图中疑似出现其他型号或简写，不能照搬引脚编号。"
            if other
            else "OCR 无法验证型号或引脚，仍需核对图纸。"
        ),
    }
