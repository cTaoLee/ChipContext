"""Read-only supply review of a single JLCEDA snapshot."""

import json
import re
from collections import Counter
from functools import cache

from .constraints import norm, verified_doc
from .part_review import audit, review_part, role
from .review import unique
from .structure import page_data

REASONS = {
    "duplicate_ref": "位号重复，无法唯一定位。",
    "model_conflict": "型号与料号或缓存不一致。",
    "package_review": "器件库封装不匹配。",
    "ambiguous": "器件库有多个候选。",
    "missing": "未缓存手册，可获取缺失手册后重试。",
    "download_failed": "获取手册失败，请核实料号或手动导入。",
    "unmatched": "器件库未找到精确匹配。",
    "unresolved": "缺少可确认的型号或立创编号。",
}


def declarations(raw):
    if isinstance(raw, str):
        raw = json.loads(raw, object_pairs_hook=unique)
    if raw is None:
        return {}
    if not isinstance(raw, dict) or any(
        not isinstance(k, str)
        or not k.strip()
        or k.strip() != k
        or type(v) not in (float, int)
        or not -1e6 < v < 1e6
        for k, v in raw.items()
    ):
        raise ValueError("请提供网络名到有限电压数值的 JSON 对象，单位 V")
    return raw


def wiring(pins):
    if not 1 <= len(pins) <= 128 or set(pins) != {str(i + 1) for i in range(len(pins))}:
        raise ValueError("缺少 pinInfoMap 或脚号不是从 1 连续编号的 1–128 脚。")
    nets = []
    for i in range(1, len(pins) + 1):
        key = str(i)
        pin = pins[key]
        if not isinstance(pin, dict) or not isinstance(pin.get("props", {}), dict):
            raise TypeError(f"{i} 脚记录格式异常。")
        for number in (
            pin.get("number", key),
            pin.get("props", {}).get("Pin Number", key),
        ):
            if str(number) != key:
                raise ValueError(f"{i} 脚编号字段冲突。")
        net = pin.get("net")
        if pin.get("netAmbiguous") or not isinstance(net, str) or net.strip() != net:
            net = None
        nets.append(net)
    return nets


def manual_tables(doc):
    """Locate conditional tables for inspection only. Never feed them into audit."""
    found = []
    pages = [
        i
        for i, text in enumerate(doc["pages"], 1)
        if re.search(r"powerpins|recommendedpowercharacteristics|operatingranges", norm(text))
    ]
    for page in pages[:20]:
        for table in page_data(doc, page)[0]["tables"]:
            title = norm(table["caption"].strip().split("\n")[-1])
            if not re.fullmatch(
                r"(?:table)?[0-9.-]*(?:powerpins|recommendedpowercharacteristics|operatingranges)",
                title,
            ):
                continue
            item = {"page": page, "table": table["table"], "title": title, "pins": []}
            rows = table["rows"]
            if (
                title.endswith("powerpins")
                and len(rows) > 2
                and [[norm(cell) for cell in row[:2]] for row in rows[:2]]
                == [["pin", "pin"], ["no.", "name"]]
            ):
                for line, row in enumerate(rows[2:], 3):
                    if len(row) >= 2 and re.fullmatch(r"[1-9][0-9]{0,2}", row[0] or "") and row[1]:
                        item["pins"].append({"pin": int(row[0]), "name": row[1], "row": line})
            found.append(item)
    return found


def evidence_for(code, package, model):
    evidence = review_part(code, package, model)
    if not evidence["pinout"] or not evidence["supply"]:
        try:
            doc = verified_doc(code, model)
            if doc["sha256"] == evidence["sha256"]:
                evidence["manual_tables"] = manual_tables(doc)
        except Exception:  # noqa: BLE001 - optional page hints must not suppress primary evidence
            evidence["manual_tables"] = []
    return evidence


def check(part, volts, extract):
    result = {k: part[k] for k in ("ref", "code", "model", "package", "pin_count")}
    pending = []
    rails = []
    result.update(
        status="unverified",
        document=part["status"],
        match=part.get("match"),
        pending=pending,
        issues=[],
        checked=[],
        power_pins=rails,
    )
    if part["status"] != "ready":
        pending.append(REASONS[part["status"]])
        return result
    package = part["package"].split(":")[-1].split("_")[0].strip()
    if not re.fullmatch(r"[A-Za-z0-9 -]{1,36}", package) or re.fullmatch(
        r"[a-fA-F0-9]{16,}", package
    ):
        pending.append("缺少可识别的封装名，请核对 FootprintName。")
        return result
    try:
        evidence = extract(part["code"], package, part["model"])
    except Exception:  # noqa: BLE001 - isolate damaged PDFs without exposing private paths
        pending.append("手册校验或表格提取失败，请检查缓存和 PDF。")
        return result
    mapping = evidence["pinout"]
    supply = evidence["supply"]
    result.update(sha256=evidence["sha256"], supply=supply, package_used=package)
    pending.extend(evidence["pending"])
    tables = evidence.get("manual_tables", [])
    result["manual_tables"] = tables
    for table in tables:
        pending.append(f"请核对第 {table['page']} 页表 {table['table']} 的封装、工作条件和脚注。")
    if mapping:
        result["pin_page"] = mapping["page"]
    try:
        nets = wiring(part["_pins"])
    except (TypeError, ValueError) as exc:
        pending.append(str(exc))
        return result
    if not mapping:
        for table in tables:
            for pin in table["pins"]:
                number = pin["pin"]
                if number <= len(nets):
                    net = nets[number - 1]
                    rails.append(
                        {
                            **pin,
                            "page": table["page"],
                            "net": net,
                            "symbol": part["_pins"][str(number)].get("name"),
                            "voltage_v": volts.get(net),
                            "manual_only": True,
                        }
                    )
        if rails:
            pending.append(
                "仅按电源表脚号列出候选网络，名称可能含脚注。请核对多电源域、输入输出方向和裸露焊盘。"
            )
        return result
    if len(nets) == len(mapping["pins"]):
        for pin in mapping["pins"]:
            if not role(pin):
                continue
            number = pin["pin"]
            net = nets[number - 1]
            label = part["_pins"][str(number)].get("name")
            if isinstance(label, str) and label.strip() and norm(label) != norm(pin["name"]):
                pending.append(
                    f"{number} 脚符号名 {label} 与手册 {pin['name']} 不同，请核对别名和封装。"
                )
            rails.append(
                {
                    "pin": number,
                    "name": pin["name"],
                    "net": net,
                    "voltage_v": volts.get(net),
                    "page": pin.get("page", mapping["page"]),
                }
            )
    # review_part also flags repeated pin names during evidence extraction.
    issues, checked = audit(mapping, supply, {"pins": nets, "voltages": volts}, pending, enet=True)
    pending[:] = list(dict.fromkeys(pending))
    for issue in issues:
        if "pin" in issue:
            issue["net"] = nets[issue["pin"] - 1]
    result.update(
        issues=issues,
        checked=checked,
        status="conflict" if issues else "partial" if pending else "checked",
    )
    return result


def report(monitor, voltages=None, prepare=False):
    volts = declarations(voltages)
    rows, warning = monitor.sync(prepare, power=True)
    extract = cache(evidence_for)
    parts = [check(p, volts, extract) for p in rows if p["chip"]]
    counts = Counter(p["status"] for p in parts)
    rails = {pin["net"] for p in parts for pin in p["power_pins"] if pin["net"]}
    pending = []
    if not parts:
        pending.append("未识别到 U 或 IC 位号的芯片。")
    unused = sorted(volts.keys() - rails)
    if unused:
        pending.append("以下声明未匹配到可识别的供电脚或地脚：" + "、".join(unused))
    status = (
        "conflict"
        if counts["conflict"]
        else (
            "unverified"
            if counts["unverified"] == len(parts)
            else "partial"
            if pending or counts["partial"] or counts["unverified"]
            else "checked"
        )
    )
    return {
        "source": "session" if monitor.session else "board",
        "total": len(rows),
        "chips": len(parts),
        "status": status,
        "counts": {s: counts[s] for s in ("conflict", "partial", "unverified", "checked")},
        "unknown_voltages": sorted(rails - volts.keys()),
        "pending": pending,
        "warning": warning,
        "parts": parts,
        "notice": "只检查识别出的 U/IC 供电脚，电压由用户声明，以器件地为 0 V。请复核封装和原页。未验证普通信号、负载、外围件及实际电压。",
    }
