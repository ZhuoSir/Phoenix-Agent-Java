"""A5 核查项：澄清或修改的通知时限。

依据：《中华人民共和国招标投标法》第二十三条（招标文件，≥15 日）；
      《实施条例》第二十一条（资格预审文件，≥3 日）。
口径：间隔 = 递交截止日 − 澄清/修改发出（截止）日，按自然日。
"""
from __future__ import annotations

from datetime import date

from . import RuleResult, RuleSpec, undecidable

REQUIRED = {"prequal": 3, "tender": 15}
LABEL = {"prequal": "资格预审文件", "tender": "招标文件"}


def _run(facts: dict) -> RuleResult:
    doc_type = facts.get("doc_type", "prequal")
    if doc_type not in REQUIRED:
        return undecidable(f"未知文件类型：{doc_type}")
    notice = date.fromisoformat(facts["notice_at"])
    deadline = date.fromisoformat(facts["deadline"])
    if deadline < notice:
        return undecidable(f"递交截止日早于澄清日：{notice} → {deadline}")
    days = (deadline - notice).days
    need = REQUIRED[doc_type]
    verdict = "pass" if days >= need else "gap"
    return RuleResult(
        verdict=verdict,
        calc=f"间隔 = {notice} 至 {deadline} = {days} 日，"
             f"要求 ≥{need} 日（{LABEL[doc_type]}）",
        evidence=facts.get("evidence", []),
    )


SPEC = RuleSpec(
    id="A5",
    name="澄清或修改的通知时限",
    required_facts=("notice_at", "deadline"),
    handler=_run,
)
