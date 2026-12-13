"""Rank datasheet evidence by lexical relevance, engineering terms and section intent."""

import itertools
import math
import re
import unicodedata
from dataclasses import dataclass

from . import cache
from .context import normalize
from .structure import page_data, pin_candidates, variant_match

# Synonyms expand retrieval only. The answer still has to come from the source.
CONCEPTS = (
    ("引脚", "管脚", "号脚", "pin", "pinout", "pinning"),
    ("封装", "package", "packaging"),
    ("电源电压", "供电电压", "supply voltage", "supply range"),
    ("输入电压", "input voltage", "input supply voltage"),
    ("电压", "voltage"),
    ("电流", "current"),
    ("输出", "output"),
    ("输入", "input"),
    ("压差", "dropout"),
    ("结温", "junction temperature"),
    ("工作温度", "环境温度", "ambient temperature", "free-air temperature"),
    ("电容", "capacitor", "capacitance"),
    ("退耦", "去耦", "旁路", "decoupling", "bypass"),
    ("电阻", "阻值", "resistor", "resistance"),
    ("反馈", "feedback"),
    ("反相放大器", "inverting amplifier"),
    ("放大器", "amplifier"),
    ("时钟", "clock"),
    ("频率", "frequency"),
    ("典型应用", "typical application", "application circuit", "应用电路", "参考电路"),
    ("原理图", "schematic"),
    ("设计要求", "设计参数", "design requirements", "design parameters"),
    ("集电极", "collector"),
    ("发射极", "emitter"),
    ("级联", "cascade", "cascading", "daisy chain"),
    ("布线", "routing", "routed"),
    ("布局", "layout", "placement"),
    ("接地", "ground", "gnd"),
    ("功耗", "power dissipation"),
    ("额定值", "ratings"),
    ("转换时间", "transition time", "rise and fall time"),
    ("最大", "maximum", "max"),
    ("典型值", "typical", "typ"),
    ("最小", "minimum", "min"),
    ("标称", "nominal", "nom"),
)
RECOMMENDED = (
    "recommended operating",
    "建议运行条件",
    "建议工作条件",
    "推荐运行条件",
    "推荐工作条件",
)
ABSOLUTE = ("absolute maximum", "绝对最大", "极限参数")
PIN_TABLE = (
    "pin functions",
    "pin function table",
    "pin assignments",
    "pin descriptions",
    "pin configuration",
    "pinning information",
    "引脚功能",
    "引脚号",
    "引脚配置",
    "管脚功能",
    "功能说明",
    "function diagram",
)
SECTIONS = {
    "pinout": PIN_TABLE,
    "power": ("electrical characteristics", "电气参数", "电气特性", "电气性能", *RECOMMENDED),
    "application": (
        "典型应用",
        "典型电路",
        "参考电路",
        "应用电路",
        "应用原理图",
        "应用和实现",
        "typical application",
        "application circuit",
        "design requirements",
        "application information",
    ),
    "layout": (
        "layout guidelines",
        "layout example",
        "pcb layout",
        "布线建议",
        "布局指南",
        "布局示例",
    ),
    "custom": (),
}
PACKAGE_RE = re.compile(
    r"\b(?:sot|soic|ssop|sop|tssop|qfn|msop|pdip|dip|dfn|to(?=[- ]?\d))[- ]?\d*\b",
    re.IGNORECASE | re.ASCII,
)
TOKEN_RE = re.compile(r"[a-z0-9]+(?:[.-][a-z0-9]+)*[+#]?|[\u4e00-\u9fff]+")
NOISE = frozenset(
    [
        "the",
        "what",
        "which",
        "when",
        "how",
        "where",
        "and",
        "are",
        "this",
        "that",
        "for",
        "with",
        "can",
        "from",
        "into",
        "at",
        "or",
        "in",
        "is",
        "of",
        "to",
        "does",
        "its",
        "than",
        "per",
        "has",
        "have",
        "using",
        "used",
        "under",
        "number",
        "value",
        "specified",
        "shown",
        "listed",
        "stated",
        "how",
        "much",
        "should",
        "requires",
        "require",
        "needed",
        "needs",
        "datasheet",
        "device",
    ]
)


def tokens(raw):
    for word in TOKEN_RE.findall(unicodedata.normalize("NFKC", raw).casefold()):
        if word[0].isascii():
            if word not in NOISE and len(word) > 1:
                yield word
        else:
            for a, b in itertools.pairwise(word):
                yield a + b


def has(text, phrases):
    return any(normalize(p) in text for p in phrases)


@dataclass
class Page:
    number: int
    raw: str
    ocr: bool
    text: str
    words: set[str]


def pages(doc):
    recognized = cache.ocr_pages(doc)
    for n, raw in enumerate(doc["pages"], 1):
        if cache.suspect_text(raw):
            raw = ""
        if n in recognized:
            raw += "\n" + (cache.read(recognized[n]) or {}).get("text", "")
        if raw.strip():
            yield Page(n, raw, n in recognized, normalize(raw), set(tokens(raw)))


@dataclass
class Hit:
    page: Page
    score: float
    focus: dict[str, float]
    heading: bool
    coverage: float


class Query:
    def __init__(self, task, model, pool):
        query = normalize(task)
        self.recommended = has(query, ("recommended", "推荐", "建议运行", "建议工作"))
        self.absolute = has(query, (*ABSOLUTE, "maximum absolute"))
        self.overview = has(query, ("range", "范围", "frequency", "频率", "features", "特性"))
        self.bypass = has(query, ("decoupling", "bypass", "退耦", "去耦", "旁路"))
        self.pin = bool(re.search(r"\bpins?\b|引脚|管脚|号脚|脚位", task, re.IGNORECASE | re.ASCII))
        words = list(dict.fromkeys(tokens(task)))[:40]
        pin = re.search(r"\bpin\s*(\d{1,3})\b|(\d{1,3})\s*号?脚", task, re.ASCII | re.IGNORECASE)
        self.pin_names = set(re.findall(r"[a-z][a-z0-9_]*[+#-]?", task.casefold()))
        self.pin_number = (pin[1] or pin[2]) if pin else None
        self.devices = {w for w in words if re.fullmatch(r"[a-z]{2,}\d{3,}[a-z\d]*", w)}
        self.terms = {}
        for w in words:
            count = sum(w in p.words for p in pool)
            if count:
                self.terms[w] = 1 + math.log((len(pool) + 1) / (count + 0.5))
        self.phrases = [a + b for a, b in itertools.pairwise(words) if a.isascii() and b.isascii()]
        self.groups = []
        for group in CONCEPTS:
            if any(
                (w in words if w.isascii() and " " not in w else normalize(w) in query)
                for w in group
            ):
                self.groups.append(tuple(normalize(w) for w in group))
        self.model = normalize(model)
        self.packages = {normalize(m).replace("-", "") for m in PACKAGE_RE.findall(task)}
        self.symbols = set(
            re.findall(r"(?<![A-Za-z0-9])[A-Z][A-Z0-9_]{1,8}[+#]?(?![A-Za-z0-9])", task)
        )
        self.symbols = {normalize(k) for k in self.symbols if normalize(k) != self.model}

    def match(self, text, words):
        matched = {k: w for k, w in self.terms.items() if k in words}
        for phrase in self.phrases:
            if phrase in text:
                matched[phrase] = 4
        for group in self.groups:
            key = next(
                (k for k in group if (k in words if k.isascii() and len(k) <= 4 else k in text)),
                None,
            )
            if key:
                matched[key] = max(matched.get(key, 0), 2 if len(key) < 6 else 4)
        for k in self.symbols & words:
            matched[k] = max(5, matched.get(k, 0))
        return matched

    def rank(self, pool, stage):
        hits = []
        for page in pool:
            t = page.text
            matched = self.match(t, page.words)
            heading = has(t, SECTIONS[stage])
            if stage == "power" and self.absolute:
                heading = has(t, ABSOLUTE)
            if not (matched or heading or has(t, STAGE_WORDS[stage])):
                continue
            coverage = len(self.terms.keys() & page.words) / max(1, len(self.terms))
            score = sum(matched.values()) + 4 * coverage
            if heading:
                score += 12 if stage == "pinout" and self.pin else 6
            if stage == "power":
                if self.recommended and has(t, RECOMMENDED):
                    score += 15
                if self.absolute and has(t, ABSOLUTE):
                    score += 14
                if has(t, ABSOLUTE) and not self.absolute and not has(t, RECOMMENDED):
                    score -= 3
                if has(
                    t,
                    (
                        "minmaxunit",
                        "mintypmax",
                        "minnommax",
                        "min.typ.max.",
                        "最小值最大值",
                        "最小值典型值",
                    ),
                ):
                    score += 4
            if stage == "pinout" and any(pkg in t.replace("-", "") for pkg in self.packages):
                score += 6
            if stage == "application" and has(t, ("typical application", "典型应用")):
                score += 6
            if page.number == 1:
                score += 3
                if has(t, ("features", "主要特点", "特性")) and stage in ("custom", "power"):
                    score += 8 if self.overview else 3
            if (
                self.bypass
                and has(t, PIN_TABLE)
                and has(t, ("bypass", "decoupling", "退耦", "去耦", "旁路"))
            ):
                score += 8
            if (
                heading
                and stage == "power"
                and has(
                    t, ("conditionsmin", "parametermin", "sym.mintyp", "symbolmintyp", "参数最小")
                )
            ):
                score += 4
            if self.model in t and has(
                t, ("device comparison", "型号对照", "ordering information")
            ):
                score += 4
            if has(
                t,
                (
                    "package option addendum",
                    "package materials information",
                    "tape and reel",
                    "mechanical data",
                    "important notice",
                ),
            ):
                score -= 11
            if (
                "......" in t
                and has(t, ("table of contents", "目录"))
                and not has(t, ("minmax", "mintyp", "part number", "设计要求"))
            ):
                score -= 9
            hits.append(Hit(page, score, matched, heading, coverage))
        return sorted(hits, key=lambda h: -h.score)


STAGE_WORDS = {
    "pinout": ("pin", "引脚", "管脚", "封装", "package", "sot-", "sop-"),
    "power": ("电源", "电压", "电气", "supply", "voltage", "electrical", "operating"),
    "application": ("应用", "application", "schematic", "典型"),
    "layout": ("layout", "routing", "pcb", "布局", "布线"),
    "custom": (),
}


def excerpt(raw, focus, limit):
    if len(raw) <= limit:
        return raw
    lines = raw.splitlines(keepends=True)
    scores = []
    for line in lines:
        text = normalize(line)
        scores.append(sum(v for k, v in focus.items() if k in text))
    center = max(
        range(len(lines)), key=lambda i: 2 * scores[i] + sum(scores[max(i - 2, 0) : i + 3])
    )
    pos = sum(map(len, lines[:center]))
    start = min(max(0, pos - limit // 3), len(raw) - limit)
    if start and 0 <= raw.find("\n", start) < pos:
        start = raw.find("\n", start) + 1
    end = start + limit
    if end < len(raw) and raw.rfind("\n", pos, end) > pos:
        end = raw.rfind("\n", pos, end)
    return ("…\n" if start else "") + raw[start:end].strip() + ("\n…" if end < len(raw) else "")


def grid_lines(table, model, query):
    """Keep parameter labels, test conditions and units tied to the source row."""
    for row in table.get("candidates", []):
        parts = [row["label"], *filter(None, row["conditions"])]
        label = " · ".join(" ".join(p.split()) for p in parts)
        if variant_match(model, label) is False:
            continue
        values = row["values"]
        fields = " ".join(f"{k}={v}" for k, v in values.items() if v and k != "unit")
        yield row["row"], label, f"{label} | {fields} {values['unit']}"
    if table["kind"] != "grid" or not query.pin:
        return
    rows = table["rows"]
    if not has(
        normalize(table["caption"] + " ".join(filter(None, rows[0]))),
        ("pin", "引脚", "管脚", "symbol", "name"),
    ):
        return
    head = list(rows[0])
    start = 1
    if len(rows) > 1 and any(
        re.search(r"package|name|soic|sot-|封装|名称|lead", s or "", re.IGNORECASE) for s in rows[1]
    ):
        head = [" ".join(filter(None, (a, b))) for a, b in zip(head, rows[1], strict=True)]
        start = 2
    if (
        start == 1
        and len(rows) > 2
        and any(normalize(v or "") in ("dip/so", "soic", "pdip", "msop") for v in rows[2])
    ):
        # Group headings for multiple devices and packages need the original boundaries.
        return
    # Disambiguate device columns only when both the named device and package
    # occur in a unique heading. Retain the symbol and description columns.
    packages = [{normalize(p).replace("-", "") for p in PACKAGE_RE.findall(h or "")} for h in head]
    selected = [
        j
        for j, h in enumerate(head)
        if packages[j] & query.packages and query.devices & set(tokens(h or ""))
    ]
    for i, values in enumerate(rows[start:], start + 1):
        if query.pin_number and query.pin_number not in (
            [values[selected[0]]] if len(selected) == 1 else values
        ):
            continue
        cells = []
        for j, (h, v) in enumerate(zip(head, values, strict=True)):
            if len(selected) == 1 and packages[j] and j != selected[0]:
                continue
            if v:
                name = " ".join((h or "?").split())
                value = " ".join(v.split())
                if (
                    normalize(name) in ("description", "功能说明", "说明", "function")
                    and len(value) > 70
                ):
                    continue
                cells.append(f"{name}={value}")
        if cells:
            yield i, " ".join((v or "").replace("\n", "") for v in values), " | ".join(cells)


def package_row(doc, hit, query):
    if not query.pin or "订货型号" not in hit.page.raw:
        return ""
    matches = [
        p
        for p in pin_candidates(doc["pages"], hit.page.number, allow_partial=True)
        if normalize(p["model"]) == query.model
    ]
    if len(matches) != 1:
        return ""
    pinout = matches[0]
    if query.packages and normalize(pinout["package"]).replace("-", "") not in query.packages:
        return ""
    rows = [
        p
        for p in pinout["pins"]
        if p["page"] == hit.page.number
        and (normalize(p["name"]) in query.pin_names or query.pin_number == str(p["pin"]))
    ]
    if len(rows) != 1:
        return ""
    row = rows[0]
    return f"封装列 · {pinout['model']} {pinout['package']} | {row['name']} = pin {row['pin']}\n"


def table_excerpt(doc, hit, query, limit):
    if limit < 100 or hit.page.ocr:
        return ""
    pin = package_row(doc, hit, query)
    if pin and len(pin) <= limit:
        return pin
    try:
        tables = page_data(doc, hit.page.number)[0]["tables"]
    except Exception:  # noqa: BLE001 - malformed PDFs still have searchable text
        return ""
    choices = []
    for table in tables:
        kind = table.get("category", "grid")
        if query.recommended and not query.absolute and kind == "absolute_maximum":
            continue
        for number, label, body in grid_lines(table, doc["model"], query):
            matched = query.match(normalize(label), set(tokens(label)))
            if not matched and not (query.pin_number and kind == "grid"):
                continue
            score = sum(matched.values())
            if kind == "grid":
                if query.pin_number:
                    score += 10
                    if any(
                        f"{pkg}={query.pin_number}" in normalize(body).replace("-", "")
                        for pkg in query.packages
                    ):
                        score += 12
                if query.symbols & set(tokens(label)):
                    score += 5
            else:
                score += sum(3 for group in query.groups if has(normalize(label), group))
                parameter = normalize(label.split(" · ")[0])
                score += sum(4 for group in query.groups if has(parameter, group))
            if (
                kind == "recommended_operating"
                and query.recommended
                or kind == "absolute_maximum"
                and query.absolute
            ):
                score += 7
            choices.append((score, f"T{table['table']} R{number} {kind} | {body}"))
    block = ""
    best = max((score for score, _ in choices), default=0)
    for score, line in sorted(choices, key=lambda x: -x[0])[:4]:
        if score < 0.55 * best:
            break
        if len(block) + len(line) + 1 <= limit:
            block += line + "\n"
    return block
