import concurrent.futures
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from chipcontext import cache
from chipcontext.brief import build
from chipcontext.knowledge import get_chip_profile
from chipcontext.ui import action


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(cache, "ROOT", self.root))
        self.enterContext(patch("chipcontext.source.fetch", side_effect=AssertionError("network")))
        self.code = "C98765"
        self.doc = {
            "model": "DEMO123P",
            "source": "local",
            "indexed": "date",
            "sha256": "3" * 64,
            "pages": [
                "1 Features\nSimultaneous sampling ADC with 8 channels, 16 kSPS",
                "Revision history\nDEMO123 DEMO123 DEMO123\nFeatures\nwrong",
                "Table of Contents\nRegister Map\n......",
                "4 Pin Functions\n1 AVDD",
                "Absolute Maximum Ratings\nAVDD 9V",
                "7.3 Recommended Operating Conditions\nAVDD to AVSS 4.75 5 5.25 V\nDVDD 1.8 3.6 V\nAbsolute Maximum Ratings\nAVDD 9V",
                "7.4 Electrical Characteristics\nClock 2 MHz",
                "9.6 Register Maps\nMap overview",
                "10 Typical Application\nInput network R5",
                "12 Layout\n12.1 Layout Guidelines\nKeep traces short",
                "CONFIG1 register reset flags 0xDE",
            ],
        }
        self.save()
        self.folder = self.root / "knowledge" / self.code
        table = {
            "category": "recommended_operating",
            "table": 1,
            "candidates": [
                {
                    "label": rail + " power supply",
                    "row": n,
                    "conditions": [pair],
                    "values": {"min": low, "max": high, "unit": "V"},
                }
                for n, rail, pair, low, high in [
                    (3, "Analog", "AVDD to AVSS", "4.75", "5.25"),
                    (4, "Digital", "DVDD to DGND", "1.8", "3.6"),
                ]
            ],
        }
        maximum = dict(table, category="absolute_maximum", table=2)
        self.tables = self.enterContext(
            patch(
                "chipcontext.knowledge.page_data", return_value=({"tables": [maximum, table]}, True)
            )
        )

    def save(self):
        cache.pdf_path(self.doc).write_bytes(b"%PDF-fixture")
        cache.save(self.root / (self.code + ".json"), self.doc)

    def test_index_and_separate_supplies(self):
        first = get_chip_profile(self.code)
        self.assertFalse(first["profile_hit"])
        self.assertEqual(
            first["sections"],
            {
                "overview": [1],
                "pinout": [4],
                "power": [6],
                "electrical": [7],
                "registers": [8],
                "application": [9],
                "layout": [10],
            },
        )
        power = get_chip_profile("DEMO123P", "power")
        self.assertTrue(power["profile_hit"])
        rows = power["entries"][0]["voltages"]
        self.assertEqual([(v["page"], v["table"], v["row"]) for v in rows], [(6, 1, 3), (6, 1, 4)])
        self.assertEqual([v["values"]["min"] for v in rows], ["4.75", "1.8"])
        self.assertNotIn("9V", power["entries"][0]["text"])
        self.assertEqual(self.tables.call_count, 1)
        with self.assertRaises(ValueError):
            get_chip_profile(self.code, "../../all")

    def test_new_phrasing_uses_card_not_index_or_full_ranking(self):
        build("DEMO123 是什么芯片？", [self.code])
        with (
            patch("chipcontext.cache.cached", side_effect=AssertionError("full JSON")),
            patch("chipcontext.brief.evidence", side_effect=AssertionError("full scan")),
        ):
            intro = build("介绍 DEMO123P 的主要功能、通道数和采样率")
            self.assertIn("overview · p.1", intro)
            self.assertNotIn("Revision", intro)
            for question in [
                "供电范围",
                "DEMO123 的供电要求是什么？",
                "核对 DEMO123 的模拟供电 AVDD、AVSS 和数字供电 DVDD 的推荐工作电压",
            ]:
                answer = action("brief", self.code, {"task": question})["text"]
                self.assertIn("power · p.6", answer)
                self.assertIn("T1 R3", answer)
                self.assertNotIn("9V", answer)
            self.assertTrue(action("profile", self.code, {"topic": "layout"})["profile_hit"])

    def test_overview_must_include_requested_numbers(self):
        self.doc["pages"][0] = "1 Features\nSimultaneous sampling ADC"
        self.save()
        with patch("chipcontext.brief.evidence", return_value="FULL"):
            for question in ("采样率", "通道数", "通道数和采样率"):
                self.assertIn("FULL", build(question, [self.code]))

    def test_fallback_and_bounded_query_reuse(self):
        task = "CONFIG1 register reset flags"
        first = build(task, [self.code])
        self.assertIn("0xDE", first)
        self.assertIn("p.11", first)
        with patch("chipcontext.cache.cached", side_effect=AssertionError("full JSON")):
            self.assertEqual(build(task, [self.code]), first)
        self.assertLessEqual(len(build(task, [self.code], max_chars=800)), 800)
        for i in range(40):
            build(f"private_needle_{i} CONFIG1", [self.code])
        paths = list((self.folder / "queries").glob("*.json"))
        self.assertLessEqual(len(paths), 32)
        self.assertNotIn("private_needle", "".join(p.read_text("utf8") for p in paths))

    def test_register_map_requires_explicit_columns_and_scope(self):
        self.doc["pages"][7] = (
            "Register Maps\nADDRESS REGISTER\nDEFAULT\nSETTING\n"
            "00h ID xxh variant\n01h CONFIG1 96h 1 CLK_EN\n02h CONFIG2 (1) 80h 1 TEST\n"
        )
        self.save()
        rows = get_chip_profile(self.code, "registers")["entries"][0]["registers"]
        self.assertIsNone(rows[0]["default"])
        self.assertEqual(rows[1]["address"], "01h")
        self.assertEqual(rows[2]["note"], "(1)")
        with patch("chipcontext.brief.evidence", return_value="FULL") as fallback:
            result = build("DEMO123 CONFIG1 寄存器的地址和默认值是什么？", [self.code])
            self.assertIn("01h CONFIG1 96h", result)
            self.assertIn("p.8", result)
            fallback.assert_not_called()
            for q in ("CONFIG2 默认值", "ID 地址", "CONFIG1 的时钟位如何设置", "绝对最大供电电压"):
                self.assertIn("FULL", build(q, [self.code]))
        self.doc["pages"][7] = "Register Maps\nADDRESS BITS\n01h CONFIG1 96h"
        self.save()
        self.assertFalse(get_chip_profile(self.code, "registers")["entries"][0]["registers"])

    def test_document_ocr_and_corruption_invalidate(self):
        original = get_chip_profile(self.code, "overview")
        index = self.folder / "index.json"
        broken = cache.read(index)
        broken["sections"]["power"] = None
        cache.save(index, broken)
        self.assertFalse(get_chip_profile(self.code)["profile_hit"])
        (self.folder / "overview.json").write_text("{}")
        self.assertFalse(get_chip_profile(self.code, "overview")["profile_hit"])
        self.doc["sha256"] = "6" * 64
        self.doc["pages"][0] = "Features\nReplacement"
        self.save()
        second = get_chip_profile(self.code, "overview")
        self.assertNotEqual(original["sha256"], second["sha256"])
        self.assertIn("Replacement", second["entries"][0]["text"])
        task = "ZMAGIC"
        self.assertNotIn("ZMAGIC", build(task, [self.code]))
        ocr = self.root / "ocr" / self.doc["sha256"] / "1.json"
        cache.save(ocr, {"text": "ZMAGIC converted"})
        self.assertIn("ZMAGIC", build(task, [self.code]))
        self.assertTrue(get_chip_profile(self.code, "overview")["entries"][0]["ocr"])
        cache.save(ocr, {"text": "new content"})
        self.assertNotIn("ZMAGIC", build(task, [self.code]))
        ocr.unlink()
        self.assertFalse(get_chip_profile(self.code)["profile_hit"])
        cache.pdf_path(self.doc).unlink()
        with self.assertRaises(ValueError):
            action("brief", self.code, {"task": task})

    def test_concurrent_build(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            cards = list(pool.map(get_chip_profile, [self.code] * 4))
        self.assertEqual(sum(c["profile_hit"] for c in cards), 3)
        self.assertEqual(self.tables.call_count, 1)
