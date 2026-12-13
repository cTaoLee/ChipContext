"""Local, opt-in OCR. OCR text never feeds the deterministic pin or electrical parsers."""

from threading import Lock

from . import cache
from .context import PDF_LOCK, _render
from .source import load

_engine = None
_guard = Lock()


def predict(image):
    global _engine
    with _guard:
        if _engine is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
            except ImportError as exc:
                raise ValueError("请用 uv run --extra ocr chipcontext ui 启动以启用 OCR") from exc
            _engine = RapidOCR(intra_op_num_threads=3, inter_op_num_threads=1)
        boxes, _ = _engine(image)
    return [{"text": text, "score": round(float(score), 4)} for _, text, score in (boxes or [])]


def recognize(code: str, page: int) -> dict[str, object]:
    """Run offline Chinese/English OCR on one PDF page. Verify every value against page_image."""
    doc, _ = load(code)
    if not 1 <= page <= len(doc["pages"]):
        raise ValueError("页码越界")
    digest = doc["sha256"]
    with cache.lock(f"ocr-{digest}-{page}"):
        path = cache.ROOT / "ocr" / digest / f"{page}.json"
        result = cache.read(path)
        hit = result is not None
        if not hit:
            with PDF_LOCK:
                image = _render(cache.pdf_path(doc), page)
            lines = predict(image)
            if not lines:
                raise ValueError("未识别到文字，请查看原页")
            result = {
                "text": "\n".join(x["text"] for x in lines),
                "engine": "RapidOCR",
                "lines": len(lines),
                "low_confidence": sum(x["score"] < 0.85 for x in lines),
            }
            cache.save(path, result)
    return dict(
        result,
        code=code,
        page=page,
        sha256=digest,
        cache_hit=hit,
        warning="OCR 仅作定位，可能误读型号、负号、小数点和单位。请核对原页。",
    )
