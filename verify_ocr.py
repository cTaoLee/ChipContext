"""Rasterize a known cached page into a temporary textless PDF; no PDF is committed."""

import io
import tempfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from chipcontext import cache, context, render
from chipcontext.ocr import recognize
from chipcontext.source import import_pdf


def run():
    data = io.BytesIO()
    Image.open(io.BytesIO(render("C2977777", 2))).convert("RGB").save(data, "PDF", resolution=150)
    with tempfile.TemporaryDirectory() as tmp, patch.object(cache, "ROOT", Path(tmp)):
        code = import_pdf(data.getvalue(), "CH340N")["code"]
        assert cache.cached(code)["pages"] == [""]
        assert not context(code, "custom", "CH340N")["results"]
        ocr = recognize(code, 1)
        assert not ocr["cache_hit"]
        assert "CH340N" in ocr["text"] and "引脚" in ocr["text"]
        with patch("chipcontext.ocr.predict", side_effect=AssertionError("duplicate inference")):
            assert recognize(code, 1)["cache_hit"]
        assert context(code, "custom", "CH340N")["results"][0]["includes_ocr"]
        print(
            "image-only PDF, CH340N, Chinese pin headings, OCR cache and context OK", ocr["lines"]
        )


if __name__ == "__main__":
    run()
