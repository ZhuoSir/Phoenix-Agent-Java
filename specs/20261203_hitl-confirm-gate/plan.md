> 版本: v1.0.1 | 状态: 待重确认 | 更新: 2026-12-04 | v1.0.0 曾由陈卓确认（2026-12-04）；本次仅随 requirements 转挂 v2.1.3 同步升级件编号，方案本体未改

# 技术方案：人工确认阀门接线

## 0. 坑核对（先于方案）

已核对 `specs/_project/lessons.md` 全部坑（共 **118** 条，其中 **active 23** 条逐条过），相交 12 条，另 1 条核对后无相交（L-118，见下表末行）：

| 坑 | 相交点 | 本方案如何避开 |
|---|---|---|
| **L-17** 优化前先证组件可达 | 本方案全押在框架 permission API 上 | 立项前已 javap 实证：`HarnessAgent$Builder.permissionContext(PermissionContextState)`、`PermissionEngine/Rule/Behavior` 均在出货 jar（agentscope-core/harness 2.0.4）；服务端 confirm 链路存在性已 grep 核对 |
| **L-06** 多入口枚举缺失 | builder 装配不止动态工厂一处 | 全仓枚举止步：硬编码样例 HumanInTheLoop（自带 perms，不动）、其余 HarnessAgent.builder() 调用点逐一列入 §2 矩阵 |
| **L-111** 静默失效 | ASK 没接上不会报错，表现为"照旧自己执行" | V-1 断言打在**行为**上（audit.jsonl 无记录 + 弹窗出现），不看代码有没有 set |
| **L-109** 语义回读验证 | R-05 身份注入 | 用模型伪造 `by=` 的对抗用例实测落库值，不靠读代码 |
| **L-110/L-115** 构建≠可用、验收打可见结果 | 端到端 | V-1~V-8 全部真栈（A1 实跑八项核查），禁只跑单测 |
| **L-104** replace 断言命中数 | 改 Factory/配置表 | 编辑带 assert count==1，改后回读 |
| **L-102** 环境三对齐独立用例 | 并发场景 V-8（两会话并行） | 每用例独立 sessionId，禁复用挂起态 |
| **L-113** 业务参数进 yml | 超时时长/默认策略 | `phoenix.agent.hitl.confirm-timeout-seconds`、`confirm-on-timeout=DENY` 落 application.yml |
| **L-106** 取证不截断 | 审计日志断言 | grep 前先 wc -l；audit.jsonl 用行数对账 |
| **L-63** 服务端定判别列 | confirmed_by 来源 | 一律服务端会话身份，模型入参忽略——判别列不接受客户端值 |
| **L-101** 容器内产物可读 | finding.py 若在镜像里改权限 | T-xx 涉 shell 封堵时在容器内实测执行用户视角 |
| **L-117** 探活≠传输 | 本期不出包则不涉及 | 交付动作留发版轮，届时按源可用性决策 |
| **L-118** 第三方安装脚本改写 git URL | 本期不引第三方脚本 | 无相交：本方案只新增仓库内 Java 工具与 finding.py 守卫，不执行外部安装脚本 |

## 1. 方案概述

一句话：**把框架已有的 PermissionEngine 接到 HarnessAgentFactory 上，规则来自智能体运行时配置（白名单式），配一个专用窄工具承接疑点确认，shell 绕道双保险封堵。**

```
运行时配置（tbl_data_agent_runtime_config 增一列 hitl_rules JSON，或复用现有扩展列——T-01 实测定点）
   │  形如 {"askTools":["confirm_finding"],"denyPatterns":[…]}；缺省=无规则=现状零变化（R-10）
   ▼
HarnessAgentFactory.build()
   │  有规则 ⇒ PermissionContextState.builder().mode(DEFAULT)
   │            .addAskRule(tool, rule) … .build() → builder.permissionContext(perms)
   │  无规则 ⇒ 完全不调 permissionContext（保持既有字节路径）
   ▼
模型调 confirm_finding ⇒ 框架发 RequireUserConfirmEvent ⇒ HitlCacheService 挂起
   ⇒ 前端确认框（既有通路）⇒ POST /api/admin/harness/confirm {allowed}
        ├─ 允许：执行工具；confirmed_by ← **登录会话身份**（服务端注入，模型入参被忽略/拒）；INFO 审计
        ├─ 拒绝：不执行；模型收到拒绝事实；WARN 审计
        └─ 超时（默认 300s，DENY）：本轮终止并告知（R-07）
```

**窄工具 confirm_finding(findingId)**：注册进 A1 的工具集，内部以受控方式调 `finding.py --confirm <id>`
（身份参数由服务端拼，不进模型签名）。这是唯一合法确认通道。

**shell 绕道双保险（Q3 定案）**：
1. 首选：`execute` 工具名挂 ASK 不可行（每次 parse/grep 都问，违 R-08）⇒ 改为**审计技能包侧封堵**：
   finding.py 增加环境变量守卫 `PHX_CONFIRM_GUARD`（仅当由 confirm_finding 注入的一次性 token 才放行 --confirm），
   模型经 shell 手敲 `--confirm` 时 token 缺失 ⇒ 脚本自身拒绝并非零退出（能力不依赖 matchRule）；
2. 兜底：若 Plan 评审否掉脚本守卫，退化为 DENY 规则按工具名（`execute` 整体 DENY 会毁掉七项核查 ⇒ 不采纳）
   或文件层 chmod（弱，可被 root 容器绕过 ⇒ 仅作纵深）。**结论以 ① 为准，评审可否决。**

## 2. 共享面身份矩阵

| 对象 | 既有身份 | 变更后预期 | 对面断言 |
|---|---|---|---|
| `HarnessAgent.builder()` 装配点 | ① 动态工厂 HarnessAgentFactory（本次改） ② 硬编码 HumanInTheLoop（自带 perms，不改） | ① 按配置注入；② 逐字节不变 | agent 24（制度专家，未配置）回归一轮对话无差异（V-8）；HumanInTheLoop 样例链路照常 confirm 一次 |
| `POST /api/admin/harness/confirm` | ① HITL 样例在用 ② 新阀门复用 | 协议不变 | 样例链路重放一次通过 |
| `HitlCacheService` pending 结构 | ① 单会话样例 ② 未来多会话并发 | 兼容扩展 | V-8 两会话并行互不误唤醒 |
| `tbl_data_agent_runtime_config` | ① maxIterations 等既有键 ② 新增 hitl 键 | 缺省=无规则 | 存量行读出行为与本版一致 |
| `finding.py --confirm` | ① 模型 shell 直调（现状，祸源） ② 窄工具受控调用 | ① 被守卫拒 ② 正常 | V-5 绕道失败；V-2 正路成功 |
| 分批/技能/SSE 帧序 | 既有三链路 | 不触碰 | 既有 notice 帧测试不回归 |

## 3. 关键日志点清单

| 场景 | 级别 | 触发点 | 字段 |
|---|---|---|---|
| 装配注入 | INFO | Factory（有规则时） | `agentId, askTools=[…]`（无规则不打，防噪音） |
| 确认请求发出 | INFO | 事件映射处 | `sessionId, toolName, findingId?` |
| 批准执行 | INFO | confirm 端点→恢复 | `sessionId, actor=<登录身份>, decision=allow, elapsedMs` |
| 拒绝 | WARN | 同上 | `decision=deny, actor` |
| 超时处置 | WARN | 定时器 | `timeoutSeconds, action=DENY, sessionId` |
| shell 绕道拦截 | WARN | finding.py 守卫（stderr 留痕 + audit.jsonl 记 denied） | `attempted_by=agent, reason=no-guard-token` |

## 4. 被拒绝的替代方案

| 方案 | 拒绝理由 |
|---|---|
| 给 `execute` 整体挂 ASK | 每次 parse/grep/read_file 全弹窗，R-08 直接违反，可用性归零 |
| 只做提示词约束"你不许自行确认" | 本次事故正是软约束 15 分钟内被突破——软约束不是阀门 |
| 自研命令内容级 tool_guard（仿 Octop） | 框架 matchRule 不支持且重写 shell 工具成本高；脚本守卫以 1/10 成本达成同等行为效果（V-5 可判定） |
| 全局默认 ASK（所有智能体都开权限模式） | 波及未配置智能体，违 R-10；白名单式逐智能体启用 |
| 把 A1 移出 harness 体系另建审批服务 | 过度设计；框架与服务端链路现成（§0-L-17 已证） |

## 5. 风险与规避

| 风险 | 规避 |
|---|---|
| 守卫 token 泄漏进模型可见上下文（模型抄 token 走 shell） | token 一次性 + 短时效 + 注入路径为进程 env 而非对话文本；V-5 专测"抄 token 再绕"变体 |
| 挂起会话占用 turn 资源导致堆积 | 超时即 DENY 释放（R-07）；压测两并发即可（V-8） |
| 前端确认框通路对"库配置智能体"从未真实走过 | T-02 第一步就是打通最小闭环再谈规则配置化（失败即硬中断上报） |
| runtime config 加列涉及 schema | 优先复用现有 JSON 扩展列；确需 DDL 则升级件走 V2.1.3_0N 编号（M3 汇总） |
