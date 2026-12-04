"""A10 核查项：中标候选人公示——公示期 ≥3 日，且自收到评标报告起 3 日内公示。

依据：《实施条例》第五十四条。
口径：公示期取招标人公示决定值；发布滞后需评标报告日期，缺则本项无法完全判定。
"""
from __future__ import annotations

from datetime import date, timedelta

from . import RuleResult, RuleSpec, undecidable

MIN_DAYS = 3


def _run(facts: dict) -> RuleResult:
    days = int(facts["publicity_days"])
    start = facts.get("publicity_start")
    report_at = facts.get("report_at")

    period = f"公示期 = {start} 起 {days} 日" if start else f"公示期 = {days} 日"
    if days < MIN_DAYS:
        return RuleResult(verdict="gap",
                          calc=f"{period}，不足 {MIN_DAYS} 日",
                          evidence=facts.get("evidence", []))

    if start and report_at:
        lag = (date.fromisoformat(start) - date.fromisoformat(report_at)).days
        calc = f"{period}（要求 ≥{MIN_DAYS} 日）；发布滞后 = {start} − {report_at} = {lag} 日，要求 ≤3 日"
        return RuleResult(verdict="pass" if lag <= 3 else "gap",
                          calc=calc, evidence=facts.get("evidence", []))

    # 公示期本身达标，但发布滞后无法核——整项不给 pass，避免"半对"被读成全对
    return undecidable(
        f"{period}，满足 ≥{MIN_DAYS} 日；但缺评标报告日期，无法核「3 日内公示」",
        ["report_at"])


SPEC = RuleSpec(
    id="A10",
    name="中标候选人公示时限",
    required_facts=("publicity_days",),
    handler=_run,
)
