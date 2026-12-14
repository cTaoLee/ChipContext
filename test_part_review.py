import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from chipcontext import cache
from chipcontext.constraints import (
    aliases,
    derive,
    package_parts,
    pin_column,
    supply_range,
    verified_pages,
)
from chipcontext.part_review import inputs, review_part
from chipcontext.ui import action


def grid():
    return {
        "table": 1,
        "kind": "grid",
        "caption": "Table 1. Pin Functions",
        "rows": [
            ["PIN", None, None, ""],
            ["NAME", "SOIC", "PDIP", "DESCRIPTION"],
            ["GND", "1", "3", "Ground"],
            ["EN", "2", "1", "Enable"],
            ["V\nCC", "3", "2", "Power"],
        ],
    }


def power():
    return {
        "table": 2,
        "category": "recommended_operating",
        "kind": "parameters",
        "caption": "5.1 Recommended Operating Conditions",
        "candidates": [
            {
                "row": 2,
                "label": "V\nCC",
                "conditions": ["Supply voltage", None],
                "values": {"min": "2", "nom": "3", "max": "4", "unit": "V"},
            }
        ],
        "rows": [[""], ["VCC"]],
        "review_rows": [],
    }


class Extraction(unittest.TestCase):
    def test_pin_column(self):
        for pkg, signal in (("SOIC-3", "GND"), ("PDIP-3", "EN")):
            found = pin_column(grid(), *package_parts(pkg), {}, "TEST123")
            self.assertEqual(found["pins"][0]["name"], signal)
        self.assertIsNone(pin_column(grid(), "soic", 8, {}, "TEST123"))
        self.assertIsNone(pin_column(grid(), "sop", 3, {}, "TEST123"))
        table = grid()
        table["rows"][1][2] = "SOIC"
        self.assertIsNone(pin_column(table, "soic", 3, {}, "TEST123"))
        table = grid()
        table["caption"] = "Pin Functions: TEST1234"
        self.assertIsNone(pin_column(table, "soic", 3, {}, "TEST123"))
        table = grid()
        table["rows"][2][1] = "3"
        self.assertIsNone(pin_column(table, "soic", 3, {}, "TEST123"))

    def test_pad_width_is_not_pin_count(self):
        table = {
            **grid(),
            "caption": "Pin Description SOIC 208-mil",
            "rows": [["PAD NO.", "PAD NAME"], ["1", "VCC"], ["2", "GND"]],
        }
        self.assertIsNotNone(pin_column(table, "soic", 2, {}, "TEST123"))
        self.assertIsNone(pin_column(table, "soic", 8, {}, "TEST123"))
        table["caption"] = "Pin Description SOIC 208"
        self.assertIsNone(pin_column(table, "soic", 2, {}, "TEST123"))

    def test_alias_provenance(self):
        table = grid()
        table["rows"][1][1] = "D, N, or PW"
        codes = aliases(["", "D (SOIC) N (PDIP)"], "soic")
        self.assertEqual(
            pin_column(table, "soic", 3, codes, "TEST123")["alias"], {"code": "D", "page": 2}
        )
        self.assertEqual(aliases(["D (SOIC)", "D (SSOP)"], "soic"), {})

    def test_reject_ambiguous_conditions(self):
        self.assertEqual(supply_range(power())[0][0]["rail"], "VCC")
        for change in (
            {"category": "absolute_maximum"},
            {"caption": "See recommended operating conditions."},
        ):
            self.assertFalse(supply_range({**power(), **change})[0])
        for change in ({"unit": "mV"}, {"min": None}, {"max": "±5"}, {"max": "1"}):
            table = power()
            table["candidates"][0]["values"].update(change)
            self.assertTrue(supply_range(table)[1])
        table = power()
        table["candidates"][0]["conditions"].append("ABC100 only")
        self.assertTrue(supply_range(table)[1])

    def test_repeated_tables_and_bad_pdf(self):
        doc = {"model": "TEST123", "pages": ["Pin Functions\nRecommended Operating Conditions"]}
        with patch(
            "chipcontext.constraints.page_data",
            return_value=({"tables": [grid(), grid(), power(), power()]}, True),
        ):
            self.assertEqual(derive(doc, "SOIC-3")[:2], (None, None))
        with patch("chipcontext.constraints.page_data", side_effect=ValueError("bad")):
            self.assertEqual(derive(doc, "SOIC-3")[:2], (None, None))

    def test_fingerprint(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(cache, "ROOT", Path(folder)):
            raw = b"%PDF-fixture"
            doc = {
                "model": "TEST123",
                "pages": [""],
                "source": "local",
                "sha256": cache.digest(raw),
                "indexed": "today",
            }
            code = "L000000000001"
            path = cache.pdf_path(doc)
            path.write_bytes(raw)
            cache.save(Path(folder) / (code + ".json"), doc)
            verified_pages.cache_clear()
            with patch("chipcontext.source.index", return_value=doc) as index:
                self.assertEqual(review_part(code)["status"], "unverified")
                review_part(code)
                self.assertEqual(index.call_count, 1)
                with self.assertRaises(ValueError):
                    review_part(code, expected_model="wrong")
                path.write_bytes(b"%PDF-mutated")
                with self.assertRaises(ValueError):
                    review_part(code)
                path.write_bytes(raw)
                cache.save(Path(folder) / (code + ".json"), {**doc, "pages": ["fake"]})
                with self.assertRaises(ValueError):
                    review_part(code)


class PartReview(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch(
                "chipcontext.part_review.verified_doc",
                return_value={
                    "model": "TEST123",
                    "pages": ["Pin Functions\nRecommended Operating Conditions"],
                    "sha256": "a" * 64,
                },
            )
        )
        self.enterContext(
            patch(
                "chipcontext.constraints.page_data",
                return_value=({"tables": [grid(), power()]}, True),
            )
        )

    def test_range_and_ui(self):
        for f in (2, 3.3, 4):
            result = action(
                "inspect",
                "C10090",
                {"package": "SOIC-3", "connections": json.dumps({"supply_v": f})},
            )
            self.assertEqual(result["status"], "checked")
        self.assertEqual(review_part("C10090")["status"], "partial")
        result = review_part("C10090", "SOIC-3", connections={"supply_v": 4.01})
        self.assertEqual(result["issues"][0]["rule"], "supply.range")
        self.assertEqual(result["issues"][0]["row"], 2)

    def test_net_names_not_guessed(self):
        nets = ["RETURN", "IO", "5V"]
        r = review_part("C10090", "SOIC-3", connections={"pins": nets})
        self.assertEqual(r["status"], "partial")
        r = review_part(
            "C10090", "SOIC-3", connections={"pins": nets, "voltages": {"RETURN": 0, "5V": 3}}
        )
        self.assertEqual(r["status"], "checked")
        r = review_part("C10090", "SOIC-3", connections={"pins": ["V", "EN", "V"]})
        self.assertEqual(r["issues"][0]["rule"], "power.short")
        r = review_part("C10090", "SOIC-3", connections={"pins": ["NC", "EN", "V"]})
        self.assertEqual(r["issues"][0]["rule"], "power.open")

    def test_pin_labels(self):
        result = review_part("C10090", "SOIC-3", connections={"pin_names": ["GND", "X", "VCC"]})
        self.assertEqual(result["issues"][0]["pin"], 2)
        result = review_part("C10090", "SOIC-3", connections={"pins": ["GND", "VCC"]})
        self.assertEqual(result["issues"][0]["rule"], "pin.count")

    def test_bad_inputs(self):
        for bad in (
            '{"supply_v":2,"supply_v":3}',
            {"pins": ["V"], "supply_v": 2},
            {"pins": ["V"], "voltages": {"x": 2}},
            {"pins": [""]},
            {"supply_v": True},
            {"supply_v": float("inf")},
            {"supply_v": "3.3V"},
            {},
        ):
            with self.assertRaises(ValueError):
                inputs(bad)
