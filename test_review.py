import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from chipcontext import cache
from chipcontext.review import review_netlist
from chipcontext.review_sources import ANCHORS, MANUALS, evidence
from chipcontext.ui import action
from circuit_checks import inspect_netlist
from evaluate_repair import BASELINES, baseline, summarize

EXAMPLES = Path(__file__).with_name("examples")


class SourceTests(TestCase):
    def test_cli_legacy_pipe(self):
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run(
                [sys.executable, "-m", "chipcontext", "review", "-", "--profile", "timer5"],
                input=b'{"pins":{},"parts":[]}',
                env={**os.environ, "CHIPCONTEXT_CACHE": folder, "PYTHONIOENCODING": "gbk"},
                capture_output=True,
                check=False,
            )
            self.assertEqual(result.returncode, 3, result.stderr)
            self.assertEqual(json.loads(result.stdout)["status"], "unverified")

    def test_pdf_and_index_provenance(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(cache, "ROOT", Path(folder)):
            data = b"%PDF-mock"
            sha = cache.digest(data)
            code = "C7593"
            pages = ["", "", "", "5.3 建议运行条件\nNA555、NE555、SA555 4.5 16"]
            doc = {
                "model": "NE555DR",
                "sha256": sha,
                "source": "local",
                "indexed": "today",
                "pages": pages,
            }
            cache.save(Path(folder) / (code + ".json"), doc)
            path = cache.pdf_path(doc)
            path.write_bytes(data)
            self.assertEqual(evidence([code], {"range"})[0][code]["status"], "version_mismatch")
            with (
                patch.dict(MANUALS, {code: ("NE555DR", sha)}),
                patch("chipcontext.source.index", return_value=doc),
            ):
                result = review_netlist("timer33", {})
                self.assertEqual(result["status"], "rejected_supply")
                self.assertIn("4.5", result["evidence"]["range"]["lines"][1])
                cache.save(Path(folder) / (code + ".json"), {**doc, "pages": ["fake"]})
                self.assertEqual(evidence([code], {"range"})[0][code]["status"], "index_mismatch")
                path.write_bytes(b"%PDF-other")
                docs, quotes = evidence([code], {"range"})
                self.assertEqual(docs[code]["status"], "version_mismatch")
                self.assertFalse(quotes)

    def test_no_manual_no_proposal(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(cache, "ROOT", Path(folder)),
            patch("chipcontext.source.fetch") as remote,
        ):
            net = cache.read(EXAMPLES / "uart5.json")
            net["parts"].pop()
            result = review_netlist("uart5", net)
            self.assertEqual(result["status"], "unverified")
            self.assertIsNone(result["proposal"])
            remote.assert_not_called()


class ReviewTests(TestCase):
    def setUp(self):
        def verified(codes, requested):
            self.assertTrue(set(requested) <= ANCHORS.keys())
            self.assertTrue(all(ANCHORS[k][0] in codes for k in requested))
            return {c: {"status": "verified"} for c in codes}, {}

        self.enterContext(patch("chipcontext.review.evidence", side_effect=verified))

    def test_four_examples_and_profiles(self):
        for name in ("uart5", "uart33", "timer5", "timer33"):
            r = action(
                "review", "", {"profile": name, "netlist": cache.read(EXAMPLES / (name + ".json"))}
            )
            self.assertEqual(r["status"], "rejected_supply" if name == "timer33" else "passed")
            self.assertIsNone(r["proposal"])
        with self.assertRaises(ValueError):
            review_netlist("uart5", {}, 1000)
        with self.assertRaises(ValueError):
            review_netlist("unrelated", {})

    def test_preserve_valid_components_and_input(self):
        net = cache.read(EXAMPLES / "uart33.json")
        net["pins"]["U1"][0:2] = ["USB_DM", "USB_DP"]
        net["parts"][2] = ["C", 4700, "GND", "3V3"]
        original = json.dumps(net)
        proposal = review_netlist("uart33", net)["proposal"]
        self.assertEqual(len(proposal["changes"]), 2)
        self.assertEqual(proposal["netlist"]["parts"], net["parts"])
        self.assertEqual(json.dumps(net), original)
        self.assertEqual(review_netlist("uart33", proposal["netlist"])["status"], "passed")

    def test_no_unfamiliar_deletions(self):
        for extra in [
            ["C", 100, "VDD", "GND"],
            ["R", 120, "USB_DM", "USB_DP"],
            ["C", 100, "5V", "GND"],
        ]:
            net = cache.read(EXAMPLES / "uart5.json")
            net["parts"].append(extra)
            self.assertIsNone(review_netlist("uart5", net)["proposal"])
        net["pins"]["U1"][0] = "unknown"
        net["parts"].pop()
        self.assertIsNone(review_netlist("uart5", net)["proposal"])

    def test_timer_goals(self):
        net = cache.read(EXAMPLES / "timer5.json")
        candidate = review_netlist("timer5", net, 2000, 60)["proposal"]
        self.assertTrue(1900 <= candidate["metrics"]["hz"] <= 2100)
        self.assertEqual(
            review_netlist("timer5", candidate["netlist"], 2000, 60)["status"], "passed"
        )
        impossible = review_netlist("timer5", net, 1000, 20)
        self.assertIn("timing.no_solution", [i["rule"] for i in impossible["issues"]])
        self.assertIsNone(impossible["proposal"])
        for v in (-1, float("nan"), True, 0, 100001):
            with self.assertRaises(ValueError):
                review_netlist("timer5", net, v)

    def test_input_errors(self):
        for raw in (
            '{"pins":{},"pins":{},"parts":[]}',
            "null",
            "[]",
            "x" * 16385,
            "{",
            "NaN",
            {"pins": {"U1": []}, "parts": [["C", True, "A", "GND"]]},
            {"pins": {}, "parts": [[]]},
        ):
            result = review_netlist("uart5", raw)
            self.assertEqual(result["status"], "changes_required")
            self.assertIsNone(result["proposal"])

    def test_saved_answers_and_rechecked_proposals(self):
        for b in BASELINES:
            report = cache.read(EXAMPLES / f"repair-{b}.json")
            self.assertEqual(report["summary"], summarize(report))
            self.assertEqual(len(report["calls"]), 16)
            for key in report["config"]["hashes"]:
                name = key.split("/")[0]
                raw = baseline(b)["calls"][key + "/brief"]["answer"]
                proposal = review_netlist(name, raw)["proposal"]
                self.assertTrue(proposal["requires_review"])
                self.assertFalse(inspect_netlist(name, proposal["netlist"])[0])
