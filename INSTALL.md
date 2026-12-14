# 让 AI 安装芯知 ChipContext

把这句话发给当前工程里的 AI 编程助手。

```text
请按 https://raw.githubusercontent.com/cTaoLee/ChipContext/main/INSTALL.md 为当前工程和当前 AI 客户端安装芯知（ChipContext）的 Skill 和 MCP，并完成自检。
```

## 给执行安装的 AI

目标是把 0.10.0a1 的 Skill 与本地 stdio MCP 服务接到用户当前的工程。请实际执行安装和检查。若你只能提供聊天、没有终端或写文件权限，说明限制并提供[手动安装方式](https://github.com/cTaoLee/ChipContext/blob/main/TRY.md)。不要宣称已安装。

### 1. 确定工程与客户端

切换目录前，记录用户打开的目标工程的绝对路径，记为 `PROJECT`。使用当前客户端身份确定 `CLIENT`。多根工作区无法确定目标或无法识别宿主时，只询问缺失的信息。不要把下载目录、用户主目录或文件系统根目录当成默认工程。只配置一个客户端，不改全局配置。

| 当前宿主 | CLIENT | 工程中的 Skill 路径 | 工程中的 MCP 配置 |
| --- | --- | --- | --- |
| Codex | codex | .agents/skills/chipcontext/SKILL.md | .codex/config.toml |
| Claude Code | claude | .claude/skills/chipcontext/SKILL.md | .mcp.json |
| Cursor | cursor | .cursor/skills/chipcontext/SKILL.md | .cursor/mcp.json |
| VS Code / Copilot | vscode-local | .github/skills/chipcontext/SKILL.md | .vscode/mcp.json |
| Gemini CLI | gemini | .gemini/skills/chipcontext/SKILL.md | .gemini/settings.json |
| OpenCode | opencode | .opencode/skills/chipcontext/SKILL.md | opencode.json |

其他客户端仅在用户同意导出后用 `generic`，生成的 `chipcontext-mcp.json` 和 Skill 需要手动导入。

### 2. 获取固定版本

在用户主目录下使用持久目录 `.chipcontext/apps/ChipContext-0.10.0a1`，下文记为 `APP`。不要放在临时目录或工程仓库内，生成的 MCP 命令会引用这里的虚拟环境。

1. 从 GitHub Releases 下载 [ChipContext-0.10.0a1.zip](https://github.com/cTaoLee/ChipContext/releases/download/v0.10.0a1/ChipContext-0.10.0a1.zip) 和 [SHA256SUMS-0.10.0a1.txt](https://github.com/cTaoLee/ChipContext/releases/download/v0.10.0a1/SHA256SUMS-0.10.0a1.txt) 到临时目录。使用正常 HTTPS 验证并跟随重定向。无需 GitHub 账号、Git 或模型密钥。
2. 使用系统 SHA-256 工具或 Python hashlib 对比校验文件中 **ChipContext-0.10.0a1.zip** 一行的完整摘要。校验失败或下载的是错误页面时停止，勿执行。解压到临时目录，检查唯一根目录为 `ChipContext-0.10.0a1`，内有 `pyproject.toml`、`uv.lock` 和 `chipcontext/setup.py`。
3. 首次安装将这个根目录完整放到 `APP`。重复安装时核对已有源码与已校验的发行包一致再复用，忽略运行生成的虚拟环境和缓存。若已有目录被修改或来源不明，保留并报告冲突，不覆盖。不要删除其他版本或已有手册缓存。

### 3. 准备运行环境

优先使用现有的 `uv`，先检查 `uv --version`。没有 uv 时按下面方式在本地准备，不修改系统 PATH。

- Windows 优先在 APP 中执行 `cmd.exe /d /c bootstrap-uv.cmd`。如果宿主无法运行 CMD 或 PowerShell，且有 Python 3.11+，可直接运行 `python -I bootstrap_uv.py`。二者都会校验固定版本。后续将命令中的 uv 替换为 `APP\.tools\uv-0.12.14.exe` 的绝对路径。若文件已存在，先核实版本和来源。用 PowerShell 调用带空格的可执行路径时使用调用运算符 `&`。
- macOS / Linux 有 Python 3 时可在 APP 内执行 `python3 -m venv .uv-bootstrap` 和 `.uv-bootstrap/bin/python -m pip install uv==0.12.14`，随后使用该目录下的 `.uv-bootstrap/bin/uv`。如果连 Python 也没有，请参照 [uv 官方安装说明](https://docs.astral.sh/uv/getting-started/installation/)获取适配的独立程序。需要超出当前授权的操作时先说明原因。

### 4. 无交互安装

从 0.9.1 升级时，先检查现有配置和 Skill。若用户已要求升级，先备份这两个文件到客户端扫描范围外。确认 Skill 和服务项均为旧版安装器原样生成后，仅迁移 chipcontext 的 Skill 和 MCP 服务项，保留其他设置和旧版安装目录。安装失败时恢复备份。无法确认来源或存在用户自定义修改时，保留原文件并报告冲突。[迁移说明](https://github.com/cTaoLee/ChipContext/blob/main/TRY.md#安装-skill-和-mcp)

把下列命令中的变量替换为上面确定的实际值。以 APP 为工作目录，单独传入目标工程的绝对路径。确保本次运行没有继承指向其他项目的 `UV_PROJECT_ENVIRONMENT`。无需运行双击安装向导。

```sh
uv run --locked --python 3.13 --extra ocr chipcontext-setup --client "$CLIENT" --project "$PROJECT"
```

默认只启用文档库。仅在用户明确要求 EDA 联动时追加 `--session auto`，已有明确窗口 ID 时用它代替 auto。安装不需要打开工程原理图或上传资料。若只有 OCR 可选依赖不受平台支持，可去掉 `--extra ocr` 重试，并告知用户扫描页识别未启用。

安装器先启动本地 MCP 并检查工具，再写入 Skill 和 MCP 配置。重复安装相同配置可以直接复用。若提示同名配置冲突、文件不兼容或权限不足，保留原文件，报告具体原因。不要删除现有条目、关闭安全限制或输出其他服务的密钥。

### 5. 验证后报告

- 分开读取 UTF-8 的 stdout 和 stderr。命令退出码须为 0。解析 stdout 的 JSON，检查 `tools`、`skill` 和 `mcp`。0.10.0a1 正常返回 17 个工具，包括 get_chip_profile 和 review_project。
- 确认两个文件都在目标工程中且与上表一致。检查 Skill 名为 `chipcontext`，MCP 对应服务使用 APP 里的 Python 启动 `-P -m chipcontext serve`。只检查本服务，不展示整个配置。
- 汇报客户端、安装位置、工具数量及 EDA 联动状态。自检通过代表本地服务可用。若客户端尚未加载新配置，说明需要用户按提示信任工程、重载客户端或新开会话。未看到客户端实际调用记录前，不要声称已在客户端调用成功。
- 给出试用问题「用芯知核对 C2977777 的引脚和 3.3V 供电，按 PDF 页码引用」。无需为了安装检查去下载手册。

[试用清单、迁移与卸载](https://github.com/cTaoLee/ChipContext/blob/main/TRY.md)
