"use strict";
const boardDialog = $("boardDialog");
const statuses = {
  ready: "已缓存",
  missing: "待获取",
  unmatched: "未查到",
  unresolved: "缺少资料",
  package_review: "封装待核对",
  ambiguous: "多个候选",
  duplicate_ref: "重复位号",
  missing_ref: "缺少位号",
  model_conflict: "型号冲突",
  download_failed: "下载失败",
};
let snapshot = null,
  timer = null,
  inFlight = false;
function drawBoard() {
  const host = $("boardRows");
  host.replaceChildren();
  if (!snapshot) return;
  const filter = $("partFilter").value.toUpperCase().trim();
  const rows = snapshot.parts.filter(
    (x) =>
      ($("chipsOnly").checked ? x.chip : true) &&
      [x.ref, x.model, x.code, x.value]
        .join(" ")
        .toUpperCase()
        .includes(filter),
  );
  const table = el("table");
  const head = el("tr");
  for (const text of [
    "位号",
    "型号 / 标称值",
    "封装",
    "立创编号",
    "手册",
    "操作",
  ])
    head.append(el("th", text));
  table.append(head);
  for (const part of rows.sort((a, b) =>
    a.ref.localeCompare(b.ref, "en", { numeric: true }),
  )) {
    const tr = el("tr");
    const name = el("td", part.model || part.value || "—");
    if (part.model_source === "value") name.append(el("small", "取自 Value"));
    const code = el("td", part.code || "—");
    if (part.match === "library") code.append(el("small", "器件库匹配"));
    const fp = el("td", part.package.split(":").pop().split("_")[0] || "—");
    fp.title = part.package;
    const state = el("td");
    state.append(
      el(
        "span",
        statuses[part.status] || part.status,
        part.status === "ready" ? "scope" : "",
      ),
    );
    const actions = el("td");
    if (part.status === "ready") {
      actions.append(
        btn("查看", () => openPart(part, false)),
        btn("电路", () => openPart(part, true)),
      );
    } else if (part.status === "missing" || part.status === "download_failed") {
      actions.append(btn("获取", () => openPart(part, false)));
    } else actions.textContent = "—";
    tr.append(el("td", part.ref || "—"), name, fp, code, state, actions);
    table.append(tr);
  }
  host.append(rows.length ? table : el("p", "暂无匹配的器件"));
}
async function openPart(part, ref) {
  try {
    await api("fetch", { code: part.code });
    const fresh = (await api("library")).documents.find(
      (x) => x.code === part.code,
    );
    if (!fresh || fresh.model?.toUpperCase() !== part.model.toUpperCase())
      throw Error("型号与手册不符，请核对编号");
    $("filter").value = "";
    filter = "all";
    nav("filters", filter);
    await library(part.code);
    boardDialog.close();
    if (ref) {
      mode = "reference";
      nav("tabs", mode);
      view();
    }
  } catch (e) {
    $("boardInfo").textContent = e.message;
  }
}
function schedule() {
  clearTimeout(timer);
  if (boardDialog.open && $("poll").checked)
    timer = setTimeout(() => syncBoard(), 10000);
}
async function syncBoard(reset = false, prepare = false) {
  if (inFlight || !$("session").value) return;
  if (reset) $("railValues").value = "";
  $("powerResult").replaceChildren();
  prepare = prepare || $("autoPrepare").checked;
  clearTimeout(timer);
  inFlight = true;
  const buttons = ["session", "sync", "prepare", "discover", "powerRun"];
  buttons.forEach((id) => ($(id).disabled = true));
  $("boardInfo").textContent = prepare
    ? "正在按编号获取缺失手册…"
    : "正在读取原理图…";
  try {
    snapshot = await api("sync", {
      session: $("session").value,
      reset,
      prepare,
    });
    $("boardStats").textContent =
      snapshot.total +
      " 个器件  ·  " +
      snapshot.chips +
      " 颗芯片  ·  " +
      snapshot.ready +
      " 份芯片手册已匹配";
    const delta = Object.entries(snapshot.changes)
      .filter(([, arr]) => arr.length)
      .map(
        ([k, arr]) =>
          ({ added: "新增", removed: "移除", changed: "变化" })[k] +
          " " +
          arr.join("、"),
      )
      .join("  ·  ");
    $("boardDelta").textContent = delta;
    $("boardInfo").textContent =
      snapshot.warning ||
      "最近同步 " +
        new Date().toLocaleTimeString() +
        " · " +
        (snapshot.source === "board" ? "离线网表" : "只读连接");
    drawBoard();
    if (
      prepare &&
      snapshot.parts.some(
        (p) => p.status === "ready" && !docs.some((d) => d.code === p.code),
      )
    ) {
      await library(current?.code);
    }
    if (
      prepare &&
      snapshot.parts.some((item) => item.status === "download_failed")
    ) {
      $("autoPrepare").checked = false;
      $("boardInfo").textContent =
        "部分手册未能下载，已暂停自动获取，可手动重试。";
    }
  } catch (e) {
    snapshot = null;
    drawBoard();
    $("boardStats").textContent = "未连接";
    $("boardDelta").textContent = "";
    $("boardInfo").textContent = e.message;
    $("poll").checked = false;
  } finally {
    inFlight = false;
    buttons.forEach((id) => ($(id).disabled = false));
    schedule();
  }
}
async function discover() {
  if (inFlight) return;
  clearTimeout(timer);
  snapshot = null;
  $("powerResult").replaceChildren();
  $("railValues").value = "";
  drawBoard();
  $("boardInfo").textContent = "正在查找嘉立创 EDA 窗口…";
  $("boardStats").textContent = "";
  $("boardDelta").textContent = "";
  const sel = $("session");
  sel.replaceChildren();
  try {
    const data = await api("sessions");
    if (data.fixed) sel.add(new Option("启动时指定的工程", "fixed"));
    else
      for (const s of data.sessions)
        sel.add(new Option(s.title + " · " + s.id.slice(0, 6), s.id));
    if (!sel.options.length) {
      $("boardInfo").textContent = "请打开工程并切换到原理图页，然后刷新窗口。";
      return;
    }
    if (sel.options.length > 1) {
      sel.selectedIndex = -1;
      $("boardInfo").textContent = "请选择一个工程窗口。";
      return;
    }
    await syncBoard(true);
  } catch (e) {
    $("boardInfo").textContent = e.message;
  }
}
$("boardOpen").onclick = () => {
  boardDialog.showModal();
  discover();
};
$("boardClose").onclick = () => boardDialog.close();
boardDialog.onclose = () => {
  clearTimeout(timer);
  $("poll").checked = $("autoPrepare").checked = false;
};
$("discover").onclick = discover;
$("session").onchange = () => syncBoard(true);
$("sync").onclick = () => syncBoard();
$("prepare").onclick = () => syncBoard(false, true);
$("poll").onchange = schedule;
$("partFilter").oninput = drawBoard;
$("chipsOnly").onchange = drawBoard;

function showPower(data) {
  const host = $("powerResult");
  const labels = { conflict: "异常", partial: "待核实", unverified: "无法验证", checked: "已查项无差异" };
  host.replaceChildren(el("strong", Object.entries(data.counts)
    .map(([k, count]) => labels[k] + " " + count).join(" · ")));
  if (data.unknown_voltages.length)
    host.append(el("p", "缺少电压声明 · " + data.unknown_voltages.join("、")));
  for (const msg of [data.warning, ...data.pending, data.notice])
    if (msg) host.append(el("p", msg));
  for (const p of data.parts) {
    const card = el("details");
    card.open = p.status === "conflict";
    card.dataset.status = p.status;
    card.append(el("summary", [p.ref, labels[p.status], p.model, p.code, p.package].filter(Boolean).join(" · ")));
    for (const pin of p.power_pins) {
      const net = pin.net === null ? "连接未知" : pin.net || "未连接";
      const volts = pin.voltage_v == null ? "" : " · " + pin.voltage_v + " V";
      card.append(el("p", (pin.manual_only ? "候选 · " : "") + pin.pin + " 脚 " + pin.name + " → " + net + volts + " · p." + pin.page));
    }
    if (p.supply)
      card.append(el("p", "推荐 " + p.supply.rail + " " + p.supply.min_v + "–" + p.supply.max_v + " V · p." + p.supply.page));
    for (const issue of p.issues)
      card.append(el("p", issue.message + " · p." + issue.page, "powerIssue"));
    for (const msg of p.pending) card.append(el("p", "待核实 · " + msg));
    host.append(card);
  }
}
$("railValues").oninput = () => $("powerResult").replaceChildren();
$("powerRun").onclick = async () => {
  if (inFlight) return;
  if (!snapshot || !$("session").value) return notify("请先同步工程");
  $("poll").checked = false;
  clearTimeout(timer);
  inFlight = true;
  const controls = ["discover", "session", "sync", "prepare", "powerRun", "railValues", "poll"];
  controls.forEach((id) => ($(id).disabled = true));
  $("powerResult").textContent = "正在重新读取工程并核对手册…";
  try {
    showPower(await api("power", {
      session: $("session").value,
      voltages: $("railValues").value.trim() || "{}",
    }));
  } catch (e) {
    $("powerResult").textContent = e.message;
  } finally {
    inFlight = false;
    controls.forEach((id) => ($(id).disabled = false));
  }
};
