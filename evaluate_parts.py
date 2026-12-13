"""Offline development fixtures, independent of the template reviewer."""

import argparse
import json
from pathlib import Path

from chipcontext import cache, source
from chipcontext.part_review import review_part

# Probe package, pin count, supply pin, GND pin, limits and PDF pages.
FIXTURES = {
    "C10090": ("SOIC-14", 14, 14, 7, 2, 6, 3, 4),
    "C6820": ("SOIC-14", 14, 14, 7, 2, 6, 3, 4),
    "C61060": ("SOIC-16", 16, 16, 8, 2, 6, 3, 4),
    "C2862740": ("SOT-23-5", 5, 1, 2, 1.6, 6, 4, 5),
    "C29006": ("DBV", 5, 2, 4, 1.8, 5.25, 3, 4),
    "C7972": ("SOT-23-5", 5, 5, 2, 2.7, 5.5, 3, 5),
}
# These combinations give insufficient supply evidence. They must not silently pass.
PARTIAL = {
    "C5423": "SOIC-8",
    "C87469": "SOT-23-8",
    "C10092": "SOIC-16",
    "C179173": "SOIC-8",
    "C2040": "QFN-56",
    "C8734": "LQFP-48",
    "C6186": "SOT-223",
}
DATA = Path(__file__).with_name("examples") / "part-probes.json"


def probe(code, fixture):
    package, count, power, gnd, lo, hi, pin_page, voltage_page = fixture
    nets = [f"N{i}" for i in range(1, count + 1)]
    nets[power - 1] = "RAIL"
    nets[gnd - 1] = "RETURN"

    def test(pins, value):
        levels = {"RETURN": 0, "RAIL": value}
        conn = {"pins": pins, "voltages": {n: levels[n] for n in levels if n in pins}}
        return review_part(code, package, connections=conn)

    normal = test(nets, 3.3)
    v = normal["supply"]
    p = normal["pinout"]
    if (
        not v
        or not p
        or (v["min_v"], v["max_v"], p["page"], v["page"], len(p["pins"]))
        != (lo, hi, pin_page, voltage_page, count)
    ):
        raise ValueError(f"{code} 约束提取与固定样例不同")

    def verify(report, expected):
        actual = sorted(item["rule"] for item in report["issues"])
        if actual != sorted(expected) or (expected and report["status"] != "conflict"):
            raise ValueError(f"{code} 预期 {expected}，实际 {actual}")
        if not expected and not any(
            c["rule"] == "supply.range" and c["pin"] == power for c in report["checked"]
        ):
            raise ValueError(f"{code} 没有对正确的电源脚执行范围检查")

    verify(normal, [])
    for value in (lo, hi):
        verify(test(nets, value), [])
    for value in (lo - 0.1, hi + 0.1):
        verify(test(nets, value), ["supply.range"])
    swapped = nets.copy()
    swapped[power - 1], swapped[gnd - 1] = swapped[gnd - 1], swapped[power - 1]
    verify(test(swapped, 3.3), ["supply.range", "ground.reference"])
    short = nets.copy()
    short[power - 1] = "RETURN"
    verify(test(short, 3.3), ["power.short", "supply.range"])
    opened = nets.copy()
    opened[power - 1] = "NC"
    verify(test(opened, 3.3), ["power.open"])
    verify(test(nets + ["EXTRA"], 3.3), ["pin.count"])
    return normal


def evaluate(fetch=False):
    pinned = cache.read(DATA)
    results = {}
    for code in (*FIXTURES, *PARTIAL):
        doc = source.load(code)[0] if fetch else cache.cached(code)
        if not doc or [doc["model"], doc["sha256"]] != pinned[code]:
            raise ValueError(f"{code} 缓存缺失或版本不符")
        if code in FIXTURES:
            result = probe(code, FIXTURES[code])
        else:
            result = review_part(code, PARTIAL[code], connections={"supply_v": 3.3})
            if result["supply"] or result["status"] not in ("partial", "unverified"):
                raise ValueError(f"{code} 应保留人工核对")
        results[code] = {
            "model": doc["model"],
            "status": result["status"],
            "pending": result["pending"],
        }
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fetch", action="store_true", help="尝试获取缺失手册")
    args = parser.parse_args()
    print(json.dumps(evaluate(args.fetch), indent=2))
