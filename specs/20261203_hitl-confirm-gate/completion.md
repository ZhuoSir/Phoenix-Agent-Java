# 完成清单 · hitl-confirm-gate

> 挂载 v2.1.3 ｜ 三文档 v1.0.1 / v1.0.0（陈卓 2026-12-04）｜ 更新 2026-12-04

## 一、已完成项

| 任务 | 内容 | 验证证据 | commit |
|---|---|---|---|
| T-01 | 窄工具 `confirm_finding`（继承 `ToolBase`）+ Factory 注入 ASK + 身份服务端注入 | 确认卡出现；批准前工具未执行；批准后 `actor=1000000000000000001`；`by=fake` 无效 | `ed6e1658` |
| T-02 | 确认超时按 DENY 终止 + 可配（默认 300s） | `WARN [hitl] 确认超时 timeoutSeconds=30 action=DENY`；终态 `status=cancelled` + notice 含原因 | `c52ebfcb` |
| T-03 | `finding.py` 守卫 token（`PHX_CONFIRM_GUARD`） | 无 token `exit=3` + `[hitl-guard] denied`；带 token 放行到业务校验 | `91bb1e7a` |
| T-04 | 运行配置承载 `ask_tools`（V2.1.3_01）+ 去硬编码 | 配 `confirm_finding` → 仍拦；清空 → 零弹窗直接执行（R-10） | `5bd9ef8c` |
| T-05 | 并发隔离 | 两会话 pending 并存，拒绝 B 不影响 A；顺带修 ALLOW 白名单（L-122） | `35dab85e` |
| T-06 | `--revoke` 退回误确认 | 无 token 拒绝；带 token `confirmed→draft` 并清 `confirmed_by`；二次退回 `E-STATE` | `6e02780b` |
| T-07 | 端到端：8 项核查 + 确认链 | 112 份资料/42.9s；8 项全部执行（A3/A5/A7/A15/B4 pass，A10/B5/C2 undecidable）；`confirmed_by=1000000000000000001` 落库 | 本轮 |

## 二、未完成项（如实登记）

| 任务 | 状态 | 原因 / 去向 |
|---|---|---|
| T-08 收尾四件套 | 本清单即产物；artifacts.md 已建；MILESTONE 已补行 | 无延期 |
| T-09 合并固定问 | 待用户口令 | 按流程只问不做 |

## 三、已知限制（不能假装已完成）

| # | 限制 | 影响 | 去向 |
|---|---|---|---|
| 1 | **守卫 token 可被同 uid 自造**：模型若知道 `PHX_CONFIRM_GUARD` 变量名，可 `export` 后绕过脚本守卫（实测可行） | L2 层非密码学隔离；真正的强制仍依赖 L1（服务端 ASK 阀门） | **BL-32** 执行面硬隔离 |
| 2 | **`ask_tools` 未在前端暴露**：目前只能通过 `PUT /api/agent/{id}/runtime-config` 配置 | 运营无法在界面上开阀门 | 后续 UI 任务（未立项） |
| 3 | **审计运行时目录不在卷上**：`/app/audit/runs` 与案例资料随容器重建丢失 | 每次重建需重新 `docker cp` 恢复 | 建议后续把 `/app/audit` 挂卷（未立项） |
| 4 | **确认续跑依赖时机**：客户端先断开、pending 过期后再批准，可能不落到执行 | 属 T-02 超时窗口的边界行为 | 已由 T-02 的 DENY 兜底，不再无限挂起 |

## 四、过程中登记的坑（lessons）

- **L-119** 框架权限只覆盖 `ToolBase`——只实现 `AgentTool` 的 ASK 规则形同虚设
- **L-120** 开了 `permissionContext` 后无规则工具默认 ASK，会淹没正常流程
- **L-121** 回滚脚本放错目录会被迁移器当正向件执行
- **L-122** 权限白名单必须用运行时真实工具名，否则默认 ASK 打断 agent 自身编排

## 五、缺陷核对

本 spec 过程中**未发现**既有产品的独立缺陷需登记 bugs.md（L-119~122 均为框架认知/流程坑，已入 lessons）。BL-80 已于 2026-12-04 翻「已立项(v2.1.3)」。

## 六、挂接一致性

- `releases/v2.1.3/MILESTONE.md` 已补本 spec 行（状态：Implement 7/9，T-08 完成、T-09 待合并口令）
- `specs/_project/version.md` v2.1.3 行已记 2 个 spec
- `specs/_project/backlog.md` BL-80 → 已立项(v2.1.3)
