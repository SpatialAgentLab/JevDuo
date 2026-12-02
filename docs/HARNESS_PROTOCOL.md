# JevDuo 协议实现说明

线协议（`Request / Progress / Result` v1 & v1.1、Actor binding、`model_endpoint`、UDS `tool_api`）的唯一规范来源是 [cua-contracts README](../../JevDuo-infra/packages/cua-contracts/README.md)，Schema 位于该包 `src/cua_contracts/schemas/` 并随 wheel 发布。本文只说明 **JevDuo Harness 如何实现并消费这套协议**。

## 一、公开调用入口

安装后的 CLI 入口：

```bash
.venv/bin/jevduo run --request /absolute/request.json --result /absolute/result.json
```

Python API：`jevduo.create_request`、`jevduo.run_request`、`jevduo.execute`。CLI 与 Python API 共用同一初始化入口（`jevduo.execution.initialization.initialize`），保证保留 NexAU `max_retries=0` 与出站 tool 回执配对修复。

配置校验与不透明 actor spec 导出入口：

```bash
.venv/bin/jevduo preflight --config /abs/config.json --output /abs/out.json [--export-actor /abs/dir]
```

> 一个进程内一次运行一个 session；模型凭据与环境代理覆盖在调用结束时恢复，外部调度方按调用隔离子进程。

## 二、JevDuo 对 Request 的处理

- **版本与模式**：同时接受 `protocol_version=1` 与 `"1.1"`。`mode="new"` 创建新会话；`mode="resume"` 仅允许恢复同一身份、同一 `query`、同一配置快照、同一 `desktop.instance_id`、同一 CLI 路径与版本的中断会话；已终止或跨命名空间会话明确拒绝。
- **配置快照（`config_path`）**：读取 JSON 配置快照（`model`、`harness`，可选 `models` 登记表），由 `jevduo.execution` 与各 Subagent Plugin（`prepare_desktop` / `prepare_models`）在内存中解析；原始快照文件永不改写。
- **凭据（`credentials_path`）**：强制校验权限为 `0600` 的字符串键值映射，仅在本次调用期间生效并于退出时恢复环境。
- **外部模型端点（`model_endpoint`）**：存在时通过 `jevduo.execution.model_endpoint` 覆盖 Slow、Fast Router 及各 Subagent 模型调用（支持按角色 `roles: {slow, gui_jev, fast_router}` 覆写），完整保留 URL 路径前缀并允许空 `api_key`。
- **桌面与工具通道**：
  - 优先使用 `tool_api`（UDS 契约 C），将 `screenshot`、`gui_action`、`exec` 及按任务启用的 `ask_user` 路由至环境层服务端；
  - 兼容直连 `desktop`（`http_protocol_version="osworld-http-v1"`）；当 `gui_jev` 开启 `follow_owned_dialogs=true` 时，启动前校验 `desktop.tool_version.capabilities` 包含 `list-windows --owned-by`。

## 三、JevDuo 的进度、记账与收敛语义

- **Progress 心跳**：每秒及结束时原子写入（先 `.tmp` 再 `os.replace`，root 写入时保留目标所有者避免短暂不可读窗口）。
- **步数与预记账**：
  - 一个 `step` 对应一个已持久化的非 synthetic orchestration cycle；`model_calls`、`tool_calls`、`cleanup_tool_calls` 分开累计；SDK 隐式重试关闭。
  - `Progress` 不替代 `RunBudget.charge()` 的调用前 journal 持久化；恢复时分别还原已持久化消耗与已完成周期，不重复扣减也不清零。
  - 零剩余周期的 `resume` 使用正数占位完成应用构造，立即从 journal 还原消耗并返回 `budget_exhausted`，不触发模型或桌面动作。
- **SIGTERM / SIGINT 收敛**：收到信号后停止新调用并取消当前任务，最多等待 15 秒收敛在途动作与清理（短于环境层 20 秒强杀等待）。未完成清理标记 `cleanup_complete=false`；未知交付保留未决动作记录，重新观察不自动授予重放许可。
- **Result 发布**：先原子落盘会话终止标记，再原子发布对外 Result。停止原因到 OSWorld `DONE`/`FAIL` 的映射由环境层负责。

## 四、单 Session 公开导出

Result 中的 `exports` 指向单 session 公开产物：

- `trajectory_path`：周期摘要 JSONL；
- `view_path`：`schema_version=1` 的周期、尝试、工具回执与观察视图。`jevduo.execution.history_export` 消费插件通过 `open_trajectory` 声明的[通用轨迹源](SUBAGENT_TRAJECTORIES.md)，不按插件名识别私有目录；动作与模型观察分别进入 attempt 的 `trajectory` 与 `observations`。`gui_jev` 的完整原始事件另见 [JEV_TRAJECTORIES.md](JEV_TRAJECTORIES.md)；
- `usage_path`：`schema_version=1` 的调用计数与 provider token 用量（由 `jevduo.execution.usage_export` 生成；缺失 token 保持 `null`，详见 [MODEL_USAGE.md](MODEL_USAGE.md)）；
- `llm_calls_path`：可选原始 trace 引用，供审计保留。
