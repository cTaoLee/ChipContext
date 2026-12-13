"use strict";
function referencePanel(result) {
  const d = result.selected;
  const select = $("design");
  select.replaceChildren();
  $("copyBrief").disabled = $("saveBrief").disabled = !d;
  if (!d) {
    select.add(new Option("未定位到参考电路", ""));
    const a = card("未识别到电路图注");
    a.append(
      el(
        "p",
        "可在原页中查找应用电路。扫描件请先识别对应页的文字，再返回这里查看。",
      ),
    );
    return;
  }
  for (const option of result.designs) {
    select.add(
      new Option(
        "P" + option.page + "  ·  " + option.title,
        option.id,
        false,
        d.id === option.id,
      ),
    );
  }
  select.onchange = () => view(0, 0, select.value);
  $("copyBrief").onclick = async () => {
    try {
      await navigator.clipboard.writeText(result.markdown);
      notify("已复制 Markdown");
    } catch {
      notify("无法访问剪贴板，请下载 Markdown");
    }
  };
  $("saveBrief").onclick = () => {
    const a = el("a");
    a.href = URL.createObjectURL(
      new Blob([result.markdown], { type: "text/markdown;charset=utf-8" }),
    );
    a.download = result.code + "-" + d.id + ".md";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  const jump = (n) => {
    mode = "page";
    nav("tabs", mode);
    go(n);
  };
  const main = card(d.title);
  const tools = el("div", null, "referenceActions");
  tools.append(
    el("span", d.scope, "scope"),
    el("span", d.image_kind === "crop" ? "局部原图" : "整页预览"),
    el("span", null, "grow"),
    btn("原页 P" + d.page, () => jump(d.page)),
  );
  if (d.text_page !== d.page)
    tools.append(btn("说明 P" + d.text_page, () => jump(d.text_page)));
  main.append(tools);
  const ocrResult = d.diagram_ocr;
  if (ocrResult) {
    main.append(
      el(
        "p",
        "目标 " +
          result.model +
          "  ·  图中候选 " +
          (ocrResult.model_labels.join("、") || "未识别") +
          "。" +
          ocrResult.warning,
        ocrResult.other_labels.length ? "caution" : "",
      ),
    );
  } else if (d.image_kind === "crop") {
    const scan = btn("识别图中型号与位号", () => {
      if (!ocr) {
        notify("请用 --extra ocr 启动 OCR");
        return;
      }
      view(0, 0, d.id, true);
    });
    tools.append(scan);
  }
  const im = el("img", null, "refimage");
  im.alt = d.title;
  im.src =
    "/reference?" +
    new URLSearchParams({
      code: result.code,
      design: d.id,
      sha256: result.sha256,
    });
  im.onerror = () =>
    im.replaceWith(el("p", "图像加载失败，请返回原页核对或刷新清单。"));
  main.append(im);
  if (ocrResult?.reference_labels.length)
    main.append(
      el("p", "图中位号候选  ·  " + ocrResult.reference_labels.join("、")),
    );
  const summary = card("设计依据  ·  P" + d.text_page);
  const omissions = [
    ...new Set(
      d.components
        .filter((x) => x.hint === "omission_mentioned")
        .map((x) => x.ref),
    ),
  ];
  if (omissions.length)
    summary.append(
      el(
        "p",
        "正文提及可省略的器件，请核对条件  ·  " + omissions.join("、"),
        "caution",
      ),
    );
  const notes = new Set(
    [...d.connections, ...d.components, ...d.parameters]
      .map((v) => v.evidence)
      .concat(d.notes),
  );
  if (!notes.size)
    summary.append(el("p", d.excerpt || "未找到可归属的说明，请核对原页。"));
  for (const line of notes) summary.append(el("p", line));
  if (d.target_pinout) {
    const pins = card(
      "目标引脚候选  ·  " + result.model + " / " + d.target_pinout.package,
    );
    pins.append(
      grid(
        [["引脚", "名称", "手册页码"]],
        d.target_pinout.pins.map((p) => [p.pin, p.name, p.page]),
      ),
    );
  }
  const more = el("details");
  more.append(el("summary", "查看 Markdown"), el("pre", result.markdown));
  summary.append(more);
  main.append(el("small", result.warning));
}
