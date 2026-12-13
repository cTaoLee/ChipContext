import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from chipcontext import cache, source


class CacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(cache, "ROOT", self.root))
        self.data = b"%PDF-test"
        self.fetch = self.enterContext(
            patch.object(source, "fetch", return_value=(self.data, "ABC", "test"))
        )
        self.index = self.enterContext(
            patch.object(
                source,
                "index",
                return_value={
                    "sha256": cache.digest(self.data),
                    "model": "ABC",
                    "source": "test",
                    "pages": ["text"],
                    "indexed": "2001-01-01",
                },
            )
        )

    def test_parallel_and_permanent(self):
        with ThreadPoolExecutor(5) as pool:
            hits = [r[1] for r in pool.map(source.load, [" c1 ", "C1", "c1", "C1", "C1"])]
        self.assertEqual(sum(hits), 4)
        self.fetch.assert_called_once()
        self.assertEqual(cache.inventory()["documents"][0]["pdf_bytes"], len(self.data))

    def test_check_and_failed_refresh_do_not_replace(self):
        doc, _ = source.load("C1")
        self.assertEqual(source.check_update("C1")["status"], "unchanged")
        self.fetch.return_value = (b"%PDF-new", "ABC", "test")
        self.assertEqual(source.check_update("C1")["status"], "content_changed")
        self.fetch.return_value = (self.data, "XYZ", "test")
        self.assertEqual(source.check_update("C1")["status"], "model_changed")
        self.fetch.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            source.load("C1", True)
        self.assertEqual(source.load("C1"), (doc, True))

    def test_missing_pdf_and_broken_index(self):
        doc, _ = source.load("C1")
        cache.pdf_path(doc).unlink()
        self.assertFalse(source.load("C1")[1])
        (self.root / "C1.json").write_bytes(b"{")
        self.assertFalse(source.load("C1")[1])

    def test_search_cache(self):
        with patch.object(source.httpx, "get") as get:
            get.return_value.json.return_value = {"components": [{"lcsc": 1, "mfr": "ABC"}]}
            self.assertEqual(source.search(" ABC "), source.search("abc"))
            get.assert_called_once()
            source.search("ABC", True)
            self.assertEqual(get.call_count, 2)

    def test_code_validation(self):
        with self.assertRaises(ValueError):
            source.load("../C1")
        self.fetch.assert_not_called()
