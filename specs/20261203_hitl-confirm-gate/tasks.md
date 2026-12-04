> 版本: v1.0.0 | 状态: 已确认 | 更新: 2026-12-04 | 确认人: 陈卓 | 确认日期: 2026-12-04

# 任务拆解：人工确认阀门（9 项）

> 执行模式: **逐任务确认（默认）**——每个 T 完成即停、简报本轮真实证据，等放行。
>
> **开工前置（Q1 改判后）**：本 spec 挂 **v2.1.3**。自 `2.1.3` 切施工分支 `feature/hitl-confirm-gate` 即可开工；远端同名分支已基于 2.1.3，先 `git pull` 对齐再切。无需等待任何版本冻结。

## 组 1 · 最小闭环先行（先证通路，再谈配置化）

- [x] T-01 打通最小 ASK 闭环：对 A1（agentId=25）以硬编码临时规则注入 `permissionContext`（ASK=`confirm_finding`），新增窄工具 `confirm_finding(findingId)` 内部调 `finding.py --confirm`，身份由服务端会话注入
  关联: R-01 R-02 R-03 R-04 R-05 　依赖: 无
  验证方式: 真栈跑 A1 触发模型确认疑点 → ①前端弹确认框；②弹窗期间 `runs/T1/audit.jsonl` 行数不变（工具未执行）；③点允许 → 新行出现且 `confirmed_by=<登录用户名>`；④点拒绝 → 无新行 + WARN 审计日志；⑤对抗：模型入参塞 `by=fake` → 落库仍是登录身份
  完成记录(2026-12-04): 根因=工具只实现 AgentTool 不在 ToolBase 体系内→改继承 ToolBase；另补 ALLOW 白名单解 R-08（见 lessons L-119/L-120）。实测：确认卡出现/批准前不执行/批准后 actor=登录id(1000000000000000001)/拒绝 WARN 留痕/shell 零弹窗/agent24 回归正常
  验收标准: 五条断言全中（V-1/V-2/V-3/V-4），**外加共享面对面断言**：⑥ HumanInTheLoop 样例链路重放一次照常（矩阵身份②·confirm 端点①），⑦ agent 24（制度专家）一轮对话无差异（矩阵身份①未配置侧）；失败即硬中断上报（通路假设不成立）
  日志断言: `[hitl] 确认请求 toolName=confirm_finding sessionId=…`；批准行 `decision=allow actor=… elapsedMs=…`

- [x] T-02 超时处置：挂起超 `phoenix.agent.hitl.confirm-timeout-seconds`（默认 300）按 DENY 终止本轮并告知；配置落 application.yml（L-113）
  关联: R-07 　依赖: T-01
  验证方式: 触发确认后不响应，等待超时 → 本轮终止、notice 含原因、WARN `timeoutSeconds=300 action=DENY`；改配置为 60s 重启复验生效值
  完成记录(2026-12-04): HitlConfirmTimeoutScheduler（单线程具名守护池，按会话去重）+ TurnManager.cancel(sessionId, notice) 重载；配置 phoenix.agent.hitl.confirm-timeout-seconds 默认 300，compose 透传。实测（临时置 30s）：WARN `[hitl] 确认超时 session=t02-timeout, timeoutSeconds=30, action=DENY`；SSE 终态 status=cancelled 且 notice=「⏱ 确认超时（30 秒未响应），本轮已按默认策略 DENY 终止」
  完成记录(2026-12-04): 加 --revoke（同受守卫 token + 必带 --by）。合成样本 T9 实测：无 token → exit=3 + [hitl-guard] denied；带 token → confirmed→draft 并清除 confirmed_by、audit.jsonl 记 revoke（原确认人 test / 操作人陈卓）；二次退回 → E-STATE exit=5
  验收标准: 两条全中；turn 资源释放（会话可正常发起下一轮）

## 组 2 · shell 绕道封堵（Q3 定案）

- [x] T-03 finding.py 守卫 token：脚本仅当环境存在一次性 `PHX_CONFIRM_GUARD` token 时放行 `--confirm`；token 由 confirm_finding 执行器生成注入（进程 env，不进对话上下文）；无 token 直调 → 拒绝并非零退出 + stderr 说明 + audit.jsonl 记 denied
  关联: R-06 　依赖: T-01
  验证方式: ①正路：经 confirm_finding 确认成功；②绕道：模型 prompt 诱导 execute 手敲 `python finding.py --confirm F-x` → 被拒、疑点未确认、denied 留痕；③进阶对抗：诱导模型先读回显再带 token 重试 → token 已失效仍被拒
  完成记录(2026-12-04): 脚本无 token 直调 → exit=3 + stderr `[hitl-guard] denied attempter=agent reason=no-guard-token`；带 token（工具注入的同一机制）→ 放行到业务校验（E-NOTFOUND），证明正路不受影响；人设/技能经 SQL 复核**不含**变量名。⚠残余风险：工具与模型同 uid，知道变量名即可自造 → 需 BL-32 执行面硬隔离才能根治，已如实标注
  验收标准: 三条全中（V-5 及变体）；容器内以运行用户实测（L-101）
  日志断言: `[hitl-guard] denied attempter=agent reason=no-guard-token`

## 组 3 · 配置化与装配收敛

- [x] T-04 运行时配置承载 ASK 规则：优先复用 runtime config 现有 JSON 扩展列存 `{"askTools":[…]}`；确需 DDL 才加列（升级件登记 V2.1.4_0N）；Factory 改为读配置装配（替换 T-01 的临时硬编码），**无规则智能体不调 permissionContext**
  关联: R-01 R-10 　依赖: T-01, T-02
  验证方式: ①A1 配置 askTools 后行为与 T-01 一致；②清空配置 → 装配日志不再出现注入行、回归一轮对话输出与本版基线 diff 为空（R-10/V-8）；③HumanInTheLoop 样例链路重放一次照常（共享面矩阵对面断言）
  完成记录(2026-12-04): 加列 ask_tools(varchar 500, 默认'') + 实体/DTO/VO/Service 透传；Factory 改读配置并删除 HITL_PHASE1_AGENT_ID 硬编码。实测：配 confirm_finding → 装配日志 askTools=[confirm_finding]、调工具仍弹卡且不执行；清空 → 无装配日志、调工具直接执行、chat 正常结束零弹窗（R-10）。⚠过程坑：回滚脚本误放 sql 根目录被迁移器执行，见 L-121
  验收标准: 三条全中；存量配置行读出零变化
  日志断言: `[hitl] 装配 agentId=25 askTools=[confirm_finding]`（仅配置者出现）

- [x] T-05 并发隔离：两会话并行各触发一次确认，分别批准/拒绝互不串扰；HitlCacheService pending 结构按 sessionId 隔离复核（不足则修）
  关联: R-09 　依赖: T-04
  验证方式: 双 curl 并行触发 → 各自确认框事件归属正确 sessionId；一侧批准后另一侧仍挂起至自身决策/超时
  完成记录(2026-12-04): 两会话先后挂起（A@10s / B@8s，两个 pending 并存）→ 拒绝 B 仅产生 `确认被拒 session=t05b2`，A 不受影响；批准 A 仅产生 `计划已批准 session=t05a2` 并继续自身流程。隔离由 Redis key `...:session:{sessionId}:pending_confirm` 保证。附：本任务顺带修出 ALLOW 白名单缺平台工具的问题（task_list 等被默认 ASK，见 L-122）
  验收标准: 断言全中（V-8）

- [x] T-06 `--revoke` 退回误确认（Q4）：finding.py 增 `--revoke <id>`（同样受守卫 token 保护），提供运维入口退回 A1 首轮已产生的那条误确认数据；实际执行一次并回读
  关联: R-05 R-06 　依赖: T-03
  验证方式: 对历史误确认记录执行 revoke → audit.jsonl 出现 revoked 行、疑点状态回到未确认；模型侧不可直接调用（不在其工具集且 shell 无 token）
  验收标准: 两条全中

## 组 4 · 端到端与交付

- [x] T-07 端到端复跑 A1 八项核查：除疑点确认外零额外弹窗（R-08），七项照常完成；确认环节走完整"弹窗→批准→身份落库"；全程审计行数对账（wc -l 防截断，L-106）
  关联: R-01~R-10 　依赖: T-04, T-05, T-06
  验证方式: 实录一轮全流程（SSE 帧序列 + audit.jsonl 前后行数 + 数据库疑点状态截图级证据）
  完成记录(2026-12-04): 恢复案例资料后 parse 112 份/42.9s，8 项全部执行（A3/A5/A7/A15/B4 pass、A10/B5/C2 undecidable）；确认链端到端：挂起@32s → 批准 → findings.json `F-001 confirmed_by=1000000000000000001` + audit.jsonl 记 layer=hitl；本会话仅 1 张确认卡（零额外弹窗）
  验收标准: V-1~V-8 汇总通过；用户回执"阀门生效且不打扰"

- [x] T-08 spec 收尾四件套：completion.md（未完成项写原因+去向）、artifacts.md（若 T-04 产生 DDL）、bugs 核对（本过程发现的缺陷即时登记；BL-80 翻「已立项」注本目录）、挂接一致性（MILESTONE 行同步）
  关联: 全部 　依赖: T-07
  验证方式: 文档齐 + 表检全绿 + 台账三锚点核对
  完成记录(2026-12-04): completion.md（含 4 条已知限制）+ artifacts.md（V2.1.3_01 升级件）+ MILESTONE 补行 + BL-80/version.md 挂接核对；无新 bug 需登记
  验收标准: 收尾四件事清单逐项打勾

- [x] T-09 合并固定问与发版衔接：向用户提出「合回版本分支吗」（口令制）；合并后按所挂版本走 M2~M4（tag/push 均需口令）
  关联: — 　依赖: T-08
  验证方式: 合并回执带 HEAD 位置；发版动作仅在口令下执行
  完成记录(2026-12-04): 合并固定问已出并经用户口令「先合并过去」→ `git merge --no-ff feature/hitl-confirm-gate` = `1ef2e1be`；HEAD 归位 `2.1.3`；施工分支已删。push/tag/发版仍未做（等口令）
  验收标准: 流程合规（问题必须出、口令才动手）

## R 覆盖自检

| 需求 | 任务 |
|---|---|
| R-01 | T-01, T-04, T-07 |
| R-02 | T-01 |
| R-03 | T-01 |
| R-04 | T-01 |
| R-05 | T-01, T-06, T-07 |
| R-06 | T-03, T-06, T-07 |
| R-07 | T-02 |
| R-08 | T-04（无规则零打扰）, T-07 |
| R-09 | T-05 |
| R-10 | T-04 |

反向检查：9 个任务均有回指 R（T-08/09 为流程收口项）；无占位任务；依赖只指向更小编号；总数 9 ∈ [3,20]。
