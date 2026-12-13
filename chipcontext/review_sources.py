"""Version-pinned sources for reviewed circuit constraints. No network access."""

from pypdfium2 import PdfiumError

from . import cache, source

MANUALS = {
    "C2977777": ("CH340N", "6a6922d3c4de2d4fc9b7fb2c938985d2bbd73cd381813f10e940b492baebb7c0"),
    "C39051": (
        "MCP1700T-3302E/TT",
        "9fdcf07713347004d159dca6cc58a6337275af6b32d15669e6ea217c7be711ff",
    ),
    "C7593": ("NE555DR", "db84a3c47034707b12daf18475ea18ed4439597b1acaedcc72d8f8b33fea512f"),
}
# The text layer loses column boundaries and fraction bars. Use the PDF for visual review.
ANCHORS = {
    "usb": ("C2977777", 2, ("UD+ USB", "UD- USB")),
    "serial": ("C2977777", 2, ("TXD 输出", "RXD 输入")),
    "rts": ("C2977777", 3, ("RTS# 输出", "未用到的 I/O")),
    "vcc": ("C2977777", 2, ("VCC 电源 正电源", "GND 电源 公共接地")),
    "v3": ("C2977777", 3, ("输入外部 5V 电源", "V3 引脚应该与 VCC", "其它电路的工作电压")),
    "ldo": (
        "C39051",
        10,
        ("PIN FUNCTION TABLE", "SOT-23", "GND Ground Terminal", "6VOUT", "VIN Unregulated"),
    ),
    "cin": (
        "C39051",
        12,
        ("For most applications", "a 1 µF ceramic capacitor", "ensure circuit stability"),
    ),
    "cout": ("C39051", 12, ("A minimum output capacitance", "small signal stability")),
    "timer": (
        "C7593",
        3,
        ("CONT 5", "DISCH 7", "GND 1 2", "OUT 3", "复位 4", "THRES 6", "TRIG 2", "VCC 8 20"),
    ),
    "range": ("C7593", 4, ("5.3 建议运行条件", "NA555、NE555、SA555 4.5 16")),
    "control": ("C7593", 13, ("0.01 µF", "Decoupling CONT", "图 6-5. 非稳态工作模式电路")),
    "bypass": ("C7593", 19, ("0.1µF 的陶瓷",)),
    "osc": (
        "C7593",
        13,
        (
            "图 6-5. 非稳态工作模式电路",
            "1.44",
            "RA + 2RB × C (4)",
            "≅ 1 −",
            "=RA + RB",
            "=RA + 2RB",
            "(6)",
        ),
    ),
}


def evidence(codes, requested):
    """Read only the pinned manuals and verify the origin of every returned excerpt."""
    documents, quotes = {}, {}
    for code in codes:
        model, digest = MANUALS[code]
        item = documents[code] = {"model": model, "sha256": digest, "status": "missing"}
        try:
            doc = cache.cached(code)
            if not doc:
                continue
            item["status"] = "version_mismatch"
            if (doc["model"], doc["sha256"]) != (model, digest):
                continue
            data = cache.pdf_path(doc).read_bytes()
            if cache.digest(data) != digest:
                continue
            with source.PDF_LOCK:
                pages = source.index(data, model, "public")["pages"]
        except (OSError, ValueError, TypeError, KeyError, PdfiumError):
            item["status"] = "unreadable"
            continue
        if pages != doc["pages"]:
            item["status"] = "index_mismatch"
            continue
        item["status"] = "verified"
        for key in sorted(requested):
            owner, page, anchors = ANCHORS[key]
            if owner != code:
                continue
            lines = pages[page - 1].splitlines()
            matches = [
                next(
                    (
                        line.strip()
                        for line in lines
                        if (
                            line.strip() == anchor[1:] if anchor.startswith("=") else anchor in line
                        )
                    ),
                    None,
                )
                for anchor in anchors
            ]
            if not all(matches):
                item["status"] = "anchor_missing"
                continue
            quotes[key] = {"code": code, "page": page, "lines": matches}
    return documents, quotes
