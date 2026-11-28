package com.phoenix.agent.harness.attachment;

import java.util.Locale;

/**
 * 附件通道判定（batch-content-loss T-06 / R-04、R-09、R-11）。
 *
 * <p>为什么需要它：Excel/CSV 被 Tika 拉平后是「无空行、无句末标点」的行式文本，
 * 走文章通道会按字数硬切、行被拦腰截断、第 2 块起丢表头（BUG-216 现场主因之一）。
 * 判定必须**保守可回归**：宁可把表格当文章（旧行为），不可把散文当表格（误伤 R-09/V-14）。
 */
public enum AttachmentChannel {

	/** xlsx/xls 工作簿：走 POI 结构化读取（T-12） */
	TABLE_WORKBOOK,

	/** csv：行式轻量路径（表头随行 + 行边界切，无 POI） */
	TABLE_CSV,

	/** 非工作簿的行式文本（tsv/制表符表/规整逗号表）：同 csv 轻量路径 */
	ROWISH_TEXT,

	/** 文章（docx/pdf/txt/…）：既有 Tika + DocumentChunker 路径，逐字节不变 */
	ARTICLE;

	private static final int ROWISH_MIN_LINES = 20;

	private static final int ROWISH_PROBE_LINES = 50;

	private static final double ROWISH_RATIO = 0.8d;

	/**
	 * 通道判定。
	 * @param mime 抽取/上传侧给出的 mime（可为 null）
	 * @param ext 扩展名（不含点，可为 null）
	 * @param text 抽取后的文本（可为 null；仅行式判定使用）
	 */
	public static AttachmentChannel route(String mime, String ext, String text) {
		String e = ext == null ? "" : ext.trim().toLowerCase(Locale.ROOT);
		String m = mime == null ? "" : mime.trim().toLowerCase(Locale.ROOT);
		if (e.equals("xlsx") || e.equals("xls") || m.contains("spreadsheetml") || m.contains("ms-excel")) {
			return TABLE_WORKBOOK;
		}
		if (e.equals("csv") || m.equals("text/csv")) {
			return TABLE_CSV;
		}
		if (looksRowish(text)) {
			return ROWISH_TEXT;
		}
		return ARTICLE;
	}

	/**
	 * 行式文本判定（保守）：非空行 ≥ {@value #ROWISH_MIN_LINES}，且前 {@value #ROWISH_PROBE_LINES} 个非空行里
	 * ≥80% 满足「制表符列数一致（≥2 列）」或「逗号列数一致（≥3 列）」。
	 * 散文（句子长短不一、逗号数漂移）不会命中 ⇒ 不误伤（V-14）。
	 */
	static boolean looksRowish(String text) {
		if (text == null || text.isBlank()) {
			return false;
		}
		String[] lines = text.split("\n");
		int nonEmpty = 0;
		for (String l : lines) {
			if (!l.isBlank()) {
				nonEmpty++;
			}
		}
		if (nonEmpty < ROWISH_MIN_LINES) {
			return false;
		}
		int probe = 0;
		int tabCols = -1;
		int csvCols = -1;
		int tabHit = 0;
		int csvHit = 0;
		for (String l : lines) {
			if (l.isBlank() || probe >= ROWISH_PROBE_LINES) {
				continue;
			}
			probe++;
			int tabs = count(l, '\t');
			if (tabs >= 1) {
				int cols = tabs + 1;
				if (tabCols < 0) {
					tabCols = cols;
				}
				if (cols == tabCols) {
					tabHit++;
				}
			}
			int commas = count(l, ',');
			if (commas >= 2) {
				int cols = commas + 1;
				if (csvCols < 0) {
					csvCols = cols;
				}
				if (cols == csvCols) {
					csvHit++;
				}
			}
		}
		if (probe == 0) {
			return false;
		}
		return (tabCols >= 2 && tabHit >= probe * ROWISH_RATIO) || (csvCols >= 3 && csvHit >= probe * ROWISH_RATIO);
	}

	private static int count(String s, char c) {
		int n = 0;
		for (int i = 0; i < s.length(); i++) {
			if (s.charAt(i) == c) {
				n++;
			}
		}
		return n;
	}

}
