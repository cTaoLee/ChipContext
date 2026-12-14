"""Conservative, part-independent constraints from source grids, never OCR guesses."""

import re
import unicodedata
from functools import lru_cache

from . import cache, source
from .retrieval import PIN_TABLE, RECOMMENDED, has
from .structure import compact, page_data, pin_candidates

PIN_HEADINGS = (*PIN_TABLE, "pin description", "pin name", "pin function", "管脚说明", "引脚定义")
RECOMMENDED_TITLE = re.compile(
    r"^(?:(?:表|table)?[\d.:-]+)?(?:recommendedoperatingconditions|(?:建议|推荐)(?:工作|运行)条件)(?:\(\d+\))*$"
)
RAIL = re.compile(r"v(?:cc|dd|in|s)(?:\d+)?")
VOLTAGE = r"(?:supplyvoltage(?:range)?|inputsupplyvoltage|inputvoltagerange|电源电压|供电电压|电源管脚电压|输入电源电压)"
SUPPLY = re.compile(
    rf"(?P<rail>v(?:cc|dd|in|s|i)\d*){VOLTAGE}|v{VOLTAGE}(cc|dd|in|s|i)|{VOLTAGE},?(v(?:cc|dd|in|s|i)\d*)"
)
FAMILY = r"(?:[a-z]*sop|[a-z]*dip|soic|qfn|dfn|lccc|cfp)"
PACKAGE = re.compile(
    rf"(?<![a-z0-9])(?:{FAMILY}(?:[- ]?\d+)?|sot[- ]?\d+(?:-\d+)?|to[- ]?\d+|x2son)(?![a-z0-9])",
    re.ASCII | re.IGNORECASE,
)
BLANK = {"", "—", "–", "-"}


def norm(text):
    return compact(unicodedata.normalize("NFKC", text or ""))


def package_key(text):
    return norm(text).replace("-", "")


def package_parts(package):
    text = package_key(package)
    if m := re.fullmatch(rf"({FAMILY})(\d+)", text):
        return m[1], int(m[2])
    if m := re.fullmatch(r"sot-?(\d+)-(\d+)", norm(package)):
        return "sot" + m[1], int(m[2])
    return text, None


def aliases(pages, family):
    """Use only package codes explicitly paired with the package in this document."""
    lookup = {}
    for page, raw in enumerate(pages, 1):
        for match in re.finditer(
            r"\b([A-Z]{1,4})\s*\(([A-Z0-9-]{2,12})(?:,\s*\d+)?\)",
            unicodedata.normalize("NFKC", raw),
            re.ASCII,
        ):
            if PACKAGE.fullmatch(match[2]):
                lookup.setdefault(match[1].lower(), {}).setdefault(package_key(match[2]), page)
    return {code: values[family] for code, values in lookup.items() if set(values) == {family}}


def matches_device(text, model):
    """Reject an explicitly named sibling. Do not infer a package from a model suffix."""
    names = re.findall(r"\b[A-Z]{2,}\d{3,}[A-Z0-9]*\b", text or "", re.ASCII)
    return not names or any(re.match(re.escape(name) + r"(?!\d)", model.upper()) for name in names)


def pin_column(table, family, count, codes, model):
    """Require an explicit column binding. A label such as NO. needs caption evidence."""
    rows = table["rows"]
    if table["kind"] != "grid" or len(rows) < 3:
        return None
    for line in table["caption"].splitlines():
        if has(norm(line), PIN_HEADINGS) and not matches_device(line, model):
            return None
    for i, header in enumerate(rows[:2]):
        names = [
            j
            for j, v in enumerate(header)
            if norm(v) in ("name", "pinname", "padname", "名称", "引脚名称", "symbol")
        ]
        if len(names) != 1:
            continue
        name = names[0]
        desc = next(
            (
                j
                for h in rows[: i + 1]
                for j, v in enumerate(h)
                if norm(v) in ("description", "说明", "function", "功能")
            ),
            None,
        )
        for k in range(i, min(i + 2, len(rows))):
            choices = []
            for col, label in enumerate(rows[k]):
                if col == name or col == desc or not label:
                    continue
                labels = {package_key(m) for m in PACKAGE.findall(label)}
                tag = None
                if (
                    not labels
                    and k == i
                    and norm(label) in ("pin", "pinno.", "padno.", "no.", "no", "number", "编号", "引脚号")
                ):
                    # "SOIC 208-mil" describes body width, not a 208-pin variant.
                    caption = re.sub(r"(?i)\b(SOIC)\s+\d+[- ]mil\b", r"\1", table["caption"])
                    labels = {package_key(m) for m in PACKAGE.findall(caption)}
                    if not labels and re.search(
                        rf"\b{re.escape(family)}\s+package\b",
                        table["caption"],
                        re.IGNORECASE | re.ASCII,
                    ):
                        labels = {family}
                    if len(labels) != 1:
                        continue
                if not labels and i == k and norm(rows[0][0]) in ("pin", "引脚", ""):
                    tokens = norm(label).replace("、", ",").replace("or", ",").split(",")
                    hits = [v for v in tokens if v in codes]
                    if hits:
                        tag = hits[0]
                        labels = {family}
                if family in labels or (count and family + str(count) in labels):
                    choices.append((col, tag))
            if not choices:
                continue
            if len(choices) != 1 or not any(
                norm(v) in ("pin", "引脚", "管脚", "pinno.", "padno.", "编号", "pinname")
                or norm(v).startswith("pinno.")
                for row in rows[: i + 1]
                for v in row
            ):
                return None
            col, tag = choices[0]
            if any(not matches_device(h[col], model) for h in rows[: k + 1]):
                return None
            pins = {}
            for r, values in enumerate(rows[k + 1 :], k + 2):
                raw = (values[col] or "").strip()
                if raw in BLANK:
                    continue
                signal = (values[name] or "").replace("\n", "").strip()
                if (
                    not re.fullmatch(r"[1-9]\d{0,2}", raw)
                    or int(raw) in pins
                    or not signal
                    or len(signal) > 32
                ):
                    return None
                details = (values[desc] or "") if desc is not None else ""
                pins[int(raw)] = {
                    "pin": int(raw),
                    "name": signal,
                    "row": r,
                    "description": " ".join(details.split())[:96],
                }
            if (
                not 2 <= len(pins) <= 128
                or sorted(pins) != list(range(1, len(pins) + 1))
                or (count and count != len(pins))
            ):
                return None
            result = {
                "table": table["table"],
                "column": col + 1,
                "heading": rows[k][col],
                "caption": table["caption"][-180:],
                "pins": [pins[n] for n in sorted(pins)],
            }
            if tag:
                result["alias"] = {"code": tag.upper(), "page": codes[tag]}
            return result
    return None


def supply_range(table):
    if table.get("category") != "recommended_operating":
        return [], False
    if not any(RECOMMENDED_TITLE.fullmatch(norm(line)) for line in table["caption"].splitlines()):
        return [], False
    found = []
    blocked = False
    for r in table.get("candidates", []):
        fields = r["values"]
        label = norm(r["label"])
        single = bool(re.search(r"\((?:单电源运行|singlesupplyoperation)\)", label))
        if single:
            label = re.sub(r"\((?:单电源运行|singlesupplyoperation)\)", "", label)
        conditions = [norm(v) for v in r["conditions"] if norm(v)]
        m = SUPPLY.fullmatch(label + "".join(conditions))
        if not m and not (RAIL.fullmatch(label) and not conditions):
            if RAIL.fullmatch(label) or re.search(VOLTAGE, label):
                blocked = True
            continue
        symbol = label if not m else m[1] or m[3] or "v" + m[2]
        values = [fields.get(x) for x in ("min", "max")]
        if fields.get("unit") != "V" or not all(
            re.fullmatch(r"\d+(?:\.\d+)?", x or "") for x in values
        ):
            blocked = True
            continue
        lo, hi = map(float, values)
        if not 0 < lo < hi < float("inf"):
            blocked = True
            continue
        found.append(
            {
                "rail": symbol.upper(),
                "min_v": lo,
                "max_v": hi,
                "table": table["table"],
                "row": r["row"],
                "caption": table["caption"][-180:],
                "label": r["label"],
                "conditions": r["conditions"],
                "values": fields,
                "single_supply_only": single,
            }
        )
    for n in table.get("review_rows", []):
        row = table["rows"][n - 1]
        if RAIL.fullmatch(norm(row[0])) or re.search(VOLTAGE, norm(row[0])):
            blocked = True
    return found, blocked


def derive(doc, package):
    pages = doc["pages"]
    family, count = package_parts(package)
    codes = aliases(pages, family) if family else {}
    maps = []
    ranges = []
    blocked = False
    selected = []
    for n, raw in enumerate(pages, 1):
        if cache.suspect_text(raw):
            continue
        text = norm(raw)
        pin = has(text, PIN_HEADINGS)
        voltage = has(text, RECOMMENDED)
        if pin or voltage:
            selected.append((n, pin, voltage))
    pending = []
    if len(selected) > 20:
        return None, None, ["候选页过多，需按页检查。"], []
    for n, pin, voltage in selected:
        if pin and family and "订货型号" in pages[n - 1]:
            for entry in pin_candidates(pages, n):
                if norm(entry["model"]) == norm(doc["model"]) and package_key(
                    entry["package"]
                ) == package_key(package):
                    maps.append({"page": n, "heading": entry["package"], "pins": entry["pins"]})
        try:
            tables = page_data(doc, n)[0]["tables"]
        except Exception:  # noqa: BLE001 - unusable page must not be treated as negative evidence
            return None, None, [f"第 {n} 页表格无法提取，请查原页。"], [n]
        for table in tables:
            if (
                pin
                and family
                and (mapping := pin_column(table, family, count, codes, doc["model"]))
            ):
                maps.append(dict(page=n, **mapping))
            if voltage:
                candidates, unclear = supply_range(table)
                ranges.extend(dict(page=n, **item) for item in candidates)
                blocked |= unclear
    if len(ranges) == 1:
        rail = ranges[0]
        pins = maps[0]["pins"] if len(maps) == 1 else []
        if rail["single_supply_only"] and not (
            any(norm(p["name"]) == "gnd" for p in pins)
            and any(norm(p["name"]).rstrip("+") == norm(rail["rail"]) for p in pins)
        ):
            blocked = True
        if rail["rail"] == "VI" and not any(
            norm(p["name"]) in ("in", "vi") and "supply" in norm(p.get("description")) for p in pins
        ):
            blocked = True
    if len(maps) != 1:
        pending.append(
            "未指定封装。" if not package else "没有唯一、完整的连续脚号列，请核对型号和封装。"
        )
    if len(ranges) != 1 or blocked:
        pending.append(
            "供电范围有条件、冲突或缺列，请核对原表。"
            if blocked or ranges
            else "没有找到明确的推荐供电范围。"
        )
    return (
        maps[0] if len(maps) == 1 else None,
        ranges[0] if not blocked and len(ranges) == 1 else None,
        pending,
        [n for n, _, _ in selected],
    )


@lru_cache(maxsize=16)
def verified_pages(digest):
    data = cache.pdf_path({"sha256": digest}).read_bytes()
    if cache.digest(data) != digest:
        raise ValueError("PDF 指纹不一致")
    with source.PDF_LOCK:
        pages = source.index(data, "", "local")["pages"]
    return tuple(pages)


def verified_doc(code, expected_model):
    doc = cache.cached(code)
    if not doc:
        raise ValueError("找不到完整的本地手册，请先调用 prepare_context 获取资料")
    if expected_model and norm(expected_model) != norm(doc["model"]):
        raise ValueError("目标型号与缓存手册不一致")
    if cache.digest(cache.pdf_path(doc).read_bytes()) != doc["sha256"] or tuple(
        doc["pages"]
    ) != verified_pages(doc["sha256"]):
        raise ValueError("PDF 或索引与指纹不符，请重新获取")
    return doc
