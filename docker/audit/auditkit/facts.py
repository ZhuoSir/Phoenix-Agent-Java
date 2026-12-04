#!/usr/bin/env python3
"""facts.py —— 从解析产物里抽"事实"，喂给规则。

为什么要单独一层：规则只做算术与判定，读文档的事归这里。这样规则可单测
（喂 fact 就能跑），也避免每个规则各写一套正则。

抽不到就返回空 dict —— 引擎会据此判 undecidable，**绝不猜**。
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

WS = re.compile(r"\s+")
DATE_CN = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")


def load_pages(task_root: Path) -> tuple[dict[str, dict], dict[str, list[dict]]]:
    meta = json.loads((task_root / "meta.json").read_text(encoding="utf-8"))
    id2path = {d["doc_id"]: d["path"] for d in meta["docs"]}
    by_doc: dict[str, list[dict]] = {}
    with (task_root / "pages.jsonl").open(encoding="utf-8") as f:
        for line in f:
            p = json.loads(line)
            by_doc.setdefault(p["doc_id"], []).append(p)
    return id2path, by_doc


def flat(doc_pages: list[dict]) -> str:
    """去掉所有空白：版式会把「2024 年 01 月 | 19 日」拆成多行。"""
    return WS.sub("", "\n".join(p["text"] for p in doc_pages))


def pick(id2path: dict[str, str], *hints: str, exclude: tuple[str, ...] = ()) -> str | None:
    """按**文件名**匹配（不是整条路径）。

    踩过：文件夹叫「02 资格预审文件及资格预审评审资料」，整路径匹配会把
    该目录下任何文件都当成「资格预审文件」。
    """
    for doc_id, path in id2path.items():
        name = Path(path).name
        if all(h in name for h in hints) and not any(e in name for e in exclude):
            return doc_id
    return None


def _ymd(y: str, m: str, d: str) -> date:
    return date(int(y), int(m), int(d))


def _evidence(doc_pages: list[dict], pattern: str, path: str) -> list[dict]:
    """给出一条原文证据：在哪一页、原句是什么。"""
    for p in doc_pages:
        text = WS.sub("", p["text"])
        m = re.search(pattern, text)
        if m:
            return [{"file": path, "page": p["page"], "quote": m.group(0)[:120]}]
    return []


def build(task_root: Path, item: str) -> dict:
    id2path, by_doc = load_pages(task_root)
    if item == "A3":
        return _a3(id2path, by_doc)
    if item == "A5":
        return _a5(id2path, by_doc)
    if item == "A7":
        return _a7(id2path, by_doc)
    if item == "A10":
        return _a10(id2path, by_doc)
    if item == "A15":
        return _a15(id2path, by_doc)
    if item == "B4":
        return _b4(id2path, by_doc)
    if item == "B5":
        return _b5(id2path, by_doc)
    if item == "C2":
        return _c2(id2path, by_doc)
    return {}


def _a3(id2path, by_doc) -> dict:
    """发售期：公告里「…至…」的下载/发售时段。"""
    doc_id = pick(id2path, "资格预审公告", exclude=("网页",))
    if not doc_id:
        return {}
    path, pages = id2path[doc_id], by_doc[doc_id]
    text = flat(pages)
    # 形如「2024年01月19日10时00分至2024年01月24日10时00分」
    m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日\d{1,2}时\d{1,2}分至"
                  r"(\d{4})年(\d{1,2})月(\d{1,2})日", text)
    if not m:
        return {}
    start = _ymd(*m.group(1, 2, 3))
    end = _ymd(*m.group(4, 5, 6))
    return {
        "sale_start": start.isoformat(),
        "sale_end": end.isoformat(),
        "evidence": _evidence(pages, r"\d{4}年\d{1,2}月\d{1,2}日\d{1,2}时\d{1,2}分至\d{4}年\d{1,2}月\d{1,2}日", path),
    }


def _a5(id2path, by_doc) -> dict:
    """澄清/修改：招标人修改截止时间 vs 申请递交截止时间（资格预审文件按 ≥3 日）。"""
    doc_id = pick(id2path, "补充文件", "修改后")
    if not doc_id:
        return {}
    path, pages = id2path[doc_id], by_doc[doc_id]
    text = flat(pages)
    m_notice = re.search(r"招标人修改资格预审文件的截止时间[:：]?(\d{4})年(\d{1,2})月(\d{1,2})日", text)
    m_deadline = re.search(r"递交资格预审申请文件截止时间.{0,30}?(\d{4})年(\d{1,2})月(\d{1,2})日", text)
    if not (m_notice and m_deadline):
        return {}
    return {
        "notice_at": _ymd(*m_notice.group(1, 2, 3)).isoformat(),
        "deadline": _ymd(*m_deadline.group(1, 2, 3)).isoformat(),
        "doc_type": "prequal",
        "evidence": _evidence(pages, r"招标人修改资格预审文件的截止时间[^0-9]{0,5}\d{4}年\d{1,2}月\d{1,2}日", path)
                    + _evidence(pages, r"递交资格预审申请文件截止时间.{0,30}?\d{4}年\d{1,2}月\d{1,2}日", path),
    }


def _a7(id2path, by_doc) -> dict:
    """评标（审查）委员会构成：签到表实际到会 + 抽取表计划，两者要一致。

    本案卷只有资格预审阶段的审查委员会；《实施条例》第十八条规定资格审查
    委员会遵守评标委员会的规定，故按同一要件核。
    """
    sign_id = pick(id2path, "审查委员会签到表") or pick(id2path, "评标委员会签到表")
    draw_id = pick(id2path, "专家抽取", "申请表")
    if not sign_id:
        return {}
    sign_path, sign_pages = id2path[sign_id], by_doc[sign_id]
    sign_text = flat(sign_pages)

    # 专家证号为 BP 开头；招标人代表那一行填的是身份证号，因此 BP 计数=专家人数
    experts = len(re.findall(r"BP\d{6,}", sign_text))
    # 每行一个签到时间戳，用它数实际到会人数
    members = len(re.findall(r"\d{4}/\d{1,2}/\d{1,2}\s*\d{1,2}:\d{2}:\d{2}", sign_text))
    if experts == 0 or members == 0:
        return {}

    planned = None
    if draw_id:
        draw_text = flat(by_doc[draw_id])
        m = re.search(r"委员会人数(\d{1,2})人", draw_text)
        if m:
            planned = int(m.group(1))

    if planned is not None and planned != members:
        return {"members": members, "experts": experts, "planned_members": planned,
                "conflict": f"抽取表计划 {planned} 人，签到 {members} 人",
                "evidence": _evidence(sign_pages, r"审查时间[^0-9]{0,5}\d{4}年\d{1,2}月\d{1,2}日", sign_path)}

    return {
        "members": members,
        "experts": experts,
        "committee": "资格审查委员会" if "审查委员会" in sign_path else "评标委员会",
        "planned_members": planned,
        "evidence": _evidence(sign_pages, r"审查时间[^0-9]{0,5}\d{4}年\d{1,2}月\d{1,2}日", sign_path),
    }


def _a10(id2path, by_doc) -> dict:
    """中标候选人公示：公示期（决定值）+ 公示开始日；评标报告日期本轮案卷缺失。"""
    reg_id = pick(id2path, "公示登记表")
    web_id = pick(id2path, "10-3")
    if not reg_id:
        return {}
    reg_text = flat(by_doc[reg_id])
    m_days = re.search(r"公示期限为(\d{1,2})日", reg_text)
    if not m_days:
        return {}

    start = None
    if web_id:
        m_start = re.search(r"公示开始时间(\d{4}-\d{1,2}-\d{1,2})", flat(by_doc[web_id]))
        start = m_start.group(1) if m_start else None

    facts = {
        "publicity_days": int(m_days.group(1)),
        "evidence": _evidence(by_doc[reg_id], r"公示期限为\d{1,2}日", id2path[reg_id]),
    }
    if start:
        facts["publicity_start"] = start
        facts["evidence"] += _evidence(by_doc[web_id], r"公示开始时间\d{4}-\d{1,2}-\d{1,2}", id2path[web_id])
    return facts


def _a15(id2path, by_doc) -> dict:
    """通过资格预审的申请人（正选）数量——候补不计入。"""
    doc_id = pick(id2path, "正选", "名单")
    if not doc_id:
        return {}
    path, pages = id2path[doc_id], by_doc[doc_id]
    text = flat(pages)
    # 名单每行一个评分（形如 98.83），用它数正选人数
    scores = re.findall(r"\d{2}\.\d{2}", text)
    if not scores:
        return {}
    return {
        "passed_count": len(scores),
        "evidence": _evidence(pages, r"序号申请人名称.{0,200}", path),
    }


COMPANY_RE = re.compile(r"[\u4e00-\u9fa5A-Za-z()（）]{4,40}?(?:有限责任公司|股份有限公司|有限公司)")


def norm_name(name: str) -> str:
    """规范化只做"不该算差异"的归一：空白、全半角括号。名称本身不改写。"""
    n = WS.sub("", name)
    return n.replace("（", "(").replace("）", ")").replace(" ", "")


def _names_in(text: str) -> list[str]:
    seen, out = set(), []
    for m in COMPANY_RE.finditer(WS.sub("", text)):
        name = norm_name(m.group(0))
        if name not in seen:
            seen.add(name)
            out.append(name)
    return out


def _b4(id2path, by_doc) -> dict:
    """名单一致性：正选名单 ↔ 各邀请书收件人 ↔ 投标人资格登记表。

    另外单列"文件编号重复"线索（本案卷两份邀请书都叫 06-6），它不属于名单差异，
    混进去会让差异清单失真。
    """
    passed_id = pick(id2path, "正选", "名单")
    reg_id = pick(id2path, "投标资格登记表")
    invite_ids = [d for d, p in id2path.items() if "邀请书" in p]

    if not passed_id or not invite_ids:
        return {}

    passed = _names_in("\n".join(p["text"] for p in by_doc[passed_id]))
    invited: list[str] = []
    for d in invite_ids:
        text = WS.sub("", "\n".join(p["text"] for p in by_doc[d]))
        m = re.search(r"施工投标邀请书(.{4,40}?(?:公司|中心|集团))[：:]", text)
        if m:
            invited.append(norm_name(m.group(1)))
    registered: list[str] = []
    if reg_id:
        # 只取"投标人名称"表头之后的部分：表头前是招标人与招标代理，不是投标人
        reg_text = WS.sub("", "\n".join(p["text"] for p in by_doc[reg_id]))
        cut = reg_text.find("投标人名称")
        seg = reg_text[cut:] if cut >= 0 else reg_text
        # 表尾是招标人/招标代理签章区，同样不是投标人
        for tail in ("招标代理", "招标人（盖章）", "招标人(盖章)"):
            i = seg.find(tail)
            if i > 0:
                seg = seg[:i]
                break
        registered = _names_in(seg)

    # 编号重复线索：文件名前缀相同但指向不同单位
    prefixes: dict[str, list[str]] = {}
    for d, p in id2path.items():
        if "邀请书" in p:
            prefixes.setdefault(Path(p).name.split()[0], []).append(Path(p).name)
    numbering_lead = [f"同一编号「{k}」被 {len(v)} 份不同单位的邀请书使用" for k, v in prefixes.items() if len(v) > 1]

    return {
        "lists": {"passed": passed, "invited": invited, "registered": registered},
        "numbering_lead": numbering_lead,
        "evidence": _evidence(by_doc[passed_id], r"通过资格预审的申请人（正选）名单.{0,260}", id2path[passed_id]),
    }


SCORE = r"\d{1,3}\.\d{2}"


def _scores(seg: str) -> list[float]:
    return [float(x) for x in re.findall(SCORE, seg)]


def _b5(id2path, by_doc) -> dict:
    """分值勾稽：从「评分汇总记录表」逐页取出 5 位成员的打分与合计/平均/最终得分。

    个人评分汇总表与评分记录表（zip 内，259 页/份）本轮不逐页复算——汇总表本身
    已含每位成员对每家的分数，够做"个人分 → 汇总 → 最终"三步复算。
    """
    doc_id = pick(id2path, "评分汇总记录表")
    if not doc_id:
        return {}
    path = id2path[doc_id]
    rows: list[dict] = []
    for page in sorted(by_doc[doc_id], key=lambda x: x["page"]):
        text = flat([page])
        head = text.find("评定得分")
        tail = text.find("1：")
        if head < 0 or tail < 0:
            continue
        bidders = _names_in(text[head + len("评定得分"):tail])
        members = [[float(x) for x in re.findall(SCORE, m.group(2))]
                   for m in re.finditer(r"(\d)：[\u4e00-\u9fa5]{2,4}((?:\d{1,3}\.\d{2})+)", text)]
        m_total = re.search(r"各成员评分合计((?:\d{1,3}\.\d{2})+)", text)
        m_avg = re.search(r"各成员评分平均值((?:\d{1,3}\.\d{2})+)", text)
        m_final = re.search(r"申请人最终得分((?:\d{1,3}\.\d{2})+)", text)
        if not (bidders and members and m_total and m_avg):
            continue
        totals, avgs = _scores(m_total.group(1)), _scores(m_avg.group(1))
        finals = _scores(m_final.group(1)) if m_final else avgs
        if not (len(bidders) == len(totals) == len(avgs) == len(finals)):
            continue
        for i, name in enumerate(bidders):
            col = [row[i] for row in members if i < len(row)]
            rows.append({"bidder": name, "members": col, "total": totals[i],
                         "avg": avgs[i], "final": finals[i], "page": page["page"]})

    if not rows:
        return {"evidence": []}
    return {
        "rows": rows,
        "source": path,
        "evidence": _evidence(by_doc[doc_id], r"评分汇总记录表.{0,80}", path),
    }


# 排斥性表述的"可疑信号词"：只用来缩小候选范围，判不判由模型/人定
SUSPECT_HINTS = ("本地", "本市", "注册地", "注册资金", "奖项", "获奖", "品牌", "指定",
                 "隶属", "下属", "分公司", "唯一", "战略合作", "入库", "备案")


def _c2(id2path, by_doc) -> dict:
    """C2：从资格预审文件里抽出"可能含限定条件"的句子，交模型逐条判。

    先确定性筛候选（关键词），再让模型判语义——不让模型通读全文，既省钱也可复现。
    """
    doc_id = pick(id2path, "资格预审文件", exclude=("补充",)) or pick(id2path, "招标文件")
    if not doc_id:
        return {}
    path, pages = id2path[doc_id], by_doc[doc_id]
    text = flat(pages)

    start = text.find("申请人资格要求")
    seg = text[start:start + 4000] if start >= 0 else text[:4000]
    sentences = [x for x in re.split(r"[。；]", seg) if len(x) >= 12]
    # 关键词只用于把可疑句排到前面，不做硬过滤——否则"没命中关键词"会被误当"没问题"
    sentences.sort(key=lambda x: 0 if any(h in x for h in SUSPECT_HINTS) else 1)
    candidates = sentences[:20]
    if not candidates:
        return {"candidates": [], "evidence": []}
    return {"candidates": candidates, "source": path,
            "evidence": _evidence(pages, r"申请人资格要求.{0,120}", path)}
