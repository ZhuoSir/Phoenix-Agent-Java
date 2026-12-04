# changelog · hitl-confirm-gate

> 挂载: **v2.1.3**（2026-12-04 用户改判「回退，还是走 2.1.3」；原裁决 v2.1.4 作废）
> 来源: BL-80（2026-12-03 审计智能体 A1 实跑自确认事故；并入 2.1.3 时曾撞号 BL-78，已裁决改号）

## v1.0.0（2026-12-04）— requirements 确认①

确认人 **陈卓**。本轮改动（相对 v0.1.0）：

- **补正三处**：⑤ `HumanInTheLoop.java:94` 行号复核一致；⑥ V-8 的"agent 26"库中不存在 → 改指 **agent 24（制度专家）**；⑦ Q3 原方案"按命令内容 DENY"在框架层不可实现（`ToolBase.matchRule` 默认实现 + shell 未重写）→ 定案改为**脚本侧一次性 token 为主、DENY 兜底**
- **四项裁决落盘**：Q1 挂 v2.1.4（先冻结 v2.1.3）／Q2 DENY·300s 可配／Q3 脚本守卫 token／Q4 本期做 `--revoke`
- mdtable_check 全绿（1 文件）

### 确认② plan v1.0.0（陈卓，2026-12-04）

- **修正三处**：① 全文 `V-9` → **V-8**（requirements 只定义到 V-8）；② 共享面矩阵"agent 26"→ **agent 24（制度专家）**（库中无 26）；③ 坑核对口径 117/22 → **118/23**，并补 **L-118**（安装链 git URL 劫持）核对行=无相交
- 方案要点定稿：运行时配置 `askTools` 白名单驱动装配；窄工具 `confirm_finding(findingId)` 为唯一合法通道、身份服务端注入；shell 绕道由 `finding.py` 的 `PHX_CONFIRM_GUARD` 一次性 token 封堵（不依赖 matchRule 命令级匹配）
- mdtable_check 全绿

## v1.0.1（2026-12-04）— 转挂 v2.1.3（待重确认）

- **Q1 改判**：v2.1.4 → **v2.1.3**（用户原话「回退，还是走 2.1.3」）。理由：避免在途版本二开与冻结排队；v2.1.3 承载 2 个 spec（batch-content-loss 15/15 + 本 spec）
- requirements / plan 按铁律 4 回退 `待重确认`（PATCH bump）：**R-01~R-10 与方案本体均未改**，仅挂载版本与升级件编号前缀（V2.1.4_0N → V2.1.3_0N）
- tasks v0.3.0：删去「先冻结 2.1.3 / 再建 2.1.4」三步前置，改为自 2.1.3 切施工分支即可开工
- mdtable_check 全绿（4 文件）

## Implement 进展

- **2026-12-04 T-05 完成**：两会话 pending 并存、批准/拒绝各归其会话（无串扰）；顺带修正 ALLOW 白名单——运行时真实工具名是 `glob_files/list_files/todo_write`（原写 `glob/ls/todo` 无效），且平台工具（task_*/plan_*/agent_*/session_*/memory_*/web_*）也需放开，否则默认 ASK 会打断 agent 自身编排（L-122）
- **2026-12-04 T-04 完成**：`ask_tools` 列（V2.1.3_01）+ 实体/DTO/VO/Service 透传；Factory 配置驱动装配、删除 T-01 硬编码；artifacts.md 登记升级件；过程坑 L-121（回滚脚本放错目录被当正向件执行）
- **2026-12-04 T-06 完成**：`finding.py --revoke`（confirmed→draft，同受守卫 token，必带 `--by`），补齐「退回误确认」运维入口；合成样本实测 4 条断言全过
- **2026-12-04 T-03 完成**：`finding.py` 增 `PHX_CONFIRM_GUARD` 守卫（无 token 即 exit=3 并留痕），`ConfirmFindingTool` 每次调用注入随机 UUID；人设/技能不含变量名（SQL 复核）。**残余风险**：同 uid 可自造 token，根治需 BL-32
- **2026-12-04 T-02 完成**：`HitlConfirmTimeoutScheduler`（超时 DENY + 终止本轮 + 告知）+ `TurnManager.cancel(sessionId, notice)`；配置 `phoenix.agent.hitl.confirm-timeout-seconds: 300`（compose 透传 `PHOENIX_AGENT_HITL_CONFIRMTIMEOUTSECONDS`）
- **2026-12-04 T-01 完成**：`ConfirmFindingTool`（继承 ToolBase）+ Contributor + Factory 注入 permissionContext（ASK=confirm_finding，ALLOW=常规工具白名单）；`HarnessChatServiceImpl` 补拒绝 WARN 审计（R-03）

## Implement 收尾

- **2026-12-04 T-07 完成**：端到端 8 项核查 + 确认链（`confirmed_by` 落登录身份）
- **2026-12-04 T-08 完成**：completion.md / artifacts.md / MILESTONE 挂接 / 台账核对
- **2026-12-04 T-09 完成**：合并固定问 → 用户口令「先合并过去」→ `--no-ff` 并入 `2.1.3`（merge `1ef2e1be`），施工分支已删；push/tag/发版仍待口令

### 待办
- [x] 确认①（requirements v1.0.0 · 陈卓 · 2026-12-04）
- [x] 确认②（plan v1.0.0 · 陈卓 · 2026-12-04）
- [x] 确认③（tasks v1.0.0 · 陈卓 · 2026-12-04）
