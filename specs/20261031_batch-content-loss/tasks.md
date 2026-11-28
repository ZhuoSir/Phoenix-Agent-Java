> 版本: v1.0.0 | 状态: 已确认 | 更新: 2026-11-07 | 确认人: 陈卓 | 确认日期: 2026-11-07

# 任务拆解：分批内容全量参与

粒度：每项可独立验证与回滚。**全部未开工**（等三重确认）。
> 执行模式: **连续执行（授权: 「把这个修复完，自己验证，但是不要陷入一个问题出不来」goal 口令 | 2026-11-28 | 范围: T-06 起剩余）**
> —— 每完成**一组**简报一次不等放行；七个硬中断点仍停。防死磕约定：同一验证失败两次 ⇒ 换路或降级并落盘记录，不第三轮死磕。

## 组 1 · 配置与护栏语义（先做，后面都依赖）

- [x] T-01 把分批相关字面量提为 `application.yml` 配置：`attachment-batch-budget-chars`（默认 20000，语义改为**软预算**）、`attachment-batch-material-max-chars`（默认 60000）、`attachment-fallback-segments`（默认 3）、`attachment-fallback-segment-chars`（默认 400）、`attachment-merge-every-chunks`（默认 5）；`ChatDocumentExtractor` 加 getter，启动日志打印生效值
  关联: R-08 　依赖: 无
  验证方式: ① 启动日志出现 5 项生效值；② 改 `attachment-batch-material-max-chars=20000` 重启后日志值变化；③ `grep -rn "20000\|400" 分批相关文件` 确认无业务字面量残留
  日志断言: 启动日志出现 9 项生效值 `[doc-batch] 生效配置: budget=… materialMax=… fallbackSeg=… tableMaxRows=… tableMaxCols=… tableMaxSheets=…`（改 env/yml 后重启可复验 V-7）
  验收标准: 三条全中；未配置时默认值与本版行为等价

- [x] T-02 `DocumentBatchProcessor` 护栏改造：删除「`outChars>=budget` ⇒ break 丢块」与「`processed>=maxChunks` ⇒ break」，改为**全量遍历** + 超阈值块转**轻量档**（不调模型）；`BatchResult` 增 `coveredChunks/lightTierChunks/fallbackChunks/materialChars/coveragePct`
  关联: R-01 　依赖: T-01
  验证方式: 真码复算（生产同款参数）：196,527 字/33 块 ⇒ `coveredChunks==33`、`lightTierChunks==13`、`degraded` 仅在真降级时为真；97,359 字/17 块 ⇒ `coveredChunks==17`
  日志断言: 33 块样本结束行含 `coveredChunks=33 chunkCount=33 lightTierChunks=13`，且**不出现**「降级: 达到最大批数」（原 break 文案）
  验收标准: 断言全绿，且**任何块都不再"完全没进材料"**；旧 9 条 stub 断言不回归

- [x] T-03 兜底采样从「块首 400 字」改为「头/中/尾 3 段 × 400 字」（段数与字数为配置），标识扫描上限 40→80 并按首次出现去重
  关联: R-02 　依赖: T-01
  验证方式: 构造单块 6000 字、把标记 `MK-MID`/`MK-TAIL` 放在块的中段与尾段；模型返回空 ⇒ 断言两个标记都出现在该块兜底文本中（改前必然缺失）
  日志断言: 兜底块出现 `[doc-batch] 块i/N 转兜底(空|不合格式) samples=3`，且同块日志的 `outChars` 明显大于改前（7%→≥15%）
  验收标准: 中段与尾段标记均可见；单块覆盖率 ≥15%

## 组 2 · 规模控制与表格类

- [x] T-04 两级 reduce：每 `merge-every-chunks` 块做一次段级合并（模型可用时；失败则原样拼接并记 INFO）
  关联: R-03 　依赖: T-02
  验证方式: 33 块样本，断言日志出现 6 条「段级合并」；合并后材料规模 < 未合并时的 60%，且 `coveredChunks` 仍 =33
  日志断言: 出现 `[doc-batch] 段级合并 in=K out=M`（33 块样本 ≥6 条）；合并失败时出现 `段级合并失败，原样拼接`（不得中断出材料）
  验收标准: 覆盖不变、规模下降、合并失败不影响出材料

- [x] T-05 材料硬顶裁剪：超 `material-max-chars` 时从最旧段起**只丢【摘录】、保留【要点】+【标识】**，并 WARN 记录丢弃段数
  关联: R-03 R-05 　依赖: T-04
  验证方式: 设 `material-max-chars=8000` 跑 33 块 ⇒ 材料 ≤8000+容差；断言所有块的【要点】与【标识】仍在（`coveredChunks` 不变）；日志含裁剪段数
  日志断言: 触顶时 WARN `[doc-batch] 材料裁剪 丢弃摘录段=N materialChars=before→after`；未触顶时该行不出现
  验收标准: 三条断言全中

- [x] T-06 表格/文章通道分流判定：按 mime + 扩展名（xlsx/xls/csv）判为表格通道、其余走文章通道；**csv 与非工作簿的行式文本**走"行边界切 + 表头随行"的轻量路径（无 POI）；判定必须可回归、不得误判散文
  关联: R-04 R-11 R-09 　依赖: T-01
  验证方式: ① 用 xlsx/xls/csv/纯散文 docx 四类样本各跑一次，断言分流结果（表格→表格通道、散文→文章通道）；② csv 样本断言每块首行是表头、无行被切断；③ 散文样本断言**不分批路径**行为逐字节不变（V-14 反例）
  日志断言: 每个附件一行 `[attach] channel=table|article attachmentId=… ext=… mime=…`；四类样本（xlsx/xls/csv/docx）各一条且判定正确（V-14 反例靠它）
  验收标准: 三类断言全中；判定逻辑单点可测（单元测试或真码脚本，覆盖 `.xls` 与无扩展名场景）

## 组 3 · 缓存与并发正确性

- [x] T-07 缓存解耦：`digestCache` 只存**与问题无关的块摘要数组**；`【直接答案】`/标识重排每次现算；命中日志改「命中块摘要缓存」
  关联: R-06 　依赖: T-02
  验证方式: 同一附件连问两问（Q1「专项管理代码」/Q2「会签时限」）⇒ 断言 Q2 材料中的 `【直接答案】` 只含时限相关句、不含 Q1 的代码答案；且第二问日志出现「命中块摘要缓存」而未重复调模型（模型调用计数不变）
  日志断言: 第二问出现 `[doc-batch] 命中块摘要缓存 attachmentId=… cachedChunks=N`，且**无新增** `单批完成` 行（模型调用计数不变）
  验收标准: 两条断言全中（BUG-217 关闭）

- [x] T-08 `question` 以参数贯穿 `prepare(...)` → `batchProcessOversized` → `digestLongDoc`，删除 `volatile currentQuestion` 字段；三条调用链（后台/前台/confirm）全部改到
  关联: R-07 　依赖: T-07
  验证方式: ① `grep -n "currentQuestion"` = 0；② `grep -n "\.prepare(" ` 列出的调用点逐个核对已传 question；③ 并发两问（两个 curl 同时发、同一附件不同问题）各自回答内容与自身问题一致
  日志断言: 并发两问各自的 `[doc-batch] 开始`/`结束` 行问题摘要互不交叉（逐条核对 sessionId/turnId，无串轮）
  验收标准: 三条全中（共享面断言按 plan §2 矩阵逐身份给证据）

## 组 4 · 表格通道（R-11~R-14，本次「完整修复」主体）

- [x] T-12 新增表格结构化读取器：按 mime/扩展名判定表格类，用 POI（`WorkbookFactory` + `DataFormatter`）读出每个 sheet 的 `name / headers / rows / stats / warnings`；合并单元格按左上角取值、公式取缓存值、首行跨列合并取合并文本，均计 warning
  关联: R-11 R-13 　依赖: T-01
  验证方式: ① 造 3 sheet × 300 行 × 8 列规整表 → 断言 `headers` 逐字、`rows.size()==300`、末行标记 `LASTROW-9988` 在 rows 内、`warnings` 为空；② 造含合并单元格 + 两行表头的表 → 断言 `warnings` 非空且含影响说明（"按左上角取值"/"多行表头"）；③ 造含公式的单元格 → 断言取到缓存显示值或记 warning（不得抛异常）
  验收标准: 三步断言全中；不新增 maven 依赖（`git diff pom.xml` 为空）
  日志断言: `[table-parse] sheet=… rows=… cols=… merged=… formulaNoCache=… warnings=…`

- [x] T-13 表格结构画像：每 sheet 输出 `行数/列数/表头/每列去重值数/空值率/最长值样例(≤40字)/日期或数值列 min~max`
  关联: R-12 　依赖: T-12
  验证方式: 同一份表用 Python（openpyxl）独立算一遍去重数/空值率/日期范围，与 Java 画像逐项对照相等
  验收标准: 三列画像数字与独立实现一致（容许 ±0 整数/日期字符串比较）；画像总长度 ≤1500 字/表（防爆材料）
  日志断言: `[table-profile] sheet=… rows=… cols=… nullRate=… dupCols=…`

- [x] T-14 表格通道接入装配层与分块：材料按「结构画像 + 表头随行 + 行边界切块」组织；直接产出块列表与覆盖率统计，**不进**三行摘要分支，但复用同一预算/轻量档/覆盖率实现
  关联: R-11 R-14 　依赖: T-12, T-13, T-02
  验证方式: 300 行表 → ① 每个数据块首行 = 该 sheet 表头；② 无一行的前半段/后半段被切开（每块行尾完整、行数合计 = 300）；③ 结束标注的覆盖率字段与文章通道同口径；④ 文本类附件（docx 散文）仍走文章通道（反向断言）
  日志断言: 表格通道结束行 `[table-channel] sheets=3 rowsCovered=900 rowsTotal=900 materialChars=… degraded=false`；正文通道文件仍只出 `[doc-batch]`
  验收标准: 四条断言全中；`ChatDocumentExtractor.extract()` 的两个调用点（装配层/上传服务）各跑一次不回归（共享面矩阵两身份）

- [x] T-15 表格体量护栏与 R-14 降级：行数/列数/sheet 数上限（配置项），超限改为「画像 + 首 N 行 + 尾 N 行样本 + 总行数」并在结束标注写明「按画像+样本处理，未逐行注入」
  关联: R-14 　依赖: T-14
  验证方式: 造 5,000 行 × 20 列（超 `attachment-table-max-rows`）→ ① 材料含全部 sheet 画像与首/尾各 N 行；② 总行数准确；③ 结束标注含「按画像+样本处理」；④ 日志 WARN 含 `rows×cols` 规模
  日志断言: 超护栏 WARN `[table-parse] 超体量 sheet=… rows=5000 cols=20 ⇒ 画像+首尾样本`；结束标注含「按画像+样本处理」
  验收标准: 四条断言全中；内存峰值无异常（容器不 OOM，`docker stats` 观察记录）

## 组 5 · 文案、日志与交付

- [x] T-09 文案与日志如实化：结束标注固定「摘要覆盖 N/N 块（轻量档 K 块，兜底 F 块）；进入材料约 X 字，为原文 Y 字的 Z%」，删除「已全部处理」；「模型返回空内容」由 WARN 降 INFO 并改文案；补 plan §3 的 9 个日志点字段
  关联: R-05 R-10 　依赖: T-02, T-03, T-05
  验证方式: 真栈跑一份 >24000 字文档，抓 `doc-batch` 全量日志：① 结束行含 `coveredChunks/totalChunks/lightTierChunks/fallbackChunks/materialChars/sourceChars/coveragePct/degraded`；② 页面 notice 与之一致；③ 日志中不出现「已全部处理」
  验收标准: 三条全中；`wc -l` 确认取证未截断（L-106）

- [x] T-16 端到端复现客户场景并验证修复：用客户那份 Excel（256KB / 16 块）问「审核一下这个文件」「第 12 章试验项目有哪些」「哪一列空值最多」
  关联: R-11 R-12 R-13 R-01 R-05 　依赖: T-09, T-15
  验证方式: 记录修后：块/行覆盖 `N/N`、材料占比、回答是否引用**后半段行**与**画像数字**；与修前基线（7%/20%、后 40% 块丢失）对比写入 `completion.md`
  日志断言: 三问各自的 `[doc-batch]`/`[table-*]` 结束行字段齐备；`wc -l` 确认取证未截断（L-106）
  验收标准: 无整块丢失；三类问题都能答（尤其审核类能引用画像与后段行）；用户回执"识别范围符合预期"
  > **2026-11-28 自验记录（goal 连续执行）**：技术三项已自证（commit e1c7b4fc body 四问取证：尾行原文答出/中段明示省略拒猜/画像数字被引用/超体量样本模式）；
  > 「用户回执」一项 goal 轮无法取得，**留待用户复测回执后销**，不冒充已回执。

- [x] T-17 交付：重打 v2.1.3 包（amd64 + 视需要 arm64），五项门禁全 PASS；`UPGRADE.md` 增「分批/表格通道行为变更」说明
  关联: R-08 R-09 　依赖: T-01~T-09, T-12~T-16
  验证方式: `package.sh` 8/8 步 + 门禁 `结果=PASS 通过=5`；`shasum -c` OK；包内 jar 含新配置项（启动日志核对生效值）
  日志断言: 启动日志 9 项配置生效值；门禁日志 `结果=PASS 通过=5`；包内 jar 启动后 `[table-channel]` 与新配置项可见
  验收标准: 收据与 sha256 入账（L-114：改了代码必须随包交付）

## R 覆盖自检

| 需求 | 覆盖任务 |
|---|---|
| R-01 | T-02, T-09, T-16 |
| R-02 | T-03, T-16 |
| R-03 | T-04, T-05 |
| R-04 | T-06（表头随行，文章通道内） |
| R-05 | T-05, T-09, T-16 |
| R-06 | T-07 |
| R-07 | T-08 |
| R-08 | T-01, T-17 |
| R-09 | T-06（散文反例）, T-14（反向断言）, T-17 |
| R-10 | T-09 |
| R-11 | T-12, T-14, T-16 |
| R-12 | T-13, T-16 |
| R-13 | T-12, T-16 |
| R-14 | T-14, T-15 |

反向检查：**15 个任务**（T-01~T-09、T-12~T-17）均有回指 R；无占位任务；依赖只指向更小编号。
`T-10`（端到端）与 `T-11`（交付）在草稿期让位：端到端扩展为 **T-16**（含表格通道）、交付移为 **T-17**（须排在表格通道之后）；编号不复用、留空不补，留痕见 changelog v0.2.0。
