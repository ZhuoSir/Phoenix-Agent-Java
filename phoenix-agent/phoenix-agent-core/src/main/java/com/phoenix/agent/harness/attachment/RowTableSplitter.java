package com.phoenix.agent.harness.attachment;

import java.util.ArrayList;
import java.util.List;

/**
 * 行式文本（csv/tsv/规整逗号表）轻量切分（batch-content-loss T-06 / R-04、R-11）。
 *
 * <p>与文章通道的区别：**只在行边界切**、且**每个块都带表头行**——
 * 文章通道按字数硬切会把数据行拦腰截断、且第 2 块起没有列名（BUG-216 现场实证）。
 * 不依赖 POI、不做单元格语义解析（超范围，见 requirements Non-goals）。
 */
public final class RowTableSplitter {

	private RowTableSplitter() {
	}

	/**
	 * 把行式文本切成「表头 + 行组」的块。
	 * @param text 全文（首行为表头）
	 * @param chunkSize 每块字符上限（含表头；单行超长时该行独立成块，不切断）
	 * @return 块文本列表；空输入返回空列表
	 */
	public static List<String> splitWithHeader(String text, int chunkSize) {
		List<String> out = new ArrayList<>();
		if (text == null || text.isBlank() || chunkSize <= 0) {
			return out;
		}
		String normalized = text.replace("\r\n", "\n").replace('\r', '\n');
		String[] lines = normalized.split("\n", -1);
		int idx = 0;
		// 跳过开头空行取表头
		while (idx < lines.length && lines[idx].isBlank()) {
			idx++;
		}
		if (idx >= lines.length) {
			return out;
		}
		String header = lines[idx];
		idx++;
		StringBuilder cur = new StringBuilder(header);
		for (; idx < lines.length; idx++) {
			String line = lines[idx];
			if (line.isBlank()) {
				continue;
			}
			int need = line.length() + 1;
			if (cur.length() > header.length() && cur.length() + need > chunkSize) {
				out.add(cur.toString());
				cur.setLength(0);
				cur.append(header);
			}
			cur.append('\n').append(line);
		}
		if (cur.length() > header.length()) {
			out.add(cur.toString());
		}
		return out;
	}

	/** 块内数据行数（不含表头），供覆盖统计与断言使用。 */
	public static int dataRowCount(String chunk) {
		if (chunk == null || chunk.isEmpty()) {
			return 0;
		}
		int n = 0;
		for (int i = 0; i < chunk.length(); i++) {
			if (chunk.charAt(i) == '\n') {
				n++;
			}
		}
		return n;
	}

}
