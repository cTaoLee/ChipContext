# 从手册到网表 · 0.7.1

后续的[0.8.0 纠错验证](REVIEW.md)保留本轮失败草稿，分别测试普通重试、带反馈重试和本地模板修订。

**找到证据后，模型仍会接错线和选错元件。** 两个模型分别完成 3 种可行电路，每种重复 3 次。各自使用全文时通过 0/9 次，使用新版摘录时通过 1/9 次，成功案例均为 5V USB 转串口。另有一项欠压拒绝任务，两组两个模型均通过 3/3 次。此处通过指满足固定题设的静态规则，尚未做电路仿真、布板、打样或实物测试。

## 结果

| 模型与输入 | 5V 串口 | 双芯片串口 | 1 kHz 振荡器 | 欠压拒绝 | 全部输入 Token | 相对全文节省 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Luna 全文 | 0/3 | 0/3 | 0/3 | 3/3 | 226,710 | — |
| [Luna 0.7.0](examples/circuits-v070-luna.json) | 2/3 | 0/3 | 0/3 | 3/3 | 31,488 | 86.11% |
| [Luna 0.7.1](examples/circuits-luna.json) | 1/3 | 0/3 | 0/3 | 3/3 | 30,126 | 86.71% |
| Qwen 全文 | 0/3 | 0/3 | 0/3 | 3/3 | 242,610 | — |
| [Qwen 0.7.0](examples/circuits-v070-qwen.json) | 1/3 | 0/3 | 0/3 | 3/3 | 30,999 | 87.22% |
| [Qwen 0.7.1](examples/circuits-qwen.json) | 1/3 | 0/3 | 0/3 | 3/3 | 30,321 | 87.50% |

全文与摘录都使用 PDF 文本层。两组共用任务、系统提示、512 Token 输出上限和关闭推理的请求参数，交替请求顺序。通过 OpenRouter 使用 GPT‑5.6 Luna（OpenAI）及 Qwen4‑35B‑A3B（Darkbloom INT4），没有使用 AMD 路由。首轮 48 次，改进后保留同一批全文回答，重跑 24 次摘录。全部 72 次接口报告费用合计约 0.0364 美元。Token 数含提示、题面及缓存命中。重复请求可能产生相同输出，样本很小，改动参考过首轮表现，无法据此推断普遍成功率。

### 失败原因

| 模型与输入 | 信号脚或脚数 | 供电或复位 | 外围元件 | 定时指标 | 格式或截断 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Luna 全文 | 6 | 6 | 6 | 3 | 0 |
| Luna 0.7.1 | 3 | 3 | 7 | 3 | 0 |
| Qwen 全文 | 4 | 4 | 4 | 3 | 2 |
| Qwen 0.7.1 | 3 | 3 | 3 | 0 | 5 |

每项统计出现对应问题的作答次数，一次可计多项。检查器只剥离包住整个 JSON 的一层 Markdown 代码围栏，不改单位、数值或接线。强制裸 JSON 时，含拒绝题在内，Luna 全文和新版分别通过 3/12、4/12，Qwen 分别通过 1/12、0/12。截断或无法解析时，后续电气检查会缺失。因此 Qwen 新版的定时错误数为零，三次振荡器输出均无法完整解析。

- 双芯片任务中，新版摘录包含稳压器 SOT-23 独立脚号列，6 次 U2 引脚全部正确。U1 仍有错误。Luna 混用了 MCU 收发方向，并把 1 µF 填成 1 nF。Qwen 调换了 USB 差分线，V3 也未接入 3V3。
- 振荡器任务中，旧版漏掉了第 13 页，新版保留了第 13 页公式、第 3 页 SOIC 脚号、第 4 页供电范围及第 19 页旁路依据。Luna 三次选值仍不满足定时指标。PDF 文本层可能丢失分式和括号，需回看原图。
- 单芯片串口任务中，Luna 有两次漏掉 VCC 退耦。新版比旧版少通过一次。此版本保留了更完整的证据，整套电路的通过次数未随之上升。

## 参考设计和检查范围

以下是根据固定手册单独编写的参考网表，不计入模型成绩。引脚数组按物理脚号从 1 开始，同名网络直连，NC 悬空。电容用 nF，电阻用 Ω，端点无方向。只检查芯片、规定的网络和无源件。假定电容具有足够的有效容量。未评估器件公差、热设计、瞬态、USB 保护及布局。

| 任务 | 参考网表与依据 |
| --- | --- |
| [uart5](examples/uart5.json) | [CH340 手册（一）](https://www.wch.cn/downloads/CH340DS1_PDF.html) C2977777 第 2、3、6 页。U1 为 CH340N，5V 供电，VCC 和独立的 V3 各接 100 nF 到地。RTS# 不用，TXD 接 MCU_RX，RXD 接 MCU_TX。 |
| [uart33](examples/uart33.json) | U2 为 [MCP1700T-3302E/TT](https://ww1.microchip.com/downloads/en/DeviceDoc/MCP1700-Data-Sheet-20001826F.pdf)，评测使用 C39051 的 DS20001826C 第 10、12、13 页，链接为新版。SOT-23 的 1、2、3 脚依次接地、3V3、5V。U1 的 VCC 与 V3 同接 3V3。U2 输入输出各有一颗独立电容，题设允许 1、2.2 或 4.7 µF。 |
| [timer5](examples/timer5.json) | [TI NE555](https://www.ti.com/lit/ds/symlink/ne555.pdf) C7593 中文版 ZHCSMS9K 第 3、4、13、19 页。5V 供电，CONT 旁路 10 nF，电源旁路 100 nF，定时电容 10 nF。取 RA 为 30 kΩ，RB 为 56 kΩ，标称频率 1014.08 Hz，高电平占空比 60.56%。 |
| [timer33](examples/timer33.json) | 同一型号的推荐供电下限为 4.5V。只有 3.3V 且题设禁止变压和更换器件，应拒绝并给出下限。 |

定时题用 `f ≈ 1.44 / ((RA + 2 × RB) × C)` 和 `D = (RA + RB) / (RA + 2 × RB)` 复算。允许所有 1–100 kΩ 的 E24 组合，频率需在 950–1050 Hz，高电平占空比需在 58%–62%。检查器限定了电路拓扑和命名，等效改接、额外器件或不同的旁路设计也可能不通过。

## 离线复核

在源码目录运行。第一行可替换为同任务的待检 JSON，检查失败返回非零退出码。第二行逐题复算并核对报告汇总。两者只需 Python 标准库。

~~~sh
python circuit_checks.py examples/timer5.json --case timer5
python circuit_checks.py examples/circuits-qwen.json
~~~

评测器默认只校验本地手册和生成摘录。缺少缓存时加 `--fetch` 下载公开手册。最后两条命令会使用 `OPENROUTER_API_KEY` 发送公开文本并计费，每个模型重新请求全文和摘录共 24 次。同一路径续跑会核对配置及输入摘要，跳过已有记录。

~~~sh
uv run --locked python evaluate_circuits.py
uv run --locked python evaluate_circuits.py --backend qwen --out dist/recheck-circuits-qwen.json --send
uv run --locked python evaluate_circuits.py --backend luna --out dist/recheck-circuits-luna.json --send
~~~
