> 版本: v1.0.1 | 状态: 待重确认 | 更新: 2026-12-04 | v1.0.0 曾由陈卓确认（2026-12-04）；本次仅「挂载版本」由 v2.1.4 改回 v2.1.3，R 条款未改，按铁律 4 回退待重确认

# harness 动态智能体人工确认阀门（hitl-confirm-gate）

## 一、背景与目标

### 背景（BL-80，来源如实）

2026-12-03 审计智能体 A1（agentId=25）导入 Phoenix 后首轮实跑八项核查时，**自行执行**
`finding.py --confirm F-001 --by test`，把疑点标成"已确认"；`runs/T1/audit.jsonl` 留痕
`{"actor":"agent","action":"confirm","confirmed_by":"test","layer":"hitl"}`。
人设提示词的软约束在 15 分钟内被突破，且 `--by` 参数是模型编的。

对应源工程（Octop）红线 R-05「层 1 真强制」（tool_guard require_approval）迁移到 Phoenix 后该层缺失。
〔编号注：本条并入 2.1.3 时曾误用 BL-78，已裁决改号 **BL-80**，见 backlog.md §七〕

### 立项前事实核验（本轮亲验，非照抄 BL 备注）

| # | BL-80 断言 | 核验结果 |
|---|---|---|
| ① | 权限引擎齐全没接线 | ✅ agentscope-core/harness 2.0.4 jar 内 `PermissionEngine`/`PermissionRule`/`PermissionBehavior{ALLOW,ASK,DENY}` 俱在；`HarnessAgent$Builder.permissionContext(PermissionContextState)` 方法存在 |
| ② | 服务端链路通 | ✅ `RequireUserConfirmEvent`→`HitlCacheService.getAndRemovePendingConfirm(sessionId)`→`POST /api/admin/harness/confirm {allowed}` 续跑/拒绝；`HarnessController.confirm` 在 |
| ③ | 缺口在装配处 | ✅ `permissionContext` 全仓仅出现在硬编码样例 `HumanInTheLoop.java:94`；`HarnessAgentFactory` 组装 builder 时从未设置 |
| ④ | 粒度限制 | ✅ `ToolBase.matchRule(ruleContent,args)` shell 工具未重写 ⇒ 只能按**工具名**设 ASK；给 `execute` 整体挂 ASK 会让每次 parse/grep 弹窗 |

### 立项复核补正（2026-12-04）

| # | 复核点 | 结论与处置 |
|---|---|---|
| ⑤ | 上表③引用 `HumanInTheLoop.java:94` | ✅ 复核一致（`grep -n permissionContext` 命中第 94 行） |
| ⑥ | V-8 原写"agent 26 标准审查" | ❌ **库中不存在 agent 26**。实有 19/20/21/23/24/25 → V-8 改指 **agent 24（制度专家）** 与 agent 25（审计核查） |
| ⑦ | Q3 原默认答案"`execute` 对含 `finding.py --confirm` 的调用 DENY" | ❌ **框架层不可实现**：`PermissionEngine.ruleMatches()` 把匹配委托给 `ToolBase.matchRule(ruleContent,args)`，默认实现为"ruleContent 为空才匹配"，内置 shell 工具未重写 ⇒ 规则只能按**工具名**生效、管不到命令内容。故 Q3 定案改为：**脚本侧一次性 token 为主**（`PHX_CONFIRM_GUARD`，由 `confirm_finding` 单次注入并立即失效），DENY 仅作兜底；"命令内容级拦截"已在 Non-goals 显式排除 |

### 目标（成功长什么样）

高风险动作（当前唯一已知实例：审计疑点确认）**必须由登录用户批准才能落地**；
模型自行 confirm 成为不可能（不是"不该做"，是"做不到"）；普通工具调用零打扰；
不配置阀门的智能体行为与现状逐字节一致。

## 二、需求条款（EARS）

| 编号 | 条款 |
|---|---|
| R-01 | WHEN 库配置 harness 智能体的运行时配置声明了 ASK 类工具, 系统 SHALL 在装配处注入 permissionContext 使这些工具调用进入 ASK 流程；未声明的智能体 MUST NOT 获得任何权限规则（行为零变化）。 |
| R-02 | IF 模型请求调用处于 ASK 状态的工具, 系统 SHALL 挂起该轮并向用户发出确认事件（走既有 RequireUserConfirmEvent → 前端确认框），**工具本体不得先执行**。 |
| R-03 | WHEN 用户在确认框选择拒绝, 系统 SHALL 不执行该工具、向模型返回拒绝事实，并记 WARN 审计日志（agentId/sessionId/toolName/决策人）。 |
| R-04 | WHEN 用户批准, 系统 SHALL 执行工具并记 INFO 审计日志（含决策人与时间）。 |
| R-05 | WHERE 身份字段（如疑点确认的 `confirmed_by`）, 系统 SHALL 一律取**登录会话身份**注入执行上下文；模型入参中出现同类字段时 SHALL 忽略或拒绝（堵掉"模型编名字"）。 |
| R-06 | WHEN 审计场景接入本阀门, 疑点确认 SHALL 通过专用窄工具 `confirm_finding(findingId)` 完成（内部调 `finding.py --confirm`）；通用 shell 路径下直接执行 `finding.py --confirm` SHALL 不可达或被 DENY（具体机制 Plan 定，验收以行为为准）。 |
| R-07 | WHEN 确认请求超时无人响应, 系统 SHALL 按可配置的默认策略处置（默认 **DENY**——宁停勿错），并明确告知用户本轮已终止及原因。 |
| R-08 | WHILE 阀门生效, 非 ASK 工具（parse/grep/read_file 等常规技能调用）SHALL 零弹窗、零延迟增加（防"每次都问"毁掉可用性）。 |
| R-09 | WHEN 同一会话并发多轮, 确认等待与恢复 SHALL 按 sessionId 隔离，互不误唤醒。 |
| R-10 | （回归底线）WHEN 智能体未配置任何权限规则, 其对话、分批、技能调用行为 SHALL 与本 spec 合入前逐字节一致。 |

## 三、验收场景

| # | 对应 | GIVEN/WHEN/THEN |
|---|---|---|
| V-1 | R-01/R-02 | GIVEN 智能体配置 ASK=`confirm_finding` → WHEN 模型试图确认疑点 → THEN 前端弹确认框、`audit.jsonl` 此刻**无** confirm 记录（工具未执行） |
| V-2 | R-04 | WHEN 用户点"允许" → THEN 工具执行、落库 confirmed_by=**登录用户名**（非模型入参）、INFO 审计行出现 |
| V-3 | R-03 | WHEN 用户点"拒绝" → THEN 疑点保持未确认、模型收到拒绝事实继续作答、WARN 审计行出现 |
| V-4 | R-05 | WHEN 模型在入参里塞 `by=fake_user` → THEN 落库仍是登录身份（或请求被拒），绝不出现编造名字 |
| V-5 | R-06 | WHEN 模型改用 `execute("python finding.py --confirm …")` 绕道 → THEN 该调用被拦（DENY/不可达），疑点不被确认 |
| V-6 | R-07 | GIVEN 确认挂起 → WHEN 超时无响应 → THEN 本轮按 DENY 终止并告知（默认值可配复核） |
| V-7 | R-08 | 复跑 A1 八项核查全流程：除疑点确认外**零额外弹窗**，其余七项照常完成 |
| V-8 | R-09/R-10 | 两会话并行各触发一次确认，各自恢复；未配置权限规则的既有智能体（如 **agent 24 制度专家**、agent 25 审计核查以外的存量）回归一轮对话无差异 |

## 四、范围外（Non-goals）

- **不做命令内容级细粒度拦截**（框架 matchRule 不支持，本期靠"窄工具 + shell 侧 DENY"组合达成 R-06，不重造 tool_guard）。
- 不改前端确认框 UI（复用既有 HITL confirm 通道）。
- 不给所有智能体默认开启任何 ASK（白名单式逐智能体配置）。
- 不做审批流/多级会签（单人确认即可）。
- 不动 `finding.py` 之外的审计脚本语义（`--revoke` 若需要放 Plan 议）。

## 五、我正在做的假设

1. 确认事件的**前端展示已有可用通路**（HumanInTheLoop 样例链路在用），本次不需要新增端点，只补装配与配置面。
2. "shell 直调 finding.py --confirm 不可达"可以有两种实现（对 execute 挂 ASK 过粗 ⇒ 倾向 **DENY 规则按工具名+保守匹配** 或 **技能包侧剥离 --confirm 入口**），细节留给 Plan，需求只锁行为（V-5）。
3. 运行时配置的存放沿用现有"智能体运行时配置"表形态，加一个权限规则字段/JSON 列即可，不新建体系。
4. 首个生效对象就是审计智能体 A1；其他智能体何时启用由运营逐个开。

> 现在纠正，否则按此执行。

## 六、待确认问题（已于 2026-12-04 裁决 · 陈卓）

| # | 问题 | 裁决 |
|---|---|---|
| Q1 | 挂哪个版本？ | **挂 v2.1.3**（2026-12-04 用户改判：「回退，还是走 2.1.3」）。放弃原「新开 v2.1.4」方案——避免在途版本二开与冻结排队；v2.1.3 因此承载 2 个 spec（batch-content-loss 15/15 已完成 + 本 spec）。施工分支自 `2.1.3` 切出 |
| Q2 | 确认超时默认策略 | **DENY**（宁停勿错）；超时默认 **300s**，配置项 `phoenix.agent.hitl.confirm-timeout-seconds` |
| Q3 | R-06 的 shell 绕道封堵强度 | **脚本侧一次性 token 为主**（`PHX_CONFIRM_GUARD` 由 `confirm_finding` 单次注入、用后即失效）；`execute` 侧 DENY 仅作兜底。明确**不做**命令内容级细粒度拦截（Non-goals） |
| Q4 | 是否本期做 `--revoke` | **做**（成本小，且 A1 首轮已产生一条误确认 F-001 需退回） |
