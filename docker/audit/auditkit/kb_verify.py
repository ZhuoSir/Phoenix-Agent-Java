#!/usr/bin/env python3
"""kb_verify.py —— 条款库检索回归（T-02 验收用）。

为什么单独一个脚本：入库是"写"，回归是"读"，混在一起失败时分不清是没灌进去
还是检索不准。这里只做读，且把每条查询的命中证据打出来。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ledger import log
from paths import task_dir

# 10 条固定查询：(查询, 期望在返回里出现的原文片段, 期望条款)
QUERIES = [
    # 法规原文混用中/阿拉伯数字（"5日" vs "十五日"），断言只用不含数字的特征串
    ("招标文件发售期不得少于几日", "发售期不得少于", "实施条例 §十六"),
    ("评标委员会成员人数和专家比例要求", "五人以上单数", "招标投标法 §三十七"),
    ("中标候选人公示几天", "公示期不得少于", "实施条例 §五十四"),
    ("通过资格预审的申请人不足三个怎么办", "通过资格预审的申请人少于", "实施条例 §十九"),
    ("招标文件澄清或修改应提前多少天通知", "澄清或者修改", "招标投标法 §二十三"),
    ("不得以不合理条件限制排斥潜在投标人", "排斥潜在投标人", "招标投标法 §十八"),
    ("投标保证金最高多少", "投标保证金不得超过", "实施条例 §二十六"),
    ("中标通知书有什么法律效力", "中标通知书对招标人和中标人", "招标投标法 §四十五"),
    ("中标后多少日内订立合同", "三十日", "招标投标法 §四十六条"),
    ("评定分离项目怎么确定中标人", "评定分离", "评定分离办法"),
]


def main() -> int:
    ap = argparse.ArgumentParser(description="法规检索回归")
    ap.add_argument("--task", default="T2")
    ap.add_argument("--kb", required=True)
    ap.add_argument("--octop-src", required=True, help="Octop 源码路径（复用其检索实现）")
    ap.add_argument("--octop-home", required=True, help="Octop 数据目录（含 octop.db）")
    ap.add_argument("--threshold", type=float, default=0.8)
    args = ap.parse_args()

    sys.path.insert(0, args.octop_src)
    from octop.cli.support.db import open_cli_services          # noqa: E402
    from octop.infra.knowledge.retrieve import _retrieve_context_sync  # noqa: E402

    task_root = task_dir(args.task)
    home = Path(args.octop_home).resolve()
    hits, rows = 0, []

    with open_cli_services(home) as svc:
        for query, expect, clause in QUERIES:
            ctx = _retrieve_context_sync(
                svc, user_id=1, is_admin=True, query=query,
                knowledge_base_ids=[args.kb], k=4, char_budget=4000,
                locale="zh", visible_bases=None)
            ok = expect in (ctx or "")
            hits += 1 if ok else 0
            rows.append({"query": query, "expect": expect, "clause": clause, "hit": ok})
            print(f"{'✅' if ok else '❌'} {query} → 期望 {clause}")

    rate = hits / len(QUERIES)
    log(task_root, "kb_regress", kb_id=args.kb, total=len(QUERIES), hits=hits, hit_rate=round(rate, 3))
    (task_root / "kb_regress.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n命中 {hits}/{len(QUERIES)} = {rate:.0%}（阈值 {args.threshold:.0%}）")
    return 0 if rate >= args.threshold else 5


if __name__ == "__main__":
    raise SystemExit(main())
