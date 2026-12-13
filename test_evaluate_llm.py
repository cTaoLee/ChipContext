import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from evaluate_expanded import coverage, reuse_full
from evaluate_llm import SUITE, norm, run, summarize


class ExpandedTests(unittest.TestCase):
    def test_control_and_retrieval_reports(self):
        root = Path(__file__).parent / "examples"
        for model in ("luna", "qwen"):
            report = json.loads((root / f"retrieval-{model}.json").read_bytes())
            source = root / f"expanded-{model}.json"
            baseline = json.loads(source.read_bytes())
            for old, row in zip(baseline["rows"], report["rows"], strict=True):
                self.assertEqual(old["full"], row["full"])
                for mode in ("brief", "full"):
                    (call,) = row[mode]["calls"]
                    self.assertEqual(
                        call["correct"],
                        call["finish_reason"] == "stop"
                        and norm(call["answer"]) in {norm(g) for g in row["gold"]},
                    )
            self.assertEqual(summarize(report), report["summary"])
            self.assertEqual(
                coverage([(row, None) for row in report["rows"]]),
                {"annotated_page": 150, "first_page": 135, "quote_present": 147},
            )
            reuse_full(report, source)
            report["rows"][0]["full"]["input_sha256"] = "wrong"
            with self.assertRaisesRegex(ValueError, "原文不同"):
                reuse_full(report, source)
            report["route"] = "different"
            with self.assertRaisesRegex(ValueError, "route"):
                reuse_full(report, source)


class LunaTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(__file__).parent / "examples/evaluation-luna.json"
        self.report = json.loads(self.path.read_bytes())

    def test_results_recompute(self):
        self.assertEqual(summarize(self.report), self.report["summary"])
        cases = [(code, *item) for code, (_, questions) in SUITE.items() for item in questions]
        for row, case in zip(self.report["rows"], cases, strict=True):
            self.assertEqual((row["code"], row["page"], row["question"], row["gold"]), case)
            for mode in ("brief", "full"):
                for call in row[mode]["calls"]:
                    self.assertEqual(
                        call["correct"], norm(call["answer"]) in {norm(g) for g in row["gold"]}
                    )

    def test_resume_refuses_changed_inputs_before_sending(self):
        tasks = [
            (
                row["code"],
                row["page"],
                row["question"],
                row["gold"],
                {"full": ("changed", 0), "brief": ("changed", 0)},
            )
            for row in self.report["rows"]
        ]
        client = Mock()
        with self.assertRaisesRegex(ValueError, "资料变化"):
            run(client, tasks, self.path, self.report["repeats"])
        client.post.assert_not_called()

    def test_incomplete_round_not_scored(self):
        self.report["rows"][0]["full"]["calls"].pop()
        with self.assertRaises(ValueError):
            summarize(self.report)
