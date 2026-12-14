"""Route broad questions to topic cards; leave specific questions to full-text retrieval."""

import re

from .context import normalize

# Require the entire remainder to describe a broad topic. Never discard a pin,
# register address, numeric limit or application condition to force a fast hit.
TOPIC_WORDS = {
    "overview": r"概述|简介|什么芯片|什么器件|主要功能|功能|通道数|采样率|特点|特性|overview|features|description|whatis",
    "pinout": r"引脚定义|引脚说明|管脚定义|引脚|管脚|pinout|pinfunctions",
    "power": r"模拟供电|数字供电|电源|供电|工作电压|电压|工作条件|范围|推荐|要求|模拟|数字|条件|power|supply|voltage|range|recommended|operating|conditions",
    "electrical": r"电气参数|电气特性|电气性能|electricalcharacteristics",
    "registers": r"寄存器表|寄存器列表|寄存器映射|寄存器概述|寄存器|registermap|registers?",
    "application": r"典型应用电路|典型应用|应用电路|参考电路|typicalapplication|applicationcircuit",
    "layout": r"pcb|布局|布线|指南|建议|layout|guidelines|routing",
}
RAIL = re.compile(r"(?<![a-z0-9_])(?:[ad]?vdd|[ad]?vss|vcc|[ad]?gnd)(?![a-z0-9_])", re.IGNORECASE)


def route_topic(task, model):
    text = task.casefold().replace(model.casefold(), " ")
    family = re.match(r"[a-z]{2,}\d{3,}", model.casefold())
    if family:
        text = re.sub(r"(?<![a-z0-9])" + family[0] + r"(?![a-z0-9-])", " ", text)
    rails = RAIL.findall(text)
    text = normalize(RAIL.sub("", text))
    text = re.sub(
        r"请问|请|核对|查看|查询|介绍一下|介绍|一下|这款|这个|是|的|和|与|及|多少|哪些|[、.,?！!，。？:：/]",
        "",
        text,
    )
    text = text.removesuffix("什么")
    if not text and not rails and re.search(r"介绍|什么|whatis", normalize(task)):
        return "overview", []
    register = re.fullmatch(
        r"(?:寄存器)?([a-z][a-z0-9_]{0,39})(?:寄存器)?(?:地址|默认值|复位值|地址默认值|地址复位值)",
        text,
    )
    if register and not rails:
        return "registers", [register[1].upper()]
    for key, pattern in TOPIC_WORDS.items():
        if rails and key != "power":
            continue
        if text and re.fullmatch("(?>(?:" + pattern + "))+", text):
            return key, rails
    return "", []


def render_card(topic, card, rails, budget, task=""):
    entries = card.get("entries", [])
    if not entries or budget < 240:
        return ""
    if topic == "power" and any(e["ocr"] for e in entries):
        return ""
    if topic == "registers" and rails:
        matches = [r for e in entries for r in e.get("registers", []) if r["name"] == rails[0]]
        if len(matches) != 1 or matches[0]["note"] or not matches[0]["default"]:
            return ""
        row = matches[0]
        block = (
            f"\n\n### registers · p.{row['page']}\n"
            f"ADDRESS REGISTER DEFAULT SETTING\n{row['source_line']}"
        )
        return block if len(block) <= budget else ""
    result = ""
    if topic == "pinout" and (pinout := card.get("pinout")):
        pins = " · ".join(f"{x['pin']}={x['name']} p.{x['page']}" for x in pinout["pins"])
        if len(pins) + 40 < budget // 2:
            result = f"\n{pinout['package']} · {pins}"
    for entry in entries:
        page = entry["page"]
        header = f"\n\n### {topic} · p.{page}" + (" · OCR" if entry["ocr"] else "") + "\n"
        rows = []
        for row in entry.get("voltages", []):
            conditions = " ".join(filter(None, row["conditions"]))
            values = " ".join(f"{k}={v}" for k, v in row["values"].items() if v)
            rows.append(f"T{row['table']} R{row['row']} {row['label']} {conditions} | {values}\n")
        room = budget - len(result) - len(header)
        if room < 100:
            break
        text = "".join(rows) + entry["text"]
        if len(text) > room:
            cut = text.rfind("\n", 0, room - 2)
            if cut < 70:
                return ""
            result += header + text[:cut] + "\n…"
            break
        result += header + text
    if rails and not set(rails) <= set(RAIL.findall(result.casefold())):
        return ""
    if topic == "overview":
        if "采样率" in task and not re.search(
            r"\d[\d.,]*\s*[kmg]?\s*(?:sps|samples?\s*/\s*s|采样点/秒|次/秒)", result, re.IGNORECASE
        ):
            return ""
        if "通道数" in task and not re.search(
            r"\d+[-\s]*(?:channels?|通道)", result, re.IGNORECASE
        ):
            return ""
    return result if "### " in result else ""
