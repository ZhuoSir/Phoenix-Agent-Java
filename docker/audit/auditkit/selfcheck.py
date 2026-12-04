#!/usr/bin/env python3
"""selfcheck.py —— 一键自检：跑 8 项核查，逐条比对预期，生成报告。

用法：
    python3 auditkit/selfcheck.py --task DEMO
    python3 auditkit/selfcheck.py --task DEMO --out 测试样例/核查报告_样例.docx

退出码：0 全部符合预期；1 有偏差（逐条打印差异）。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJ = ROOT.parent
PAGE_DIR = PROJ / "2.按照审计标准分析案例资料"

# 预期判定：确定性项写死，模型项给允许集合（C2 依赖模型，会有波动）
EXPECT = {
    "A3": {"pass"},
    "A5": {"pass"},
    "A7": {"pass"},
    "A10": {"undecidable"},          # 案卷缺评标报告日期
    "A15": {"pass"},
    "B4": {"pass"},                  # 06-6 重号只作线索，不影响判定
    "B5": {"undecidable"},           # 1 家平均分口径存疑
    "C2": {"gap", "undecidable"},    # 模型项：允许"有线索"或"模型不可用"
}


def run(args: list[str]) -> int:
    return subprocess.call([sys.executable, *args])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", default="DEMO")
    ap.add_argument("--out", default=None)
    ap.add_argument("--skip-parse", action="store_true")
    args = ap.parse_args()

    out = Path(args.out) if args.out else PROJ / "runs" / args.task / "report-v1.docx"
    task_root = PROJ / "runs" / args.task

    if not args.skip_parse and not (task_root / "meta.json").exists():
        print("① 解析资料 …")
        if run([str(ROOT / "parse.py"), "--task", args.task, "--dir", str(PAGE_DIR)]) != 0:
            return 1

    print("② 跑 8 项核查 …")
    items = ",".join(EXPECT)
    if run([str(ROOT / "rule_check.py"), "--task", args.task, "--items", items]) != 0:
        print("核查执行失败", file=sys.stderr)
        return 1

    print("③ 生成报告 …")
    if run([str(ROOT / "render.py"), "--task", args.task, "--out", str(out)]) != 0:
        return 1

    verdicts = json.loads((task_root / "rule_results.json").read_text(encoding="utf-8"))
    print("\n④ 逐条比对预期")
    print(f"{'项':<5}{'实际':<14}{'预期':<26}结果")
    bad = 0
    for item, allowed in EXPECT.items():
        got = (verdicts.get(item) or {}).get("verdict", "缺失")
        ok = got in allowed
        bad += 0 if ok else 1
        print(f"{item:<5}{got:<14}{'/'.join(sorted(allowed)):<26}{'✅' if ok else '❌'}")

    print(f"\n报告：{out}")
    print(f"留痕：{task_root / 'audit.jsonl'}")
    print(f"结论：{'全部符合预期' if not bad else f'{bad} 项与预期不符'}")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
