#!/usr/bin/env python3
"""rule_check.py —— 核查引擎：按注册表跑核查项，产出三态判定。

引擎只做四件事，规则实现不碰这四件：
1. 判断 facts 是否齐备（不齐 → undecidable，**不给规则自己决定**）
2. 校验 verdict 取值合法（只允许 pass / gap / undecidable）
3. 记录 executed_items（报告靠它区分"没查"和"没问题"）
4. 写留痕与 draft 产物
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ledger import log
from paths import task_dir
from facts import build as build_facts
from labels import fact_label
from rules import REGISTRY, RULE_ORDER, RuleResult, undecidable

VALID = {"pass", "gap", "undecidable"}


def evaluate(item: str, facts: dict) -> RuleResult:
    spec = REGISTRY.get(item)
    if spec is None:
        raise KeyError(f"未注册的核查项：{item}")

    # 事实齐备性由引擎统一判：这是"缺资料不许判 pass"的唯一闸口
    missing = [f for f in spec.required_facts
               if f not in facts or facts[f] in (None, "", [], {})]
    if missing:
        return undecidable(f"缺少「{'、'.join(fact_label(m) for m in missing)}」", missing)
    if spec.handler is None:
        return undecidable(f"{item} 尚未实现")

    result = spec.handler(facts)
    if result.verdict not in VALID:
        raise ValueError(f"{item} 返回了非法判定 {result.verdict!r}（只允许 {sorted(VALID)}）")
    if result.verdict in ("pass", "gap") and not result.calc:
        raise ValueError(f"{item} 判定为 {result.verdict} 但没给计算过程——结论必须可复核")
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description="核查引擎")
    ap.add_argument("--task", required=True)
    ap.add_argument("--items", required=True, help="逗号分隔，如 A3,A5,B4")
    ap.add_argument("--facts", help="事实 JSON 文件：{item: {fact: value}}")
    args = ap.parse_args()

    task_root = task_dir(args.task, create=False)
    meta_path = task_root / "meta.json"
    if not meta_path.exists():
        print(f"E-NOTASK 先跑 parse.py：{meta_path}", file=sys.stderr)
        return 3
    meta = json.loads(meta_path.read_text(encoding="utf-8"))

    requested = [s.strip().upper() for s in args.items.split(",") if s.strip()]
    unknown = [i for i in requested if i not in REGISTRY]
    if unknown:
        print(f"E-ITEM 未注册的核查项：{unknown}；可用：{list(RULE_ORDER)}", file=sys.stderr)
        return 4

    facts_map: dict[str, dict] = {}
    if args.facts:
        facts_map = json.loads(Path(args.facts).read_text(encoding="utf-8"))
        auto_facts = False
    else:
        auto_facts = True

    findings: list[dict] = []
    executed: list[str] = []
    # 每项的判定结果：报告要区分"已执行且通过"与"已执行但无法判定"，
    # 只记 executed_items 会把这二者混成一句"未发现风险"
    results_path = task_root / "rule_results.json"
    results: dict[str, dict] = {}
    if results_path.exists():
        results = json.loads(results_path.read_text(encoding="utf-8"))
    for item in [i for i in RULE_ORDER if i in requested]:      # 固定顺序，结果可比对
        t0 = time.time()
        facts = facts_map.get(item) if not auto_facts else build_facts(task_root, item)
        result = evaluate(item, facts or {})
        elapsed = int((time.time() - t0) * 1000)
        executed.append(item)
        results[item] = {"verdict": result.verdict, "calc": result.calc, "reason": result.reason}
        log(task_root, "rule_run", item=item, verdict=result.verdict, elapsed_ms=elapsed)
        if result.verdict == "gap":
            findings.append({
                "id": f"F-{len(findings) + 1:03d}",
                "check_item": item,
                "verdict": "gap",
                "calc": result.calc,
                "evidence": result.evidence,
                "state": "draft",
            })
        elif result.verdict == "undecidable":
            print(f"  ? {item} 无法判定：{result.reason}", file=sys.stderr)
        mark = {"pass": "✅", "gap": "⚠️"}.get(result.verdict, "？")
        print(f"{mark} {item} {REGISTRY[item].name} → {result.verdict}")
        if result.calc:
            print(f"     {result.calc}")

    results_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    (task_root / "findings.draft.json").write_text(
        json.dumps(findings, ensure_ascii=False, indent=2), encoding="utf-8")

    # executed_items 是报告"没查 vs 没问题"的唯一事实源，只并集不覆盖
    merged = list(dict.fromkeys(list(meta.get("executed_items") or []) + executed))
    meta["executed_items"] = merged
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n执行 {len(executed)} 项，gap {len(findings)} 条，"
          f"executed_items={merged}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
