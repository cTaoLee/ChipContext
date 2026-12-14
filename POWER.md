# 工程供电风险报告

从一份原理图网表读取所有 U、IC 加数字和可选单字母后缀的位号。每次检查读取一次工程快照，复用本地手册和[单器件约束](PARTS.md)。结果只覆盖列出的供电项目。网名不能证明电压，GND 也需声明。

## 从样例开始

在仓库根目录执行。首次使用加 `--prepare` 按编号获取缺失手册，已有缓存可省略该参数并使用 `uv run --offline --locked`。

~~~sh
uv run --locked python -m chipcontext power --board examples/power-demo.enet --prepare --voltages examples/power-volts.json
uv run --locked python -m chipcontext ui --board examples/power-demo.enet --open
~~~

网页打开「EDA 工程 → 供电风险报告」。需要手册时先点「获取缺失芯片手册」。先留空检查，查看缺少电压声明的网络，再粘贴 [电压声明](examples/power-volts.json) 并重新检查。检查会暂停自动同步，重新同步会清空报告。报告与器件筛选无关。

[合成网表](examples/power-demo.enet) 故意含故障，脚号按逆序写入。使用[固定指纹](examples/part-probes.json)的 C10090 手册，应得到以下结果。引脚表在 PDF 第 3 页，推荐范围在第 4 页。退出码 2 符合预期。

| 位号 | 结果 | 原因 |
| --- | --- | --- |
| U1 | checked | 地 0 V，正电源 3.3 V，已查项无差异 |
| U2 | conflict | 第 7、14 脚的声明电压与接地和供电要求不符 |
| U3 | partial | +5V 未声明，保留未知 |
| U4 | unverified | 无可核实的型号和料号 |
| U5 | conflict | 正电源和地同网，且声明值低于推荐下限 |
| U6 | conflict | 正电源脚明确未连接 |
| U7 | conflict | 声明 7 V，超过推荐上限 |

## 连接工程

在嘉立创 EDA 专业版打开目标原理图页。仅有一个窗口可用 auto，多个窗口请先运行 sessions 再指定会话 ID。离线可用 `--board 文件.enet` 代替 `--session auto`，文件须为 JLCEDA JSON。命令不会写入、切换、保存或关闭工程。

~~~sh
uv run --locked python -m chipcontext sessions
uv run --locked python -m chipcontext power --session auto
uv run --locked python -m chipcontext serve --session auto
~~~

最后一条供 MCP 客户端启动。沿用 [跨客户端配置](README.md#连接-agent)，通过启动参数固定网表或窗口，工具不接受路径或会话参数。先调用 `review_project` 传 `{}`，再按实际情况传入以下形式的参数。

~~~json
{"voltages":{"GND":0,"+3V3":3.3},"prepare":false}
~~~

命令行 `--voltages` 文件只写内层对象，传 `-` 从标准输入读取。网名区分大小写，值为相对器件地的伏特数，不能是字符串。不同参考地、随时间变化的电源和带条件的工作模式需分别核查。未匹配的声明会提示。不要把样例电压直接套在工程上。

实时模式通过 lceda-pro 等待 waitForAllDocsConsistent，调用 getNetlistFile 获取 JLCEDA 网表，核对前后图页和工程 ID。缺编号时沿用原有器件库精确型号查询。按需准备手册仅用 C 编号查询，离线网表默认不联网。MCP 宿主能看到报告中的网络名和器件资料，涉及私有设计时可直接用本地命令行或网页。报告请保存在仓库外。

## 判断边界

- 依据 [EasyEDA 官方 .enet 规范](https://github.com/easyeda/easyeda-netlist-format/blob/main/easyeda-pro-netlist-format.md)，优先读取 FootprintName，Footprint 可能只是 ID。去掉库前缀和下划线尺寸后缀用于查表。实际焊盘、封装变体与订货型号仍需核实。
- 按 pinInfoMap 键排序并交叉核对存在的 number 和 props 中的 Pin Number。仅支持 1 起连续编号、最多 128 脚。球栅坐标、编号冲突、缺表等保留为未验证。net 空字符串表示未连接，字段缺失或歧义为未知，字面名 NC 仍作为网络处理。
- issues 记录差异和页码，power_pins 列出脚号、网名和电压，unknown_voltages 汇总需补充声明的网络。manual_tables 和 manual_only 仅给出人工查表线索，可能含脚注、方向或变体条件。即使填入电压也不能借此判为合格。请按 sha256 核对手册版本，用 structure 和 page_image 查看原表。
- 退出码 0 表示所有识别出的芯片已查项无差异，2 表示至少一处冲突，3 表示仍待核实或无法验证，读取失败为 1。冲突和待核实项可同时存在。非 U/IC 位号、信号连接、带载能力、稳压器压差、上电时序和实测电压不在检查范围内。

## 复现开发验证

~~~sh
uv run --locked python -m unittest
uv run --locked python smoke.py
uv run --locked python evaluate_parts.py
~~~

另可下载[官方复杂样例](https://github.com/easyeda/easyeda-netlist-format/blob/main/example/easyeda-pro-netlist-example-complex.enet) 到仓库外，再用 power --board 读取。验证文件 SHA-256 为 `9b358c4b5899638fcd34b4c4ab4dd0f8cf0088d0c90fcb465c5ed86d70175a18`，共 496 个器件，识别 22 个 U/IC 位号。空缓存不获取手册时，22 个均未验证。该样例验证导入和保守处理，不代表电气检查覆盖率。
