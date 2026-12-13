import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from chipcontext import cache, project
from chipcontext.context import context


def record(ref="U1", value="DEMO123", code="", package="Lib:MSOP-8_3x3mm", net="NET1"):
    return {
        "props": {
            "Designator": ref,
            "Value": value,
            "Supplier Part": code,
            "Origin Footprint": package,
        },
        "pinInfoMap": {"1": {"net": net}},
    }


def board(*records, uid="demo"):
    return {"projectId": uid, "components": {str(i): r for i, r in enumerate(records)}}


class ProjectTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.object(cache, "ROOT", self.root))
        self.live = self.enterContext(patch.object(project, "live", return_value=board(record())))
        self.cli = self.enterContext(
            patch.object(
                project,
                "cli",
                return_value=[[{"model": "DEMO123", "package": "MSOP-8_L3", "code": "C1"}]],
            )
        )
        self.monitor = project.Monitor(session="abc")

    def test_match_and_cache(self):
        row = self.monitor.sync()["parts"][0]
        self.assertEqual((row["match"], row["code"], row["status"]), ("library", "C1", "missing"))
        self.assertNotIn("NET1", str(row))
        self.assertNotIn("NET1", str(self.cli.call_args))
        self.monitor.sync()
        self.cli.assert_called_once()

    def test_pin_count(self):
        item = record(package="SOT-23")
        item["pinInfoMap"] = {str(i): {} for i in range(3)}
        self.live.return_value = board(item)
        self.cli.return_value[0][0]["package"] = "SOT-23-3_FOO"
        self.assertEqual(self.monitor.sync()["parts"][0]["code"], "C1")

    def test_ambiguous(self):
        self.cli.return_value[0].append({"model": "DEMO123", "package": "MSOP-8", "code": "C2"})
        with patch.object(project, "load") as load:
            report = self.monitor.sync(True)
            self.assertEqual(report["parts"][0]["status"], "ambiguous")
            load.assert_not_called()

    def test_variant_and_package(self):
        item = project.parts(board(record()))[0]
        self.assertEqual(
            project.match(item, [{"code": "C1", "package": "MSOP-8", "model": "DEMO123TR"}]),
            (None, "unmatched"),
        )
        self.assertEqual(
            project.match(item, [{"code": "C1", "package": "SOP-8", "model": "DEMO123"}]),
            (None, "package_review"),
        )

    def test_same_code_different_models(self):
        self.live.return_value = board(record(code="C1"), record("U2", "DEMO124", "C1"))
        with patch.object(project, "load") as load:
            rows = self.monitor.sync(True)["parts"]
            self.assertTrue(all(i["status"] == "model_conflict" for i in rows))
            load.assert_not_called()

    def test_prefetch_is_opt_in_and_deduplicates(self):
        self.live.return_value = board(
            record(code="C1"), record("U2", code="C1"), record("R1", "10K")
        )
        with patch.object(project, "load", return_value=({"model": "DEMO123"}, False)) as load:
            self.monitor.sync()
            load.assert_not_called()
            self.assertEqual(self.monitor.sync(True)["ready"], 2)
            load.assert_called_once_with("C1")

    def test_offline_replacement_and_wiring(self):
        path = self.root / "demo.json"
        watch = project.Monitor(board=path)
        path.write_text(json.dumps(board(record(), record("U2"), record("R1", "10K"))))
        watch.sync()
        path.write_text(
            json.dumps(
                board(record(value="REPLACED1"), record("U3"), record("R1", "10K", net="NET2"))
            )
        )
        self.assertEqual(
            watch.sync()["changes"], {"added": ["U3"], "removed": ["U2"], "changed": ["R1", "U1"]}
        )
        self.cli.assert_not_called()

    def test_project_changed(self):
        self.monitor.sync()
        self.live.return_value = board(record(), uid="different")
        with self.assertRaisesRegex(ValueError, "切换"):
            self.monitor.sync()

    def test_invalid_ref(self):
        self.live.return_value = board(record(), record())
        with self.assertRaises(ValueError):
            project.select_part(self.monitor.sync(), "U1")

    def test_damaged_text_prefers_ocr(self):
        info = {"model": "TEST", "pages": ["\ufffd" * 50], "sha256": "e" * 64}
        cache.save(self.root / "ocr" / info["sha256"] / "1.json", {"text": "引脚表"})
        with patch("chipcontext.context.load", return_value=(info, True)):
            out = context("C1")
            self.assertEqual(out["suspect_text_pages"], [1])
            self.assertNotIn("\ufffd", out["results"][0]["excerpt"])
