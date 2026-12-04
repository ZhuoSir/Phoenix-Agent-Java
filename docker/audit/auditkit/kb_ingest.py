#!/usr/bin/env python3
"""kb_ingest.py —— 把按条款切好的 md 灌进 Octop「审计法规库」。

为什么用 HTTP API 而不是直接写库：知识库的切块/向量化/状态机都在 Octop 服务里，
绕过去会得到一份"文件在、索引不在"的假知识库。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ledger import log
from paths import task_dir

DEFAULT_OCTOP = "http://127.0.0.1:8088"
KB_NAME = "审计法规库"


def login(session: requests.Session, base: str, user: str, password: str) -> None:
    r = session.post(f"{base}/api/auth/login", json={"username": user, "password": password}, timeout=20)
    r.raise_for_status()
    session.headers["Authorization"] = "Bearer " + r.json()["access_token"]


def ensure_kb(session: requests.Session, base: str) -> str:
    """找同名库；没有就建。返回 kb_id。"""
    for kb in session.get(f"{base}/api/knowledge-bases", timeout=20).json() or []:
        if kb.get("name") == KB_NAME:
            return kb["id"]
    r = session.post(f"{base}/api/knowledge-bases",
                     json={"name": KB_NAME, "description": "审计核查依据库：17 部法规按条款切分"},
                     timeout=30)
    r.raise_for_status()
    return r.json()["id"]


def upload(session: requests.Session, base: str, kb_id: str, md_dir: Path) -> list[dict]:
    existing = {d.get("filename") for d in
                (session.get(f"{base}/api/knowledge-bases/{kb_id}/documents", timeout=30).json() or [])}
    out = []
    for md in sorted(md_dir.glob("*.md")):
        if md.name in existing:
            out.append({"file": md.name, "status": "exists"})
            continue
        with md.open("rb") as f:
            r = session.post(f"{base}/api/knowledge-bases/{kb_id}/documents",
                             files={"upload": (md.name, f, "text/markdown")},
                             data={"path": md.name}, timeout=120)
        out.append({"file": md.name, "status": r.status_code,
                    "id": (r.json() or {}).get("id") if r.status_code < 400 else r.text[:80]})
    return out


def wait_ready(session: requests.Session, base: str, kb_id: str, timeout_s: int = 600) -> list[dict]:
    deadline = time.time() + timeout_s
    docs: list[dict] = []
    while time.time() < deadline:
        docs = session.get(f"{base}/api/knowledge-bases/{kb_id}/documents", timeout=30).json() or []
        pending = [d for d in docs if (d.get("status") or "") in ("pending", "processing")]
        if not pending:
            return docs
        time.sleep(3)
    return docs


def main() -> int:
    ap = argparse.ArgumentParser(description="法规知识库灌入")
    ap.add_argument("--task", default="T2")
    ap.add_argument("--octop", default=DEFAULT_OCTOP)
    ap.add_argument("--user", default="admin")
    ap.add_argument("--password", required=True)
    args = ap.parse_args()

    task_root = task_dir(args.task)
    md_dir = task_root / "kb_docs"
    if not md_dir.is_dir():
        print(f"E-NODOC 先跑 build_clauses.py：{md_dir}", file=sys.stderr)
        return 3

    s = requests.Session()   # 不设全局 Content-Type：文件上传要 multipart，requests 自己会写对
    login(s, args.octop, args.user, args.password)

    t0 = time.time()
    kb_id = ensure_kb(s, args.octop)
    uploaded = upload(s, args.octop, kb_id, md_dir)
    bad = [u for u in uploaded if isinstance(u.get("status"), int) and u["status"] >= 400]
    if bad:
        print(f"上传失败 {len(bad)} 个，首个：{bad[0]}", file=sys.stderr)
    docs = wait_ready(s, args.octop, kb_id)

    ready = [d for d in docs if (d.get("status") or "") == "ready"]
    failed = [d for d in docs if (d.get("status") or "") not in ("ready", "pending", "processing")]
    chunks = sum(int(d.get("chunk_count") or 0) for d in ready)
    elapsed = int((time.time() - t0) * 1000)

    # clauses 取本地条款库条数：入库份数不等于条款数，两者都要能对账
    clauses_file = task_root / "clauses.jsonl"
    clauses = sum(1 for _ in clauses_file.open(encoding="utf-8")) if clauses_file.exists() else 0
    log(task_root, "kb_ingest", kb_id=kb_id,
        docs=len(ready), clauses=clauses, chunks=chunks,
        failed=len(failed), elapsed_ms=elapsed)

    print(f"知识库 {KB_NAME}（{kb_id}）：ready {len(ready)}/{len(docs)} 份，共 {chunks} 块，"
          f"失败 {len(failed)}，耗时 {elapsed / 1000:.1f}s")
    for d in failed[:5]:
        print(f"  ✗ {d.get('filename')}: {str(d.get('error_message'))[:100]}")
    print(f"KB_ID={kb_id}")
    return 0 if not failed else 4


if __name__ == "__main__":
    raise SystemExit(main())
