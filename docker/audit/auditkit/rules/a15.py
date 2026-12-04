"""A15 核查项：通过资格预审的申请人不少于 3 个。

依据：《实施条例》第十九条。
口径：只数正选名单；候补不计入。
"""
from __future__ import annotations

from . import RuleResult, RuleSpec

MIN_COUNT = 3


def _run(facts: dict) -> RuleResult:
    n = int(facts["passed_count"])
    return RuleResult(
        verdict="pass" if n >= MIN_COUNT else "gap",
        calc=f"通过资格预审（正选）= {n} 个，要求 ≥{MIN_COUNT} 个（候补不计入）",
        evidence=facts.get("evidence", []),
    )


SPEC = RuleSpec(
    id="A15",
    name="通过资格预审申请人不少于3个",
    required_facts=("passed_count",),
    handler=_run,
)
