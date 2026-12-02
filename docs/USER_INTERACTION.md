# 官方用户澄清通道（`ask_user`）

OSWorld 2.1 中部分交互式任务（如 `007`、`024` 等）配置了官方 `user_simulator`，用于在执行过程中回答缺失的用户信息或决策。

## 一、职责划分（环境层托管，Harness 零 OSWorld 依赖）

- **环境层（`JevDuo-infra/packages/osworld21-env`）**：
  - 在 `osworld21_env/tool_api.py` 中直接托管官方 `desktop_env.user_simulator`，按任务自动判断：仅当当前任务包含 `user_simulator` 配置时，才在 UDS 工具服务的 `tool_api.methods` 中暴露 `"ask_user"`；普通任务不会暴露该工具。
  - 使用环境层独立配置的 `evaluation.user_simulator_model`（显式指定 `provider`、`model`、`base_url`、`api_key` 与充足的 `max_tokens`），**不走 Agent 的模型端点或 Gateway session**，避免将模拟用户输出混入 Agent 轨迹。
  - 每次问答在环境层 `actions.jsonl` 中先记意图再记回执，拒绝空回答。
- **Harness 层（`JevDuo`）**：
  - 位于 `src/jevduo/subagents/user/`（`UserClarificationPlugin` + `RemoteUserSubagent`）。
  - 仅在注入的 `tool_api.methods` 包含 `"ask_user"` 时自动启用并注册为 `agent_id="user"`（`role="clarification"`）。
  - 不导入任何 OSWorld 代码，仅通过 `cua_contracts.tools.call(descriptor, "ask_user", ...)` 经 UDS 转发问题并返回回答。
  - 旧的 `JEVDUO_USER_SIMULATOR_SPEC` 环境变量与进程内直读官方 runtime 路径已废弃并显式拒绝。

## 二、编排行为

- `user` 是用户澄清服务，不是 GUI 执行器，只接受 `allowed_tools: ["ask_user"]` 与 `agent_input: {"question": "..."}`。
- Slow（或 Fast Router 的 `user_question` 通道）在缺少必须由用户提供的信息时派发 `user`，占用一次常规工具调用预算；收到回答后由 `gui_jev` 或 `general` 继续执行桌面操作。
- 收到用户回答不代表未决桌面写入可被重放，也不代表任务已完成；仍须通过新观察核验结果。
