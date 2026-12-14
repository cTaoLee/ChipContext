# 单器件约束检查 · 0.9.0

芯知现在能从已缓存的中英文手册表格中提取引脚和推荐供电范围。无需先为器件编写电路模板。适用范围是引脚连续编号、正电源和 GND 关系明确的单器件。检查结果只覆盖报告中的项目。

多器件工程可使用[工程供电风险报告](POWER.md)，自动读取物理脚号与网络。

## 快速验证

在文档库获取 C10090 并选中，打开「AI 接入 → 器件约束」，填写 `SOIC-14`。先留空输入查看证据，然后粘贴[反接样例](examples/part-fault.json)。在这个例子中，第 7 脚所在网络声明为 3.3 V，第 14 脚所在网络声明为 0 V。核对[原厂 SN74HC00 手册](https://www.ti.com/lit/ds/symlink/sn74hc00.pdf)的引脚与推荐运行条件，能定位到两处差异。

MCP 调用 `review_part` 时可使用以下参数。命令行 `--connections` 文件和界面的输入框只填写 `connections` 的内容。

~~~json
{
  "code": "C10090",
  "package": "SOIC-14",
  "expected_model": "SN74HC00DR",
  "connections": {
    "pins": ["A1","B1","Y1","A2","B2","Y2","GROUND","Y3","A3","B3","Y4","A4","B4","VLOGIC"],
    "voltages": {"GROUND": 0, "VLOGIC": 3.3}
  }
}
~~~

- `code` 可用立创 C 编号或本地 L 编号。先用 `prepare_context` 或文档库准备手册。检查时仅读取缓存，核对 PDF 指纹和索引。如传入 `expected_model`，还会校验缓存的型号。请自行确认导入的手册属于该器件。
- `package` 填手册标明的封装，例如 SOIC-14、SOT-23-5。只有表格标题明确关联时才可用 DBV 等封装代码。程序按调用者选择的封装查表，不能保证订货后缀与该封装相符。省略封装会保留引脚待核实提示。
- 省略 `connections` 可只提取约束。只想查电压时可传 `{"supply_v":3.3}`，不能同时传 `pins`。该项只比较声明值与表格范围，无法验证稳压器压差、输出带载能力或实际工作状态。
- `pins` 从第 1 脚起填入网络名，未连接用 NC。网络名区分大小写。`voltages` 为这些网络相对器件地的电压，单位 V，数值不加引号。缺少声明时不从网络名推测电压。可另传 `pin_names` 数组核对符号脚名，名称不同时还需判断别名和极性。
- 输入最多 128 个脚，文本输入不超过 16384 字符。CLI 可用 `--connections -` 读取标准输入。MCP 和界面均不会写入工程。

## 如何读报告

| 状态 | CLI 退出码 | 解读 |
| --- | ---: | --- |
| extracted | 0 | 已提取引脚与供电信息，未做接线检查 |
| checked | 0 | 已执行的检查项未发现差异 |
| conflict | 2 | 存在脚数、脚名、供电或接地差异，同时查看待核实项 |
| partial | 3 | 只提取到部分证据，或需要补充电压、核实重名引脚等 |
| unverified | 3 | 缺少可用的结构化证据 |

`checked` 数组记录实际检查项，`issues` 定位差异，`pending` 列出未确认的部分。用 `pinout`、`supply` 的 PDF 页码、表号和行号查原文，列号从 1 起。部分封装别名另附关联页。通过 `structure` 核对表格，通过 `page_image` 核对原图。

只使用文本层和按页提取的表格。绝对最大额定值、典型值单列和 OCR 猜测不会当作推荐供电上下限。遇到多组供电范围、无法区分的型号条件、脚号缺失或冲突，保留人工核实项。最多分析 20 个候选页。无表格线、扫描件、跨页表、负电源、多电源域和球栅坐标均可能缺少结果。PDF 文本层可能丢失上划线，提取结果不能证明信号极性。程序不验证任意信号线的目的端，也不自动修改连接。

## 开发样本验证

[评测脚本](evaluate_parts.py)与[固定手册指纹](examples/part-probes.json)独立于运行时代码。下面 6 款器件均没有使用 0.8 的电路模板。每款执行 9 次检查，分别覆盖 3.3 V、推荐上下限、低于下限、高于上限、电源与地反接、同网短接、电源未连接和多出一个脚。54 次均得到预期的差异集合。脚本还核对供电脚、范围和页码。这里的页码指固定 PDF，原厂在线版本可能不同。

| 料号 | 资料与封装 | 引脚页 / 推荐供电页 |
| --- | --- | --- |
| C10090 | [SN74HC00DR](https://www.ti.com/lit/ds/symlink/sn74hc00.pdf) · SOIC-14 | 3 / 4 |
| C6820 | [SN74HC14DR](https://www.ti.com/lit/ds/symlink/sn74hc14.pdf) · SOIC-14 | 3 / 4 |
| C61060 | [SN74HC165DR](https://www.ti.com/lit/ds/symlink/sn74hc165.pdf) · SOIC-16 | 3 / 4 |
| C2862740 | [TPS7A2033PDBVR](https://www.ti.com/lit/ds/symlink/tps7a20.pdf) · SOT-23-5 | 4 / 5 |
| C29006 | [TPS60401DBVR](https://www.ti.com/lit/ds/symlink/tps60401.pdf) · DBV | 3 / 4 |
| C7972 | [LMV321IDBVR](https://www.ti.com/lit/ds/symlink/lmv321.pdf) · SOT-23-5，限单电源 | 3 / 5 |

SN74HC165DR 的两个输出在文本层同名，因此电源测试符合预期时仍返回 `partial`。另有 7 个保守处理样例，LM358DR 和 INA219AIDCNR 只取得引脚列，SN74HC595DR、W25Q32JVSSIQ、RP2040、STM32F103C8T6 和 AMS1117-3.3 在指定输入下均未形成可用的约束组合。这些是开发中选取的样例，不能推算任意芯片的覆盖率或准确率。

~~~sh
uv run --locked python evaluate_parts.py
~~~

已有缓存时可完全离线执行。加 `--fetch` 可尝试下载缺失的公开手册，版本或型号与固定样例不同时停止评测。无需大模型密钥。
