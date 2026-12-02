# `gui_jev` 与 `agent-desktop` CLI 适配说明

`gui_jev` Subagent（位于 `src/jevduo/subagents/gui_jev/`）内置了纯 Python 桌面决策库 `jev_desktop`（`src/jevduo/subagents/gui_jev/jev_desktop/`），通过客体机上的 `agent-desktop` Rust CLI 完成基于无障碍树（AX）的观察与执行。

## 一、调用链

`JevSubagent` → `jev_desktop.JevLoop` → 有限候选选择（`jevduo.choice_model`）→ `_Desktop` / `_Bridge` → `ScopedRuntime` 预算与日志 → `JevEnvironment` → 环境层 UDS `exec`（或兼容直连 OSWorld `/execute`）→ 客体 `/opt/jev/agent-desktop/bin/agent-desktop`。

- 有限选择后端默认使用 `chat_completions`（`k3.1-pro`），保留原有 Jev 请求/回答结构，也可切回 `typesafe`；字段内容由共享 Slow 文本回调生成。
- 客体 `agent-desktop` 与 `agent-desktop-linux-clipboard-owner` 由独立 fork 仓库 `../agent-desktop` 构建发布，环境层仅在 `actor.desktop_tools` 声明 `"agent-desktop"` 时每题注入到固定路径 `/opt/jev/agent-desktop/bin/`。

## 二、文本、剪贴板与资源路径契约

- **文本写入（`TYPE_TEXT` / `INSERT_TEXT`）**：
  - `desktop.clipboard_text` 在 JevDuo 中默认开启（可显式设为 `false`）。
  - 仅在原生 `set-value` 明确拒绝且回执满足 `not_delivered` / `safe`、完整拥有窗口、可读原值、唯一焦点等条件全部满足时，`TYPE_TEXT` 才走剪贴板整字段替换（通过全选复制比对原值、粘贴一次后 AX 精确读回）。`INSERT_TEXT` 不走剪贴板回退。
  - 反馈保留 `verification_scope: element_value`、`application_commit: not_verified`；写入内容正确与保存/发送/提交必须分别核验。
  - 不确定写入、取消和超时均保留防重放证据，绝不盲目重放。
- **资源路径绑定（`resources`）**：
  - 文件路径必须由调用方通过子目标合同的 `agent_input.resources` 显式传入（最多 16 项，绝对路径，无重复、无控制字符），不能从屏幕推测；未传时继承静态 `gui_jev.options.resources`，传空列表可禁用。
  - `OPEN_RESOURCE:n` 以独立参数 `launch <app> --arg=<literal path> --timeout 5000` 发出单次请求（不经过 shell）。已交付但未核验的请求保留失败回执并禁用后续资源编号，防止换窗口后重复投递。

## 三、能力校验边界

- `follow_owned_dialogs` 严格作为布尔策略配置（基线为 `false`），不提供自动探测开启模式。
- 当 `follow_owned_dialogs: true` 时，`GuiJevPlugin.prepare_desktop()` 会在启动模型前校验 `desktop.tool_version.capabilities` 是否声明了 `"list-windows --owned-by"`，缺失则立即报错。

## 四、本地测试

```bash
.venv/bin/python -m pytest -q tests/subagents/gui_jev/ tests/test_jev_subagent.py tests/test_jev_chat.py
```

测试使用脚本化 HTTP 与内存 transport 覆盖候选选择、文本回调、剪贴板读回、资源路径绑定、未知交付、取消清理与能力校验，不启动真实 VM 或调用真实模型。
