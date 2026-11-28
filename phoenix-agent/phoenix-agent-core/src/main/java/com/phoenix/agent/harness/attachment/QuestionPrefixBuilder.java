package com.phoenix.agent.harness.attachment;

import java.util.ArrayList;
import java.util.List;

/**
 * 按用户问题生成的材料前置（batch-content-loss T-07/T-08 / R-06、R-07）。
 *
 * <p>从 {@code ChatAttachmentAssembler} 抽出的**纯静态**实现：不持有状态、不读单例字段，
 * 问题以参数传入 ⇒ 并发多轮不会串（BUG-217 的第二半）。缓存只缓存块摘要，本类输出每次现算。
 */
final class QuestionPrefixBuilder {

	/** 问题关键词（与既有 A/B 优化同一组，避免口径分叉） */
	private static final String[] KEYS = { "代码", "编号", "文号", "时限", "日期", "金额", "比例", "部门", "责任人" };

	private QuestionPrefixBuilder() {
	}

	/** A+B：按问题关键词从全文挑「标签—值」原文句（≤3 条），作为直接答案。 */
	static String directAnswer(String text, String question) {
		if (text == null || question == null || question.isBlank()) {
			return "";
		}
		List<String> hits = new ArrayList<>();
		for (String ctx : DocumentBatchProcessor.scanLabeledContexts(text, 24)) {
			for (String k : KEYS) {
				if (question.contains(k) && ctx.contains(k)) {
					hits.add("「" + k + "」" + ctx);
					break;
				}
			}
			if (hits.size() >= 3) {
				break;
			}
		}
		return String.join("\n", hits);
	}

	/** B：把命中问题关键词的上下文提到最前。 */
	static List<String> prioritize(List<String> ctxs, String question) {
		if (question == null || question.isBlank() || ctxs.isEmpty()) {
			return ctxs;
		}
		List<String> hit = new ArrayList<>();
		List<String> rest = new ArrayList<>();
		for (String c : ctxs) {
			boolean matched = false;
			for (String k : KEYS) {
				if (question.contains(k) && c.contains(k)) {
					matched = true;
					break;
				}
			}
			(matched ? hit : rest).add(c);
		}
		hit.addAll(rest);
		return hit;
	}

	/**
	 * 组装问题相关前置。
	 * @return 二元组：[0]=材料头（【直接答案】+【全文关键标识】），[1]=材料尾（再次强调·直接答案；无则为空串）
	 */
	static String[] prefixAndTail(String text, String question) {
		List<String> ctxs = prioritize(DocumentBatchProcessor.scanLabeledContexts(text, 24), question);
		StringBuilder head = new StringBuilder();
		String direct = directAnswer(text, question);
		if (!direct.isEmpty()) {
			head.append("【直接答案（规则匹配原文，逐字）】\n").append(direct).append("\n\n");
		}
		if (!ctxs.isEmpty()) {
			head.append("【全文关键标识（含上下文，规则扫描逐字保留）】\n");
			for (int i = 0; i < Math.min(10, ctxs.size()); i++) {
				head.append("- ").append(ctxs.get(i)).append('\n');
			}
			head.append('\n');
		}
		String tail = direct.isEmpty() ? "" : "\n\n【再次强调·直接答案】" + direct;
		return new String[] { head.toString(), tail };
	}

}
