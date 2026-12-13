"use strict";
const $ = (id) => document.getElementById(id);
const el = (tag, text, cls) => {
  const e = document.createElement(tag);
  if (text != null) e.textContent = text;
  if (cls) e.className = cls;
  return e;
};
const btn = (label, fn) => {
  const b = el("button", label);
  b.onclick = fn;
  return b;
};
let docs = [],
  current,
  page = 1,
  mode = "page",
  filter = "all",
  source = "online",
  zoom = false,
  request = 0,
  ocr = false,
  noticeTimer;
function notify(text) {
  clearTimeout(noticeTimer);
  $("notice").hidden = false;
  $("notice").textContent = text;
  noticeTimer = setTimeout(() => ($("notice").hidden = true), 5000);
}
async function api(name, args = {}, body) {
  const reply = await fetch("/api/" + name, {
    method: "POST",
    headers: { "X-ChipContext": "1" },
    body: body ?? JSON.stringify(args),
  });
  const value = await reply.json();
  if (!reply.ok) throw Error(value.error);
  return value;
}
function nav(id, key) {
  for (const b of $(id).children)
    b.classList.toggle("on", b.dataset.key === key);
}
function wire(id, fn) {
  $(id).onclick = (e) => {
    let k = e.target.dataset.key;
    if (k) {
      nav(id, k);
      fn(k);
    }
  };
}
function mb(n) {
  return (n / 1e6).toFixed(2) + " MB";
}
function list() {
  const q = $("filter").value.toLowerCase().trim();
  $("list").replaceChildren();
  for (const d of docs) {
    if (!(d.code + " " + d.model).toLowerCase().includes(q)) continue;
    if (
      (filter === "local" && d.source !== "local") ||
      (filter === "structured" && !d.structure_pages.length) ||
      (filter === "ocr" && !d.ocr_pages.length)
    )
      continue;
    const item = btn("", () => select(d));
    item.className = "doc" + (current?.code === d.code ? " on" : "");
    const info = el("div");
    info.append(
      el("strong", d.model),
      el(
        "small",
        d.code + "  ·  " + d.page_count + " 页  ·  " + mb(d.pdf_bytes),
      ),
    );
    item.append(el("span", "PDF", "badge"), info);
    $("list").append(item);
  }
  if (!$("list").childElementCount) $("list").append(el("p", "暂无匹配文档"));
}
async function library(code) {
  const data = await api("library");
  ocr = data.ocr_enabled;
  docs = data.documents.filter((d) => d.status === "ready");
  $("total").textContent = docs.length;
  $("state").textContent = "本地服务在线";
  $("foot").textContent =
    "永久缓存  ·  " +
    docs.reduce((s, d) => s + d.page_count, 0) +
    " 页  ·  " +
    mb(docs.reduce((s, d) => s + d.pdf_bytes, 0)) +
    (data.documents.length > docs.length ? "  ·  有文件缺失" : "");
  const d =
    docs.find((x) => x.code === code) ||
    docs.find((x) => x.code === "C2977777") ||
    docs[0];
  $("empty").hidden = !!d;
  $("reader").hidden = !d;
  if (!d) {
    current = null;
    list();
    return;
  }

  select(d);
}
function select(d) {
  current = d;
  page = 1;
  mode = "page";
  zoom = false;
  nav("tabs", mode);
  list();
  $("name").textContent = d.model;
  $("check").hidden = d.source === "local";
  $("refresh").hidden = true;
  $("sub").textContent =
    d.code +
    "  ·  " +
    d.page_count +
    " 页  ·  " +
    mb(d.pdf_bytes) +
    "  ·  " +
    new Date(d.indexed).toLocaleDateString() +
    " 收录  ·  ";
  if (d.source === "local") $("sub").append("本地导入");
  else {
    let a = el("a", "嘉立创详情 ↗");
    a.href = "https://jlcpcb.com/partdetail/" + d.code;
    a.target = "_blank";
    a.rel = "noreferrer";
    $("sub").append(a);
  }
  $("sub").title = "SHA-256 " + d.sha256;
  $("matches").hidden = true;
  $("query").value = "";
  view();
}
const pane = $("pane");
function card(title) {
  let a = el("article");
  a.append(el("h3", title));
  pane.append(a);
  return a;
}
function grid(headers, rows) {
  let t = el("table");
  for (const [i, r] of [...headers, ...rows].entries()) {
    let tr = el("tr");
    for (let c of r) tr.append(el(i < headers.length ? "th" : "td", c ?? "—"));
    t.append(tr);
  }
  return t;
}
async function view(table = 0, offset = 0, design = "", analyze_image = false) {
  const reference = mode === "reference";
  $("designbar").hidden = !reference;
  document.querySelector(".bar").hidden = reference;
  $("scan").hidden = reference;
  if (reference) {
    $("matches").hidden = true;
    $("design").disabled =
      $("copyBrief").disabled =
      $("saveBrief").disabled =
        true;
  }
  const id = ++request;
  const d = current;
  const opts = { code: d.code, page, table, offset };
  $("page").value = page;
  $("count").textContent = "/ " + d.page_count;
  $("prev").disabled = page === 1;
  $("next").disabled = page === d.page_count;
  $("zoom").hidden = mode !== "page";
  $("zoom").textContent = zoom ? "适应宽度" : "放大";
  $("scan").textContent = d.ocr_pages.includes(page)
    ? "查看 OCR"
    : "识别本页 OCR";
  pane.replaceChildren();
  pane.scrollTop = 0;
  pane.scrollLeft = 0;
  if (mode === "page") {
    const im = el("img");
    im.className = zoom ? "wide" : "";
    im.alt = d.model + " · 第 " + page + " 页";
    im.src = "/page?" + new URLSearchParams({ code: d.code, page });
    im.onerror = () => {
      if (id === request) notify("原页加载失败");
    };
    pane.append(im);
    return;
  }
  pane.textContent = "正在读取…";
  try {
    if (reference) {
      Object.assign(opts, { design, analyze_image });
      if (analyze_image) pane.textContent = "正在本机识别图中型号与位号…";
    }
    const r = await api(mode, opts);
    if (id !== request) return;
    pane.replaceChildren();
    if (reference) {
      $("design").disabled = false;
      referencePanel(r);
      return;
    }
    if (mode === "text") {
      if (r.suspect)
        pane.append(
          el(
            "p",
            r.ocr
              ? "本页原始文字可能乱码。已优先展示 OCR，请核对原图。"
              : "本页原始文字可能乱码，建议点击「识别本页 OCR」。",
            "caution",
          ),
        );
      if (r.ocr) {
        let a = card("OCR 识别 · " + r.ocr.lines + " 段");
        a.append(
          el(
            "p",
            r.ocr.low_confidence +
              " 段置信度低于 85%。请核对负号、小数点及单位。",
          ),
          el("pre", r.ocr.text),
        );
      }
      const a = card("原始文本 · 第 " + page + " 页");
      a.append(el("pre", r.text || "未发现文字层，可点击「识别本页 OCR」。"));
      return;
    }
    if (!d.structure_pages.includes(page)) {
      d.structure_pages.push(page);
      list();
    }
    if (table) {
      let a = card("表 " + table);
      a.append(
        btn("返回目录", () => view()),
        el("p", r.caption),
        grid(r.headers, r.rows),
      );
      if (r.review_rows?.length)
        a.append(el("p", "请复核原表行号 " + r.review_rows.join("、")));
      if (r.other_variant_rows?.length)
        a.append(el("p", "其他型号行号 " + r.other_variant_rows.join("、")));
      if (offset) a.append(btn("上一组", () => view(table, offset - 12)));
      if (r.next_offset != null)
        a.append(btn("下一组", () => view(table, r.next_offset)));
      if (r.candidates?.length)
        card("参数候选 · 请核对原页条件").append(
          el("pre", JSON.stringify(r.candidates, null, 2)),
        );
      return;
    }
    if (r.pinout) {
      const a = card(r.pinout.package + " · 引脚候选");
      a.append(
        grid(
          [["编号", "名称", "来源页"]],
          r.pinout.pins.map((p) => [p.pin, p.name, p.page]),
        ),
      );
    }
    const a = card("第 " + page + " 页 · " + r.tables.length + " 张表");
    a.append(el("p", r.warning));
    if (!r.tables.length)
      a.append(el("p", "未找到可提取的网格，请查看原页或文本。"));
    for (const t of r.tables) {
      a.append(
        btn("表 " + t.table + " · " + t.row_count + " 行", () => view(t.table)),
        el("p", t.notice || t.caption || "未标注表名"),
      );
    }
  } catch (e) {
    if (id === request) {
      pane.textContent = e.message;
      if (reference) pane.append(btn("重新查看目录", () => view()));
    }
  }
}
function go(n) {
  if (Number.isInteger(n) && n >= 1 && n <= current.page_count) {
    page = n;
    view();
  } else $("page").value = page;
}
$("page").onchange = () => go(Number($("page").value));
$("page").onkeydown = (e) => {
  if (e.key === "Enter") e.target.blur();
};
$("prev").onclick = () => go(page - 1);
$("next").onclick = () => go(page + 1);
$("zoom").onclick = () => {
  zoom = !zoom;
  view();
};
wire("tabs", (k) => {
  mode = k;
  view();
});
wire("filters", (k) => {
  filter = k;
  list();
});
$("filter").oninput = list;
$("reload").onclick = () =>
  library(current?.code).catch((e) => notify(e.message));
$("find").onsubmit = async (e) => {
  e.preventDefault();
  const query = $("query").value.trim(),
    code = current.code;
  const box = $("matches");
  box.hidden = !query;
  if (!query) return;
  try {
    const r = await api("find", { code, query });
    if (current.code !== code || query !== $("query").value.trim()) return;
    box.textContent = r.pages.length + " 页匹配";
    for (const n of r.pages) box.append(btn("第 " + n + " 页", () => go(n)));
    if (r.pages.length) go(r.pages[0]);
  } catch (e) {
    notify(e.message);
  }
};
async function busy(button, label, fn) {
  const b = $(button),
    text = b.textContent;
  b.disabled = true;
  b.textContent = label;
  try {
    await fn();
  } catch (e) {
    notify(e.message);
  } finally {
    b.disabled = false;
    b.textContent = text;
    if (button === "scan")
      b.textContent = current.ocr_pages.includes(page)
        ? "查看 OCR"
        : "识别本页 OCR";
  }
}
$("scan").onclick = () =>
  busy("scan", "正在识别…", async () => {
    const code = current.code,
      n = page;
    if (!current.ocr_pages.includes(n)) {
      if (!ocr) throw Error("请用 uv run --extra ocr chipcontext ui 启动 OCR");
      await api("ocr", { code, page: n });
      if (current.code !== code) return;
      current.ocr_pages.push(n);
      list();
    }
    if (page === n) {
      mode = "text";
      nav("tabs", mode);
      view();
    }
  });
$("check").onclick = () =>
  busy("check", "正在比对…", async () => {
    const code = current.code,
      r = await api("check", { code });
    if (current.code !== code) return;
    $("refresh").hidden = r.status !== "content_changed";
    notify(
      {
        unchanged: "与平台文件一致",
        model_changed: "型号有变化，未替换本地文件",
        content_changed: "文件内容有变化，可手动更新",
      }[r.status],
    );
  });
$("refresh").onclick = () =>
  busy("refresh", "更新中…", async () => {
    const code = current.code;
    await api("fetch", { code, refresh: true });
    if (current.code === code) await library(code);
  });
function sourceMode(k) {
  source = k;
  const f = k === "file";
  $("fields").hidden = !f;
  $("file").required = $("model").required = f;
  $("code").required = !f;
  $("codeLabel").textContent = f ? "立创编号（可选）" : "立创编号";
  $("error").textContent = "";
  $("hint").textContent = f
    ? "PDF 不超过 96 MB。留空编号时自动生成本地编号，文件保留在本机。"
    : "按编号下载嘉立创提供的手册，已缓存的文档会直接打开。";
  $("submit").textContent = f ? "导入文档" : "获取文档";
}
wire("source", sourceMode);
sourceMode("online");
$("add").onclick = () => $("dialog").showModal();
$("close").onclick = () => $("dialog").close();
$("upload").onsubmit = async (e) => {
  e.preventDefault();
  const code = $("code").value.trim().toUpperCase(),
    model = $("model").value.trim(),
    f = $("file").files[0];
  $("error").textContent = "";
  const form = $("upload");
  const controls = [...form.querySelectorAll("button,input")];
  try {
    if ((code || source === "online") && !/^C[0-9]{1,12}$/.test(code))
      throw Error("请输入有效的立创编号");
    if (source === "file" && (!f || f.size > 96000000 || !model))
      throw Error("请选择有效文件并填写型号");
    controls.forEach((b) => (b.disabled = true));
    $("submit").textContent = "正在获取并建立索引…";
    const r =
      source === "file"
        ? await api("import?" + new URLSearchParams({ code, model }), {}, f)
        : await api("fetch", { code });
    $("dialog").close();
    form.reset();
    $("filter").value = "";
    filter = "all";
    nav("filters", filter);
    await library(r.code);
  } catch (err) {
    $("error").textContent = err.message;
  } finally {
    controls.forEach((b) => (b.disabled = false));
    $("submit").textContent = source === "file" ? "导入文档" : "获取文档";
  }
};
library().catch((e) => {
  $("state").textContent = "加载失败";
  notify(e.message);
});
