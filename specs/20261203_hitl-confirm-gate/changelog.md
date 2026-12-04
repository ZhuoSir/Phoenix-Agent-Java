# changelog · hitl-confirm-gate

> 挂载: **v2.1.4**（2026-12-04 用户裁决 Q1；v2.1.3 未冻结，建版前置=先发版 v2.1.3）
> 来源: BL-80（2026-12-03 审计智能体 A1 实跑自确认事故；并入 2.1.3 时曾撞号 BL-78，已裁决改号）

## v1.0.0（2026-12-04）— requirements 确认①

确认人 **陈卓**。本轮改动（相对 v0.1.0）：

- **补正三处**：⑤ `HumanInTheLoop.java:94` 行号复核一致；⑥ V-8 的"agent 26"库中不存在 → 改指 **agent 24（制度专家）**；⑦ Q3 原方案"按命令内容 DENY"在框架层不可实现（`ToolBase.matchRule` 默认实现 + shell 未重写）→ 定案改为**脚本侧一次性 token 为主、DENY 兜底**
- **四项裁决落盘**：Q1 挂 v2.1.4（先冻结 v2.1.3）／Q2 DENY·300s 可配／Q3 脚本守卫 token／Q4 本期做 `--revoke`
- mdtable_check 全绿（1 文件）

### 待办
- [x] 确认①（requirements v1.0.0 · 陈卓 · 2026-12-04）
- [ ] 确认②（plan，重点核 Q3 封堵机制选型）
- [ ] 确认③（tasks）
