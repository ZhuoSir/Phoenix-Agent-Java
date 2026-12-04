#!/usr/bin/env python3
"""deploy.py —— 用 Octop REST API 把 A1 配起来。

做五件事：建专家 → 推人设与脚本 → 装工作区技能 → 挂法规知识库 → 收紧工具面。
只改自己这一份配置，不碰其它专家（部署后要跑对面断言）。

用法：
    python3 deploy.py --octop http://127.0.0.1:8088 --password *** \
        --kb 7TQ4CB --python /abs/path/to/Octop/.venv-linux/bin/python
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parents[1]
AGENT_NAME = "A1 审计核查"

# 只开这 8 个内置工具；其余全部关闭（web/memory/cron/编辑类一律不给）
ALLOWED_TOOLS = {"execute", "read_file", "write_file", "grep", "glob",
                 "search_knowledge", "ask_user_question", "send_file_to_user"}


def login(s: requests.Session, base: str, user: str, pw: str) -> None:
    r = s.post(f"{base}/api/auth/login", json={"username": user, "password": pw}, timeout=20)
    r.raise_for_status()
    s.headers["Authorization"] = "Bearer " + r.json()["access_token"]


def ensure_agent(s: requests.Session, base: str, persona: str) -> dict:
    agents = s.get(f"{base}/api/agents", timeout=20).json()
    hit = next((a for a in agents if a.get("name") == AGENT_NAME), None)
    if hit:
        aid = hit["agent_id"]
        s.patch(f"{base}/api/agents/{aid}", json={"system_prompt": persona}, timeout=30)
        return {"agent_id": aid, "created": False}
    r = s.post(f"{base}/api/agents", json={
        "name": AGENT_NAME,
        "description": "招投标资料事后核查：只出差异与证据，不出结论",
        "system_prompt": persona,
    }, timeout=60)
    r.raise_for_status()
    return {"agent_id": r.json()["agent_id"], "created": True}


def push_files(s: requests.Session, base: str, aid: str, python_path: str) -> list[str]:
    pushed = []
    files = sorted((ROOT / "auditkit").glob("*.py")) + sorted((ROOT / "auditkit" / "rules").glob("*.py"))
    for f in files:
        rel = f.relative_to(ROOT).as_posix()
        r = s.put(f"{base}/api/agents/{aid}/workspace/file",
                  params={"path": rel},
                  json={"content": f.read_text(encoding="utf-8")}, timeout=60)
        if r.status_code < 400:
            pushed.append(rel)
    # 记录解释器路径：工作区脚本依赖 pymupdf/rapidocr，系统 python 没有
    s.put(f"{base}/api/agents/{aid}/workspace/file", params={"path": "RUNNER.md"},
          json={"content": f"# 运行约定\n\n所有 auditkit 脚本必须用：`{python_path}`\n\n"
                           f"例：`{python_path} auditkit/rule_check.py --task T1 --items A3`\n"},
          timeout=30)
    return pushed


def install_skill(s: requests.Session, base: str, aid: str) -> int:
    content = (ROOT / "agents" / "a1-审计核查" / "skills" / "audit-check-sop.md").read_text(encoding="utf-8")
    name = "audit-check-sop"
    body = {"name": name, "content": content}
    r = s.post(f"{base}/api/agents/{aid}/skills", json=body, timeout=60)
    if r.status_code == 409:                 # 已存在则先删后建（API 无 PUT）
        s.delete(f"{base}/api/agents/{aid}/skills/{name}", timeout=30)
        r = s.post(f"{base}/api/agents/{aid}/skills", json=body, timeout=60)
    return r.status_code


def attach_kb(s: requests.Session, base: str, aid: str, kb: str) -> int:
    r = s.patch(f"{base}/api/agents/{aid}", json={"knowledge_base_ids": [kb]}, timeout=30)
    return r.status_code


def tighten_tools(s: requests.Session, base: str, aid: str) -> tuple[int, int]:
    r = s.get(f"{base}/api/agents/{aid}/tool-settings", timeout=30)
    data = r.json()
    builtin = data.get("builtin") or data.get("tools") or []
    names = [t if isinstance(t, str) else t.get("name") for t in builtin]
    disabled = [n for n in names if n and n not in ALLOWED_TOOLS]
    r2 = s.put(f"{base}/api/agents/{aid}/tool-settings",
               json={"disabled_builtin": disabled}, timeout=60)
    return r2.status_code, len(disabled)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--octop", default="http://127.0.0.1:8088")
    ap.add_argument("--user", default="admin")
    ap.add_argument("--password", required=True)
    ap.add_argument("--kb", required=True, help="审计法规库 kb_id")
    ap.add_argument("--python", required=True, help="解析依赖所在的解释器绝对路径")
    args = ap.parse_args()

    base = args.octop.rstrip("/")
    s = requests.Session()
    login(s, base, args.user, args.password)

    persona = (ROOT / "agents" / "a1-审计核查" / "prompt" / "system.md").read_text(encoding="utf-8")
    before = {a["agent_id"]: a for a in s.get(f"{base}/api/agents", timeout=20).json()}

    info = ensure_agent(s, base, persona)
    aid = info["agent_id"]
    pushed = push_files(s, base, aid, args.python)
    skill_code = install_skill(s, base, aid)
    kb_code = attach_kb(s, base, aid, args.kb)
    tools_code, disabled_count = tighten_tools(s, base, aid)

    after = s.get(f"{base}/api/agents", timeout=20).json()
    # 对面断言：其它专家的关键字段不得变化
    changed = []
    for a in after:
        if a["agent_id"] == aid or a["agent_id"] not in before:
            continue
        b = before[a["agent_id"]]
        for key in ("mcp_servers", "knowledge_base_ids", "system_prompt"):
            if b.get(key) != a.get(key):
                changed.append(f"{a['agent_id']}:{key}")
    checks = {
        "agent": bool(aid),
        "files": len(pushed) >= 8,
        "skill": skill_code < 400,
        "kb": kb_code < 400,
        "tools": tools_code < 400 and disabled_count > 0,
    }
    print(json.dumps({"agent_id": aid, "created": info["created"], "pushed": len(pushed),
                      "skill": skill_code, "kb": kb_code,
                      "tools_disabled": disabled_count, "selfcheck": checks,
                      "other_agents_changed": changed}, ensure_ascii=False, indent=2))
    return 0 if all(checks.values()) else 4


if __name__ == "__main__":
    raise SystemExit(main())
