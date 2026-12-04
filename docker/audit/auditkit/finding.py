#!/usr/bin/env python3
"""finding.py —— 疑点写入与状态流转。

三道校验（缺一不落盘）：
  ① 引用真实：quote 归一化后必须在该文件该页原文里命中
  ② 依据存在：clause_id 必须存在于本地条款库
  ③ 三件齐备：差异描述 / 证据 / 依据

确认通道（R-05 三层）：
  L1 服务端阀门：confirm_finding 工具被 ASK 规则拦住，没人批准根本不会被调用（Phoenix harness）。
  L2 守卫 token：`--confirm` 必须带环境变量 PHX_CONFIRM_GUARD（由 confirm_finding 单次注入，
     值随机、仅存在于该子进程 env）。模型经 shell 手敲时没有它 ⇒ 直接拒绝并留痕。
  L3 可选 TTY：AUDIT_CONFIRM_REQUIRE_TTY=1 时还要求 stdin 是 TTY。

⚠ 残余风险（如实记录，不假装是密码学隔离）：工具与模型在容器内是同一 uid，
若模型知道变量名并自己 export，仍可绕过 L2。真正的隔离需要 OS 级执行身份分离（BL-32）。
因此 人设/技能中**不得出现 PHX_CONFIRM_GUARD 字样**，靠"不告诉它"降低可达性。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ledger import log
from paths import task_dir

WS = re.compile(r"\s+")
CONFIRM_WORD = "确认"
EXIT_VALIDATION = 5
EXIT_GUARD = 3
GUARD_ENV = "PHX_CONFIRM_GUARD"


def norm(s: str) -> str:
    """归一化：去空白与 Markdown 强调符，两侧一致后再比。"""
    return WS.sub("", s).replace("**", "").replace("*", "").replace("`", "")


class Reject(Exception):
    def __init__(self, code: str, msg: str):
        super().__init__(msg)
        self.code = code


def load_task(task_id: str) -> tuple[Path, list[dict], dict[str, dict], dict[str, str]]:
    root = task_dir(task_id, create=False)
    findings_file = root / "findings.json"
    findings = json.loads(findings_file.read_text(encoding="utf-8")) if findings_file.exists() else []
    clauses = {}
    # 条款库与任务无关，建一次共用；先找任务目录，再回落项目级
    cpath = root / "clauses.jsonl"
    if not cpath.exists():
        cpath = Path(__file__).resolve().parents[1] / "clauses.jsonl"
    if cpath.exists():
        for line in cpath.open(encoding="utf-8"):
            c = json.loads(line)
            clauses[c["clause_id"]] = c
    pages: dict[str, str] = {}
    ppath = root / "pages.jsonl"
    if ppath.exists():
        for line in ppath.open(encoding="utf-8"):
            p = json.loads(line)
            pages[f"{p['doc_id']}:{p['page']}"] = p["text"]
    return root, findings, clauses, pages


def verify(root: Path, f: dict, clauses: dict, pages: dict) -> None:
    statement = (f.get("statement") or "").strip()
    evidence = f.get("evidence") or []
    basis = f.get("basis") or []
    if not statement:
        raise Reject("E-INCOMPLETE", "缺差异描述 statement")
    if not evidence:
        raise Reject("E-INCOMPLETE", "缺证据 evidence")
    if not basis:
        raise Reject("E-INCOMPLETE", "缺依据 basis")

    # 依赖关系：条款与页面都要能在本地库里查到
    for b in basis:
        cid = b.get("clause_id")
        if not cid or cid not in clauses:
            raise Reject("E-BASIS", f"条款不存在：{cid}")
        if b.get("quote") and norm(b["quote"]) not in norm(clauses[cid]["quote"]):
            raise Reject("E-BASIS", f"依据引文与条款原文不符：{cid}")

    for e in evidence:
        key = f"{e.get('doc_id')}:{e.get('page')}"
        text = pages.get(key)
        if text is None:
            raise Reject("E-REF", f"页面不存在：{key}")
        if norm(e.get("quote", "")) not in norm(text):
            raise Reject("E-REF", f"引文不在原文中：{key}")

    if str(f.get("severity")) == "高" and len(basis) < 2:
        raise Reject("E-BASIS", "高等级疑点需 ≥2 条依据")


def main() -> int:
    ap = argparse.ArgumentParser(description="疑点写入与确认")
    ap.add_argument("--task", required=True)
    ap.add_argument("--add", metavar="JSON_FILE", help="提交一条疑点（JSON 文件）")
    ap.add_argument("--confirm", metavar="FINDING_ID")
    ap.add_argument("--reject", metavar="FINDING_ID")
    ap.add_argument("--revoke", metavar="FINDING_ID",
                    help="退回误确认（confirmed → draft），运维用；同样受守卫 token 保护")
    ap.add_argument("--by", help="确认人（--confirm 必填）")
    ap.add_argument("--reason", help="打回原因（--reject 必填）")
    args = ap.parse_args()

    root, findings, clauses, pages = load_task(args.task)
    fpath = root / "findings.json"

    if args.add:
        payload = json.loads(Path(args.add).read_text(encoding="utf-8"))
        try:
            verify(root, payload, clauses, pages)
        except Reject as exc:
            log(root, "finding_reject", level="WARN", code=exc.code, detail=str(exc))
            print(f"{exc.code} {exc}", file=sys.stderr)
            return EXIT_VALIDATION
        fid = payload.get("id") or f"F-{len(findings) + 1:03d}"
        payload["id"] = fid
        payload["state"] = "draft"
        findings.append(payload)
        fpath.write_text(json.dumps(findings, ensure_ascii=False, indent=2), encoding="utf-8")
        log(root, "finding_add", finding_id=fid, check_item=payload.get("check_item", ""),
            severity=payload.get("severity", ""))
        print(f"已写入 {fid}（状态 draft）")
        return 0

    if args.confirm:
        # L2 守卫（hitl-confirm-gate T-03 / R-06）：没有工具注入的一次性 token 一律拒绝。
        # 这条挡的是"模型绕过窄工具、直接用 execute 手敲 --confirm"的路径。
        if not os.environ.get(GUARD_ENV, "").strip():
            log(root, "confirm_denied", level="WARN", reason="no_guard_token",
                finding_id=args.confirm, actor="agent")
            print("[hitl-guard] denied attempter=agent reason=no-guard-token", file=sys.stderr)
            return EXIT_GUARD
        if not args.by:
            print("E-INCOMPLETE --confirm 必须带 --by", file=sys.stderr)
            return EXIT_VALIDATION
        # 批准由人做（Octop HITL 在服务端拦截本命令，未获批准根本跑不到这里）；
        # 执行由智能体做。只有在需要"纯手工确认"的场景才开 AUDIT_CONFIRM_REQUIRE_TTY=1。
        if os.environ.get("AUDIT_CONFIRM_REQUIRE_TTY") == "1" and not sys.stdin.isatty():
            log(root, "confirm_denied", level="WARN", reason="non_tty",
                finding_id=args.confirm, actor="agent")
            print("E-NOT-INTERACTIVE 确认只能由人在终端交互完成", file=sys.stderr)
            return 2
        if os.environ.get("AUDIT_CONFIRM_REQUIRE_TTY") == "1":
            print(f"即将确认 {args.confirm}，确认人：{args.by}")
            if input(f"输入「{CONFIRM_WORD}」以继续：").strip() != CONFIRM_WORD:
                print("已取消", file=sys.stderr)
                return 2
        target = next((f for f in findings if f["id"] == args.confirm), None)
        if not target:
            print(f"E-NOTFOUND {args.confirm}", file=sys.stderr)
            return 4
        target["state"] = "confirmed"
        target["confirmed_by"] = args.by
        fpath.write_text(json.dumps(findings, ensure_ascii=False, indent=2), encoding="utf-8")
        log(root, "confirm", finding_id=args.confirm, confirmed_by=args.by,
            layer="tty" if os.environ.get("AUDIT_CONFIRM_REQUIRE_TTY") == "1" else "hitl")
        print(f"{args.confirm} 已确认（{args.by}）")
        return 0

    if args.revoke:
        # 退回误确认（hitl-confirm-gate T-06 / Q4）：状态机 confirmed → draft。
        # 与 --confirm 同级保护（守卫 token + 必须给 --by）：退回同样是"改结论状态"，不能由模型自决。
        if not os.environ.get(GUARD_ENV, "").strip():
            log(root, "revoke_denied", level="WARN", reason="no_guard_token",
                finding_id=args.revoke, actor="agent")
            print("[hitl-guard] denied attempter=agent reason=no-guard-token", file=sys.stderr)
            return EXIT_GUARD
        if not args.by:
            print("E-INCOMPLETE --revoke 必须带 --by", file=sys.stderr)
            return EXIT_VALIDATION
        target = next((f for f in findings if f["id"] == args.revoke), None)
        if not target:
            print(f"E-NOTFOUND {args.revoke}", file=sys.stderr)
            return 4
        if target.get("state") != "confirmed":
            print(f"E-STATE {args.revoke} 当前状态 {target.get('state')}，仅 confirmed 可退回",
                  file=sys.stderr)
            return EXIT_VALIDATION
        previous = target.get("confirmed_by")
        target["state"] = "draft"
        target.pop("confirmed_by", None)
        fpath.write_text(json.dumps(findings, ensure_ascii=False, indent=2), encoding="utf-8")
        log(root, "revoke", finding_id=args.revoke, revoked_by=args.by,
            previous_confirmed_by=previous, reason=args.reason or "")
        print(f"{args.revoke} 已退回 draft（原确认人：{previous}，操作人：{args.by}）")
        return 0

    if args.reject:
        if not args.reason:
            print("E-INCOMPLETE --reject 必须带 --reason", file=sys.stderr)
            return EXIT_VALIDATION
        target = next((f for f in findings if f["id"] == args.reject), None)
        if not target:
            print(f"E-NOTFOUND {args.reject}", file=sys.stderr)
            return 4
        target["state"] = "rejected"
        target["reject_reason"] = args.reason
        fpath.write_text(json.dumps(findings, ensure_ascii=False, indent=2), encoding="utf-8")
        log(root, "finding_reject", level="WARN", code="HUMAN_REJECT",
            finding_id=args.reject, detail=args.reason)
        print(f"{args.reject} 已打回")
        return 0

    print("用法：--add / --confirm / --reject / --revoke 之一", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
