"""Read-only JLCEDA Pro adapter. Never send a schematic or net names to the catalog."""

import json
import re
import subprocess
import threading
import time
from collections import Counter
from pathlib import Path

from . import cache
from .executable import eda_executable
from .review import unique
from .source import load

READ = """const before=await eda.dmt_SelectControl.getCurrentDocumentInfo();
if(before?.documentType!==1 || !before.parentProjectUuid) throw Error("SCHEMATIC_REQUIRED");
const ready=await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:8000});
if(!ready.ok)throw Error("NOT_READY");
const f=await eda.sch_ManufactureData.getNetlistFile(undefined,'JLCEDA');
if(!f) throw Error('NO_NETLIST');
const net=JSON.parse(await f.text());
const after=await eda.dmt_SelectControl.getCurrentDocumentInfo();
if(!before.tabId || before.tabId!==after?.tabId || before.uuid!==after?.uuid ||
 after?.parentProjectUuid!==before.parentProjectUuid ||
 net.projectId!==before.parentProjectUuid)
 throw Error("PROJECT_CHANGED");
return JSON.stringify(net);"""

LOOKUP = """const out=[];
for(const name of __CLI__.args.names){
 const g=await eda.lib_Device.search(name,undefined,undefined,undefined,20,1);
 out.push(g.filter(d=>d.name?.toUpperCase()===name.toUpperCase())
  .map(d=>({model:d.name,code:d.supplierId,package:d.footprintName})));
}
return out;"""

_CLI_LOCK = threading.RLock()
CHIP = re.compile(r"(?:U|IC)\d+[A-Z]?", re.IGNORECASE)
MPN = re.compile(r"(?=.*[a-zA-Z])(?=.*[0-9])[a-zA-Z0-9][a-zA-Z0-9.+_/-]{2,79}")
SESSION_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,119}")


def cli(*args):
    with _CLI_LOCK:
        try:
            proc = subprocess.run(
                [eda_executable(), *args],
                capture_output=True,
                check=False,
                encoding="utf8",
                timeout=65,
            )
        except FileNotFoundError as exc:
            raise ValueError("无法启动 lceda-pro，请检查 CHIPCONTEXT_LCEDA_PRO 和 PATH") from exc
        except subprocess.TimeoutExpired as exc:
            raise ValueError("EDA 响应超时，请检查当前窗口") from exc
    try:
        msg = json.loads(proc.stdout.strip().lstrip("\ufeff"))
    except ValueError as exc:
        raise ValueError("EDA 未返回有效结果，请检查专业版和会话") from exc
    if proc.returncode or msg.get("ok") is not True:
        error = msg.get("error") or {}
        message = str(error.get("message", ""))
        for tag, reason in {
            "SCHEMATIC_REQUIRED": "请切换到工程的原理图页",
            "PROJECT_CHANGED": "读取过程中切换了工程或图页，请重新同步",
            "NO_NETLIST": "原理图网表不可用",
            "NOT_READY": "原理图还未同步完成",
        }.items():
            if tag in message:
                raise ValueError(reason)
        raise ValueError("EDA 调用失败 " + str(error.get("code", "")) + "，请检查会话与原理图")
    return msg.get("value")


def sessions():
    result = cli("session", "list")
    if not isinstance(result, list):
        raise TypeError("无法读取 EDA 会话清单")
    return [
        {
            "id": str(s["sessionId"]),
            "title": s.get("title") or "EDA",
            "origin": s.get("origin", ""),
        }
        for s in result
        if s.get("sessionId")
    ]


def resolve_session(value):
    if value == "auto":
        available = sessions()
        if len(available) != 1:
            raise ValueError("需要唯一 EDA 窗口，请先打开原理图或指定 --session")
        value = available[0]["id"]
    if not SESSION_ID.fullmatch(value):
        raise ValueError("无效会话")
    return value


def live(session):
    result = cli("invoke", "--session", resolve_session(session), "--code", READ)
    net = json.loads(result, object_pairs_hook=unique) if isinstance(result, str) else result
    if not isinstance(net, dict) or not net.get("projectId"):
        raise ValueError("缺少工程标识，无法安全匹配")
    return net


def parts(net, *, fingerprint=False, include_pins=False):
    if not isinstance(net, dict) or not isinstance(net.get("components"), (dict, list)):
        raise TypeError("未找到 components，请核对 JLCEDA JSON 网表")
    rows = net["components"]
    out = []
    for row in rows.values() if isinstance(rows, dict) else rows:
        if not isinstance(row, dict):
            raise TypeError("无效器件记录")
        attrs = {**row, **(row.get("props") or {}), **(row.get("attributes") or {})}

        def field(*names, attrs=attrs):
            return next(
                (str(attrs[k]).strip() for k in names if attrs.get(k) and str(attrs[k]).strip()),
                "",
            )

        ref = field("Designator", "designator", "位号")
        code = field(
            "Supplier Part", "Supplier Part Number", "LCSC", "供应商编号", "立创编号"
        ).upper()
        model = field("Manufacturer Part", "Manufacturer Part Number", "制造商编号", "型号")
        value = field("Value", "值")
        chip = bool(CHIP.fullmatch(ref))
        origin = "mpn" if model else ""
        if not model and chip and MPN.fullmatch(value):
            model = value
            origin = "value"
        pins = row.get("pinInfoMap")
        if not isinstance(pins, dict):
            pins = {}
        out.append(
            {
                "ref": ref,
                "model": model,
                "model_source": origin,
                "chip": chip,
                "package": field(
                    "FootprintName",
                    "Origin Footprint",
                    "封装",
                    "Supplier Footprint",
                    "Footprint",
                ),
                "code": code if re.fullmatch(r"C[0-9]{1,12}", code) else None,
                "pin_count": len(pins),
                "value": value,
            }
        )
        if include_pins:
            out[-1]["_pins"] = pins
        if fingerprint:
            out[-1]["_wiring"] = cache.digest(json.dumps(pins, sort_keys=True).encode())
    return out


def package_name(package, pins):
    name = package.split(":")[-1].split("_")[0].upper()
    name = re.sub(r"[-\s]", "", name)
    if name == "SOT23" and pins in (3, 5, 6):
        name += str(pins)
    return name


def match(item, choices):
    exact = {
        x["code"]: x
        for x in choices
        if re.fullmatch(r"C[0-9]{1,12}", str(x.get("code")))
        and str(x.get("model", "")).casefold() == item["model"].casefold()
    }
    if len(exact) != 1:
        return None, "ambiguous" if exact else "unmatched"
    candidate = next(iter(exact.values()))
    fp = package_name(item["package"], item["pin_count"])
    if not fp or fp != package_name(candidate.get("package") or "", 0):
        return None, "package_review"
    return candidate["code"], "library"


class Monitor:
    def __init__(self, board=None, session=None):
        self.board = board
        self.session = session
        self.project = None
        self.previous = None
        self.lookups = {}
        self.lock = threading.Lock()

    def lookup(self, names):
        now = time.monotonic()
        pending = sorted({s for s in names if self.lookups.get(s, (0,))[0] <= now})
        for i in range(0, len(pending), 20):
            batch = pending[i : i + 20]
            results = cli(
                "invoke",
                "--session",
                self.session,
                "--code",
                LOOKUP,
                "--args",
                json.dumps({"names": batch}, ensure_ascii=False),
            )
            if not isinstance(results, list) or len(results) != len(batch):
                raise ValueError("器件库响应异常")
            for name, items in zip(batch, results, strict=True):
                self.lookups[name] = (now + (3600 if items else 60), items)

    def snapshot(self, *, power=False):
        if self.session:
            self.session = resolve_session(self.session)
            net = live(self.session)
        elif self.board:
            net = json.loads(Path(self.board).read_text("utf-8-sig"), object_pairs_hook=unique)
        else:
            raise ValueError("请指定 --board 或 --session")
        project = net.get("projectId") if isinstance(net, dict) else None
        if self.project and self.project != project:
            raise ValueError("检测到工程切换，已停止匹配，请重新连接")
        rows = parts(net, fingerprint=not power, include_pins=power)
        self.project = project
        return rows

    def sync(self, prepare=False, *, power=False):
        with self.lock:
            rows = self.snapshot(power=power)
            counts = Counter(p["ref"].casefold() for p in rows)
            needs = [
                p
                for p in rows
                if p["chip"]
                and not p["code"]
                and MPN.fullmatch(p["model"])
                and counts[p["ref"].casefold()] == 1
            ]
            warning = ""
            if needs and self.session:
                try:
                    self.lookup(p["model"] for p in needs)
                except ValueError as exc:
                    warning = str(exc)
            for item in needs:
                hit = self.lookups.get(item["model"])
                if hit and hit[0] > time.monotonic():
                    item["code"], item["match"] = match(item, hit[1])
            documents = {}
            identities = {}
            for p in rows:
                if p["code"] and p["model"]:
                    identities.setdefault(p["code"], set()).add(p["model"].casefold())
            conflicts = {c for c, models in identities.items() if len(models) > 1}
            for p in rows:
                code = p["code"]
                if not p["ref"] or counts[p["ref"].casefold()] != 1:
                    p["status"] = "duplicate_ref" if p["ref"] else "missing_ref"
                elif code in conflicts:
                    p["status"] = "model_conflict"
                elif not p["model"] or not code:
                    p["status"] = p.get("match", "unresolved")
                else:
                    p.setdefault("match", "netlist")
                    if code not in documents:
                        documents[code] = cache.cached(code)
                    doc = documents[code]
                    if doc is None:
                        p["status"] = "missing"
                    elif doc["model"].casefold() != p["model"].casefold():
                        p["status"] = "model_conflict"
                    else:
                        p["status"] = "ready"
            if prepare:
                failures = set()
                for p in rows:
                    if p["status"] != "missing" or not p["chip"]:
                        continue
                    code = p["code"]
                    if not documents[code] and code not in failures:
                        try:
                            documents[code] = load(code)[0]
                        except Exception:  # noqa: BLE001 - isolate unavailable suppliers
                            failures.add(code)
                    p["status"] = (
                        "download_failed"
                        if code in failures
                        else "ready"
                        if documents[code]["model"].casefold() == p["model"].casefold()
                        else "model_conflict"
                    )
            if power:
                # Return the same snapshot for analysis without consuming sync changes.
                return rows, warning
            current = {
                p["ref"]: (
                    p["code"] if p.get("match") == "netlist" else None,
                    p["model"],
                    p["package"],
                    p["value"],
                    p["pin_count"],
                    p.pop("_wiring"),
                )
                for p in rows
                if p["ref"]
            }
            for p in rows:
                p.pop("_wiring", None)
            prior = self.previous if self.previous is not None else current
            changes = {
                "added": sorted(current.keys() - prior.keys()),
                "removed": sorted(prior.keys() - current.keys()),
                "changed": sorted(
                    r for r in current.keys() & prior.keys() if current[r] != prior[r]
                ),
            }
            self.previous = current
            chips = [p for p in rows if p["chip"]]
            return {
                "source": "session" if self.session else "board",
                "total": len(rows),
                "chips": len(chips),
                "ready": sum(p["status"] == "ready" for p in chips),
                "parts": rows,
                "changes": changes,
                "warning": warning,
            }


def select_part(report, ref):
    found = [p for p in report["parts"] if p["ref"].casefold() == ref.casefold()]
    if len(found) != 1 or found[0]["status"] not in ("ready", "missing"):
        raise ValueError("位号、型号、封装或料号不明确，停止自动匹配")
    return found[0]
