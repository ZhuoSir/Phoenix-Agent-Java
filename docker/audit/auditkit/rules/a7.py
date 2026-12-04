"""A7 核查项：评标（审查）委员会 5 人以上单数、技术经济专家不少于 2/3。

依据：《中华人民共和国招标投标法》第三十七条；
      《实施条例》第十八条（资格审查委员会遵守评标委员会的规定）。
口径：人数按签到表实际到会；专家人数按专家证号识别。
"""
from __future__ import annotations

from fractions import Fraction

from . import RuleResult, RuleSpec, undecidable

MIN_MEMBERS = 5
EXPERT_RATIO = Fraction(2, 3)


def _run(facts: dict) -> RuleResult:
    if facts.get("conflict"):
        return undecidable(f"计划与实到不一致：{facts['conflict']}")

    members = int(facts["members"])
    experts = int(facts["experts"])
    if members <= 0:
        return undecidable("签到人数为 0，无法判定")

    ratio = Fraction(experts, members)
    problems = []
    if members < MIN_MEMBERS:
        problems.append(f"人数 {members} 少于 {MIN_MEMBERS}")
    if members % 2 == 0:
        problems.append(f"人数 {members} 不是单数")
    if ratio < EXPERT_RATIO:
        problems.append(f"专家占比 {float(ratio):.1%} 低于 2/3")

    calc = (f"{facts.get('committee', '评标委员会')} {members} 人"
            f"（{'单数' if members % 2 else '偶数'}，要求 ≥{MIN_MEMBERS} 且为单数），"
            f"专家 {experts}/{members} = {float(ratio):.1%}，要求 ≥66.7%")
    return RuleResult(verdict="gap" if problems else "pass",
                      calc=calc + ("；" + "；".join(problems) if problems else ""),
                      evidence=facts.get("evidence", []))


SPEC = RuleSpec(
    id="A7",
    name="评标委员会5人以上单数、专家占比≥2/3",
    required_facts=("members", "experts"),
    handler=_run,
)
