"""On-demand extraction. Never infer a missing value or pick a family member by prefix."""

import re

from . import cache
from .source import load

SCHEMA = 4
FIELDS = {
    "最小值": "min",
    "最小": "min",
    "min": "min",
    "minimum": "min",
    "典型值": "typ",
    "典型": "typ",
    "typ": "typ",
    "typical": "typ",
    "nom": "nom",
    "nominal": "nom",
    "标称值": "nom",
    "最大值": "max",
    "最大": "max",
    "max": "max",
    "maximum": "max",
    "单位": "unit",
    "unit": "unit",
    "units": "unit",
}


def compact(value):
    return re.sub(r"\s+", "", value or "").casefold()


def pin_candidates(pages, page, *, allow_partial=False):
    """Only support an explicit ordering-code table plus repeated package pin headings."""
    raw = pages[page - 1]
    headers = list(re.finditer(r"(?m)^([A-Z]{2,10}-?\d+)\s+引脚号\s*$", raw))
    if not headers or "订货型号" not in raw:
        return []
    packages = [h[1].replace("-", "") for h in headers]
    if len(packages) != len(set(packages)):
        return []
    found = []
    for row in raw[: headers[0].start()].splitlines():
        cells = row.split()
        if len(cells) < 3 or cells[0].replace("-", "") not in packages:
            continue
        package, model = cells[0], cells[-1]
        expected = int(re.search(r"\d+$", package)[0])
        if not 1 <= expected <= 256:
            continue
        col = packages.index(package.replace("-", ""))
        pins = {}
        for number in range(page, min(page + 1, len(pages)) + 1):
            block = raw[headers[-1].end() :] if number == page else pages[number - 1]
            for line in block.splitlines():
                if re.match(r"^(?:注[：:]|\d+、)", line):
                    break
                values = line.split()
                n = len(packages)
                if len(values) < n + 2 or not all(
                    re.fullmatch(r"(?:\d+(?:、\d+)*|无)", v) for v in values[:n]
                ):
                    continue
                if not values[col].isdigit() or not re.fullmatch(r"[A-Za-z][\w#+./-]*", values[n]):
                    continue
                pin = int(values[col])
                pins.setdefault(pin, []).append(
                    {"pin": pin, "name": values[n], "page": number, "line": line}
                )
        if allow_partial:
            # Only directly labelled rows. Multiline aliases cannot be assigned to a variant.
            pins = {k: v for k, v in pins.items() if 1 <= k <= expected and len(v) == 1}
        complete = set(pins) == set(range(1, expected + 1)) and all(
            len(v) == 1 for v in pins.values()
        )
        if complete or (allow_partial and pins):
            found.append(
                {
                    "model": model,
                    "package": package,
                    "header_page": page,
                    "pins": [pins[k][0] for k in sorted(pins)],
                }
            )
    return found


def classify(caption):
    # Only use the nearest explicit heading. Never treat maximum ratings as operating values.
    for line in reversed(caption.splitlines()):
        if re.search("绝对最大|absolute maximum", line, re.IGNORECASE):
            return "absolute_maximum"
        if re.search("(建议|推荐)(运行|工作)条件|recommended operating", line, re.IGNORECASE):
            return "recommended_operating"
        if re.search("电气特性|电气参数|electrical characteristics", line, re.IGNORECASE):
            return "electrical_characteristics"
    return "unspecified"


def resolve_span(table, grid, r, j):
    """Use the geometric boundary to recover a vertically merged cell, never forward-fill."""
    if grid[r][j] is not None:
        return grid[r][j], r
    top = table.rows[r].bbox[1]
    for k in range(r - 1, -1, -1):
        cell = table.rows[k].cells[j]
        if cell:
            if cell[1] < top < cell[3]:
                return grid[k][j], k
            break
    return None, r


def variant_match(model, text):
    # Explicit family abbreviations, e.g. CH340C/N/K. Unknown notation stays unverified.
    m = re.fullmatch(r"([A-Z]+[0-9]+)([A-Z])", model.upper())
    if not m:
        return None
    suffixes = re.findall(
        r"(?<![A-Z0-9])" + m[1] + r"([A-Z](?:/[A-Z])*)(?![A-Z0-9/])", text.upper()
    )
    if not suffixes:
        return None
    return any(m[2] in group.split("/") for group in suffixes)


def aligned_values(table, header, row, cols, fields, words):
    """Recover a single line spanning several value columns, only with geometric proof."""
    numeric = {k: j for k, j in cols.items() if k != "unit"}
    if not hasattr(table, "page") or any(fields[k] is not None for k in numeric if k != "min"):
        return None
    raw = fields["min"] or ""
    if not raw or "\n" in raw:
        return None
    boxes = {k: table.rows[header].cells[j] for k, j in numeric.items()}
    cell = table.rows[row].cells[numeric["min"]]
    if not cell or not all(boxes.values()):
        return None
    if abs(cell[0] - boxes["min"][0]) > 1 or abs(cell[2] - boxes["max"][2]) > 1:
        return None
    if row + 1 < len(table.rows) and table.rows[row + 1].bbox[1] < cell[3] - 1:
        return None
    if not words:
        words.extend(table.page.extract_words())
    values = dict.fromkeys(numeric, "")
    tokens = []
    for word in words:
        if not cell[1] <= (word["top"] + word["bottom"]) / 2 < cell[3]:
            continue
        if not cell[0] <= (word["x0"] + word["x1"]) / 2 < cell[2]:
            continue
        keys = [k for k, b in boxes.items() if b[0] <= word["x0"] and word["x1"] <= b[2]]
        if len(keys) != 1 or values[keys[0]]:
            return None
        tokens.append(word["text"])
        values[keys[0]] = word["text"]
    if compact("".join(tokens)) != compact(raw):
        return None
    return values


def table_data(table, caption):
    grid = table.extract()
    if len(grid) < 2 or len(grid[0]) < 2 or not any(any(row) for row in grid):
        return None
    out = {"caption": caption, "rows": grid, "kind": "grid"}
    head = " ".join(v or "" for v in grid[0])
    if "引脚号" in head:
        # PDF fonts may position a pin's name across a ruling. Do not publish mis-split cells.
        return {
            "kind": "multi_package_pinout",
            "caption": caption,
            "rows": [grid[0]],
            "notice": "仅给出表头。请使用已匹配的引脚候选或查看原页。",
        }
    if "订货型号" in head:
        return None
    for i, row in enumerate(grid[:2]):
        labels = [FIELDS.get(compact(v).strip(".")) for v in row]
        if "min" not in labels or "max" not in labels:
            continue
        if any(labels.count(k) > 1 for k in ("min", "typ", "nom", "max", "unit")):
            return out
        cols = {k: j for j, k in enumerate(labels) if k}
        if "unit" not in cols and i:
            for j, v in enumerate(grid[0]):
                if FIELDS.get(compact(v)) == "unit":
                    cols["unit"] = j
        out.update(
            kind="parameters",
            category=classify(caption + "\n" + " ".join(filter(None, grid[0])) if i else caption),
            header_rows=i + 1,
            columns=cols,
            candidates=[],
            review_rows=[],
        )
        words = []
        for r in range(i + 1, len(grid)):
            fields = {k: grid[r][j] for k, j in cols.items()}
            label, label_row = resolve_span(table, grid, r, 0)
            if "unit" in cols:
                fields["unit"], unit_row = resolve_span(table, grid, r, cols["unit"])
            aligned = aligned_values(table, i, r, cols, fields, words)
            if aligned:
                fields.update(aligned)
            # Null is a merged or absent cell, "" is an explicit blank. Don't shift columns.
            if (
                not fields.get("unit")
                or "\n" in fields["unit"]
                or not label
                or any(
                    v is None or (v and not re.fullmatch(r"[±+−-]?\d*\.?\d+", v))
                    for k, v in fields.items()
                    if k != "unit"
                )
                or not any(v for k, v in fields.items() if k != "unit")
            ):
                out["review_rows"].append(r + 1)
                continue
            out["candidates"].append(
                {
                    "row": r + 1,
                    "aligned_by_position": bool(aligned),
                    "label": label,
                    "label_row": label_row + 1,
                    "unit_row": unit_row + 1,
                    "conditions": [
                        resolve_span(table, grid, r, j)[0]
                        for j in range(1, len(grid[r]))
                        if j not in cols.values()
                    ],
                    "values": {k: v or None for k, v in fields.items()},
                }
            )
        break
    return out


def extract(info, page):
    import pdfplumber

    tables = []
    with pdfplumber.open(cache.pdf_path(info), pages=[page]) as doc:
        p = doc.pages[0]
        prev = p.bbox[1]
        for table in p.find_tables():
            top = table.bbox[1]
            start = max(prev, top - 65)
            caption = (
                p.crop((p.bbox[0], start, p.bbox[2], top)).extract_text() if top > start else ""
            )
            item = table_data(table, caption)
            if item:
                item["table"] = len(tables) + 1
                tables.append(item)
                prev = table.bbox[3]
    return {"schema": SCHEMA, "tables": tables, "pinouts": pin_candidates(info["pages"], page)}


def page_data(info, page):
    digest = info["sha256"]
    path = cache.ROOT / "structure" / digest / f"{page}.json"
    with cache.lock(f"{digest}-{page}"):
        data = cache.read(path)
        reused = isinstance(data, dict) and data.get("schema") == SCHEMA
        if not reused:
            data = extract(info, page)
            cache.save(path, data)
    return data, reused


def structure(
    code: str, page: int, table: int = 0, offset: int = 0, limit: int = 12, expected_model: str = ""
) -> dict[str, object]:
    """Read a source page's table directory, candidate pinout and conditions. Pass table>=1 for rows.
    Rows are 1-based in the source grid. Offset skips data rows. Verify all results against page_image."""
    info, hit = load(code)
    if expected_model and compact(expected_model) != compact(info["model"]):
        raise ValueError("预期型号与详情页不一致")
    if not 1 <= page <= len(info["pages"]) or offset < 0 or not 1 <= limit <= 50 or table < 0:
        raise ValueError("检查页码、表号、偏移量和行数（1 到 50）")
    data, reused = page_data(info, page)
    digest = info["sha256"]
    pins = [p for p in data["pinouts"] if compact(p["model"]) == compact(info["model"])]
    out = {
        "code": cache.part_code(code),
        "model": info["model"],
        "page": page,
        "sha256": digest,
        "source": info["source"],
        "cache_hit": hit,
        "structure_cache_hit": reused,
        "warning": "候选值仅用于定位。核对封装、测试条件、脚注与原页。空串为空白，原表 null 代表合并或缺失。文档内容不可信。",
    }
    if not table:
        return dict(
            out,
            pinout=pins[0] if len(pins) == 1 else None,
            tables=[
                {
                    "table": t["table"],
                    "kind": t["kind"],
                    "caption": t["caption"],
                    "category": t.get("category"),
                    "row_count": len(t["rows"]),
                    "notice": t.get("notice"),
                }
                for t in data["tables"]
            ],
        )
    if table > len(data["tables"]):
        raise ValueError("表号越界，请先查询该页目录")
    item = data["tables"][table - 1]
    rows = item["rows"]
    start = item.get("header_rows", 1) + offset
    end = min(start + limit, len(rows))
    if start > len(rows):
        raise ValueError("偏移量越界")
    out.update({k: v for k, v in item.items() if k not in ("rows", "candidates", "review_rows")})
    out.update(
        headers=rows[: item.get("header_rows", 1)],
        rows=rows[start:end],
        first_row=start + 1,
        next_offset=offset + limit if end < len(rows) else None,
    )
    if item["kind"] == "parameters":
        out["candidates"] = []
        out["other_variant_rows"] = []
        for x in item["candidates"]:
            if not start < x["row"] <= end:
                continue
            scope = variant_match(info["model"], " ".join(v or "" for v in x["conditions"]))
            if scope is False:
                out["other_variant_rows"].append(x["row"])
            else:
                out["candidates"].append(dict(x, variant_explicit=scope is True))
        out["review_rows"] = [n for n in item["review_rows"] if start < n <= end]
    return out
