#!/usr/bin/env python3
"""build_clauses.py —— 法规 → 条款库（clauses.jsonl）+ 按条款切好的入库文档。

为什么按"条"切而不是让知识库自己分块：报告里的一句依据要能定位到"第几条"，
知识库的定长分块会把一条拆到两个 chunk 里，引用就对不上了。

两份老式 .doc（OLE2）本机无转换器，**不静默跳过**：记进 gaps.json 并在日志里报。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pymupdf

from ledger import log, now_iso
from paths import PathDenied, resolve_under_base, task_dir

# 法规元数据：文件名 → (全称, 简称, 效力层级)
# 简称只用于内部索引与 clause_id；报告正文一律输出全称（2026-12-01 拍板）
LAW_META = {
    "中华人民共和国招标投标法_中国人大网.pdf":
        ("中华人民共和国招标投标法", "招标投标法", "法律"),
    "中华人民共和国招标投标法实施条例.pdf":
        ("中华人民共和国招标投标法实施条例", "实施条例", "行政法规"),
    "北京市招标投标条例.pdf":
        ("北京市招标投标条例", "北京市条例", "地方性法规"),
    "招标人主体责任履行指引.pdf":
        ("招标人主体责任履行指引", "主体责任指引", "规范性文件"),
    "北京市公共资源交易目录（2025 年本）.pdf":
        ("北京市公共资源交易目录（2025 年本）", "交易目录2025", "规范性文件"),
    "关于印发《北京市工程建设项目招标方案核准办法》的通知.pdf":
        ("北京市工程建设项目招标方案核准办法", "方案核准办法", "规范性文件"),
    "北京市住房和城乡建设委员会关于印发《北京市房屋建筑和市政基础设施工程“评定分离”管理办法（试行）》 的通知.pdf":
        ("北京市房屋建筑和市政基础设施工程“评定分离”管理办法（试行）", "评定分离办法", "规范性文件"),
    "北京市发展和改革委员会等11部门关于印发北京市工程建设项目招标投标负面行为清单的通知-本委规范性文件-北京市发展和改革委员会.pdf":
        ("北京市工程建设项目招标投标负面行为清单", "负面行为清单", "规范性文件"),
    "北京市住房和城乡建设委员会关于进一步加强和规范建设工程招标投标工作的通知.pdf":
        ("关于进一步加强和规范建设工程招标投标工作的通知", "加强规范通知", "规范性文件"),
    "北京市住房和城乡建设委员会关于进一步落实招标人主体责任加强招投标服务监管有关事项的通知.pdf":
        ("关于进一步落实招标人主体责任加强招投标服务监管有关事项的通知", "主体责任通知", "规范性文件"),
    "北京市住房和城乡建设委员会关于进一步规范北京市房屋建筑和市政基础设施工程施工发包承包活动的通知.pdf":
        ("关于进一步规范房屋建筑和市政基础设施工程施工发包承包活动的通知", "发包承包规范通知", "规范性文件"),
    "北京市住房和城乡建设委员会关于贯彻执行《建筑工程施工发包与承包计价管理办法》的通知.pdf":
        ("关于贯彻执行《建筑工程施工发包与承包计价管理办法》的通知", "计价办法贯彻通知", "规范性文件"),
    "北京市建设委员会 北京市工商行政管理局关于实施《北京市房屋建筑和市政基础设施工程施工总承包合同示范文本》的通知.pdf":
        ("关于实施《北京市房屋建筑和市政基础设施工程施工总承包合同示范文本》的通知", "示范文本通知", "规范性文件"),
    "北京市住房和城乡建设委员会 北京市工商行政管理局 关于印发《北京市房屋建筑和市政基础设施工程施工合同管理办法》的通知.pdf":
        ("北京市房屋建筑和市政基础设施工程施工合同管理办法", "施工合同管理办法", "规范性文件"),
    "关于印发《关于加强建设工程材料设备采购的招标投标管理的若干规定》的通知.pdf":
        ("关于加强建设工程材料设备采购的招标投标管理的若干规定", "材料设备采购规定", "规范性文件"),
}

# 老式 .doc，本机无 libreoffice，无法抽取 → 显式记 gap
UNCONVERTIBLE = {
    "《建筑工程施工发包与承包计价管理办法》第16号令.doc": "OLE2 .doc，需转 docx/txt 后再入库",
    "北京市建设工程施工综合定量评标办法.doc": "OLE2 .doc，需转 docx/txt 后再入库",
}

CLAUSE_RE = re.compile(r"^\s*(第[一二三四五六七八九十百零]+条)\s*(.*)$", re.MULTILINE)
SECTION_RE = re.compile(r"^\s*([一二三四五六七八九十]+)、\s*(.*)$", re.MULTILINE)
# 网页导航等噪声：出现在条款正文前，会污染首条内容
NOISE_PATTERNS = (
    r"^网站无障碍.*$", r"^首页\|.*$", r"^当前位置.*$", r"^网站首页.*$",
    r"^\.*$", r"^\d{4}年\d{1,2}月\d{1,2}日 星期.*$",
)


def clean_page_text(text: str) -> str:
    lines = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if any(re.match(p, s) for p in NOISE_PATTERNS):
            continue
        lines.append(s)
    return "\n".join(lines)


def collect_clauses(pdf: Path) -> tuple[list[dict], dict, str]:
    """按「条 → 一、二、 → 整篇」三级降级切分，返回条款、统计、粒度。

    为什么要降级：北京市的多份文件是"通知+附件"体，没有"第X条"；负面行为清单
    就是这种体。不收它们，C2 就少了最直接的依据。
    """
    with pymupdf.open(str(pdf)) as doc:
        pages = [clean_page_text(p.get_text()) for p in doc]

    chunks, offset = [], 0
    for i, page_text in enumerate(pages, start=1):
        chunks.append((offset, i, page_text))
        offset += len(page_text) + 1
    full = "\n".join(p for _, _, p in chunks)

    def page_at(pos: int) -> int:
        last = 1
        for start, page, _text in chunks:
            if pos >= start:
                last = page
            else:
                break
        return last

    # 级别 1：行首"第X条"
    heads = [(m.start(), m.group(1), "条") for m in CLAUSE_RE.finditer(full)]
    # 级别 2："一、二、"（行首）
    if len(heads) < 3:
        heads = [(m.start(), m.group(1), "节") for m in SECTION_RE.finditer(full)]
    # 级别 3：整篇一块
    if len(heads) < 2:
        body = re.sub(r"\s+", "", full)
        if len(body) < 50:
            return [], {"clauses": 0, "pages": len(pages), "dupes": 0}, "none"
        return ([{"clause": "全文", "quote": body[:2000], "page": 1}],
                {"clauses": 1, "pages": len(pages), "dupes": 0}, "全文")

    kind = heads[0][2]
    clauses: list[dict] = []
    for idx, (start, label, _k) in enumerate(heads):
        end = heads[idx + 1][0] if idx + 1 < len(heads) else len(full)
        body = full[start:end].strip()
        clauses.append({
            "clause": label,
            "quote": re.sub(r"\s+", "", body)[:1200],
            "page": page_at(start),
        })
    stats = {
        "clauses": len(clauses),
        "pages": len(pages),
        "dupes": len(clauses) - len({c["clause"] for c in clauses}),
    }
    return clauses, stats, kind


def clause_key(clause: str, kind: str) -> str:
    """clause_id 的后半段：条=「三十二」，节=「一」，整篇=「全文」。"""
    if kind == "条":
        return clause[1:-1]
    if kind == "节":
        return clause.rstrip("、")
    return clause


def to_markdown(law: str, clauses: list[dict]) -> str:
    """每条款一个 `## 第X条` 小节——知识库按标题切块，chunk 天然对齐条款。"""
    out = [f"# {law}", ""]
    for c in clauses:
        out.append(f"## {c['clause']}")
        out.append(c["quote"])
        out.append("")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description="法规条款库构建")
    ap.add_argument("--task", default="T2")
    ap.add_argument("--dir", default="1.理解审计标准")
    args = ap.parse_args()

    try:
        root = resolve_under_base(args.dir)
    except PathDenied as exc:
        print(f"E-PATH {exc}", file=sys.stderr)
        return 2

    task_root = task_dir(args.task)
    kb_dir = task_root / "kb_docs"
    kb_dir.mkdir(parents=True, exist_ok=True)

    all_clauses: list[dict] = []
    gaps: list[dict] = []

    for path in sorted(root.iterdir()):
        if path.is_dir() or path.name.startswith("."):
            continue
        if path.suffix.lower() == ".doc":
            gaps.append({"file": path.name, "reason": UNCONVERTIBLE.get(path.name, "未支持的 .doc")})
            continue
        if path.suffix.lower() != ".pdf":
            continue
        meta = LAW_META.get(path.name)
        if not meta:
            gaps.append({"file": path.name, "reason": "未登记的法规（缺元数据，未入库）"})
            continue

        law, short, level = meta
        clauses, stats, kind = collect_clauses(path)
        if stats["clauses"] == 0:
            gaps.append({"file": path.name, "reason": "无可抽取文本（可能是扫描件），未入库"})
            continue

        for c in clauses:
            all_clauses.append({
                "clause_id": f"{short}-§{clause_key(c['clause'], kind)}",
                "boundary": kind,
                "law": law,
                "short": short,
                "level": level,
                "clause": c["clause"],
                "quote": c["quote"],
                "page": c["page"],
                "source_file": path.name,
            })

        (kb_dir / f"{short}.md").write_text(to_markdown(law, clauses), encoding="utf-8")
        flag = f"  重复 {stats['dupes']}" if stats["dupes"] else ""
        print(f"{short:<12} {kind:<2} {stats['clauses']:>3} 块 页 {stats['pages']:>2}{flag}")

    ids = [c["clause_id"] for c in all_clauses]
    dupes = sorted({i for i in ids if ids.count(i) > 1})

    body = "\n".join(json.dumps(c, ensure_ascii=False) for c in all_clauses) + "\n"
    (task_root / "clauses.jsonl").write_text(body, encoding="utf-8")
    # 项目级副本：条款库与任务无关，finding 校验直接用它
    (Path(__file__).resolve().parents[1] / "clauses.jsonl").write_text(body, encoding="utf-8")
    (task_root / "gaps.json").write_text(json.dumps(gaps, ensure_ascii=False, indent=2), encoding="utf-8")

    log(task_root, "clause_build", docs=len(list(kb_dir.glob("*.md"))),
        clauses=len(all_clauses), gaps=len(gaps), dupes=len(dupes), built_at=now_iso())

    print(f"\n条款库：{len(all_clauses)} 条，来自 {len(list(kb_dir.glob('*.md')))} 部法规；"
          f"重复 clause_id {len(dupes)} 个；未入库 {len(gaps)} 份")
    if gaps:
        print("未入库清单：")
        for g in gaps:
            print(f"  - {g['file']}: {g['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
