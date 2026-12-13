import json
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from chipcontext import cache
from chipcontext.brief import build, stages
from chipcontext.connect import CLIENTS, config, install
from chipcontext.retrieval import Query, grid_lines
from chipcontext.ui import action
from evaluate import norm


class BriefTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(cache, "ROOT", self.root))
        self.enterContext(patch("chipcontext.source.fetch", side_effect=AssertionError("network")))
        self.doc = {
            "model": "ABC123",
            "indexed": "date",
            "source": "local",
            "sha256": "2" * 64,
            "pages": [
                "Pin functions\npinout\n1 GND",
                "Recommended operating conditions\nsupply voltage 3.3 V",
                "典型应用电路",
                "PCB 布局布线",
            ],
        }
        cache.pdf_path(self.doc).write_bytes(b"%PDF-fixture")
        cache.save(self.root / "C12345.json", self.doc)
        self.item = {
            "code": "C12345",
            "ref": "U1",
            "chip": True,
            "status": "ready",
            "model": "ABC123",
            "package": "SOP-8",
        }
        self.snapshot = Mock(
            return_value={
                "changes": {"changed": ["U1"], "added": []},
                "parts": [self.item, {**self.item, "ref": "U2", "status": "unresolved"}],
            }
        )

    def test_routes(self):
        self.assertEqual(stages("U1 电源和 PCB 走线"), ["power", "layout"])
        self.assertEqual(stages("pinout and reference circuit"), ["pinout", "application"])
        result = build("C12345 核对引脚和供电", snapshot=self.snapshot)
        self.snapshot.assert_not_called()
        self.assertIn("GND", result)
        self.assertIn("3.3 V", result)
        self.assertIn("p.2", result)
        self.assertNotIn("布局布线", result)
        self.assertIn("ABC123", build("abc123的典型应用"))
        self.assertIn("未命中", build("nothinghere", ["ABC123"]))

    def test_project(self):
        self.assertIn("U1 ABC123 SOP-8", build("检查引脚", snapshot=self.snapshot))
        self.snapshot.assert_called_once()
        self.assertIn("p.4", build("u1布局", snapshot=self.snapshot))
        with self.assertRaises(ValueError):
            build("U2供电", snapshot=self.snapshot)
        with self.assertRaises(ValueError):
            build("XYZ987供电", snapshot=self.snapshot)
        self.item["model"] = "OTHER"
        with self.assertRaises(ValueError):
            build("U1供电", snapshot=self.snapshot)

    def test_bilingual_ranking_and_fallback(self):
        self.doc["pages"] = [
            "Typical Application\nGain settings",
            "Typical Application\nInverting Amplifier\nFeedback resistor RF = 20 kΩ",
        ]
        cache.save(self.root / "C12345.json", self.doc)
        result = build("典型应用中反相放大器的反馈电阻是多少", ["C12345"], max_chars=800)
        self.assertIn("application · p.2", result)
        self.assertIn("20 kΩ", result)
        self.doc["pages"] = [
            f"Electrical characteristics\nSupply voltage, mode {i}\n" + "limits\n" * 250
            for i in range(5)
        ]
        cache.save(self.root / "C12345.json", self.doc)
        with patch("chipcontext.retrieval.page_data", side_effect=ValueError("broken table")):
            large = build("Supply voltage", ["C12345"])
            small = build("Supply voltage", ["C12345"], max_chars=800)
        self.assertIn("已补充候选原文", large)
        self.assertEqual(large.count("### power"), 4)
        self.assertLessEqual(len(large), 3600)
        self.assertEqual(small.count("### power"), 1)
        self.assertLessEqual(len(small), 800)

    def test_partial_pin_row_requires_exact_package(self):
        self.doc["pages"] = [
            (
                "订货型号\nSOP-8 demo ABC123\nSSOP-12 demo ABC123A\n"
                "SSOP12 引脚号\nSOP8 引脚号\n9 3 UD+ data\n8 4 UD- data"
            )
        ]
        cache.save(self.root / "C12345.json", self.doc)
        for symbol, pin in [("UD+", 3), ("UD-", 4)]:
            result = build(f"SOP-8 中 {symbol} 是几号脚", ["C12345"])
            self.assertIn(f"封装列 · ABC123 SOP-8 | {symbol} = pin {pin}", result)
        self.assertNotIn("封装列", build("SSOP-12 中 UD+ 是几号脚", ["C12345"]))

    def test_design_keeps_calculation_and_bypass_evidence(self):
        self.doc["pages"] = [
            "主要特点 设计 非稳态 典型应用",
            "引脚功能\n1 GND\n2 VCC",
            "非稳态工作模式\n计算公式\nf = 1 / T",
            "建议运行条件\n电源电压 3 V",
            "电源旁路电容 100 nF",
        ]
        cache.save(self.root / "C12345.json", self.doc)
        result = build("设计非稳态电路，核对引脚、建议运行条件及电源旁路", ["C12345"])
        self.assertIn("f = 1 / T", result)
        self.assertIn("100 nF", result)
        self.assertIn("1 GND", result)
        self.assertIn("电源电压 3 V", result)

    def test_pin_number_only_in_target_device_column(self):
        table = {
            "kind": "grid",
            "caption": "Pin Functions",
            "rows": [
                ["ABC123 PDIP", "ABC124 PDIP", "Symbol"],
                ["2", "1", "VDD"],
                ["1", "3", "VSS"],
            ],
        }
        query = Query("ABC123 PDIP pin 1", "ABC123", [])
        lines = list(grid_lines(table, "ABC123", query))
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0][2], "ABC123 PDIP=1 | Symbol=VSS")

    def test_duplicate_and_budget(self):
        cache.save(self.root / "C12346.json", self.doc)
        with self.assertRaisesRegex(ValueError, "多个文档"):
            build("ABC123 电压")
        with self.assertRaises(ValueError):
            build("电压", ["C12345"] * 5)
        self.doc["pages"] = ["supply voltage\n" * 600]
        cache.save(self.root / "C12345.json", self.doc)
        result = build("power", ["C12345", "C12346"], max_chars=1000)
        self.assertLessEqual(len(result), 1000)
        self.assertIn("C12346", result)
        self.assertIn("…", result)

    def test_ocr_and_ui(self):
        self.doc["pages"] = ["(cid:1)" * 10]
        cache.save(self.root / "C12345.json", self.doc)
        cache.save(self.root / "ocr" / self.doc["sha256"] / "1.json", {"text": "引脚功能 1 GND"})
        with patch("chipcontext.retrieval.page_data") as tables:
            result = action("brief", "C12345", {"task": "引脚"})["text"]
            tables.assert_not_called()
        self.assertIn("p.1 · OCR", result)
        self.assertNotIn("cid:", result)
        self.assertIn("GND", result)
        self.assertIn(
            "--session", action("connect", "", {"client": "cursor", "live": True})["content"]
        )

    def test_scoring(self):
        self.assertEqual(norm(" 145 ℃."), norm("145°C"))
        self.assertNotEqual(norm("2uA"), norm("less than 2uA"))
        self.assertNotEqual(norm("1.3"), norm("1.3 V"))


class ConnectTests(unittest.TestCase):
    def setUp(self):
        # Windows runners may expose TEMP through an 8.3 alias such as RUNNER~1.
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_launchers(self):
        for client, (file, group) in CLIENTS.items():
            with self.subTest(client=client):
                preview = config(client, session="auto")
                path = install(self.root, client, preview)
                self.assertEqual(path, self.root / file)
                before = path.read_bytes()
                data = (tomllib.loads if client == "codex" else json.loads)(before.decode())
                entry = (data[group]["servers"] if client == "opencode" else data[group])[
                    "chipcontext"
                ]
                command = (
                    entry["command"] if client == "opencode" else [entry["command"], *entry["args"]]
                )
                self.assertEqual(
                    command,
                    [sys.executable, "-P", "-m", "chipcontext", "serve", "--session", "auto"],
                )
                install(self.root, client, preview)
                with self.assertRaises(ValueError):
                    install(self.root, client, config(client))
                self.assertEqual(path.read_bytes(), before)

    def test_merge(self):
        path = self.root / ".mcp.json"
        path.write_text('{"mcpServers":{"existing":{}},"x":true}')
        install(self.root, "claude", config("claude"))
        obj = json.loads(path.read_text(encoding="utf8"))
        self.assertIn("existing", obj["mcpServers"])
        self.assertTrue(obj["x"])
        for invalid in ['{"x":1,"x":2}', "{ //note\n}", "[]"]:
            path.write_text(invalid)
            with self.assertRaises((ValueError, TypeError)):
                install(self.root, "claude", config("claude"))
            self.assertEqual(path.read_text(), invalid)

    def test_toml(self):
        path = self.root / ".codex/config.toml"
        path.parent.mkdir()
        path.write_text("# keep\n[other]\nvalue=7\n")
        board = self.root / "带 空格.json"
        board.write_text("{}")
        install(self.root, "codex", config("codex", board=board))
        text = path.read_text(encoding="utf8")
        self.assertIn("# keep", text)
        self.assertEqual(tomllib.loads(text)["mcp_servers"]["chipcontext"]["args"][-1], str(board))
