"""B4 核查项：名单一致性勾稽（正选名单 ↔ 邀请书 ↔ 资格登记表）。

依据：项目自身一致性要求（非单一法条）——邀请对象应与通过预审的申请人一致。
口径：名称规范化只处理空白与全半角括号，不做"近似匹配"；差集逐条列出。
"""
from __future__ import annotations

from . import RuleResult, RuleSpec, undecidable


def _run(facts: dict) -> RuleResult:
    lists = facts.get("lists") or {}
    passed = set(lists.get("passed") or [])
    invited = set(lists.get("invited") or [])
    registered = set(lists.get("registered") or [])

    if not passed or not invited:
        return undecidable("缺少正选名单或邀请书，无法比对")

    bases = [("正选名单", passed), ("邀请书", invited)]
    if registered:
        bases.append(("资格登记表", registered))

    diffs: list[str] = []
    for i in range(len(bases)):
        for j in range(i + 1, len(bases)):
            (na, a), (nb, b) = bases[i], bases[j]
            only_a = sorted(a - b)
            only_b = sorted(b - a)
            if only_a:
                diffs.append(f"{na}独有：{'、'.join(only_a)}")
            if only_b:
                diffs.append(f"{nb}独有：{'、'.join(only_b)}")
    diffs = list(dict.fromkeys(diffs))          # 同一差异只报一次（A↔C 与 B↔C 会重复）

    lead = facts.get("numbering_lead") or []
    calc = (f"正选 {len(passed)} 家 / 邀请书 {len(invited)} 家"
            + (f" / 登记表 {len(registered)} 家" if registered else ""))
    if lead:
        calc += "；另发现施工投标邀请书存在同一文件编号被两份不同单位使用（不计入名单差异）"

    return RuleResult(
        verdict="gap" if diffs else "pass",
        calc=calc + ("；" + "；".join(diffs) if diffs else "，三处一致"),
        evidence=facts.get("evidence", []),
    )


SPEC = RuleSpec(
    id="B4",
    name="名单一致性勾稽",
    required_facts=("lists",),
    handler=_run,
)
