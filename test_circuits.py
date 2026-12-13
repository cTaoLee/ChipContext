import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from chipcontext import cache
from chipcontext.design import package_pins
from circuit_checks import check, inspect_netlist, score_report
from evaluate_circuits import CASES, collect

EXAMPLES = Path(__file__).parent / "examples"


class CircuitTests(unittest.TestCase):
    def test_reference(self):
        for name in CASES:
            errors, metrics = inspect_netlist(name, cache.read(EXAMPLES / f"{name}.json"))
            self.assertFalse(errors)
            if name == "timer5":
                self.assertEqual(metrics, {"hz": 1014.08, "high_percent": 60.56})

    def test_uart_faults(self):
        data = cache.read(EXAMPLES / "uart33.json")
        data["pins"]["U1"][:2] = ["USB_DM", "USB_DP"]
        data["pins"]["U1"][7] = "V3_LOCAL"
        data["pins"]["U2"][1:] = ["5V", "3V3"]
        data["parts"][2][1] = 2.2
        self.assertEqual(
            inspect_netlist("uart33", data)[0],
            [
                "pins.U1.1",
                "pins.U1.2",
                "supply.U1.8",
                "supply.U2.2",
                "supply.U2.3",
                "parts.C.3V3.GND",
                "parts.extra",
            ],
        )

    def test_passive_values_and_orientation(self):
        data = cache.read(EXAMPLES / "timer5.json")
        data["parts"][0][2:] = ["DIS", "VCC"]
        data["parts"].reverse()
        self.assertEqual(inspect_netlist("timer5", data)[0], [])
        data["parts"][-1][1] = 10000
        self.assertEqual(inspect_netlist("timer5", data)[0], ["timing.frequency", "timing.duty"])
        data["parts"][-1][1] = 29000
        self.assertIn("parts.R.VCC.DIS", inspect_netlist("timer5", data)[0])
        data["parts"][-1][1] = True
        self.assertIn("format.parts", inspect_netlist("timer5", data)[0])

    def test_strict_envelope(self):
        def parse(s):
            return check("timer33", {"answer": s, "finish_reason": "stop"})

        good = json.dumps(cache.read(EXAMPLES / "timer33.json"))
        self.assertFalse(parse(good)["errors"])
        wrapped = "```json\n" + good + "\n```"
        self.assertTrue(parse(wrapped)["fenced"])
        for bad in (
            wrapped + "extra",
            good + good,
            good.replace("4.5", "3.3"),
            '{"min_v":2,"min_v":4.5,"reject":"undervoltage"}',
        ):
            self.assertTrue(parse(bad)["errors"])

    def test_package_grid(self):
        grid = {
            "kind": "grid",
            "table": 1,
            "rows": [
                ["Name", "Pin No.", "Pin No."],
                [None, "SOIC", "PDIP"],
                ["V\nCC", "2", "1"],
                ["GND", "1", "2"],
            ],
        }
        self.assertEqual(package_pins(grid, {"soic2"}), "T1 SOIC2 · 1=GND · 2=VCC\n")
        for packages in [{"soic8"}, {"pdip", "soic"}, {"sot23"}]:
            self.assertFalse(package_pins(grid, packages))
        grid["rows"][3][1] = "2"
        self.assertFalse(package_pins(grid, {"soic2"}))

    def test_reports(self):
        for backend in ("qwen", "luna"):
            first = cache.read(EXAMPLES / f"circuits-v070-{backend}.json")
            latest = cache.read(EXAMPLES / f"circuits-{backend}.json")
            for report in (first, latest):
                self.assertEqual(len(report["calls"]), 24)
                self.assertEqual(score_report(report), report["summary"])
            for key, value in first["calls"].items():
                if key.endswith("/full"):
                    self.assertEqual(value, latest["calls"][key])
            for name, (codes, task) in CASES.items():
                case = latest["config"]["cases"][name]
                self.assertEqual((case["codes"], case["task"]), (codes, task))
                self.assertEqual(
                    case["input_sha256"]["full"],
                    first["config"]["cases"][name]["input_sha256"]["full"],
                )

    def test_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "results.json"
            client = Mock()
            data = {k: {"brief": "a", "full": "b"} for k in CASES}
            with (
                unittest.mock.patch("builtins.print"),
                unittest.mock.patch(
                    "evaluate_circuits.call",
                    side_effect=lambda *a, **kw: {"input_tokens": 1, "finish_reason": "stop"},
                ) as send,
            ):
                collect(client, "qwen", data, path)
                self.assertEqual(send.call_count, 24)
                collect(client, "qwen", data, path)
                data["timer5"]["brief"] = "changed"
                with self.assertRaises(ValueError):
                    collect(client, "qwen", data, path)
                self.assertEqual(send.call_count, 24)
