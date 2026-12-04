"""labels.py —— 对外表述用的中文名。

为什么单独一层：核查项编号（A3/B4/C2）和案卷文件编号（02-1/10-3/11/12）
是内部排班用的，给人看时一律翻成业务名称；否则读者要先学一套编码才看得懂报告。
"""
from __future__ import annotations

import re

# 核查项 → 业务名称（报告、会话、清单里的唯一叫法）
ITEM_LABEL = {
    "A3": "资格预审文件的发售期",
    "A5": "澄清或修改的通知时限",
    "A7": "评审委员会的组成",
    "A10": "中标候选人的公示",
    "A15": "通过资格预审的申请人数量",
    "B4": "投标人名单的一致性",
    "B5": "评分结果的勾稽",
    "C2": "资格条件中的排斥性表述",
}

_PREFIX = re.compile(r"^\s*\d{1,2}(?:[-－]\d{1,2})?\s*[、.．]?\s*")
_NOISE = re.compile(r"^(附表|附件)\s*\d+\s*[:：]?\s*")


def doc_title(name: str) -> str:
    """文件编号去掉，只留标题：`02-1资格预审公告.pdf` → `资格预审公告`。"""
    base = name.rsplit("/", 1)[-1]
    base = re.sub(r"\.(pdf|PDF|docx?|zip)$", "", base)
    base = _PREFIX.sub("", base)
    base = _NOISE.sub("", base)
    return base.strip() or name


def item_label(code: str) -> str:
    return ITEM_LABEL.get(code, code)


def ordinals(n: int) -> str:
    """1 → 一，用于"第一条"这类表述。"""
    cn = "零一二三四五六七八九十"
    if n <= 10:
        return cn[n]
    if n < 20:
        return "十" + cn[n - 10]
    return str(n)


# 事实字段 → 中文（报告里"缺少事实：xxx"用，不能把内部键名直接给人看）
FACT_LABEL = {
    "sale_start": "发售开始日",
    "sale_end": "发售结束日",
    "notice_at": "澄清或修改的发出日",
    "deadline": "递交截止日",
    "members": "委员会人数",
    "experts": "专家人数",
    "publicity_days": "公示期限",
    "publicity_start": "公示开始日",
    "report_at": "评标报告日期",
    "passed_count": "通过资格预审的正选人数",
    "lists": "三处名单（正选名单、投标邀请书、资格登记表）",
    "rows": "评分汇总表数据",
    "candidates": "待判定的条款文本",
    "llm": "模型配置",
    "score_method": "评分办法依据",
}


def fact_label(key: str) -> str:
    return FACT_LABEL.get(key, "相关资料")
