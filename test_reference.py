import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from chipcontext import cache
from chipcontext.diagram import analyze_labels
from chipcontext.reference import get_reference_design, headings, image_bytes


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(cache, "ROOT", Path(tmp.name)))
        self.doc = {
            "pages": [
                "1.2. 示意 A（下图）\n对于 AB123X/N，无需 C1 和 C2。\n1.3. 示意 B（下图）",
                "上图电阻 R3 可选。\n1.4. 另一小节\n请使用 R4。",
            ],
            "model": "AB123N",
            "source": "local",
            "sha256": "a" * 64,
        }
        self.enterContext(patch("chipcontext.reference.load", return_value=(self.doc, True)))
        self.enterContext(patch("chipcontext.reference.crop_bounds", return_value=None))

    def test_multiple_sections_and_continuation(self):
        a = get_reference_design("C123", "示意 A")
        self.assertEqual(a["selected"]["scope"], "型号出现在系列简写中")
        self.assertEqual([r["ref"] for r in a["selected"]["components"]], ["C1", "C2"])
        b = get_reference_design("C123", design="p1-2")
        self.assertEqual(b["selected"]["text_page"], 2)
        self.assertIn("R3", b["markdown"])
        self.assertNotIn("R4", b["markdown"])

    def test_unknown(self):
        self.assertIsNone(get_reference_design("C123", "nothing")["selected"])
        with self.assertRaises(ValueError):
            get_reference_design("C123", expected_model="AB123X")
        with self.assertRaises(ValueError):
            get_reference_design("C123", design="../bogus")
        with self.assertRaises(ValueError):
            image_bytes("C123", "p1-1", "outdated")

    def test_figure_vs_prose(self):
        for line in [
            "Figure 15 shows a timer circuit in detail",
            "Figure 2: Circuit Waveforms",
            "图 1. 测试电路波形",
            "7.2 典型应用............12",
        ]:
            self.assertFalse(list(headings(line)))
        rows = list(
            headings(
                "Figure 12: Circuit for Astable Operation Figure 13: Typical Astable Waveforms"
            )
        )
        self.assertEqual(rows[0][1], "Figure 12: Circuit for Astable Operation")

    def test_scope_and_negative_rules(self):
        self.doc["pages"] = [
            "2.1. 电路（下图）\n对于 AB123X，VDD 短接到 VCC。严禁 VSS 短接到 VCC。"
        ]
        self.assertFalse(get_reference_design("C123")["selected"]["connections"])

    def test_ocr_no_wiring(self):
        self.doc["pages"] = [""]
        cache.save(
            cache.ROOT / "ocr" / self.doc["sha256"] / "1.json",
            {"text": "2.1. 示例（下图）\nVSS 短接到 VCC。"},
        )
        r = get_reference_design("C123")["selected"]
        self.assertEqual(r["origin"], "ocr")
        self.assertEqual(r["connections"], [])
        self.assertEqual(r["image_kind"], "page")

    def test_label_conflict(self):
        labels = analyze_labels(
            [
                {"score": 0.99, "text": "AB123T"},
                {"score": 0.3, "text": "AB123N"},
                {"score": 0.98, "text": "C23"},
            ],
            "AB123N",
        )
        self.assertEqual(labels["other_labels"], ["AB123T"])
        self.assertEqual(labels["reference_labels"], ["C23"])

    def test_safe_title(self):
        self.doc["model"] = "part\n![inject](file)"
        self.doc["pages"] = ["1.1. <img>（下图）"]
        md = get_reference_design("C123")["markdown"]
        self.assertNotIn("![inject]", md)
        self.assertNotIn("<img>", md)

    def test_cached_model_lookup(self):
        docs = [{"code": "C1", "status": "ready", "model": "AB123N"}]
        with patch.object(cache, "inventory", return_value={"documents": docs}):
            self.assertEqual(get_reference_design("ab123n")["code"], "C1")
            docs.append(dict(docs[0], code="C2"))
            with self.assertRaisesRegex(ValueError, "C1、C2"):
                get_reference_design("AB123N")
            with self.assertRaises(ValueError):
                get_reference_design("AB123")
