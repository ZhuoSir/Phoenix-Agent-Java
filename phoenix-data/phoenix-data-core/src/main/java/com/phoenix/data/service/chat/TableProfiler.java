package com.phoenix.data.service.chat;

import com.phoenix.data.service.chat.TableWorkbookReader.ColumnKind;
import com.phoenix.data.service.chat.TableWorkbookReader.SheetTable;

import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/**
 * 表格结构画像（batch-content-loss T-13 / R-12）。
 *
 * <p>给"审核/核查"类问题提供**可判定的结构事实**：行/列/列名/去重值数/空值率/取值样例/数值与日期范围。
 * 纯静态、无 IO、无模型；范围解析失败就留空（不猜，R-13 同精神）。
 */
public final class TableProfiler {

	/** 单列去重值计数上限（防大表内存膨胀） */
	private static final int DISTINCT_CAP = 5000;

	/** 画像文本每表上限（plan P3） */
	public static final int RENDER_MAX_CHARS = 1500;

	/** 画像里详展的列数上限（其余只给列名） */
	private static final int DETAIL_COLS = 20;

	private static final DateTimeFormatter[] DATE_FORMATS = { DateTimeFormatter.ofPattern("yyyy-MM-dd"),
			DateTimeFormatter.ofPattern("yyyy/M/d"), DateTimeFormatter.ofPattern("yyyy/MM/dd"),
			DateTimeFormatter.ofPattern("yyyy-M-d") };

	public record ColumnStat(String name, int distinct, double nullRate, String sample, String range) {
	}

	public record SheetProfile(String sheetName, int rows, int cols, List<ColumnStat> columns, List<String> warnings) {
	}

	private TableProfiler() {
	}

	public static SheetProfile profile(SheetTable t) {
		int rows = t.rows().size();
		int cols = t.headers().size();
		List<ColumnStat> stats = new ArrayList<>();
		for (int c = 0; c < cols; c++) {
			Set<String> distinct = new HashSet<>();
			int blank = 0;
			String sample = "";
			List<String> values = new ArrayList<>();
			for (List<String> row : t.rows()) {
				String v = c < row.size() ? row.get(c) : "";
				if (v == null || v.isBlank()) {
					blank++;
					continue;
				}
				if (distinct.size() < DISTINCT_CAP) {
					distinct.add(v);
				}
				values.add(v);
				if (v.length() > sample.length() && v.length() <= 40) {
					sample = v;
				}
				else if (sample.isEmpty() && !v.isBlank()) {
					sample = v.length() > 40 ? v.substring(0, 40) + "…" : v;
				}
			}
			String name = c < t.headers().size() ? t.headers().get(c) : ("列" + (c + 1));
			String range = rangeOf(t.columnKinds().size() > c ? t.columnKinds().get(c) : ColumnKind.TEXT, values);
			stats.add(new ColumnStat(name, distinct.size(), rows == 0 ? 0d : Math.round(blank * 10000d / rows) / 100d,
					sample, range));
		}
		stats.sort(Comparator.comparingInt(ColumnStat::distinct).reversed());
		return new SheetProfile(t.name(), rows, cols, stats, t.warnings());
	}

	/** 数值/日期列的取值范围；解析率不足 80% 返回 null（不猜） */
	static String rangeOf(ColumnKind kind, List<String> values) {
		if (values.isEmpty() || (kind != ColumnKind.NUMERIC && kind != ColumnKind.DATE)) {
			return null;
		}
		if (kind == ColumnKind.NUMERIC) {
			double min = Double.MAX_VALUE;
			double max = -Double.MAX_VALUE;
			int ok = 0;
			for (String v : values) {
				Double d = parseNumber(v);
				if (d == null) {
					continue;
				}
				ok++;
				min = Math.min(min, d);
				max = Math.max(max, d);
			}
			return ok >= values.size() * 0.8 ? fmt(min) + " ~ " + fmt(max) : null;
		}
		long min = Long.MAX_VALUE;
		long max = Long.MIN_VALUE;
		int ok = 0;
		for (String v : values) {
			Long d = parseDateDays(v);
			if (d == null) {
				continue;
			}
			ok++;
			min = Math.min(min, d);
			max = Math.max(max, d);
		}
		if (ok < values.size() * 0.8) {
			return null;
		}
		return LocalDate.EPOCH.plus(min, ChronoUnit.DAYS) + " ~ " + LocalDate.EPOCH.plus(max, ChronoUnit.DAYS);
	}

	private static Double parseNumber(String v) {
		String t = v.replace(",", "").replace("％", "%").trim();
		if (t.endsWith("%")) {
			t = t.substring(0, t.length() - 1);
		}
		try {
			return Double.parseDouble(t);
		}
		catch (NumberFormatException e) {
			return null;
		}
	}

	private static Long parseDateDays(String v) {
		String t = v.trim();
		for (DateTimeFormatter f : DATE_FORMATS) {
			try {
				return LocalDate.EPOCH.until(LocalDate.parse(t, f), ChronoUnit.DAYS);
			}
			catch (Exception ignored) {
				// 试下一种格式
			}
		}
		return null;
	}

	private static String fmt(double d) {
		return d == Math.rint(d) ? String.valueOf((long) d) : String.valueOf(Math.round(d * 100d) / 100d);
	}

	/**
	 * 画像渲染（≤ {@value #RENDER_MAX_CHARS} 字/表）：去重值最多的前 {@value #DETAIL_COLS} 列详展，其余只给列名。
	 */
	public static String render(SheetProfile p) {
		StringBuilder sb = new StringBuilder();
		sb.append("【表格结构画像】sheet=").append(p.sheetName()).append(" 行=").append(p.rows()).append(" 列=")
			.append(p.cols()).append('\n');
		int shown = 0;
		for (ColumnStat c : p.columns()) {
			if (shown >= DETAIL_COLS) {
				break;
			}
			shown++;
			sb.append("- ").append(c.name()).append(": 去重=").append(c.distinct()).append(" 空值率=")
				.append(c.nullRate()).append('%');
			if (c.range() != null) {
				sb.append(" 范围=").append(c.range());
			}
			if (!c.sample().isBlank()) {
				sb.append(" 样例=").append(c.sample());
			}
			sb.append('\n');
			if (sb.length() > RENDER_MAX_CHARS - 80) {
				sb.append("- …（画像按长度截断）\n");
				break;
			}
		}
		if (p.columns().size() > DETAIL_COLS) {
			StringBuilder rest = new StringBuilder();
			for (int i = DETAIL_COLS; i < p.columns().size(); i++) {
				rest.append(p.columns().get(i).name()).append(' ');
			}
			sb.append("- 其余 ").append(p.columns().size() - DETAIL_COLS).append(" 列仅列名: ").append(rest).append('\n');
		}
		for (String w : p.warnings()) {
			sb.append("- 警告: ").append(w).append('\n');
		}
		if (sb.length() > RENDER_MAX_CHARS) {
			return sb.substring(0, RENDER_MAX_CHARS) + "\n- …（画像截断）\n";
		}
		return sb.toString();
	}

}
