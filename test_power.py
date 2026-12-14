import json
import unittest
from pathlib import Path
from unittest.mock import patch

from chipcontext import power, project

DEMO = Path(__file__).parent / "examples" / "power-demo.enet"
VOLTS = json.loads(DEMO.with_name("power-volts.json").read_text())


class PowerTests(unittest.TestCase):
    def setUp(self):
        self.board = json.loads(DEMO.read_text())
        self.rows = self.board["components"]
        self.pins = self.rows["gge1"]["pinInfoMap"]
        self.live = self.enterContext(patch.object(project, "live", return_value=self.board))
        self.doc = self.enterContext(
            patch.object(project.cache, "cached", return_value={"model": "SN74HC00DR"})
        )
        self.monitor = project.Monitor(session="sample")
        self.extract = self.enterContext(
            patch.object(
                power,
                "review_part",
                return_value={
                    "sha256": "a" * 64,
                    "pending": [],
                    "pinout": {
                        "page": 3,
                        "pins": [
                            {"pin": i, "name": {7: "GND", 14: "VCC"}.get(i, f"P{i}")}
                            for i in range(1, 15)
                        ],
                    },
                    "supply": {
                        "rail": "VCC",
                        "min_v": 2,
                        "max_v": 6,
                        "page": 4,
                        "table": 3,
                        "row": 2,
                    },
                },
            )
        )

    def test_demo(self):
        original = DEMO.read_bytes()
        r = power.report(project.Monitor(board=DEMO), VOLTS)
        self.assertEqual(DEMO.read_bytes(), original)
        self.live.assert_not_called()
        self.extract.assert_called_once_with("C10090", "SOIC-14", "SN74HC00DR")
        self.assertEqual(r["counts"], {"checked": 1, "conflict": 4, "partial": 1, "unverified": 1})
        self.assertEqual(r["unknown_voltages"], ["+5V"])
        self.assertEqual((r["total"], r["chips"], r["status"]), (8, 7, "conflict"))
        a, b, c, d, e, f, g = r["parts"]
        self.assertEqual(a["power_pins"][1]["net"], "+3V3")
        self.assertEqual([x["page"] for x in b["issues"]], [3, 4])
        self.assertEqual(c["status"], "partial")
        self.assertEqual(d["status"], "unverified")
        self.assertEqual(e["issues"][0]["rule"], "power.short")
        self.assertEqual(f["issues"][0]["rule"], "power.open")
        self.assertEqual(g["issues"][0]["actual_v"], 7)

    def single(self, volts=None):
        self.board["components"] = [self.rows["gge1"]]
        return power.report(self.monitor, volts)

    def test_no_inference_and_named_nc(self):
        r = self.single()
        self.assertEqual(r["status"], "partial")
        self.assertEqual(r["unknown_voltages"], ["+3V3", "GND"])
        self.pins["14"]["net"] = "NC"
        self.assertEqual(self.single()["parts"][0]["issues"], [])
        self.pins["7"]["net"] = "NC"
        self.assertEqual(self.single()["parts"][0]["issues"][0]["rule"], "power.short")

    def test_unknown_not_open(self):
        for pin in ({}, {"net": None}, {"net": "", "netAmbiguous": True}):
            self.pins["14"] = pin
            p = self.single({"GND": 0})["parts"][0]
            self.assertEqual((p["status"], p["issues"]), ("partial", []))

    def test_wrong_number_and_bga(self):
        self.pins["7"]["props"]["Pin Number"] = "8"
        self.assertEqual(self.single()["status"], "unverified")
        self.pins["A1"] = self.pins.pop("7")
        self.assertEqual(self.single()["status"], "unverified")

    def test_missing_manual_and_explicit_prepare(self):
        self.doc.return_value = None
        with patch.object(project, "load", side_effect=OSError("private")) as fetch:
            self.assertEqual(power.report(self.monitor)["status"], "unverified")
            fetch.assert_not_called()
            r = power.report(self.monitor, prepare=True)
            fetch.assert_called_once_with("C10090")
            self.assertEqual(r["parts"][0]["document"], "download_failed")
            self.assertNotIn("private", str(r))

    def test_sync_redacts_unidentified_rows(self):
        self.rows["gge1"]["props"].pop("Designator")
        self.assertNotIn("+3V3", str(self.monitor.sync()))

    def test_baseline_and_single_read(self):
        self.monitor.sync()
        self.pins["14"]["net"] = "NEW"
        power.report(self.monitor)
        self.assertEqual(self.live.call_count, 2)
        self.assertEqual(self.monitor.sync()["changes"]["changed"], ["U1"])

    def test_unmatched_and_invalid_declarations(self):
        for v in ('{"V":1,"V":2}', {"V": True}, {"V": float("nan")}, [], {"V": "5"}):
            with self.assertRaises(ValueError):
                self.single(v)
        self.live.assert_not_called()
        self.assertEqual(self.single(VOLTS)["status"], "partial")
        self.assertEqual(self.single({"GND": 0, "+3V3": 3.3})["status"], "checked")

    def test_duplicates_and_empty(self):
        self.board["components"] = [self.rows["gge1"]] * 2
        self.assertEqual(power.report(self.monitor)["parts"][0]["document"], "duplicate_ref")
        self.board["components"] = []
        self.assertEqual(power.report(self.monitor)["status"], "unverified")
        self.extract.assert_not_called()

    def test_conditional_tables_never_decide(self):
        doc = {"pages": ["Power Pins", "Operating Ranges"]}
        table = {
            "caption": "Table 2-10. Power Pins",
            "table": 1,
            "rows": [["Pin", "Pin"], ["No.", "Name"], ["14", "VDD"], ["7", "GND"]],
        }
        other = {"caption": "9.2 Operating Ranges", "table": 2, "rows": []}
        with patch.object(
            power,
            "page_data",
            side_effect=[({"tables": [table]}, True), ({"tables": [other]}, True)],
        ):
            tables = power.manual_tables(doc)
        self.assertEqual([t["page"] for t in tables], [1, 2])
        self.extract.return_value.update(pinout=None, supply=None)
        with (
            patch.object(power, "verified_doc", return_value={"sha256": "a" * 64}),
            patch.object(power, "manual_tables", return_value=tables),
        ):
            part = self.single({"GND": 0, "+3V3": 7})["parts"][0]
        self.assertTrue(part["power_pins"][0]["manual_only"])
        self.assertEqual(part["power_pins"][0]["net"], "+3V3")
        self.assertEqual((part["status"], part["issues"]), ("unverified", []))

    def test_damaged_pdf_isolated(self):
        evidence = self.extract.return_value
        self.extract.side_effect = [ValueError("private"), evidence]
        self.rows["gge1"]["props"]["FootprintName"] = "SOIC14"
        result = power.report(self.monitor, VOLTS)
        self.assertEqual(result["parts"][0]["status"], "unverified")
        self.assertEqual(result["parts"][1]["status"], "conflict")
        self.assertNotIn("private", str(result))
