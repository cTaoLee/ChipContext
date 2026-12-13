"""Deterministic checks for the constrained circuit tasks. No model as judge."""

import argparse
import json
import math
import re
from collections import Counter
from pathlib import Path
from statistics import median

# CH340 manual (I) pp. 2-3; MCP1700 DS20001826C pp. 10, 12-13.
UART = ["USB_DP", "USB_DM", "GND", "NC", "5V", "MCU_RX", "MCU_TX", "V3_LOCAL"]
# TI ZHCSMS9K pp. 3, 4, 13, 19.
TIMER = ["GND", "TIM", "OUT", "VCC", "CTRL", "TIM", "DIS", "VCC"]
E24 = {
    n * factor
    for factor in (100, 1000)
    for n in (
        10,
        11,
        12,
        13,
        15,
        16,
        18,
        20,
        22,
        24,
        27,
        30,
        33,
        36,
        39,
        43,
        47,
        51,
        56,
        62,
        68,
        75,
        82,
        91,
    )
} | {100000}


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate key")
    return dict(pairs)


def number(v):
    return type(v) in (int, float) and 0 < v <= 1e9 and math.isfinite(v)


def inspect_netlist(name, data):
    if not isinstance(data, dict):
        return ["format"], {}
    if name == "timer33":
        return ([] if data == {"reject": "undervoltage", "min_v": 4.5} else ["supply.reject"]), {}
    if "reject" in data:
        return ["rejected"], {}
    if (
        set(data) != {"pins", "parts"}
        or not isinstance(data["pins"], dict)
        or not isinstance(data["parts"], list)
    ):
        return ["format"], {}
    supply = {"U1": {3, 5, 8}}
    pins = {"U1": UART.copy()}
    caps = [("5V", 100), ("V3_LOCAL", 100)]
    if name == "uart33":
        pins["U1"][4] = pins["U1"][7] = "3V3"
        pins["U2"] = ["GND", "3V3", "5V"]
        supply["U2"] = {1, 2, 3}
        caps = [("3V3", 100)]
    elif name == "timer5":
        pins = {"U1": TIMER}
        supply = {"U1": {1, 4, 8}}
        caps = [("CTRL", 10), ("TIM", 10), ("VCC", 100)]
    elif name != "uart5":
        raise ValueError(name)
    errors = []
    if set(data["pins"]) != set(pins):
        errors.append("pins.devices")
    for ref, expected in pins.items():
        nets = data["pins"].get(ref)
        if not isinstance(nets, list) or len(nets) != len(expected):
            errors.append(f"pins.{ref}.length")
            continue
        for i, (net, target) in enumerate(zip(nets, expected, strict=True), 1):
            if net != target:
                kind = "supply" if i in supply[ref] else "pins"
                errors.append(f"{kind}.{ref}.{i}")
    parts = Counter()
    for item in data["parts"]:
        if not isinstance(item, list) or len(item) != 4:
            return errors + ["format.parts"], {}
        kind, value, a, b = item
        if (
            kind not in ("R", "C")
            or not number(value)
            or not isinstance(a, str)
            or not isinstance(b, str)
            or a == b
        ):
            return errors + ["format.parts"], {}
        parts[kind, value, frozenset((a, b))] += 1

    def take(kind, a, b, allowed):
        for v in sorted(allowed):
            k = (kind, v, frozenset((a, b)))
            if parts[k]:
                parts[k] -= 1
                return v
        errors.append(f"parts.{kind}.{a}.{b}")
        return None

    for net, value in caps:
        take("C", net, "GND", [value])
    if name == "uart33":
        for net in ("5V", "3V3"):
            take("C", net, "GND", [1000, 2200, 4700])
    metrics = {}
    if name == "timer5":
        ra = take("R", "VCC", "DIS", E24)
        rb = take("R", "DIS", "TIM", E24)
        if ra and rb and "parts.C.TIM.GND" not in errors:
            hz = 1.44 / ((ra + 2 * rb) * 10e-9)
            high = (ra + rb) / (ra + 2 * rb)
            metrics = {"hz": round(hz, 2), "high_percent": round(high * 100, 2)}
            if not 950 <= hz <= 1050:
                errors.append("timing.frequency")
            if not 0.58 <= high <= 0.62:
                errors.append("timing.duty")
    if parts.total():
        errors.append("parts.extra")
    return errors, metrics


def check(name, call):
    if call["finish_reason"] != "stop":
        return {"errors": ["format.truncated"]}
    answer = call["answer"].strip()
    fenced = re.fullmatch(r"```(?:json)?\s*\n(.*)\n```", answer, re.DOTALL | re.IGNORECASE)
    try:
        data = json.loads(fenced[1] if fenced else answer, object_pairs_hook=unique)
    except (ValueError, RecursionError):
        return {"errors": ["format.json"]}
    errors, metrics = inspect_netlist(name, data)
    return {"errors": errors, "fenced": bool(fenced), **metrics}


def score_report(report):
    cfg = report["config"]
    keys = [(name, i) for name in cfg["cases"] for i in range(1, cfg["rounds"] + 1)]
    result = {}
    for mode in ("full", "brief"):
        counts = Counter()
        calls = []
        failures = Counter()
        strict = 0
        for name, i in keys:
            entry = report["calls"][f"{name}/{i}/{mode}"]
            calls.append(entry)
            checked = check(name, entry)
            errors = checked["errors"]
            strict += int(not errors and not checked["fenced"])
            failures.update({s.split(".")[0] for s in errors})
            counts[name] += int(not errors)
        result[mode] = {
            "passed": counts.total(),
            "strict_json_passed": strict,
            "cases": dict(counts),
            "failures": dict(sorted(failures.items())),
            "input_tokens": sum(c["input_tokens"] for c in calls),
            "output_tokens": sum(c["output_tokens"] for c in calls),
            "cached_tokens": sum(c["cached_tokens"] for c in calls),
            "cost_usd": round(sum(c["cost_usd"] for c in calls), 9)
            if all(c["cost_usd"] is not None for c in calls)
            else None,
            "api_ms_median": round(median(c["api_ms"] for c in calls), 2),
        }
    result["input_saved_percent"] = round(
        100 * (1 - result["brief"]["input_tokens"] / result["full"]["input_tokens"]), 2
    )
    return result


def main():
    parser = argparse.ArgumentParser(description="检查固定设计任务的网表，或离线复核整份评测报告")
    parser.add_argument("file", type=Path)
    parser.add_argument("--case", choices=("uart5", "uart33", "timer5", "timer33"))
    args = parser.parse_args()
    raw = args.file.read_text(encoding="utf-8-sig")
    if args.case:
        result = check(args.case, {"answer": raw, "finish_reason": "stop"})
        print(json.dumps(result, ensure_ascii=False))
        return int(bool(result["errors"]))
    report = json.loads(raw, object_pairs_hook=unique)
    for key, entry in sorted(report["calls"].items()):
        print(key, check(key.split("/")[0], entry))
    summary = score_report(report)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if summary != report["summary"]:
        raise ValueError("逐项复算结果与报告汇总不同")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
