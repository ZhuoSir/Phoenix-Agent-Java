package com.phoenix.agent.harness.attachment;

import com.phoenix.agent.service.harness.HarnessModelRegistry;
import com.phoenix.data.component.AdminRoleGuard;
import com.phoenix.data.entity.ChatAttachment;
import com.phoenix.data.service.chat.ChatAttachmentService;
import com.phoenix.data.service.chat.ChatDocumentExtractor;
import com.phoenix.data.service.file.FileStorageService;
import io.agentscope.core.message.ContentBlock;
import io.agentscope.core.message.ImageBlock;
import io.agentscope.core.message.Base64Source;
import io.agentscope.core.message.TextBlock;
import io.agentscope.core.message.UserMessage;
import io.agentscope.core.model.GenerateOptions;
import io.agentscope.core.model.ChatModelBase;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.core.io.Resource;
import org.springframework.stereotype.Component;
import reactor.core.publisher.Flux;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Schedulers;

import java.util.ArrayList;
import java.util.Base64;
import java.util.List;

/**
 * 对话附件装配器（chat-attachment-understanding T-06，plan 决策2 v1.3.0 **两阶段**）。
 *
 * <p>**阶段1**：图片交 MULTIMODAL 模型（qwen3.8-max）做结构化视觉理解 → 描述文本；
 * **阶段2**：把「图片描述 + 文档抽取文本 + 用户提示词」交给**正常 agent 循环**
 * （技能/工具/记忆/会话工作区全部保留 —— AgentScope 无 per-call 模型覆盖，故不在此换模型）。
 *
 * <p>R-07：MULTIMODAL 未配置/失败 ⇒ **降级但显式告知**，绝不产出"假装看过图"的内容；
 * 只发图片而无文本可答时，明确说明无法理解图片（不编造）。
 * <p>共享面 S1'：attachmentIds 为空即**短路返回**，既有调用零额外开销、行为逐字节不变。
 */
@Slf4j
@Component
@RequiredArgsConstructor
public class ChatAttachmentAssembler {

	/** 阶段1 单图字节上限（base64 会膨胀 ~33%，过大直接跳过并告知） */
	private static final int MAX_IMAGE_BYTES = 8 * 1024 * 1024;

	/** 结构化视觉理解提示词：要求只描述确实存在的内容，抑制编造 */
	private static final String DESCRIBE_PROMPT = """
			请对这张图片做结构化视觉理解，供后续对话使用。依次输出：
			1) 图片类型（界面截图/照片/图表/文档扫描/其他）；
			2) 版面与关键元素（位置关系、图标、按钮、表格结构等）；
			3) 图中出现的文字（原样转录，保留数字与编号）；
			4) 若为图表：坐标轴、图例、趋势与关键数值；
			5) 值得注意的细节或异常。
			只描述图片中确实存在的内容，不要推测或编造。""";

	private final ChatAttachmentService chatAttachmentService;

	private final ChatDocumentExtractor documentExtractor;

	private final FileStorageService fileStorageService;

	private final AdminRoleGuard adminRoleGuard;

	private final HarnessModelRegistry harnessModelRegistry;

	private final com.phoenix.data.service.chat.TableWorkbookReader tableWorkbookReader;

	/** 装配结果：注入文本 + 用户可见告知 + 是否降级 */
	public record Context(String injectedText, List<String> notices, boolean degraded) {

		public boolean empty() {
			return (injectedText == null || injectedText.isBlank()) && notices.isEmpty();
		}

		public static Context none() {
			return new Context(null, List.of(), false);
		}

	}

	/** 单个附件的载入结果（阶段1 之前） */
	private record Loaded(ChatAttachment att, String docText, String docNotice, byte[] imageBytes,
			AttachmentChannel channel, com.phoenix.data.service.chat.TableWorkbookReader.WorkbookTables tables) {
	}

	/**
	 * 装配附件上下文。attachmentIds 为空 ⇒ 立即返回空上下文（S1' 短路，不做任何 IO）。
	 */
	public Mono<Context> prepare(List<Long> attachmentIds, String viewerId) {
		return prepare(attachmentIds, viewerId, null);
	}

	/**
	 * 装配附件上下文（T-09：超长文档走分批处理）。
	 * @param progress 进度回调（可为 null）：参数为「第 x 批 / 共 N 批」提示文案，由上层转成 notice 帧
	 */
	public Mono<Context> prepare(List<Long> attachmentIds, String viewerId, java.util.function.Consumer<String> progress) {
		return prepare(attachmentIds, viewerId, progress, null);
	}

	/**
	 * 装配附件上下文（T-09 + A/B 优化）。
	 * @param question 用户问题（用于 B：检索式前置；可为 null）
	 */
	public Mono<Context> prepare(List<Long> attachmentIds, String viewerId,
			java.util.function.Consumer<String> progress, String question) {
		if (attachmentIds == null || attachmentIds.isEmpty()) {
			return Mono.just(Context.none());
		}
		boolean superAdmin = viewerId != null && adminRoleGuard.isAdmin(viewerId);
		return Mono.fromCallable(() -> load(attachmentIds, viewerId, superAdmin))
			.subscribeOn(Schedulers.boundedElastic())
			.flatMap(loaded -> batchProcessOversized(loaded, progress, question))
			.flatMap(this::describeImages);
	}

	/** digest 结果：摘要文本 + 覆盖率说明（T-06 降级文案 / T-08 幂等复用） */
	private record DigestResult(String digest, String coverage) {
	}

	/**
	 * 缓存值（T-07 / R-06）：**只存与用户问题无关**的块摘要段与覆盖率说明。
	 * 按问题生成的【直接答案】/标识重排每次现算 ⇒ 换问题不会命中上一问的答案（BUG-217）。
	 */
	private record CachedBatch(java.util.List<String> segments, String coverage) {
	}

	/** T-08：同轮同附件幂等缓存（key=attachmentId:chars，10 分钟过期） */
	private final java.util.Map<String, Object[]> digestCache = new java.util.concurrent.ConcurrentHashMap<>();


	/** T-09：超长文档分批（长度 > maxExtractChars 才触发；否则原样返回，R-10） */
	private Mono<List<Loaded>> batchProcessOversized(List<Loaded> loaded, java.util.function.Consumer<String> progress,
			String question) {
		boolean anyOversized = loaded.stream()
			.anyMatch(l -> (l.docText() != null && l.docText().length() > documentExtractor.getMaxExtractChars())
					|| (l.tables() != null && l.docText() == null));
		if (!anyOversized) {
			return Mono.just(loaded);
		}
		return Mono.fromCallable(() -> {
			List<Loaded> out = new ArrayList<>();
			for (Loaded l : loaded) {
				boolean isTable = l.tables() != null && l.docText() == null;
				if (!isTable
						&& (l.docText() == null || l.docText().length() <= documentExtractor.getMaxExtractChars())) {
					out.add(l);
					continue;
				}
				DigestResult dr = digestLongDoc(l, progress, question);
				if (dr == null) {
					out.add(l);
					continue;
				}
				String notice = (isTable
						? "附件《" + l.att().getFileName() + "》为表格，已按「结构画像 + 表头随行分块」处理；"
						: "附件《" + l.att().getFileName() + "》内容较长，已分批处理（摘要+关键标识+关键摘录）；")
						+ dr.coverage();
				log.info("[doc-batch] digest 就绪: attachmentId={}, digestChars={}, head={}", l.att().getId(),
						dr.digest() == null ? 0 : dr.digest().length(),
						dr.digest() == null ? "" : dr.digest().replace("\n", " ").substring(0,
								Math.min(600, dr.digest().length())));
				out.add(new Loaded(l.att(), dr.digest(), notice, null, l.channel(), l.tables()));
			}
			return out;
		}).subscribeOn(Schedulers.boundedElastic());
	}

	private static int pctSafe(int a, int b) {
		return b == 0 ? 0 : (int) Math.round(a * 100.0 / b);
	}

	/**
	 * 表格通道（T-14/T-15 / R-11~R-14）：画像 + 表头随行分块；超体量表降级为画像+首尾样本。
	 * 返回的 BatchResult.segments 已含画像块与警告块（均与问题无关，可随缓存复用）。
	 */
	private DocumentBatchProcessor.BatchResult digestWorkbook(Loaded l, DocumentBatchProcessor.Options opt,
			DocumentBatchProcessor.ChatFn chatFn, java.util.function.BiConsumer<Integer, Integer> progressFn) {
		int maxRows = documentExtractor.getTableMaxRows();
		int maxCols = documentExtractor.getTableMaxCols();
		int maxSheets = documentExtractor.getTableMaxSheets();
		int sampleRows = documentExtractor.getTableSampleRows();
		List<com.phoenix.data.service.chat.TableWorkbookReader.SheetTable> sheets = l.tables().sheets();
		List<String> profiles = new ArrayList<>();
		List<String> bookWarnings = new ArrayList<>(l.tables().warnings());
		List<DocumentChunker.Chunk> chunks = new ArrayList<>();
		boolean sampled = false;
		int off = 0;
		int sourceChars = 0;
		if (sheets.size() > maxSheets) {
			bookWarnings.add("共 " + sheets.size() + " 个工作表，超过上限 " + maxSheets + "，第 " + (maxSheets + 1)
					+ " 表起仅出画像+首尾样本");
		}
		for (int si = 0; si < sheets.size(); si++) {
			com.phoenix.data.service.chat.TableWorkbookReader.SheetTable t = sheets.get(si);
			profiles.add(com.phoenix.data.service.chat.TableProfiler
				.render(com.phoenix.data.service.chat.TableProfiler.profile(t)));
			boolean over = si >= maxSheets || t.rows().size() > maxRows || t.headers().size() > maxCols;
			if (over) {
				sampled = true;
				log.warn("[table-parse] 超体量 sheet={} rows={} cols={} sheetIdx={} ⇒ 画像+首尾样本", t.name(),
						t.rows().size(), t.headers().size(), si + 1);
				bookWarnings.add("工作表「" + t.name() + "」超体量护栏，按画像+首尾样本处理，未逐行注入");
				String text = TableMaterialRenderer.sampleSheetText(t, maxCols, sampleRows);
				chunks.add(new DocumentChunker.Chunk(chunks.size(), text, off, off + text.length()));
				off += text.length();
				sourceChars += text.length();
			}
			else {
				String text = TableMaterialRenderer.sheetRowText(t, maxCols);
				sourceChars += text.length();
				for (String rc : RowTableSplitter.splitWithHeader(text, opt.chunkSize())) {
					chunks.add(new DocumentChunker.Chunk(chunks.size(), rc, off, off + rc.length()));
					off += rc.length();
				}
			}
		}
		// 行文本总量超材料硬顶 ⇒ 全表改样本模式（R-14：保画像+首尾样本+总行数，不撑爆上下文）
		if (sourceChars > opt.materialMaxChars()) {
			log.warn("[table-parse] 行文本总量 {} 字超材料硬顶 {} ⇒ 全表改画像+首尾样本", sourceChars,
					opt.materialMaxChars());
			bookWarnings.add("行文本总量超材料硬顶，全部工作表按画像+首尾样本处理，未逐行注入");
			chunks = new ArrayList<>();
			off = 0;
			sourceChars = 0;
			sampled = true;
			for (com.phoenix.data.service.chat.TableWorkbookReader.SheetTable t2 : sheets) {
				String text = TableMaterialRenderer.sampleSheetText(t2, maxCols, sampleRows);
				chunks.add(new DocumentChunker.Chunk(chunks.size(), text, off, off + text.length()));
				off += text.length();
				sourceChars += text.length();
			}
		}
		List<String> segments = new ArrayList<>();
		segments.add(String.join("\n", profiles));
		int covered = chunks.size();
		if (chatFn == null) {
			// 无模型：行文本/样本逐块原样入材料（确定性，覆盖=块数）
			segments.addAll(chunks.stream().map(DocumentChunker.Chunk::text).toList());
		}
		else {
			DocumentBatchProcessor.BatchResult r = DocumentBatchProcessor.processChunks(chunks, sourceChars, opt,
					chatFn, progressFn);
			segments.addAll(r.segments());
			covered = r.coveredChunks();
			if (!bookWarnings.isEmpty()) {
				segments.add("【表格读取警告】\n- " + String.join("\n- ", bookWarnings));
				String coverage = r.coverageNote() + (sampled ? "；超体量表按画像+样本处理，未逐行注入" : "");
				return new DocumentBatchProcessor.BatchResult(r.totalChunks(), r.processedChunks(),
						r.degraded() || sampled, r.digest(), coverage, r.elapsedMs(), covered, r.lightTierChunks(),
						r.fallbackChunks(), r.materialChars(), r.coveragePct(), segments);
			}
			String coverage = r.coverageNote() + (sampled ? "；超体量表按画像+样本处理，未逐行注入" : "");
			return new DocumentBatchProcessor.BatchResult(r.totalChunks(), r.processedChunks(), r.degraded() || sampled,
					r.digest(), coverage, r.elapsedMs(), covered, r.lightTierChunks(), r.fallbackChunks(),
					r.materialChars(), r.coveragePct(), segments);
		}
		if (!bookWarnings.isEmpty()) {
			segments.add("【表格读取警告】\n- " + String.join("\n- ", bookWarnings));
		}
		String coverage = "表格 " + sheets.size() + " 表，行文本按块注入 " + covered + "/" + chunks.size()
				+ " 块（无模型参与）" + (sampled ? "；超体量表按画像+样本处理，未逐行注入" : "");
		log.info("[table-channel] sheets={} rowsTotal={} chunks={} covered={} sampled={} materialChars={}",
				sheets.size(), sheets.stream().mapToInt(x -> x.rows().size()).sum(), chunks.size(), covered, sampled,
				sourceChars);
		return new DocumentBatchProcessor.BatchResult(chunks.size(), covered, sampled, String.join("\n\n", segments),
				coverage, 0, covered, 0, 0, sourceChars, pctSafe(covered, chunks.size()), segments);
	}

	/** 调模型逐批抽要点（同步，运行在 boundedElastic） */
	private DigestResult digestLongDoc(Loaded l, java.util.function.Consumer<String> progress, String question) {
		// T-07/T-08：同附件同长度 10 分钟内**模型批处理**只跑一次；缓存值不含问题相关内容
		// 表格通道 docText 为 null ⇒ 用总行数做缓存键的第二段（T-14 修复 NPE）
		int sizeKey = l.docText() != null ? l.docText().length()
				: (l.tables() == null ? 0 : l.tables().sheets().stream().mapToInt(t -> t.rows().size()).sum());
		String cacheKey = l.att().getId() + ":" + sizeKey;
		CachedBatch cb = null;
		Object[] cached = digestCache.get(cacheKey);
		if (cached != null && (long) cached[0] > System.currentTimeMillis()) {
			cb = (CachedBatch) cached[1];
			log.info("[doc-batch] 命中块摘要缓存，跳过重复模型批处理: attachmentId={}, cachedChunks={}, sizeKey={}",
					l.att().getId(), cb.segments().size(), sizeKey);
			if (progress != null) {
				progress.accept(cb.coverage());
			}
		}
		try {
			if (cb == null) {
				ChatModelBase model = harnessModelRegistry.getOpenAIChatModel();
				if (model == null && l.tables() == null) {
					log.warn("[doc-batch] 无可用 CHAT 模型，跳过分批（保持原文注入）: file={}", l.att().getFileName());
					return null;
				}
				if (model == null) {
					log.warn("[doc-batch] 无可用 CHAT 模型，表格通道走确定性注入（画像+行文本/样本）: file={}",
							l.att().getFileName());
				}
				DocumentBatchProcessor.ChatFn chatFn = model == null ? null : prompt -> {
					UserMessage msg = new UserMessage(List.of(TextBlock.builder().text(prompt).build()));
					// 本地小模型（qwen3:8b）思考链很长：关思考 + 限输出，避免单批超过超时或重复 token
					GenerateOptions opts = GenerateOptions.builder()
						.temperature(0.2)
						.maxTokens(800)
						.thinkingBudget(0)
						.build();
					StringBuilder sb = model.stream(List.of(msg), List.of(), opts)
						.map(r -> textOf(r.getContent()))
						.reduce(new StringBuilder(), StringBuilder::append)
						.block(java.time.Duration.ofSeconds(documentExtractor.getChunkTimeoutSeconds()));
					return sb == null ? null : sb.toString();
				};
				// T-01/T-03：分批参数（预算、兜底采样粒度）全部来自配置，不再用字面量
				DocumentBatchProcessor.Options opt = new DocumentBatchProcessor.Options(documentExtractor.getChunkSize(),
					documentExtractor.getChunkOverlap(), documentExtractor.getMaxChunks(),
					documentExtractor.getBatchBudgetChars(), documentExtractor.getFallbackSegments(),
						documentExtractor.getFallbackSegmentChars(), documentExtractor.getMergeEveryChunks(), 1,
						documentExtractor.getMaterialMaxChars());
				java.util.function.BiConsumer<Integer, Integer> progressFn = (i, n) -> {
					if (progress != null) {
						progress.accept("正在处理第 " + i + "/" + n + " 批…");
					}
				};
				DocumentBatchProcessor.BatchResult r;
				if (l.tables() != null) {
					r = digestWorkbook(l, opt, chatFn, progressFn);
				}
				else if (l.channel() == AttachmentChannel.TABLE_CSV || l.channel() == AttachmentChannel.ROWISH_TEXT) {
				// T-06 / R-04：行式文本不走文章切分——行边界切块 + 每块带表头（无 POI、零新依赖）
					List<String> rowChunks = RowTableSplitter.splitWithHeader(l.docText(), documentExtractor.getChunkSize());
					List<DocumentChunker.Chunk> chunks = new ArrayList<>();
					int off = 0;
					for (int ci = 0; ci < rowChunks.size(); ci++) {
						String rc = rowChunks.get(ci);
						chunks.add(new DocumentChunker.Chunk(ci, rc, off, off + rc.length()));
						off += rc.length();
					}
					log.info("[attach] 行式通道切分: attachmentId={}, chunks={}, 首块行数={}", l.att().getId(), chunks.size(),
							chunks.isEmpty() ? 0 : RowTableSplitter.dataRowCount(chunks.get(0).text()) + 1);
					r = DocumentBatchProcessor.processChunks(chunks, l.docText().length(), opt, chatFn, progressFn);
				}
				else {
					r = DocumentBatchProcessor.process(l.docText(), opt, chatFn, progressFn);
				}
				if (progress != null) {
					progress.accept(r.coverageNote());
				}
				cb = new CachedBatch(r.segments(), r.coverageNote());
				digestCache.put(cacheKey, new Object[] { System.currentTimeMillis() + 10 * 60 * 1000L, cb });
			}
			// T-07 / R-06：以下前置内容**与问题相关**，每次现算、不进缓存；T-08：问题以参数传入（无单例字段）
			String[] prefix = QuestionPrefixBuilder.prefixAndTail(l.docText(), question);
			String idHeader = prefix[0];
			String tailDirect = prefix[1];
			return new DigestResult(idHeader + String.join("\n\n", cb.segments()) + tailDirect, cb.coverage());
		}
		catch (Exception e) {
			log.warn("[doc-batch] 分批失败，回退原文注入: file={}, reason={}", l.att().getFileName(), e.toString());
			return null;
		}
	}

	/**
	 * 把附件材料追加到用户原文之后（react 族复用；harness 族走 buildUserMessage）。
	 * **ctx 为空/无注入文本时原样返回 content** ⇒ 不带 attachmentIds 的既有调用行为不变（S1'）。
	 */
	public String enrich(String content, Context ctx) {
		if (ctx == null || ctx.injectedText() == null || ctx.injectedText().isBlank()) {
			return content;
		}
		return (content == null ? "" : content) + "\n\n" + ctx.injectedText();
	}

	/** 同步载入 + 鉴权 + 文档抽取（弹性线程） */
	private List<Loaded> load(List<Long> ids, String viewerId, boolean superAdmin) {
		List<Loaded> out = new ArrayList<>();
		for (Long id : ids) {
			if (id == null) {
				continue;
			}
			try {
				// R-11 / L-58：逐个校验归属（非本人且非超管 → 403 由 service 抛）
				ChatAttachment att = chatAttachmentService.requireAccessible(id, viewerId, superAdmin);
				Resource res = chatAttachmentService.openResource(att);
				byte[] bytes = res.getContentAsByteArray();
				if ("IMAGE".equals(att.getKind())) {
					if (bytes.length > MAX_IMAGE_BYTES) {
						out.add(new Loaded(att, null, "图片过大（超过 " + (MAX_IMAGE_BYTES / 1024 / 1024)
								+ "MB），本次未参与图片理解", null, null, null));
					}
					else {
						out.add(new Loaded(att, null, null, bytes, null, null));
					}
				}
				else {
					// 文档：一律就地重新抽取（status 可能陈旧；且需要**具体失败原因**注入，R-09）。
					// 注意：不得对 EXTRACT_FAILED 短路成笼统文案 —— 否则模型不知道"为什么"，
					// 会回答"没收到附件"而不是"这是扫描件、本期不支持"（用户实测反馈 2026-10-09）。
					ChatDocumentExtractor.ExtractResult er = documentExtractor.extract(bytes, att.getMime(), att.getFileName());
					if (!er.isOk()) {
						out.add(new Loaded(att, null, "附件《" + att.getFileName() + "》解析失败：" + er.getFailureReason()
								+ "（其内容未参与本次回答）", null, null, null));
						continue;
					}
					String notice = er.isTruncated()
							? ("附件《" + att.getFileName() + "》超过单文档安全上限（"
									+ documentExtractor.getSafeMaxChars() + " 字符），仅处理前 "
									+ documentExtractor.getSafeMaxChars() + " 字符")
							: null;
					// T-06：通道判定 + 逐附件日志（判定保守：散文必为 ARTICLE，见 V-14 反例）
					AttachmentChannel channel = AttachmentChannel.route(att.getMime(), att.getExt(), er.getText());
					log.info("[attach] channel={} attachmentId={} ext={} mime={} chars={}", channel, id, att.getExt(),
							att.getMime(), er.getText() == null ? 0 : er.getText().length());
					if (channel == AttachmentChannel.TABLE_WORKBOOK) {
						// T-12/T-14：工作簿走结构化读取，不再用 Tika 拉平文本
						try {
							com.phoenix.data.service.chat.TableWorkbookReader.WorkbookTables tables = tableWorkbookReader
								.read(bytes);
							int totalRows = tables.sheets().stream().mapToInt(t -> t.rows().size()).sum();
							log.info("[table-parse] 读取成功 attachmentId={} sheets={} totalRows={} warnings={}", id,
									tables.sheets().size(), totalRows, tables.warnings().size());
							String rendered = TableMaterialRenderer.renderSmall(tables,
									documentExtractor.getTableMaxCols());
							if (rendered.length() <= documentExtractor.getMaxExtractChars()) {
								// 小表：画像+全行直接注入，不触发分批（R-09 精神：能全给就全给）
								out.add(new Loaded(att, rendered, null, null, channel, tables));
							}
							else {
								out.add(new Loaded(att, null, null, null, channel, tables));
							}
						}
						catch (Exception e) {
							log.warn("[table-parse] 表格读取失败，按解析失败告知: attachmentId={}, reason={}", id, e.toString());
							out.add(new Loaded(att, null, "附件《" + att.getFileName() + "》表格结构无法读取：" + e.getMessage()
									+ "（其内容未参与本次回答）", null, channel, null));
						}
						continue;
					}
					out.add(new Loaded(att, er.getText(), notice, null, channel, null));
				}
			}
			catch (Exception e) {
				// 单个附件失败不拖垮整轮：记告知，继续装配其余附件
				log.warn("附件装配失败: id={}, reason={}", id, e.getMessage());
				out.add(new Loaded(null, null, "附件(id=" + id + ")不可用：" + e.getMessage(), null, null, null));
			}
		}
		return out;
	}

	/** 阶段1：图片 → 多模态结构化描述（无 MULTIMODAL 配置 ⇒ 降级并显式告知，R-07） */
	private Mono<Context> describeImages(List<Loaded> loaded) {
		List<Loaded> images = loaded.stream().filter(l -> l.imageBytes() != null).toList();
		if (images.isEmpty()) {
			return Mono.just(build(loaded, List.of(), false));
		}
		ChatModelBase model = harnessModelRegistry.getOpenAIMultimodalModel();
		if (model == null) {
			// R-07：降级但显式告知；绝不暗示"看过图"
			List<String> notices = new ArrayList<>();
			for (Loaded l : images) {
				notices.add("图片《" + l.att().getFileName() + "》未被理解（多模态模型不可用），本次仅根据文本内容作答");
			}
			log.warn("含图请求但未配置 MULTIMODAL 模型 ⇒ 按 R-07 降级并显式告知（{} 张图）", images.size());
			return Mono.just(build(loaded, notices, true));
		}
		return Flux.fromIterable(images)
			.concatMap(l -> describe(model, l).map(desc -> new String[] { l.att().getFileName(), desc })
				.onErrorResume(e -> {
					log.warn("图片理解失败，按 R-07 降级: name={}, reason={}", l.att().getFileName(), e.getMessage());
					return Mono.just(new String[] { l.att().getFileName(), null });
				}))
			.collectList()
			.map(results -> {
				List<String> notices = new ArrayList<>();
				List<String[]> ok = new ArrayList<>();
				boolean degraded = false;
				for (String[] r : results) {
					if (r[1] == null || r[1].isBlank()) {
						notices.add("图片《" + r[0] + "》未被理解（多模态调用失败），本次仅根据文本内容作答");
						degraded = true;
					}
					else {
						ok.add(r);
					}
				}
				return build(loaded, ok, notices, degraded);
			});
	}

	private Mono<String> describe(ChatModelBase model, Loaded l) {
		List<ContentBlock> blocks = List.of(TextBlock.builder().text(DESCRIBE_PROMPT).build(),
				ImageBlock.builder()
					.source(Base64Source.builder()
						.mediaType(l.att().getMime())
						.data(Base64.getEncoder().encodeToString(l.imageBytes()))
						.build())
					.build());
		UserMessage msg = new UserMessage(blocks);
		return model.stream(List.of(msg), List.of(), GenerateOptions.builder().build())
			.map(r -> textOf(r.getContent()))
			.reduce(new StringBuilder(), StringBuilder::append)
			.map(sb -> sb.toString().trim());
	}

	private String textOf(List<ContentBlock> blocks) {
		if (blocks == null) {
			return "";
		}
		StringBuilder sb = new StringBuilder();
		for (ContentBlock b : blocks) {
			if (b instanceof TextBlock t && t.getText() != null) {
				sb.append(t.getText());
			}
		}
		return sb.toString();
	}

	private Context build(List<Loaded> loaded, List<String> notices, boolean degraded) {
		return build(loaded, List.of(), notices, degraded);
	}

	/** 组装注入文本：文档原文 + 图片描述 + 反编造约束 */
	private Context build(List<Loaded> loaded, List<String[]> imageDescs, List<String> extraNotices, boolean degraded) {
		List<String> notices = new ArrayList<>();
		StringBuilder sb = new StringBuilder();
		int idx = 1;
		for (Loaded l : loaded) {
			if (l.docNotice() != null) {
				notices.add(l.docNotice());
			}
			if (l.docText() != null && !l.docText().isBlank()) {
				sb.append(idx++).append(") 文档《").append(l.att().getFileName()).append("》(").append(l.att().getExt())
					.append(") 内容：\n").append(l.docText()).append("\n\n");
			}
		}
		for (String[] d : imageDescs) {
			sb.append(idx++).append(") 图片《").append(d[0]).append("》的视觉理解（由多模态模型生成）：\n").append(d[1]).append("\n\n");
		}
		notices.addAll(extraNotices);
		String injected = null;
		if (sb.length() > 0) {
			injected = "[附件材料]\n"
					+ "（说明：若下方内容带有「分批处理」字样，则是超长附件经分批抽取后的摘要；"
					+ "其中【标识】与【标识·规则扫描】行逐字保留了原文的编号/代码/日期/时限，"
					+ "回答编号类问题时请直接在这些行里查找并原样给出。）\n"
					+ sb.toString().trim()
					+ "\n[附件材料结束]\n请仅基于上述附件材料与用户问题作答；"
					+ "若问题问及编号/代码/日期/时限，答案可在【标识】或【标识·规则扫描】行找到，请直接引用原值；"
					+ "材料中没有的信息不要编造，如材料不足请明确说明。"
					// 现场实证（2026-10-24）：模型不知道附件文本已在上下文里，会反复 read_file 同一路径
					// （返回 43 字符）直到被工具熔断 ⇒ 整轮空回答。必须显式告知"不要再读文件"。
					+ "\n**重要**：上述附件文本已由系统抽取并放在上下文里，**不要再调用 read_file 或任何解析类技能**"
					+ "去重新读取这些文件；直接基于上面的文本作答。";
		}
		else if (!notices.isEmpty()) {
			// 全部附件都不可用：把原因作为材料注入，要求模型如实告知（R-09：不得用空内容继续生成）
			injected = "[附件状态]\n" + String.join("\n", notices)
					+ "\n[附件状态结束]\n**回答要求（必须遵守）**：你的回答**第一句**就要直接照抄上面的原因类别"
					+ "（例如「该附件为扫描件/图片型 PDF，没有可提取的文本层」或「文档受保护或已加密」），"
					+ "明确告知用户本次无法读取其内容；**不得自我介绍、不得声称收到过附件正文、不得编造内容**。";
		}
		return new Context(injected, List.copyOf(notices), degraded);
	}

}
