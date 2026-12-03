# changelog · hitl-confirm-gate

> 挂载: **待定**（启动版本问句见 requirements §六 Q1；建议新开 v2.1.4）
> 来源: BL-80（2026-12-03 审计智能体 A1 实跑自确认事故；并入 2.1.3 时曾撞号 BL-78，已裁决改号）

## v0.1.0（2026-12-03）— 立项

- 事实核验四项全部亲验（框架 API javap 实证 / confirm 链路 grep / Factory 缺口定位 / matchRule 限制确认），详见 requirements §一表格
- 坑核对 12 条（active 共 22 条全过，相交者列表化）；共享面矩阵 6 对象；日志点 6 条；被拒方案 5 个；风险 4 条
- tasks 9 项，关键顺序设计：**T-01 先打最小闭环**（通路假设若不成立即硬中断，不死磕后续）
- 待确认：Q1 版本归属 / Q2 超时默认 DENY·300s / Q3 绕道封堵选"脚本守卫 token" / Q4 随本期做 --revoke

### 待办
- [ ] 确认①（requirements）
- [ ] 确认②（plan，重点核 Q3 封堵机制选型）
- [ ] 确认③（tasks）
