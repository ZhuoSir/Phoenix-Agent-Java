#!/usr/bin/env python3
"""pipeline.py —— 一条命令跑完：解析 → 核查 → 报告。

给人测试用：不想逐条命令敲时，用这个。
    python3 auditkit/pipeline.py --task T2 --dir "2.按照审计标准分析案例资料"
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY_EXE = sys.executable


def run(args: list[str]) -> int:
    print(f"\n$ {' '.join(args)}")
    return subprocess.call([PY_EXE, *args])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True)
    ap.add_argument("--dir", default="2.按照审计标准分析案例资料")
    ap.add_argument("--items", default="A3,A5,A7,A10,A15,B4,B5,C2")
    ap.add_argument("--report", default=None)
    args = ap.parse_args()

    if (code := run([str(ROOT / "parse.py"), "--task", args.task, "--dir", args.dir])) != 0:
        return code
    code = run([str(ROOT / "rule_check.py"), "--task", args.task, "--items", args.items])
    if code != 0:
        return code
    out = args.report or f"runs/{args.task}/report-v1.docx"
    return run([str(ROOT / "render.py"), "--task", args.task, "--out", out])


if __name__ == "__main__":
    raise SystemExit(main())
