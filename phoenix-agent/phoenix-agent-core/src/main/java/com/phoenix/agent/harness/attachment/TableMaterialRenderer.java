package com.phoenix.agent.harness.attachment;

import com.phoenix.data.service.chat.TableProfiler;
import com.phoenix.data.service.chat.TableWorkbookReader.SheetTable;
import com.phoenix.data.service.chat.TableWorkbookReader.WorkbookTables;

import java.util.List;

/**
 * 表格材料渲染（batch-content-loss T-14 / R-11、R-12、R-14）。
 *
 * <p>把结构化读取结果渲染成"模型可读、行不被切断"的文本：
 * 每个工作表 = 画像块 + 「表头行 + 数据行（制表符分隔）」；超体量表 = 画像 + 首尾样本。
 */
final class TableMaterialRenderer {

	/** 单元格展示上限（防单格超长撑爆块） */
	private static final int CELL_MAX = 80;

	private TableMaterialRenderer() {
	}

	/** 小表直注：全部表的画像 + 全部行 */
	static String renderSmall(WorkbookTables tables, int maxCols) {
		StringBuilder sb = new StringBuilder();
		for (SheetTable t : tables.sheets()) {
			sb.append(TableProfiler.render(TableProfiler.profile(t)));
			sb.append(sheetRowText(t, maxCols)).append('\n');
		}
		if (!tables.warnings().isEmpty()) {
			sb.append("【表格读取警告】\n- ").append(String.join("\n- ", tables.warnings())).append('\n');
		}
		return sb.toString();
	}

	/** 单表行文本：首行表头 + 数据行（制表符分隔；列超上限截断） */
	static String sheetRowText(SheetTable t, int maxCols) {
		StringBuilder sb = new StringBuilder();
		sb.append(sheetLabel(t)).append('\t').append(joinRow(t.headers(), maxCols));
		for (List<String> row : t.rows()) {
			sb.append('\n').append(joinRow(row, maxCols));
		}
		return sb.toString();
	}

	/** 超体量表：画像在外层加，这里只出「表头 + 首 N 行 + 省略标记 + 尾 N 行」 */
	static String sampleSheetText(SheetTable t, int maxCols, int sampleRows) {
		int n = Math.max(1, sampleRows);
		StringBuilder sb = new StringBuilder();
		sb.append(sheetLabel(t)).append("（超体量，首尾样本）").append('\t').append(joinRow(t.headers(), maxCols));
		List<List<String>> rows = t.rows();
		int take = Math.min(n, rows.size());
		for (int i = 0; i < take; i++) {
			sb.append('\n').append(joinRow(rows.get(i), maxCols));
		}
		if (rows.size() > 2 * n) {
			sb.append("\n…（中间 ").append(rows.size() - 2 * n).append(" 行省略，结构见画像）…");
			for (int i = rows.size() - n; i < rows.size(); i++) {
				sb.append('\n').append(joinRow(rows.get(i), maxCols));
			}
		}
		else if (rows.size() > take) {
			for (int i = take; i < rows.size(); i++) {
				sb.append('\n').append(joinRow(rows.get(i), maxCols));
			}
		}
		return sb.toString();
	}

	private static String sheetLabel(SheetTable t) {
		return "【工作表 " + t.name() + "】";
	}

	private static String joinRow(List<String> cells, int maxCols) {
		StringBuilder sb = new StringBuilder();
		int limit = Math.min(cells.size(), Math.max(1, maxCols));
		for (int i = 0; i < limit; i++) {
			if (i > 0) {
				sb.append('\t');
			}
			String v = cells.get(i) == null ? "" : cells.get(i);
			sb.append(v.length() > CELL_MAX ? v.substring(0, CELL_MAX) + "…" : v);
		}
		return sb.toString();
	}

}
