# 升级件 · hitl-confirm-gate

> 挂载版本 v2.1.3 ｜ 登记 2026-12-04（T-04 产生）

## 一、SQL 升级件

| 序号 | 文件 | 类型 | 说明 | 回滚 |
|---|---|---|---|---|
| V2.1.3_01 | `releases/v2.1.3/sql/V2.1.3_01__hitl_ask_tools_ddl.sql` | DDL | `tbl_data_agent_runtime_config` 增列 `ask_tools varchar(500) NOT NULL DEFAULT ''`，承载 ASK 工具白名单 | `sql/rollback/V2.1.3_01__hitl_ask_tools_ddl_rollback.sql` |

**兼容性**：默认空串 ⇒ 存量行零影响、不启用阀门（R-10）；PG 加列带默认值属元数据操作，不重写表。

## 二、配置变更

| 键 | 默认 | 说明 |
|---|---|---|
| `phoenix.agent.hitl.confirm-timeout-seconds` | 300 | 确认挂起超时秒数，超时按 DENY 终止本轮 |

环境变量覆盖：`PHOENIX_AGENT_HITL_CONFIRMTIMEOUTSECONDS`（compose 已透传）。

## 三、部署顺序

1. 执行 `V2.1.3_01__hitl_ask_tools_ddl.sql`
2. 升级后端镜像（含 `ConfirmFindingTool` 与 `HitlConfirmTimeoutScheduler`）
3. 运行配置里给目标智能体填 `askTools=confirm_finding` 才启用阀门（**默认不启用**）
