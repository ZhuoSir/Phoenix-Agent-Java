#!/usr/bin/env python3
"""render.py —— 按模板生成风险分析报告（读 runs/<task>/ 的真实产物）。

模板是纯骨架（六个章节标题 + 每节的"写作要求"），所以保留版面、重建正文。
关键规则：**"没执行"与"已执行未发现"必须分开写**，由 rule_results.json 的
verdict 决定，而不是"这一节有没有疑点"。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from labels import doc_title, item_label, ordinals

CST = timezone(timedelta(hours=8))


def cn_date(value: str) -> str:
    """2026-12-01 / 2026-12-01T14:35:47+08:00 → 2026年12月1日"""
    if not value:
        return ""
    m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})", str(value))
    return f"{int(m.group(1))}年{int(m.group(2))}月{int(m.group(3))}日" if m else str(value)


ISO_DATE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")


def cn_dates_in_text(text: str) -> str:
    """把正文里的 2024-01-19 写成 2024年1月19日。

    只用于我们自己写的说明与计算过程；**证据引文必须保持逐字原文**，不能替换。
    """
    if not text:
        return ""
    return ISO_DATE.sub(lambda m: f"{int(m.group(1))}年{int(m.group(2))}月{int(m.group(3))}日", text)


def cn_datetime(value: str | None = None) -> str:
    """→ 2026年12月1日 14:35（报告生成时间用当前时刻）"""
    if value:
        m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})[T ](\d{1,2}):(\d{2})", str(value))
        if m:
            return f"{int(m.group(1))}年{int(m.group(2))}月{int(m.group(3))}日 {int(m.group(4))}:{m.group(5)}"
        return cn_date(value)
    now = datetime.now(CST)
    return f"{now.year}年{now.month}月{now.day}日 {now.hour:02d}:{now.minute:02d}"
from ledger import log
from paths import task_dir

_HERE = Path(__file__).resolve().parent
# 模板查找顺序：工作区 templates/ → 项目 3.输出风险分析报告/ → 工作区根
_TEMPLATE_CANDIDATES = (
    _HERE.parent / "templates" / "风险分析报告模板.docx",
    _HERE.parent / "3.输出风险分析报告" / "风险分析报告模板.docx",
    _HERE.parent / "风险分析报告模板.docx",
    _HERE.parent.parent / "3.输出风险分析报告" / "风险分析报告模板.docx",
)
DEFAULT_TEMPLATE = next((p for p in _TEMPLATE_CANDIDATES if p.exists()), _TEMPLATE_CANDIDATES[0])

SECTIONS = [
    ("标前准备阶段风险", []),
    ("招标投标阶段风险", ["A3", "A5", "A15", "B4"]),
    ("开标评标阶段风险", ["A7", "A10", "B5", "C2"]),
    ("定标与合同履约阶段风险", []),
]



def _font(run, name: str, size: float, bold: bool = False) -> None:
    run.font.name = name
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = RGBColor(0, 0, 0)
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)


def _p(doc, text="", *, size=12, bold=False, font="宋体", align=None, indent=0, after=6):
    para = doc.add_paragraph()
    if align is not None:
        para.alignment = align
    pf = para.paragraph_format
    pf.line_spacing = 1.5
    pf.space_after = Pt(after)
    if indent:
        pf.first_line_indent = Pt(size * indent)
    if text:
        _font(para.add_run(text), font, size, bold)
    return para


def _header(section, text: str) -> None:
    para = section.header.paragraphs[0]
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _font(para.add_run(text), "宋体", 9)
    p_pr = para._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single"); bottom.set(qn("w:sz"), "4")
    bottom.set(qn("w:space"), "1"); bottom.set(qn("w:color"), "000000")
    borders.append(bottom); p_pr.append(borders)


def _footer(section) -> None:
    para = section.footer.paragraphs[0]
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _font(para.add_run(), "宋体", 9)
    fld = OxmlElement("w:fldSimple"); fld.set(qn("w:instr"), "PAGE")
    para._p.append(fld)


def _table(doc, findings: list[dict]) -> None:
    cols = ["序号", "所在环节", "风险描述", "对应规则依据", "风险等级", "是否已实际发生"]
    t = doc.add_table(rows=1, cols=len(cols))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single"); el.set(qn("w:sz"), "4")
        el.set(qn("w:space"), "0"); el.set(qn("w:color"), "000000")
        borders.append(el)
    t._tbl.tblPr.append(borders)
    for i, c in enumerate(cols):
        cell = t.rows[0].cells[i]; cell.text = ""
        _font(cell.paragraphs[0].add_run(c), "黑体", 9, True)
        cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    for n, f in enumerate(findings, start=1):
        row = t.add_row().cells
        vals = [ordinals(n), f.get("section", ""), f.get("statement", ""),
                "；".join(b.get("clause", "") for b in f.get("basis", [])),
                f.get("severity", "未定级"), f.get("occurred", "待核")]
        for i, v in enumerate(vals):
            row[i].text = ""
            _font(row[i].paragraphs[0].add_run(str(v)), "宋体", 9)
    doc.add_paragraph()


def _pending_text(f: dict) -> str:
    """待确认事项的展示文字：有陈述用陈述，没有就用核查项名兜底。"""
    return f.get("statement") or f"{item_label(f.get('check_item', ''))}：发现待确认事项"


def render(task_id: str, out: Path, template: Path) -> dict:
    root = task_dir(task_id, create=False)
    meta = json.loads((root / "meta.json").read_text(encoding="utf-8"))
    findings = json.loads((root / "findings.json").read_text(encoding="utf-8")) if (root / "findings.json").exists() else []
    # 规则跑出的 gap 只是草稿；没有经人工确认就不进结论，但要让人看到"有东西待确认"
    draft_file = root / "findings.draft.json"
    if draft_file.exists():
        known = {f["id"] for f in findings}
        for d in json.loads(draft_file.read_text(encoding="utf-8")):
            if d.get("id") not in known:
                d["state"] = "draft"
                findings.append(d)
    verdicts = json.loads((root / "rule_results.json").read_text(encoding="utf-8")) if (root / "rule_results.json").exists() else {}

    project = meta.get("project", {})
    src = meta.get("source_summary", {})
    confirmed = [f for f in findings if f.get("state") == "confirmed"]
    pending = [f for f in findings if f.get("state") == "draft"]

    for f in findings:
        f["section"] = next((s for s, items in SECTIONS if f.get("check_item") in items), "")

    doc = Document(str(template))
    body = doc.element.body
    for child in list(body):
        if not child.tag.endswith("}sectPr"):
            body.remove(child)

    _p(doc, "风险分析报告", size=22, bold=True, font="黑体", align=WD_ALIGN_PARAGRAPH.CENTER, after=18)
    _p(doc, f"（{project.get('name', '')} · 招投标资料核查）", size=10, font="楷体",
       align=WD_ALIGN_PARAGRAPH.CENTER, after=12)

    _p(doc, "招标项目概况", size=16, bold=True, font="黑体", after=8)
    lines = [
        f"项目名称：{project.get('name', '')}",
        f"核查范围与资料情况：来源 {src.get('source_files', 0)} 份"
        f"（文档 {src.get('source_pdfs', 0)} 份、压缩包 {src.get('source_zips', 0)} 个，"
        f"包内展开 {src.get('expanded', 0)} 份），可解析 {len(meta.get('docs', []))} 份。",
        f"本次已核查：{'、'.join(item_label(i) for i in (meta.get('executed_items') or [])) or '无'}",
        f"核查日期：{cn_date(meta.get('created_at') or '')}",
        "核查依据：《中华人民共和国招标投标法》《中华人民共和国招标投标法实施条例》"
        "《北京市招标投标条例》《北京市工程建设项目招标投标负面行为清单》等。",
    ]
    for line in lines:
        _p(doc, line)

    for title, items in SECTIONS:
        _p(doc, title, size=16, bold=True, font="黑体", after=8)
        ran = [i for i in items if i in verdicts]
        if not ran:
            _p(doc, "本次未执行本节核查项——不构成「无风险」结论。", indent=2)
            continue
        for item in ran:
            v = verdicts[item]
            name = item_label(item)
            if v["verdict"] == "pass":
                _p(doc, f"{name}：核查通过。{cn_dates_in_text(v.get('calc', ''))}", indent=2)
            elif v["verdict"] == "undecidable":
                _p(doc, f"{name}：无法判定。{cn_dates_in_text(v.get('calc') or v.get('reason', ''))}", indent=2)
            else:
                _p(doc, f"{name}：不通过。{cn_dates_in_text(v.get('calc', ''))}", indent=2)
        for f in confirmed:
            if f.get("section") != title:
                continue
            for e in f.get("evidence", []):
                # 文件名去编号与扩展名；引文保持逐字原文，不做任何替换
                src = doc_title(str(e.get("file") or e.get("doc_id") or "")) or "相关资料"
                _p(doc, f"证据：{src} 第 {e.get('page')} 页「{e.get('quote', '')}」",
                   size=10.5, indent=2)
            for b in f.get("basis", []):
                _p(doc, f"依据：{b.get('law', '')}{b.get('clause', '')}"
                        + (f"「{b['quote']}」" if b.get("quote") else ""), size=10.5, indent=2)

    _p(doc, "风险汇总", size=16, bold=True, font="黑体", after=8)
    _table(doc, confirmed)
    undecided = [item_label(k) for k, v in verdicts.items() if v["verdict"] == "undecidable"]
    _p(doc, "说明：风险等级按发生概率与影响程度综合判定；「是否已实际发生」为待核时，需业务方补充事实。",
       size=10.5)
    if undecided:
        _p(doc, f"因资料不足无法判定的核查项：{'、'.join(undecided)}（原因见各节）。", size=10.5)
    if pending:
        pending_text = "；".join(cn_dates_in_text(_pending_text(f)) for f in pending)
        _p(doc, f"另有 {len(pending)} 条待确认事项（未经人确认，不计入本报告结论）：{pending_text}。",
           size=10.5)

    _p(doc, "")
    _p(doc, f"核查人：审计组　　确认人：{confirmed[0].get('confirmed_by', '') if confirmed else '（待确认）'}", size=10.5)
    _p(doc, f"报告生成时间：{cn_datetime()}", size=10.5)

    _header(doc.sections[0], f"{project.get('name', '')} 招投标资料核查报告")
    _footer(doc.sections[0])

    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    stats = {"confirmed": len(confirmed), "pending": len(pending),
             "not_executed": sum(1 for _, items in SECTIONS if not [i for i in items if i in verdicts])}
    log(root, "render_done", version=out.name, **stats)
    return stats


def main() -> int:
    ap = argparse.ArgumentParser(description="生成风险分析报告")
    ap.add_argument("--task", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--template", default=str(DEFAULT_TEMPLATE))
    args = ap.parse_args()
    stats = render(args.task, Path(args.out), Path(args.template))
    print(f"已生成 {args.out}（确认 {stats['confirmed']} 条 / 待确认 {stats['pending']} 条 / "
          f"未执行章节 {stats['not_executed']} 个）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
