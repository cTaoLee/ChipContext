import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

import chipcontext as cc
from chipcontext import cache, source
from chipcontext.download import MAX_BYTES, download
from chipcontext.ui import action


class Download(unittest.TestCase):
    def test_range_resume(self):
        data = b"%PDF-abc1234"
        calls = []

        def mock(req):
            calls.append(req.headers["range"])
            if len(calls) == 2:
                raise httpx.ReadTimeout("temporary")
            i = 0 if len(calls) == 1 else 6
            return httpx.Response(
                206,
                headers={"ETag": '"revision1"', "Content-Range": f"bytes {i}-{i + 5}/12"},
                content=data[i : i + 6],
            )

        with patch("time.sleep"), httpx.Client(transport=httpx.MockTransport(mock)) as client:
            self.assertEqual(download(client, "https://example.org"), data)
        self.assertEqual(calls[1], calls[2])
        self.assertTrue(calls[1].startswith("bytes=6-"))

    def test_bad_chunks(self):
        def mock(req):
            return httpx.Response(206, headers={"Content-Range": "bytes 2-6/7"}, content=b"%PDF-")

        with (
            httpx.Client(transport=httpx.MockTransport(mock)) as client,
            self.assertRaises(ValueError),
        ):
            download(client, "https://example.org")

    def test_server_ignores_range(self):
        with httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, content=b"%PDF-doc"))
        ) as client:
            self.assertEqual(download(client, "https://example.org"), b"%PDF-doc")

    def test_limits(self):
        for body, headers in [
            (b"<html>blocked", {}),
            (b"%PDF-x", {"Content-Length": str(MAX_BYTES + 1)}),
        ]:
            with (
                httpx.Client(
                    transport=httpx.MockTransport(
                        lambda req, body=body, headers=headers: httpx.Response(
                            200, headers=headers, content=body
                        )
                    )
                ) as client,
                self.assertRaises(ValueError),
            ):
                download(client, "https://example.org")


class Library(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(cache, "ROOT", Path(tmp.name)))
        self.data = b"%PDF-test"
        self.enterContext(
            patch.object(
                source,
                "index",
                side_effect=lambda data, model, origin: {
                    "pages": [""],
                    "sha256": cache.digest(data),
                    "model": model,
                    "source": origin,
                    "indexed": "now",
                },
            )
        )

    def test_local_pdf(self):
        code = source.import_pdf(self.data, "ABC")["code"]
        self.assertTrue(code.startswith("L"))
        self.assertEqual(cache.inventory()["documents"][0]["code"], code)
        with self.assertRaises(ValueError):
            source.import_pdf(self.data, "XYZ")
        with self.assertRaises(ValueError):
            source.import_pdf(b"not a PDF", "ABC")
        with (
            patch.object(source, "fetch", side_effect=AssertionError("must not upload")),
            self.assertRaises(ValueError),
        ):
            source.load(code, True)

    def test_reuse_ocr(self):
        code = source.import_pdf(self.data, "XYZ", "C123")["code"]
        with (
            patch("chipcontext.ocr._render", return_value=b"png"),
            patch(
                "chipcontext.ocr.predict", return_value=[{"text": "pinout X123", "score": 0.7}]
            ) as predict,
        ):
            self.assertFalse(cc.recognize(code, 1)["cache_hit"])
            self.assertTrue(cc.recognize(code, 1)["cache_hit"])
            predict.assert_called_once()
        self.assertEqual(action("find", code, {"query": "X123"})["pages"], [1])
        self.assertTrue(cc.context(code)["results"][0]["includes_ocr"])
        self.assertEqual(cache.cached(code)["pages"], [""])
