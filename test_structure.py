from types import SimpleNamespace
from unittest import TestCase

import httpx

from chipcontext.source import link, stream_manual
from chipcontext.structure import classify, pin_candidates, table_data, variant_match


class StructureTests(TestCase):
    def test_ratings(self):
        self.assertEqual(classify("Absolute Maximum Ratings"), "absolute_maximum")
        self.assertEqual(classify("建议运行条件"), "recommended_operating")
        self.assertEqual(classify("random heading"), "unspecified")

    def test_family(self):
        self.assertTrue(variant_match("CH340N", "CH340C/N/E"))
        self.assertFalse(variant_match("CH340N", "CH340C/E"))
        self.assertIsNone(variant_match("CH340N", "3 V"))
        self.assertIsNone(variant_match("CH340N", "CH340N2"))

    def test_incomplete_pinout(self):
        header = "订货型号\nSOP-2 demo TEST9\nSOP2\n引脚号\n1 A name"
        self.assertEqual(pin_candidates([header], 1), [])
        self.assertEqual(pin_candidates([header], 1, allow_partial=True)[0]["pins"][0]["name"], "A")
        self.assertEqual(pin_candidates([header + "\n1 B alias"], 1, allow_partial=True), [])
        self.assertEqual(pin_candidates([header + "\n1 B alias\n2 C name"], 1), [])
        pins = pin_candidates([header, "2 B name"], 1)[0]["pins"]
        self.assertEqual(pins[1]["page"], 2)

    def test_empty_not_zero(self):
        rows = [
            ["Parameter", "Min", "Typ", "Max", "Unit"],
            ["A", "", "5", "7", "V"],
            ["B", "0", "1 2", "", "V"],
        ]
        table = SimpleNamespace(extract=lambda: rows)
        item = table_data(table, "Recommended Operating Conditions")
        self.assertIsNone(item["candidates"][0]["values"]["min"])
        self.assertEqual(item["review_rows"], [3])

    def test_vertical_span(self):
        grid = [["名称", "最小值", "最大值", "单位"], ["A", "1", "2", "V"], [None, "3", "4", None]]
        row1 = SimpleNamespace(cells=[(0, 1, 1, 3), None, None, (3, 1, 4, 3)])
        row2 = SimpleNamespace(bbox=(0, 2, 4, 3))
        t = SimpleNamespace(extract=lambda: grid, rows=[None, row1, row2])
        data = table_data(t, "电气参数")
        self.assertEqual(data["candidates"][1]["unit_row"], 2)
        row1.cells[3] = (3, 1, 4, 2)
        self.assertEqual(table_data(t, "电气参数")["review_rows"], [3])

    def test_horizontal_span_keeps_empty_nominal_and_condition(self):
        rows = [
            ["Parameter", "Min", "Nom.", "Max", "Unit", "Conditions"],
            ["Supply", "2 5", None, None, "V", "TA = 25 °C"],
        ]
        words = [
            {"text": "2", "x0": 12, "x1": 18, "top": 12, "bottom": 18},
            {"text": "5", "x0": 32, "x1": 38, "top": 12, "bottom": 18},
        ]
        table = SimpleNamespace(
            extract=lambda: rows,
            page=SimpleNamespace(extract_words=lambda: words),
            rows=[
                SimpleNamespace(cells=[(x, 0, x + 10, 10) for x in range(0, 60, 10)]),
                SimpleNamespace(cells=[None, (10, 10, 40, 20), None, None, None, None]),
            ],
        )
        data = table_data(table, "Recommended Operating Conditions")
        self.assertEqual(data["rows"][1][1:4], ["2 5", None, None])
        row = data["candidates"][0]
        self.assertTrue(row["aligned_by_position"])
        self.assertEqual(row["conditions"], ["TA = 25 °C"])
        self.assertEqual(row["values"], {"min": "2", "nom": None, "max": "5", "unit": "V"})
        words[1]["x0"] = 29  # The word now crosses a column boundary.
        self.assertEqual(table_data(table, "")["review_rows"], [2])
        words[1].update(x0=32, text="6")
        self.assertEqual(table_data(table, "")["review_rows"], [2])

    def test_ti_link_and_redirect(self):
        html = '<a href="https://www.ti.com/cn/lit/gpn/sa555">NE555DR Datasheet (PDF)</a>'
        url, model = link(html, "C7593")
        self.assertEqual(model, "NE555DR")
        with self.assertRaises(ValueError):
            link(html.replace("www.ti.com", "www.ti.com.fake.org"), "C7593")
        transport = httpx.MockTransport(
            lambda req: httpx.Response(302, headers={"location": "https://example.org/a"})
        )
        with (
            httpx.Client(transport=transport) as client,
            self.assertRaises(ValueError),
            stream_manual(client, url),
        ):
            pass
