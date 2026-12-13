"""Repeatable offline benchmark. Requires one already cached document."""

import json
import shutil
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from chipcontext import cache, context, structure


def measure(fn):
    start = perf_counter()
    value = fn()
    return value, (perf_counter() - start) * 1000


def run(code, page):
    info = cache.cached(code)
    if not info:
        print(code, "not cached, skipped")
        return
    with TemporaryDirectory() as tmp:
        shutil.copy(cache.pdf_path(info), tmp)
        cache.save(Path(tmp) / (code + ".json"), info)
        with (
            patch.object(cache, "ROOT", Path(tmp)),
            patch("httpx.Client.send", side_effect=AssertionError("network")),
        ):
            result, first = measure(lambda: structure(code, page))
            assert not result["structure_cache_hit"]
            with patch("chipcontext.structure.extract", side_effect=AssertionError("reparse")):
                hot = [measure(lambda: structure(code, page))[1] for _ in range(50)]
                excerpts = [measure(lambda: context(code))[1] for _ in range(50)]
            print(
                json.dumps(
                    {
                        "code": code,
                        "page": page,
                        "first_structure_ms": round(first, 2),
                        "median_structure_ms": round(median(hot), 2),
                        "median_context_ms": round(median(excerpts), 2),
                    }
                )
            )


if __name__ == "__main__":
    for pair in [("C2977777", 2), ("C16581", 5), ("C695838", 4), ("C7593", 4)]:
        run(*pair)
