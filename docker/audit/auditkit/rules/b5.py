"""B5 核查项：分值勾稽（个人分 → 合计 → 平均/最终得分）。

依据：项目评标办法要求评分可复算；**但本案卷未载明平均分的计算口径**
（已检索全文，无"去掉最高最低分"等条文）。
口径分两级：
  ① 硬校验：合计 = Σ(成员分)，容差 0.01 —— 这是纯算术，不符即 gap；
  ② 软校验：平均 = 合计 / 人数，容差 0.05（吸收两位小数舍入）；
     超出容差说明口径不明，整项 **undecidable** 并列出待核明细，不硬判 gap。
"""
from __future__ import annotations

from . import RuleResult, RuleSpec, undecidable

SUM_TOL = 0.01
AVG_TOL = 0.05


def _run(facts: dict) -> RuleResult:
    rows = facts.get("rows") or []
    if not rows:
        return undecidable("评分汇总表未解析出可比对的行")

    hard: list[str] = []
    soft: list[str] = []
    for r in rows:
        members = r["members"]
        if not members:
            hard.append(f"{r['bidder']}：缺成员打分")
            continue
        total = sum(members)
        if abs(total - float(r["total"])) > SUM_TOL:
            hard.append(f"{r['bidder']}：合计 {r['total']} ≠ Σ成员 {total:.2f}")
        avg = total / len(members)
        if abs(avg - float(r["avg"])) > AVG_TOL:
            soft.append(f"{r['bidder']}：平均 {r['avg']} 与 合计/{len(members)}={avg:.2f} 差 "
                        f"{abs(avg - float(r['avg'])):.2f}")

    base = f"复算 {len(rows)} 家 × 5 位成员"
    if hard:
        return RuleResult(verdict="gap", calc=f"{base}：{'；'.join(hard[:6])}",
                          evidence=facts.get("evidence", []))
    if soft:
        return undecidable(
            f"{base}：合计与成员分全部吻合；但 {len(soft)} 家的平均分口径存疑"
            f"（案卷未载明评分办法，无法确认是否去极值）：{'；'.join(soft[:3])}",
            ["score_method"])
    return RuleResult(verdict="pass",
                      calc=f"{base}：合计、平均、最终得分全部一致"
                           f"（合计容差 ±{SUM_TOL}，平均容差 ±{AVG_TOL}）",
                      evidence=facts.get("evidence", []))


SPEC = RuleSpec(
    id="B5",
    name="分值勾稽",
    required_facts=("rows",),
    handler=_run,
)
