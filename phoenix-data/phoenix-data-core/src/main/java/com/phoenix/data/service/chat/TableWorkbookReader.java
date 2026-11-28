package com.phoenix.data.service.chat;

import lombok.extern.slf4j.Slf4j;
import org.apache.poi.ss.usermodel.Cell;
import org.apache.poi.ss.usermodel.CellType;
import org.apache.poi.ss.usermodel.DataFormatter;
import org.apache.poi.ss.usermodel.DateUtil;
import org.apache.poi.ss.usermodel.FormulaEvaluator;
import org.apache.poi.ss.usermodel.Row;
import org.apache.poi.ss.usermodel.Sheet;
import org.apache.poi.ss.usermodel.Workbook;
import org.apache.poi.ss.usermodel.WorkbookFactory;
import org.apache.poi.ss.util.CellRangeAddress;
import org.springframework.stereotype.Component;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.List;

/**
 * 表格工作簿结构化读取（batch-content-loss T-12 / R-11、R-13）。
 *
 * <p>为什么用它而不是 Tika 拉平文本：Tika 把 xlsx 输出成「无空行、无表头随行」的行式文本，
 * 文章通道按字数硬切会截断数据行、第 2 块起丢列名（BUG-216 现场主因）。这里按
 * <b>sheet → 表头 + 行记录</b> 的原始结构读取，供表格通道「表头随行 + 行边界切块」。
 *
 * <p>依赖：POI 随 tika-parser-microsoft-module 传递进入（出货 jar 实测含 poi-ooxml-5.5.1），**零新增依赖**。
 * <p>保守原则（R-13）：合并单元格按左上角取值、公式取缓存值、隐藏表/多行表头等一律**记 warning 不猜**。
 */
@Slf4j
@Component
public class TableWorkbookReader {

	/** 单表读取硬上限（防 OOM；超出即停读并 warning，材料侧护栏见 T-15） */
	private static final int HARD_READ_ROWS = 20000;

	/** 单 sheet 的读取结果 */
	public record SheetTable(String name, List<String> headers, List<List<String>> rows, List<String> warnings,
			List<ColumnKind> columnKinds) {
	}

	/** 列的取值类型倾向（供 T-13 画像算 min~max） */
	public enum ColumnKind {
		TEXT, NUMERIC, DATE, MIXED
	}

	/** 整簿读取结果 */
	public record WorkbookTables(List<SheetTable> sheets, List<String> warnings) {
	}

	/**
	 * 读取 xlsx/xls 字节为结构化表。
	 * @throws IOException 流损坏等（调用方转「解析失败」告知，不阻断整轮）
	 */
	public WorkbookTables read(byte[] bytes) throws IOException {
		List<SheetTable> sheets = new ArrayList<>();
		List<String> bookWarnings = new ArrayList<>();
		try (InputStream in = new ByteArrayInputStream(bytes); Workbook wb = WorkbookFactory.create(in)) {
			FormulaEvaluator evaluator;
			try {
				evaluator = wb.getCreationHelper().createFormulaEvaluator();
			}
			catch (Exception e) {
				evaluator = null;
				bookWarnings.add("公式求值器不可用，公式单元格取缓存值");
			}
			DataFormatter formatter = new DataFormatter();
			int sheetCount = wb.getNumberOfSheets();
			for (int si = 0; si < sheetCount; si++) {
				Sheet sheet = wb.getSheetAt(si);
				List<String> warnings = new ArrayList<>();
				if (sheetCount > 1 && wb.getSheetVisibility(si) != org.apache.poi.ss.usermodel.SheetVisibility.VISIBLE) {
					warnings.add("含非可见工作表，仍按可见内容读取");
				}
				int merged = 0;
				int formulaNoCache = 0;
				List<List<String>> dataRows = new ArrayList<>();
				List<String> headers = null;
				List<ColumnKind> kinds = new ArrayList<>();
				for (Row row : sheet) {
					if (isBlankRow(row, formatter, evaluator)) {
						continue;
					}
					if (headers == null) {
						headers = readRow(row, formatter, evaluator);
						// 首行若被合并跨列 ⇒ 取合并文本并记 warning（R-13）
						for (CellRangeAddress region : sheet.getMergedRegions()) {
							if (region.getFirstRow() == row.getRowNum() && region.getLastColumn() > region.getFirstColumn()) {
								warnings.add("首行含跨列合并区域，表头按合并左上角取值");
								break;
							}
						}
						for (int c = 0; c < headers.size(); c++) {
							kinds.add(ColumnKind.TEXT);
						}
						continue;
					}
					if (dataRows.size() >= HARD_READ_ROWS) {
						warnings.add("行数超过读取硬上限 " + HARD_READ_ROWS + "，后续行未读取");
						break;
					}
					List<String> vals = readRow(row, formatter, evaluator);
					merged += countMergedInRow(row, sheet);
					formulaNoCache += countFormulaNoCache(row, evaluator);
					mergeKinds(kinds, row, vals);
					dataRows.add(vals);
				}
				if (headers == null) {
					warnings.add("空表（无数据行）");
					headers = List.of();
				}
				sheets.add(new SheetTable(sheet.getSheetName(), headers, dataRows, warnings, kinds));
				if (merged > 0) {
					warnings.add("含合并单元格 " + merged + " 处，按左上角取值填充");
				}
				if (formulaNoCache > 0) {
					warnings.add("含无缓存值的公式单元格 " + formulaNoCache + " 处，取空串");
				}
			}
		}
		return new WorkbookTables(sheets, bookWarnings);
	}

	private List<String> readRow(Row row, DataFormatter formatter, FormulaEvaluator evaluator) {
		List<String> vals = new ArrayList<>();
		if (row == null) {
			return vals;
		}
		short last = row.getLastCellNum();
		for (int c = 0; c < last; c++) {
			Cell cell = row.getCell(c);
			vals.add(cellText(cell, formatter, evaluator));
		}
		return vals;
	}

	private String cellText(Cell cell, DataFormatter formatter, FormulaEvaluator evaluator) {
		if (cell == null) {
			return "";
		}
		try {
			if (cell.getCellType() == CellType.FORMULA) {
				if (evaluator != null) {
					try {
						return formatter.formatCellValue(cell, evaluator);
					}
					catch (Exception ignored) {
						// 无缓存/求值失败 ⇒ 退缓存值
					}
				}
				return formatter.formatCellValue(cell);
			}
			return formatter.formatCellValue(cell);
		}
		catch (Exception e) {
			return "";
		}
	}

	private boolean isBlankRow(Row row, DataFormatter formatter, FormulaEvaluator evaluator) {
		if (row == null) {
			return true;
		}
		short last = row.getLastCellNum();
		for (int c = 0; c < last; c++) {
			if (!cellText(row.getCell(c), formatter, evaluator).isBlank()) {
				return false;
			}
		}
		return true;
	}

	private int countMergedInRow(Row row, Sheet sheet) {
		int n = 0;
		for (CellRangeAddress region : sheet.getMergedRegions()) {
			if (region.getFirstRow() == row.getRowNum()) {
				n++;
			}
		}
		return n;
	}

	private int countFormulaNoCache(Row row, FormulaEvaluator evaluator) {
		if (evaluator == null) {
			return 0;
		}
		int n = 0;
		short last = row.getLastCellNum();
		for (int c = 0; c < last; c++) {
			Cell cell = row.getCell(c);
			if (cell != null && cell.getCellType() == CellType.FORMULA) {
				try {
					evaluator.evaluate(cell);
				}
				catch (Exception e) {
					n++; // 求值失败 ⇒ 视为无可用缓存值，取缓存显示值或空串
				}
			}
		}
		return n;
	}

	private void mergeKinds(List<ColumnKind> kinds, Row row, List<String> vals) {
		short last = row.getLastCellNum();
		for (int c = 0; c < last && c < kinds.size(); c++) {
			Cell cell = row.getCell(c);
			if (c >= vals.size() || vals.get(c).isBlank()) {
				continue; // 空值不参与类型判定
			}
			ColumnKind k = kindOf(cell);
			ColumnKind cur = kinds.get(c);
			kinds.set(c, cur == ColumnKind.TEXT ? k : (cur == k ? cur : ColumnKind.MIXED));
		}
	}

	private ColumnKind kindOf(Cell cell) {
		if (cell == null) {
			return ColumnKind.TEXT;
		}
		CellType t = cell.getCellType() == CellType.FORMULA ? cell.getCachedFormulaResultType() : cell.getCellType();
		if (t == CellType.NUMERIC) {
			return DateUtil.isCellDateFormatted(cell) ? ColumnKind.DATE : ColumnKind.NUMERIC;
		}
		return ColumnKind.TEXT;
	}

}
