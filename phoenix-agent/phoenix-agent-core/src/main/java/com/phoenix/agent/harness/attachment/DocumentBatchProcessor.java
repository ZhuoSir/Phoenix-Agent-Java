package com.phoenix.agent.harness.attachment;

import com.phoenix.agent.harness.attachment.DocumentChunker.Chunk;
import lombok.extern.slf4j.Slf4j;

import java.util.ArrayList;
import java.util.List;
import java.util.function.BiConsumer;

/**
 * 超长文档分批处理器（long-doc-chunking T-04 / R-02、R-03、R-06、R-08）。
 *
 * <p>map：逐块调用模型抽「本块要点 + 关键原文摘录」；reduce：按顺序聚合成结构化摘要。
 * <ul>
 *   <li>串行处理（成本与限流可控）；单块失败重试 {@code retry} 次，仍失败则跳过并记录；</li>
 *   <li>护栏：块数 > {@code maxChunks} 或累计输出 > {@code budgetChars} ⇒ 降级（只保留已处理块 + 覆盖率说明）；</li>
 *   <li>进度：通过 {@code progress} 回调上报「正在处理第 x/N 批」，由上层转成 notice 帧；</li>
 *   <li>纯编排、无 Spring 依赖：模型调用以 {@link ChatFn} 注入，便于单测与复用。</li>
 * </ul>
 */
@Slf4j
public final class DocumentBatchProcessor {

	/** 模型调用抽象（真实实现见装配器；测试用 stub） */
	public interface ChatFn {
		String call(String prompt) throws Exception;
	}

	/**
	 * 处理结果。
	 *
	 * <p>T-02（R-01）：新增覆盖度字段——{@code coveredChunks} = 真正产出材料的块数（正常应等于 {@code totalChunks}）；
	 * {@code lightTierChunks} = 超软预算/超批数后转「轻量档」（不调模型，只做确定性抽取）的块数；
	 * {@code fallbackChunks} = 模型输出不可用而走兜底的块数；{@code materialChars}/{@code coveragePct} 供文案与日志如实标注。
	 */
	public record BatchResult(int totalChunks, int processedChunks, boolean degraded, String digest,
			String coverageNote, long elapsedMs, int coveredChunks, int lightTierChunks, int fallbackChunks,
			int materialChars, int coveragePct, List<String> segments) {
	}

	/**
	 * 分批参数（T-03：把参数收敛成一个值对象，避免 8~10 个位置参数——code-style 方法参数 ≤4）。
	 *
	 * @param fallbackSegments 兜底/轻量档的块内均匀采样段数（头/中/尾，默认 3）
	 * @param fallbackSegmentChars 每段字符数（默认 400）
	 */
	public record Options(int chunkSize, int overlap, int maxChunks, int budgetChars, int fallbackSegments,
			int fallbackSegmentChars, int mergeEveryChunks, int retry, int materialMaxChars) {

		/** 8 参便利构造（T-05 前的调用面）：材料硬顶取默认 {@link #DEFAULT_MATERIAL_MAX_CHARS}。 */
		public Options(int chunkSize, int overlap, int maxChunks, int budgetChars, int fallbackSegments,
				int fallbackSegmentChars, int mergeEveryChunks, int retry) {
			this(chunkSize, overlap, maxChunks, budgetChars, fallbackSegments, fallbackSegmentChars, mergeEveryChunks,
					retry, DEFAULT_MATERIAL_MAX_CHARS);
		}

		public static Options defaults() {
			return new Options(6000, 300, 20, 20000, DEFAULT_FALLBACK_SEGMENTS, DEFAULT_FALLBACK_SEGMENT_CHARS,
					DEFAULT_MERGE_EVERY_CHUNKS, 1, DEFAULT_MATERIAL_MAX_CHARS);
		}

	}

	private DocumentBatchProcessor() {
	}

	/** 材料硬顶默认值（T-05；运行期以配置为准：`attachment-batch-material-max-chars`） */
	public static final int DEFAULT_MATERIAL_MAX_CHARS = 60000;

	/** 两级 reduce 默认间隔（T-04；运行期以配置为准：`attachment-merge-every-chunks`，0 = 关闭） */
	public static final int DEFAULT_MERGE_EVERY_CHUNKS = 5;

	/** 兜底采样默认值（T-03；运行期以配置为准：`attachment-fallback-segments/-segment-chars`） */
	public static final int DEFAULT_FALLBACK_SEGMENTS = 3;

	public static final int DEFAULT_FALLBACK_SEGMENT_CHARS = 400;

	/** 兼容入口（旧签名）：采样粒度取默认 3 段 × 400 字。 */
	public static BatchResult process(String fullText, int chunkSize, int overlap, int maxChunks, int budgetChars,
			int retry, ChatFn chat, BiConsumer<Integer, Integer> progress) {
		return process(fullText,
				new Options(chunkSize, overlap, maxChunks, budgetChars, DEFAULT_FALLBACK_SEGMENTS,
						DEFAULT_FALLBACK_SEGMENT_CHARS, DEFAULT_MERGE_EVERY_CHUNKS, retry),
				chat, progress);
	}

	public static BatchResult process(String fullText, Options opt, ChatFn chat,
			BiConsumer<Integer, Integer> progress) {
		return processChunks(DocumentChunker.chunk(fullText, opt.chunkSize(), opt.overlap()),
				fullText == null ? 0 : fullText.length(), opt, chat, progress);
	}

	/**
	 * 以**预先切好的块**跑分批（T-06）：行式文本（csv/tsv）与表格通道（T-14）自己控制切分
	 * （行边界 + 表头随行），文章通道仍走 {@link #process} 的语义切分。统计口径与护栏完全共用。
	 * @param sourceChars 原文字符数（覆盖率分母；行式通道传全文长度）
	 */
	public static BatchResult processChunks(List<Chunk> chunks, int sourceChars, Options opt, ChatFn chat,
			BiConsumer<Integer, Integer> progress) {
		int chunkSize = opt.chunkSize();
		int maxChunks = opt.maxChunks();
		int budgetChars = opt.budgetChars();
		int retry = opt.retry();
		int mergeEvery = opt.mergeEveryChunks();
		int materialMaxChars = Math.max(500, opt.materialMaxChars());
		int fallbackSegments = Math.max(1, opt.fallbackSegments());
		int fallbackSegmentChars = Math.max(50, opt.fallbackSegmentChars());
		long t0 = System.currentTimeMillis();
		int total = chunks.size();
		log.info("[doc-batch] 开始 chars={}, chunkCount={}, chunkSize={}, maxChunks={}, budgetChars={}, fallbackSegments={}, fallbackSegmentChars={}",
				sourceChars, total, chunkSize, maxChunks, budgetChars, fallbackSegments, fallbackSegmentChars);

		List<String> parts = new ArrayList<>();
		int processed = 0;
		int outChars = 0;
		int modelUsed = 0;
		int lightTier = 0;
		List<Integer> failed = new ArrayList<>();
		int[] fallback = { 0 };

		for (Chunk c : chunks) {
			// T-02 / R-01：超软预算或超批数 ⇒ 该块转「轻量档」继续覆盖，**不再 break 丢块**
			boolean overMaxChunks = modelUsed >= maxChunks;
			boolean overBudget = outChars >= budgetChars;
			if (progress != null) {
				progress.accept(c.index() + 1, total);
			}
			String part;
			if (overMaxChunks || overBudget) {
				lightTier++;
				part = deterministicExtract(c, fallbackSegments, fallbackSegmentChars);
				log.info("[doc-batch] 块{}/{} 转轻量档(原因={}) 采样字符={}", c.index() + 1, total,
						overMaxChunks ? "超最大批数 maxChunks=" + maxChunks : "超软预算 budgetChars=" + budgetChars,
						part.length());
			}
			else {
				modelUsed++;
				part = mapWithRetry(c, total, retry, chat, failed, fallback, fallbackSegments, fallbackSegmentChars);
			}
			if (part == null || part.isBlank()) {
				continue;
			}
			processed++;
			outChars += part.length();
			parts.add("### 第 " + (c.index() + 1) + "/" + total + " 块\n" + part);
			log.debug("[doc-batch] 单批完成 index={}, outChars={}", c.index(), part.length());
		}

		// T-04 / R-03：两级 reduce —— 每 mergeEvery 块合并为一段（0 = 关闭）；合并失败则原样拼接，绝不丢内容
		List<String> finalParts = mergeGroups(parts, mergeEvery, total, chat, progress);
		// T-05 / R-03：材料硬顶 —— 超顶时从最旧段起只丢【摘录】，保【要点】【标识】与覆盖计数
		int[] trimmed = { 0 };
		finalParts = enforceMaterialCap(finalParts, materialMaxChars, trimmed);
		String digest = String.join("\n\n", finalParts);
		int materialChars = digest.length();
		// T-09 口径修正：coveragePct = **字数占比**（材料/原文），与文案「为原文 Y 字的 Z%」一致；
		// 块覆盖率由「摘要覆盖 processed/total 块」表达，两者不再混用
		int coveragePct = pct(materialChars, sourceChars);
		boolean degraded = lightTier > 0 || !failed.isEmpty();
		// T-09 / R-05：统一如实文案——覆盖块数/轻量档/兜底/材料占比，**不再出现「已全部处理」**
		String coverage = "摘要覆盖 " + processed + "/" + total + " 块（轻量档 " + lightTier + " 块，兜底 " + fallback[0]
				+ " 块）；进入材料约 " + materialChars + " 字，为原文 " + sourceChars + " 字的 " + coveragePct + "%";
		if (!failed.isEmpty()) {
			coverage += "；第 " + failed + " 块处理失败（其内容未进入材料）";
		}
		long ms = System.currentTimeMillis() - t0;
		log.info(
				"[doc-batch] 结束 chunkCount={}, processed={}, coveredChunks={}, lightTierChunks={}, fallbackChunks={}, degraded={}, failed={}, materialChars={}, sourceChars={}, coveragePct={}, totalMs={}",
				total, processed, processed, lightTier, fallback[0], degraded, failed, materialChars, sourceChars,
				coveragePct, ms);
		return new BatchResult(total, processed, degraded, digest, coverage, ms, processed, lightTier, fallback[0],
				materialChars, coveragePct, List.copyOf(finalParts));
	}

	/** 规则扫描关键标识（不依赖模型）：编号/代码、日期、时限、条款号 */
	private static final java.util.regex.Pattern[] ID_PATTERNS = {
			java.util.regex.Pattern.compile("\\b[A-Z]{2,}[A-Z0-9]*(?:-\\d+){1,3}\\b"),   // TC-8899 / FD-2026-0117
			java.util.regex.Pattern.compile("\\b\\d{4}-\\d{2}-\\d{2}\\b"),                 // 2026-07-01
			java.util.regex.Pattern.compile("\\d+\\s*个工作日"),                             // 7 个工作日
			java.util.regex.Pattern.compile("第[0-9一二三四五六七八九十百零]+[章条]") };

	static java.util.List<String> scanIdentifiers(String text) {
		java.util.LinkedHashSet<String> out = new java.util.LinkedHashSet<>();
		if (text == null) {
			return java.util.List.of();
		}
		for (java.util.regex.Pattern p : ID_PATTERNS) {
			java.util.regex.Matcher m = p.matcher(text);
			while (m.find()) {
				String v = m.group().trim();
				if (!v.isEmpty()) {
					out.add(v);
				}
				if (out.size() >= 40) {
					return new java.util.ArrayList<>(out);
				}
			}
		}
		return new java.util.ArrayList<>(out);
	}

	/**
	 * A：标签化上下文抽取 —— 对每个标识取**前后文窗口**，保留"标签→值"的绑定
	 * （例如「本章设立专项管理代码 TC-8899」），避免只吐裸值导致模型无法判断含义。
	 */
	static java.util.List<String> scanLabeledContexts(String text, int window) {
		java.util.LinkedHashSet<String> out = new java.util.LinkedHashSet<>();
		if (text == null) {
			return java.util.List.of();
		}
		String flat = text.replace("\r", " ").replace("\n", " ").replaceAll("\\s+", " ");
		for (java.util.regex.Pattern p : ID_PATTERNS) {
			java.util.regex.Matcher m = p.matcher(flat);
			while (m.find()) {
				int st = Math.max(0, m.start() - window);
				int en = Math.min(flat.length(), m.end() + Math.min(8, window / 2));
				String snippet = flat.substring(st, en).trim();
				// 去掉片段开头的半句（从第一个标点之后开始更干净）
				int cut = Math.max(snippet.lastIndexOf('。'), snippet.lastIndexOf('；'));
				if (cut >= 0 && cut + 1 < snippet.length()) {
					snippet = snippet.substring(cut + 1).trim();
				}
				if (!snippet.isEmpty()) {
					out.add(snippet);
				}
				if (out.size() >= 30) {
					return new java.util.ArrayList<>(out);
				}
			}
		}
		return new java.util.ArrayList<>(out);
	}

	/** 模型输出是否"像模板回声"（实测 qwen3 会原样回抄【要点】… 这种占位） */
	private static boolean looksLikeEcho(String out) {
		if (out == null) {
			return true;
		}
		String t = out.replace(" ", "");
		return t.contains("【要点】…") || t.contains("【要点】...") || out.contains("… / 【标识】") || out.length() < 12;
	}

	private static String mapWithRetry(Chunk c, int total, int retry, ChatFn chat, List<Integer> failed, int[] fallback,
			int fallbackSegments, int fallbackSegmentChars) {
		int attempts = Math.max(0, retry) + 1;
		for (int i = 1; i <= attempts; i++) {
			try {
				String out = chat.call(buildMapPrompt(c, total));
				if (out == null || out.isBlank()) {
					throw new IllegalStateException("模型返回空内容");
				}
				// 模型可能不守格式（实测：答成评审意见 / 回抄模板）⇒ 不注入垃圾，按失败重试
				if (!out.contains("【") || looksLikeEcho(out)) {
					throw new IllegalStateException("模型输出不合格式或为模板回声，拒绝注入");
				}
				// 关键标识由**规则扫描**兜底拼接（模型漏抄也不丢编号/日期/时限）
				List<String> ids = scanIdentifiers(c.text());
				log.info("[doc-batch] 块{}/{} 规则扫描标识数={} 明细={}", c.index() + 1, total, ids.size(),
						ids.isEmpty() ? "无" : String.join(",", ids.subList(0, Math.min(12, ids.size()))));
				String scanned = ids.isEmpty() ? "无" : String.join("；", ids);
				return out.trim() + "\n【标识·规则扫描】" + scanned;
			}
			catch (Exception e) {
				String msg = e.toString();
				// Q4：「模型返回空内容/输出不合格式」会走重试或兜底，属可自愈 ⇒ INFO；真异常（超时/传输错误）仍 WARN
				if (msg.contains("空内容") || msg.contains("不合格式")) {
					log.info("[doc-batch] 单批模型输出不可用（空/不合格式/回声），转重试或兜底 index={}, attempt={}/{}",
							c.index(), i, attempts);
				}
				else {
					log.warn("[doc-batch] 单批失败 index={}, attempt={}/{}, error={}", c.index(), i, attempts, msg);
				}
			}
		}
		// 模型不守格式/失败 ⇒ **确定性兜底**（不判失败、不丢内容）
		fallback[0]++;
		log.info("[doc-batch] 块{}/{} 模型输出不可用，转确定性兜底（原文采样+规则扫描）", c.index() + 1, total);
		return deterministicExtract(c, fallbackSegments, fallbackSegmentChars);
	}

	/**
	 * 材料硬顶裁剪（T-05 / R-03）：拼接长度超 {@code cap} 时，从**最旧段**开始逐段删除其【摘录】行，
	 * 直到回到 cap 内或所有段的摘录都已删除。
	 *
	 * <p>为什么只丢【摘录】：【要点】是结论、【标识】是逐字锚点（编号/日期/时限），丢了就无法回答编号类问题；
	 * 【摘录】是冗余的原文复述，牺牲它对回答能力影响最小。
	 * <p>**不删整段、不动覆盖计数**：若删完全部摘录仍超 cap（标识+要点本身超限），记 WARN 说明"硬顶未达"
	 * 并原样返回——保每块覆盖（R-01）优先于精确贴顶；现场处置是调大 material-max-chars 或减小 max-chunks。
	 * @param trimmedExcerpts 出参：被删除的摘录段数
	 */
	static List<String> enforceMaterialCap(List<String> parts, int cap, int[] trimmedExcerpts) {
		if (parts.isEmpty()) {
			return parts;
		}
		List<String> work = new ArrayList<>(parts);
		int len = joinedLength(work);
		if (len <= cap) {
			return work;
		}
		int before = len;
		for (int i = 0; i < work.size() && len > cap; i++) {
			String part = work.get(i);
			int cut = part.indexOf("\n【摘录】");
			if (cut < 0) {
				continue; // 该段已无摘录可丢
			}
			String kept = part.substring(0, cut);
			work.set(i, kept);
			trimmedExcerpts[0]++;
			len = joinedLength(work);
		}
		log.warn("[doc-batch] 材料裁剪 丢弃摘录段={} materialChars={}→{} cap={}", trimmedExcerpts[0], before, len, cap);
		if (len > cap) {
			log.warn("[doc-batch] 硬顶未达：删完全部摘录后仍 {} 字 > cap {}（标识+要点本身超限）；"
					+ "为保每块覆盖未进一步裁剪，建议调大 attachment-batch-material-max-chars 或减小 attachment-max-chunks",
					len, cap);
		}
		return work;
	}

	private static int joinedLength(List<String> parts) {
		int n = 0;
		for (String p : parts) {
			n += p.length();
		}
		return n + Math.max(0, parts.size() - 1) * 2; // join("\n\n")
	}

	/**
	 * 两级 reduce（T-04 / R-03）：把相邻 {@code mergeEvery} 个块合并成一段，压缩材料规模、让上下文更连贯。
	 *
	 * <p>纪律：合并是**尽力而为**——任何异常/空输出都退回「原样拼接」并记 INFO，绝不因为合并失败少一块内容。
	 * 单段只有 1 块时不合并（合并它纯亏一次模型调用）。
	 */
	private static List<String> mergeGroups(List<String> parts, int mergeEvery, int total, ChatFn chat,
			BiConsumer<Integer, Integer> progress) {
		if (mergeEvery <= 0 || parts.size() <= mergeEvery) {
			return parts;
		}
		List<String> out = new ArrayList<>();
		for (int i = 0; i < parts.size(); i += mergeEvery) {
			int end = Math.min(parts.size(), i + mergeEvery);
			List<String> window = parts.subList(i, end);
			if (window.size() < 2) {
				out.addAll(window);
				continue;
			}
			String in = String.join("\n", window);
			String merged = null;
			try {
				merged = chat.call(buildMergePrompt(in, i + 1, end, total));
			}
			catch (Exception e) {
				log.info("[doc-batch] 段级合并失败，原样拼接 blocks={}-{} err={}", i + 1, end, e.toString());
			}
			if (merged == null || merged.isBlank()) {
				log.info("[doc-batch] 段级合并无输出，原样拼接 blocks={}-{}", i + 1, end);
				out.addAll(window);
				continue;
			}
			String body = merged.trim();
			log.info("[doc-batch] 段级合并 blocks={}-{} in={} out={}", i + 1, end, in.length(), body.length());
			out.add("### 第 " + (i + 1) + "-" + end + "/" + total + " 块（已合并）\n" + body);
		}
		return out;
	}

	/** 合并提示词：只做去重归并，标识原样保留（T-04） */
	static String buildMergePrompt(String blocks, int from, int to, int total) {
		return """
				【合并任务】把下面同一文档相邻片段的抽取结果合并成一段，只做去重与归并，不做评价与建议。
				【要求】① 把各片段【标识】/【标识·规则扫描】里的编号/代码/日期/时限**原样保留并去重**，合到一行；
				② 要点合并同类项，不超过 200 字；③ 每个片段至少保留 1 条原文摘录，总摘录不超过 10 条；
				④ 只输出【要点】【标识】【摘录】三行，不要输出其他任何文字。
				--- 片段 %d~%d / 共 %d 块 开始 ---
				%s
				--- 片段结束 ---
				""".formatted(from, to, total, blocks);
	}

	/**
	 * 确定性抽取（T-02 提取为独立方法，供「兜底」与「轻量档」共用）：
	 * 原文摘录 + 规则扫描标识，不依赖模型。
	 *
	 * <p>注：T-03 会把这里的"块首 400 字"升级为"头/中/尾均匀采样"；本任务只做护栏语义改造，
	 * 采样质量保持原样以免一个任务里混两件事。
	 */
	static String deterministicExtract(Chunk c, int segments, int segmentChars) {
		String sampled = sampleSegments(c.text(), segments, segmentChars);
		List<String> ids = scanIdentifiers(c.text());
		// 采样文本只放一次（原实现【要点】与【摘录】各放一份，白占一倍材料预算）
		return "【要点】原文采样（" + segments + " 段 × " + segmentChars + " 字，约 " + sampled.length() + " 字）\n【标识】"
				+ (ids.isEmpty() ? "无" : String.join("；", ids)) + "\n【摘录】" + sampled;
	}

	/**
	 * 块内**均匀采样**（T-03 / R-02）：取头、中、尾各 {@code segmentChars} 字，段间用「 … 」标记省略。
	 *
	 * <p>为什么：旧实现只取块首 400 字（块内覆盖约 7%，且 Excel 场景块首几乎全是表头），
	 * 模型据此作答会漏掉块的中后段。均匀采样把单块覆盖提到约 20%，且尾部内容不再必然丢失。
	 * <p>短块（长度 ≤ 段数×每段字数）直接返回全文，不做重复拼接（避免"同一句话出现三次"的噪声）。
	 */
	static String sampleSegments(String text, int segments, int segmentChars) {
		String flat = text == null ? "" : text.replace("\r", " ").replace("\n", " ").replaceAll("\\s+", " ").trim();
		int segs = Math.max(1, segments);
		int chars = Math.max(1, segmentChars);
		if (flat.isEmpty() || flat.length() <= segs * chars) {
			return flat;
		}
		StringBuilder sb = new StringBuilder();
		for (int i = 0; i < segs; i++) {
			int start = (int) Math.round((double) i * (flat.length() - chars) / Math.max(1, segs - 1));
			start = Math.max(0, Math.min(start, flat.length() - chars));
			if (i > 0) {
				sb.append(" … ");
			}
			sb.append(flat, start, start + chars);
		}
		return sb.toString();
	}

	static String buildMapPrompt(Chunk c, int total) {
		String instruction = """
				【任务】只做信息抽取，不做任何评价、分析、建议、纠错或格式意见。
				【输出格式】严格三行，行首标签不可改：
				【要点】<不超过 120 字>
				【标识】<把本块出现的编号/代码/文号/日期/时限/金额/比例/责任人/部门，逐条原样抄录，用「；」分隔；没有则写 无>
				【摘录】<3~5 条原文逐字摘录，每条不超过 40 字，用「；」分隔>
				【硬约束】编号类短标识必须出现在【标识】里；不得输出除这三行以外的任何文字。
				""";
		return instruction + "\n--- 第 %d/%d 块原文开始 ---\n".formatted(c.index() + 1, total)
				+ c.text()
				+ "\n--- 第 %d/%d 块原文结束 ---\n".formatted(c.index() + 1, total)
				+ "【重复一遍】只输出三行：【要点】… / 【标识】… / 【摘录】…。禁止评价或建议。";
	}


	private static int pct(int a, int b) {
		return b == 0 ? 0 : (int) Math.round(a * 100.0 / b);
	}

}
