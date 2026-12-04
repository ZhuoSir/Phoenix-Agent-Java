"""C2 核查项：排斥性条款识别（唯一模型类）。

依据：《中华人民共和国招标投标法》第十八条（不得以不合理条件限制或排斥潜在投标人）；
      《北京市工程建设项目招标投标负面行为清单》。
口径：模型只判"这段表述是否为与项目需要无关的限定条件"，并**必须逐字引用原文**；
      产物不得出现"违法/违规/排斥/串标"等定性词——定性归人。
"""
from __future__ import annotations

from llm import LLMUnavailable, chat_json
from . import RuleResult, RuleSpec, undecidable

FORBIDDEN = ("违法", "违规", "排斥", "串标", "围标", "应当处罚", "构成")
BATCH = 10

SYSTEM = (
    "你是招投标审计核查助手。判断给定条款文本中，是否存在"
    "“以不合理条件限制、排斥潜在投标人”的表述（依据《招标投标法》第十八条）。\n"
    "只输出 JSON：{\"results\":[{\"i\":序号,\"suspicious\":true|false,"
    "\"quote\":\"逐字取自该条文的原文片段\",\"reason\":\"不超过40字，只说明该条件与项目实际需要不匹配之处\"}]}\n"
    "硬要求：quote 必须逐字来自对应条文，不得改写；reason 中不得出现“违法/违规/排斥/串标/构成”等定性词。"
)


def _judge(candidates: list[str]) -> tuple[list[dict], str]:
    hits: list[dict] = []
    seen: set[str] = set()
    used = ""
    for start in range(0, len(candidates), BATCH):
        batch = candidates[start:start + BATCH]
        listing = "\n".join(f"{i}. {t}" for i, t in enumerate(batch))
        out = chat_json(SYSTEM, listing)
        for r in out.get("results") or []:
            i = r.get("i")
            if not isinstance(i, int) or not 0 <= i < len(batch):
                continue
            if not r.get("suspicious"):
                continue
            quote = str(r.get("quote") or "").strip()
            reason = str(r.get("reason") or "").strip()
            # 引用必须逐字命中，否则丢弃——宁可漏，不可编
            if not quote or quote not in batch[i]:
                continue
            # 半句片段（如"…的，方可于"）没有信息量，且容易误导人审，丢弃
            if len(quote) < 12 or not any(w in quote for w in ("须", "应", "不得", "要求", "具备", "以上")):
                continue
            if any(w in reason for w in FORBIDDEN):
                reason = "（理由含定性表述，已隐去，请人工复核）"
            key = quote[:12]                      # 同一实质问题在多条里出现时只留一条
            if key in seen:
                continue
            seen.add(key)
            hits.append({"index": start + i, "quote": quote, "reason": reason,
                         "text": batch[i][:200]})
        used = f"{len(candidates)} 条"
    return hits, used


def _run(facts: dict) -> RuleResult:
    candidates = facts.get("candidates") or []
    if not candidates:
        return undecidable("未抽取到可判定的条款文本")

    try:
        hits, used = _judge(candidates)
    except LLMUnavailable as exc:
        return undecidable(f"模型不可用：{exc}", ["llm"])
    except Exception as exc:                     # 网络/解析失败都不许降级成 pass
        return undecidable(f"模型调用失败：{type(exc).__name__}: {exc}", ["llm"])

    if hits:
        detail = "；".join(f"「{h['quote'][:40]}」{h['reason']}" for h in hits[:3])
        return RuleResult(
            verdict="gap",
            calc=f"判定 {used}，可疑 {len(hits)} 条：{detail}（定性由审计人员判断）",
            evidence=facts.get("evidence", []) + [
                {"file": facts.get("source", ""), "page": "", "quote": h["quote"]} for h in hits[:5]
            ],
        )
    return RuleResult(
        verdict="pass",
        calc=f"判定 {used}，未发现与项目需要无关的限定条件",
        evidence=facts.get("evidence", []),
    )


SPEC = RuleSpec(
    id="C2",
    name="排斥性条款识别",
    required_facts=("candidates",),
    handler=_run,
)
