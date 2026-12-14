# 芯知 0.10.0a1 试用清单

先用一份公开手册验证从下载到引用的全过程，再换一个你熟悉的器件。无需注册或配置模型密钥。仓库不附带厂商 PDF。

试用新版可先查看 [ADS1299 芯片档案](PROFILE.md) 和 [工程供电风险报告](POWER.md)。

## 安装 Skill 和 MCP

**想让 AI 自动完成安装？** [复制这句安装口令](INSTALL.md)，发给当前工程中的 AI 编程助手。

**Windows** 请完整解压到固定的可写目录，双击「一键安装.cmd」。按提示选择 AI 客户端，粘贴或拖入你用 AI 打开的工程目录，按需启用嘉立创 EDA 联动。首次使用需要联网准备 uv、Python 3.13 和 OCR 依赖。安装器不会安装 EDA 或更改系统 PATH。

**终端或自动化** 在解压目录中运行。把路径换成已有工程。最后的 `--session auto` 可省略，省略后只使用文档库。已有 wheel 环境可直接运行 `chipcontext-setup`。

~~~sh
uv run --locked --python 3.13 --extra ocr chipcontext-setup --client cursor --project "D:/projects/my-board" --session auto
~~~

| 客户端 | --client | 工程内的 Skill 目录 | MCP 文件 |
| --- | --- | --- | --- |
| [Codex](https://developers.openai.com/codex/skills/) | codex | .agents/skills/chipcontext | .codex/config.toml |
| [Claude Code](https://code.claude.com/docs/en/skills) | claude | .claude/skills/chipcontext | .mcp.json |
| [Cursor](https://cursor.com/docs/context/skills) | cursor | .cursor/skills/chipcontext | .cursor/mcp.json |
| [VS Code](https://code.visualstudio.com/docs/copilot/customization/agent-skills) | vscode-local | .github/skills/chipcontext | .vscode/mcp.json |
| [Gemini CLI](https://geminicli.com/docs/cli/skills/) | gemini | .gemini/skills/chipcontext | .gemini/settings.json |
| [OpenCode](https://opencode.ai/docs/skills/) | opencode | .opencode/skills/chipcontext | opencode.json |
| 通用导出，需手动导入 | generic | .agents/skills/chipcontext | chipcontext-mcp.json |

安装器先启动自己的本地 MCP 服务并检查工具清单。自检不读取原理图或下载手册。已有其他服务配置会合并，同名配置或 Skill 不一致时会停止。若从 0.9.1 迁移，先备份工程里的 MCP 配置和上表对应的 chipcontext Skill 目录。确认旧版 Skill 无自定义修改后，将其移到客户端扫描范围外，仅移除 MCP 配置中的 chipcontext 服务项，再运行安装器。原有手册缓存可以复用。保留安装目录和虚拟环境，避免把带有本机绝对路径的配置提交到公开仓库。

客户端需支持并启用项目级 Skill 和 MCP。信任该工程并新开会话，按提示允许工具调用。输入「用芯知核对 C2977777 的引脚和 3.3V 供电，按页引用」，检查调用记录有 `prepare_context` 且返回了编号、型号与页码。自检通过只表示本地 MCP 能启动，客户端能否自动选择 Skill 还取决于版本、设置和模型。

卸载时删除对应工程中由芯知安装的 Skill 文件，并从配置中仅删除 chipcontext 服务项。其他服务与缓存可以保留。

### Windows 排查

- 如果执行器无法启动 CMD 或 PowerShell，且已有 Python 3.11+，在项目根目录直接运行下面两行。第一行只用 Python 标准库下载固定版本 uv 并校验 SHA-256，第二行按需替换客户端和工程路径。执行器出现 Shell.NotFoundError 且没有任何 [bootstrap] 输出时，不能据此断定下载失败。保留执行器错误和脚本退出码分别排查。
- EDA 的 CLI 依次检查 `CHIPCONTEXT_LCEDA_PRO`、PATH 和 Windows 常见安装目录。自定义目录可在 PowerShell 设置 `$env:CHIPCONTEXT_LCEDA_PRO = 'D:\EDA\lceda-pro.exe'`，然后从同一环境运行 `uv run --locked chipcontext sessions` 或启动 AI 客户端。指定路径无效会明确报错。多个窗口请用具体会话 ID 替换 auto。
- CLI 的 JSON、Markdown 使用 UTF-8 输出。自动化程序请按 UTF-8 读取 stdout，并分开记录 stderr。若旧版 PowerShell 重定向乱码，先执行 `[Console]::OutputEncoding = [Text.Encoding]::UTF8`。

~~~powershell
python -I bootstrap_uv.py
.\.tools\uv-0.12.14.exe run --locked --python 3.13 --extra ocr chipcontext-setup --client codex --project "D:/projects/my-board"
~~~

## 启动文档库

下载 ZIP 并完整解压到可写目录。请勿直接在压缩包里启动。

- **Windows x64** 双击「启动芯知.cmd」。如果找不到 uv，按 Y 从 PyPI 下载锁定版本，校验 SHA-256 后只把 uv 放入本目录的 `.tools`。启动器会用 uv 准备 Python 3.13、项目虚拟环境和 OCR 依赖。首次启动可能需要几分钟。
- **其他系统或手动启动** 先[安装 uv](https://docs.astral.sh/uv/getting-started/installation/)，在项目根目录执行下方命令。基础版可读文本 PDF，需要处理扫描件时再加 `--extra ocr`。

~~~sh
uv run --locked --python 3.13 chipcontext ui --open
~~~

浏览器未打开时，确认终端已启动服务，再访问 <http://127.0.0.1:8776/>。端口冲突可在命令末尾加 `--port 8777`。保持终端打开，使用完毕按 Ctrl+C。若仅通过启动器下载过 uv，下文命令中的 `uv` 可替换为 `.\.tools\uv-0.12.14.exe`。命令行如果也要保留 OCR，请在 `--locked` 后加 `--extra ocr`。

## 三项验证

| 操作 | 核对结果 |
| --- | --- |
| 添加文档 → 从嘉立创获取 → 输入 `C2977777` → 获取文档 | 选中 CH340N，能打开 PDF 原页。平台下载失败可选「导入 PDF」，填写型号并导入自己的手册。 |
| AI 接入 → 试用当前手册 → 输入「核对引脚和 3.3V 供电」→ 准备资料 | 结果包含型号、编号、SHA256 和页码。对照原页核对 SOP-8 引脚，留意同一手册中的其他型号。用「复制资料」将摘录交给 AI。 |
| 停止服务，断网后重新启动，选中刚才的文档再次提问 | 手册和页码仍可读取，指纹不变。请勿点击「检查更新」或刷新远端资料。 |

也可以用终端验证缓存。先联网执行第一行，之后执行第二、三行。手动导入时用实际分配的 L 编号替换 C 编号。

~~~sh
uv run --locked chipcontext brief C2977777 --query "核对引脚和 3.3V 供电"
uv run --locked --offline chipcontext cache C2977777
uv run --locked --offline chipcontext brief C2977777 --query "核对引脚和 3.3V 供电"
~~~

`--offline` 只限制 uv 下载依赖。验证芯知离线读取时，请使用已缓存的编号。默认缓存目录为用户主目录下的 `.chipcontext`，不会自动过期。

## 可选验证

- **离线网表自检**。在依赖已就绪的环境执行 `uv run --locked --offline python circuit_checks.py examples/timer5.json --case timer5`。此示例只检查随包提供的网表，预期错误列表为空，标称频率约 1014 Hz。
- **故意接错的器件**。先获取 `C10090`，在「AI 接入 → 器件约束」输入封装 `SOIC-14`，粘贴 [part-fault.json](examples/part-fault.json) 的内容后点击「提取并核对」。预期指出电源和地连接异常。详见[单器件核对](PARTS.md)。
- **MCP 客户端**。按[接入说明](README.md#连接-agent)创建配置，在新会话中要求「调用 prepare_context 核对 C2977777 的引脚与供电，按页引用」。确认客户端有实际调用记录，比较引用页和原文。移动项目或虚拟环境后请重新生成配置。

## 提交反馈

[填写 GitHub 试用反馈](https://github.com/cTaoLee/ChipContext/issues/new/choose)。请提供版本、系统、启动方式、公开器件编号、封装、页码、具体问题、实际与预期结果。下载报错时请说明能否手动导入。验证成功的新型号同样有价值。

公开反馈前请移除密钥、本机路径、工程内容、私有手册和聊天记录。芯知在本机处理 PDF，联机取件会向数据源发送编号，使用云端 AI 时客户端可能发送摘录。设计结论请回到对应型号的原页核实。
