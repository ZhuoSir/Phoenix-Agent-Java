"""路径白名单与任务目录解析（四个脚本共用）。

为什么单独抽出来：parse / rule_check / finding / render 都要读写
`runs/<task>/`，一旦各自实现路径校验，迟早出现"某个脚本忘了挡 ../"。
"""
from __future__ import annotations

import re
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]          # 审计智能体/
ALLOWED_DIRS = (
    "1.理解审计标准",
    "2.按照审计标准分析案例资料",
    "3.输出风险分析报告",
    "runs",
)
TASK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


class PathDenied(Exception):
    """越界路径。退出码统一为 2（见工具契约 §1）。"""


def resolve_under_base(raw: str | Path) -> Path:
    """把入参解析成 BASE 下的绝对路径；越界则抛 PathDenied。

    用 resolve() 之后再比对前缀，`../` 与软链都挡得住。
    """
    p = Path(raw)
    target = (p if p.is_absolute() else BASE / p).resolve()
    base = BASE.resolve()
    for name in ALLOWED_DIRS:
        root = (base / name).resolve()
        if target == root or root in target.parents:
            return target
    raise PathDenied(f"路径不在白名单内：{raw}")


def task_dir(task_id: str, *, create: bool = True) -> Path:
    if not TASK_ID_RE.match(task_id or ""):
        raise PathDenied(f"非法任务号：{task_id!r}（只允许字母数字下划线短横）")
    d = (BASE / "runs" / task_id).resolve()
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d
