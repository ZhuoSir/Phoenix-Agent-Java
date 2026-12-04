"""核查项注册表。

设计要点：
1. **三态强制**：只有 pass / gap / undecidable。缺资料却返回 pass 是漏报的源头，
   所以"facts 不齐"由引擎统一拦成 undecidable，不让各条规则各自决定。
2. **一件一条**：新增核查项 = 加一个 handler + 一行注册，不改引擎。
3. **handler 为 None** 表示尚未实现：引擎返回 undecidable 并注明，绝不返回 pass
   （T-04~T-08 会把它们逐个替换成真实现）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Literal

Verdict = Literal["pass", "gap", "undecidable"]


@dataclass
class RuleResult:
    verdict: Verdict
    calc: str = ""
    evidence: list[dict] = field(default_factory=list)
    reason: str = ""
    facts_missing: list[str] = field(default_factory=list)


Handler = Callable[[dict[str, Any]], RuleResult]


@dataclass(frozen=True)
class RuleSpec:
    id: str
    name: str
    required_facts: tuple[str, ...]
    handler: Handler | None = None


def undecidable(reason: str, missing: list[str] | None = None) -> RuleResult:
    return RuleResult(verdict="undecidable", reason=reason, facts_missing=missing or [])


def _registry() -> dict[str, RuleSpec]:
    from .a3 import SPEC as a3
    from .a5 import SPEC as a5
    from .a7 import SPEC as a7
    from .a10 import SPEC as a10
    from .a15 import SPEC as a15
    from .b4 import SPEC as b4
    from .b5 import SPEC as b5
    from .c2 import SPEC as c2

    return {s.id: s for s in (a3, a5, a7, a10, a15, b4, b5, c2)}


REGISTRY: dict[str, RuleSpec] = _registry()

RULE_ORDER = ("A3", "A5", "A7", "A10", "A15", "B4", "B5", "C2")
