import unittest
from unittest.mock import patch
import chipcontext as cc
from chipcontext.source import link

DOC = {
    "sha256": "0" * 64,
    "model": "CH340N",
    "pages": ["CH340G 引脚", "CH340N 引脚说明 封装", "电源 电压"],
}


@patch("chipcontext.context.load", return_value=(DOC, True))
class Evidence(unittest.TestCase):
    def test_rank(self, mock):
        result = cc.context("C2977777")
        self.assertEqual(result["results"][0]["page"], 2)
        self.assertEqual(result["model_pages"], [2])

    def test_wrong_variant(self, mock):
        with self.assertRaises(ValueError):
            cc.context("C2977777", expected_model="CH340G")

    def test_missing(self, mock):
        self.assertEqual(cc.context("C2977777", "custom", "XYZ")["status"], "no_text_match")

    @patch.object(cc, "BOARD", "examples/board.json")
    def test_board(self, mock):
        self.assertEqual(cc.project_context("U1")["part"]["model"], "CH340N")
        with self.assertRaises(ValueError):
            cc.project_context("U2")
        self.assertEqual(mock.call_count, 1)

    def test_source(self, mock):
        html = '<a href="https://jlc-prod-smt.oss-eu-central-1.aliyuncs.com/smtDataManualFile/1-C123.pdf?a=1&amp;b=2">ABC Datasheet (PDF)</a>'
        self.assertTrue(link(html, "C123")[0].endswith("a=1&b=2"))
        with self.assertRaises(ValueError):
            link(html, "C124")
        with self.assertRaises(ValueError):
            link(html.replace("aliyuncs.com", "example.org"), "C123")
