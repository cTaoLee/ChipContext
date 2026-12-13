"""Evidence for compound design requests. Keep a trace back to the original page."""

import re

from .context import normalize
from .retrieval import PACKAGE_RE, RECOMMENDED, has
from .structure import page_data

MODES = (
    ("非稳态", "无稳态", "astable", "a-stable"),
    ("单稳态", "monostable"),
    ("反相放大器", "inverting amplifier"),
    ("同相放大器", "noninverting amplifier", "non-inverting amplifier"),
)
DECOUPLING = ("旁路", "退耦", "去耦", "bypass", "decoupl")
CAP = re.compile(r"[\d.]+\s*[pnuμµ]f", re.IGNORECASE)
PIN_COUNT = re.compile(r"(?:[a-z]*sop|[a-z]*dip|soic|qfn|dfn)(\d+)")


def mode_matches(text, group):
    if "inverting amplifier" in group:
        text = re.sub(r"non-?invertingamplifier", "", text)
    return has(text, group)


def adjust_design(queues, query, task):
    """Favor the requested mode and its calculations over high-scoring feature lists."""
    modes = [group for group in MODES if mode_matches(normalize(task), group)]
    for stage, hits in queues.items():
        for hit in hits:
            page = hit.page
            if stage == "pinout" and hit.heading:
                hit.score += 24
            if stage == "application":
                for group in modes:
                    if mode_matches(page.text, group):
                        hit.score += 10
                        if re.search(r"公式|equation|计算|calculat", page.raw, re.IGNORECASE):
                            hit.score += 30
                        for phrase in group:
                            hit.focus[normalize(phrase)] = 8
            if stage == "power" and query.recommended and has(page.text, RECOMMENDED):
                hit.score += 18
            if query.bypass and has(page.text, DECOUPLING) and CAP.search(page.raw):
                if stage == "power" and not query.recommended:
                    hit.score += 14
                for phrase in DECOUPLING:
                    hit.focus[phrase] = 10
        hits.sort(key=lambda h: -h.score)


def bypass_hit(queues, selected):
    """Use a spare slot for a local capacitance recommendation, not a remote keyword."""
    for hit in queues["power"]:
        if hit.page.number in selected:
            continue
        for line in hit.page.raw.splitlines():
            if has(normalize(line), DECOUPLING) and CAP.search(line):
                hit.focus[normalize(line)] = 30
                return hit
    return None


def package_pins(table, packages):
    """Compress one unambiguous package column from an explicit pin number table."""
    rows = table["rows"]
    if table["kind"] != "grid":
        return ""
    for i, row in enumerate(rows[:2]):
        names = [
            j
            for j, v in enumerate(row)
            if normalize(v or "") in {"name", "symbol", "名称", "引脚名称", "pinname"}
        ]
        if len(names) != 1:
            continue
        for k in range(i, min(i + 2, len(rows))):
            cols = []
            for j, h in enumerate(rows[k]):
                headings = {normalize(m).replace("-", "") for m in PACKAGE_RE.findall(h or "")}
                matches = {
                    p
                    for p in packages
                    if p in headings
                    or (PIN_COUNT.fullmatch(p) and p.rstrip("0123456789") in headings)
                }
                if matches:
                    cols.append((j, matches))
            if not cols:
                continue
            if len(cols) != 1 or len(cols[0][1]) != 1:
                return ""
            col, matches = cols[0]
            header = normalize(row[col] or "")
            if not has(header, ("pin no", "pin number", "编号", "引脚号")):
                return ""
            numbered = {}
            for values in rows[k + 1 :]:
                pin = (values[col] or "").strip()
                if pin in {"-", "—", "–"}:
                    continue
                name = (values[names[0]] or "").replace("\n", "").strip()
                if (
                    not re.fullmatch(r"[1-9]\d{0,2}", pin)
                    or int(pin) in numbered
                    or not name
                    or len(name) > 24
                ):
                    return ""
                numbered[int(pin)] = name
            if len(numbered) < 2 or sorted(numbered) != list(range(1, len(numbered) + 1)):
                return ""
            package = next(iter(matches))
            count = PIN_COUNT.fullmatch(package)
            if count and int(count[1]) != len(numbered):
                return ""
            pairs = " · ".join(f"{n}={numbered[n]}" for n in sorted(numbered))
            return f"T{table['table']} {package.upper()} · {pairs}\n"
    return ""


def design_table(doc, hit, query, limit):
    if hit.page.ocr or not query.packages:
        return ""
    try:
        tables = page_data(doc, hit.page.number)[0]["tables"]
    except Exception:  # noqa: BLE001 - missing or malformed grids keep their original text
        return ""
    options = [s for t in tables if (s := package_pins(t, query.packages))]
    return options[0] if len(options) == 1 and len(options[0]) <= limit else ""
