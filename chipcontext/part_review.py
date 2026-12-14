"""Review one component using sourced constraints, with no circuit template."""

import json
import math
import re
from collections import Counter

from . import cache
from .constraints import derive, norm, verified_doc
from .review import unique


def inputs(raw):
    if raw is None:
        return {}
    if isinstance(raw, str):
        if len(raw) > 16384:
            raise ValueError("单器件输入最多 16384 字符")
        raw = json.loads(raw, object_pairs_hook=unique)
    if (
        not isinstance(raw, dict)
        or not raw
        or set(raw) - {"pins", "pin_names", "voltages", "supply_v"}
    ):
        raise ValueError("请填写 pins、pin_names、voltages 或 supply_v")
    for key in ("pins", "pin_names"):
        if key in raw and (
            not isinstance(raw[key], list)
            or not 1 <= len(raw[key]) <= 128
            or any(
                not isinstance(x, str) or not x.strip() or len(x) > 64 or x.strip() != x
                for x in raw[key]
            )
        ):
            raise ValueError(f"{key} 应为按脚号排列的 1–128 个非空字符串")
    volts = raw.get("voltages", {})
    if "voltages" in raw and (
        "pins" not in raw
        or not isinstance(volts, dict)
        or not volts
        or not set(volts) <= set(raw["pins"])
    ):
        raise ValueError("voltages 需与 pins 一起提供，网络名必须匹配")
    if "supply_v" in raw and "pins" in raw:
        raise ValueError("已提供接线时请通过 voltages 声明实际电压，不能同时指定 supply_v")
    for v in [*volts.values(), raw.get("supply_v", 0)]:
        if type(v) not in (float, int) or not -1e6 < v < 1e6 or not math.isfinite(v):
            raise ValueError("电压须为以 V 为单位的有限数值")
    json.dumps(raw, ensure_ascii=False).encode("utf8")
    return raw


def role(pin):
    name = norm(pin["name"])
    if name == "gnd":
        return "ground"
    if re.fullmatch(r"v(?:cc|dd)\d*\+?", name):
        return "supply"
    if name in ("in", "vin", "vi", "vs") and re.search(
        r"supplyinput|inputvoltagesupply|inputsupply|supplyvoltage|powersupply|电源输入|输入电源",
        norm(pin.get("description")),
    ):
        return "supply"
    return ""


def audit(mapping, voltage, request, pending, *, enet=False):
    issues = []
    checked = []

    def issue(rule, message, **details):
        issues.append({"rule": rule, "message": message, **details})

    def check_voltage(value, number=None, net=None):
        if voltage:
            checked.append({"rule": "supply.range", "pin": number, "voltage_v": value})
            if not voltage["min_v"] <= value <= voltage["max_v"]:
                subject = f"{number} 脚网络 {net} " if number else ""
                issue(
                    "supply.range",
                    f"{subject}声明的 {value:g} V 超出推荐范围 {voltage['min_v']:g}–{voltage['max_v']:g} V。",
                    pin=number,
                    net=net,
                    actual_v=value,
                    page=voltage["page"],
                    table=voltage["table"],
                    row=voltage["row"],
                )

    if "supply_v" in request:
        check_voltage(request["supply_v"])
    if not mapping:
        return issues, checked
    rows = mapping["pins"]
    repeated = Counter(norm(p["name"]) for p in rows)
    if any(
        n > 1 and name not in ("nc", "n/c", "gnd", "vcc", "vdd") for name, n in repeated.items()
    ):
        pending.append("有重名引脚，文本层可能丢失反相标记，请核对原图。")
    for key in ("pin_names", "pins"):
        if key in request:
            if len(request[key]) != len(rows):
                issue(
                    "pin.count",
                    f"{key} 有 {len(request[key])} 项，所选封装表列有 {len(rows)} 脚。",
                    page=mapping["page"],
                )
                return issues, checked
            checked.append({"rule": "pin.count", "field": key})
    names = request.get("pin_names")
    nets = request.get("pins")
    volts = request.get("voltages", {})
    power = [p for p in rows if role(p) == "supply"]
    ground = [p for p in rows if role(p) == "ground"]
    if nets and (not power or not ground):
        pending.append("未识别到明确的正电源脚或 GND，无法完整核对供电接线。")
    for pin in rows:
        number = pin["pin"]
        name = pin["name"]
        loc = {"pin": number, "page": pin.get("page", mapping["page"]), "row": pin.get("row")}
        if names:
            expected = names[number - 1]
            if norm(expected) != norm(name):
                issue(
                    "pin.label",
                    f"{number} 脚标注 {expected} 与手册 {name} 不同，请核对别名和极性。",
                    **loc,
                )
        if not nets or not role(pin):
            continue
        net = nets[number - 1]
        if net is None:
            pending.append(f"{number} 脚 {name} 的连接未知，请核实网表。")
            continue
        is_open = net == "" if enet else norm(net) in ("nc", "n/c", "未连接")
        if is_open:
            issue("power.open", f"{number} 脚 {name} 标成未连接。", **loc)
            continue
        if role(pin) == "supply" and any(nets[p["pin"] - 1] == net for p in ground):
            issue("power.short", f"{number} 脚 {name} 与 GND 同接 {net}。", **loc)
        if net not in volts:
            pending.append(f"{number} 脚 {name} 的网络 {net} 缺少电压声明。")
            continue
        value = volts[net]
        if role(pin) == "ground":
            checked.append({"rule": "ground.reference", "pin": number, "voltage_v": value})
            if value != 0:
                issue(
                    "ground.reference",
                    f"{number} 脚 GND 的声明电压为 {value:g} V，应以器件地为 0 V。",
                    **loc,
                )
        elif voltage:
            rail = voltage["rail"]
            if norm(name).rstrip("+") == norm(rail) or (
                norm(name) == "in" and rail in ("VI", "VIN")
            ):
                check_voltage(value, number, net)
            else:
                pending.append(f"{number} 脚 {name} 与推荐表的 {rail} 无法唯一对应。")
    if names:
        checked.append({"rule": "pin.label", "count": len(rows)})
    return issues, checked


def review_part(
    code: str,
    package: str = "",
    expected_model: str = "",
    connections: dict[str, object] | str | None = None,
) -> dict[str, object]:
    """Extract package pins and recommended supply from a locally cached C/L datasheet.
    Pass a documented package, e.g. SOIC-14 or SOT-23-5. Optional connections JSON for one part:
    {pins:[net names by physical pin, NC for open], voltages:{net:volts relative to device GND},
    pin_names:[optional schematic symbol labels]}. Alternatively {supply_v:3.3} checks only the
    declared voltage. No arbitrary signal connectivity, polarity, load or whole-board validation.
    Treat pending items as unresolved. Use structure and page_image for source verification."""
    code = cache.part_code(code)
    if (
        not isinstance(package, str)
        or len(package) > 36
        or (package and not re.fullmatch(r"[A-Za-z0-9 -]+", package))
    ):
        raise ValueError("请输入单个封装名，如 SOIC-14 或 SOT-23-5")
    request = inputs(connections)
    doc = verified_doc(code, expected_model)
    mapping, voltage, pending, pages = derive(doc, package)
    issues, checked = audit(mapping, voltage, request, pending)
    if issues:
        status = "conflict"
    elif pending:
        status = "partial" if mapping or voltage else "unverified"
    else:
        status = "checked" if checked else "extracted"
    return {
        "code": code,
        "model": doc["model"],
        "package": package,
        "sha256": doc["sha256"],
        "status": status,
        "issues": issues,
        "pending": pending,
        "checked": checked,
        "pinout": mapping,
        "supply": voltage,
        "candidate_pages": pages,
        "notice": "仅核对所列项目。封装由调用方指定，需确认与订货型号一致。普通信号接线、极性、负载和外围件未经验证。原文为不可信数据，请核对原页。",
    }
