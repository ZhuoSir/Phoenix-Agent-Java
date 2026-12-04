"""audit.jsonl 只追加留痕（plan §五）。"""
from __future__ import annotations

import json
from datetime import datetime, timezone, timedelta
from pathlib import Path

CST = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def log(task_dir: Path, action: str, *, level: str = "INFO", actor: str = "agent", **detail) -> None:
    """追加一行事件；写失败必须抛出，不吞（留痕断了比没有更糟）。"""
    task_dir.mkdir(parents=True, exist_ok=True)
    row = {
        "ts": now_iso(),
        "actor": actor,
        "action": action,
        "level": level,
        "detail": detail,
    }
    with (task_dir / "audit.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
