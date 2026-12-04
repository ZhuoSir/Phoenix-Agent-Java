"""A3 核查项：文件发售期不少于5日。

依据：《中华人民共和国招标投标法实施条例》第十六条。
口径：发售期 = 结束日 − 开始日 + 1（含首尾，按自然日）。
"""
from __future__ import annotations

from datetime import date

from . import RuleResult, RuleSpec, undecidable

REQUIRED_DAYS = 5


def _run(facts: dict) -> RuleResult:
    start = date.fromisoformat(facts["sale_start"])
    end = date.fromisoformat(facts["sale_end"])
    if end < start:
        return undecidable(f"发售期结束日早于开始日：{start} → {end}")
    days = (end - start).days + 1
    verdict = "pass" if days >= REQUIRED_DAYS else "gap"
    return RuleResult(
        verdict=verdict,
        calc=f"发售期 = {start} 至 {end} = {days} 日（含首尾），要求 ≥{REQUIRED_DAYS} 日",
        evidence=facts.get("evidence", []),
    )


SPEC = RuleSpec(
    id="A3",
    name="文件发售期不少于5日",
    required_facts=("sale_start", "sale_end"),
    handler=_run,
)
