#!/usr/bin/env python3
"""parse.py —— 资料登记与解析：PDF → 页文本 + 行坐标，纯图页走本地 OCR。

为什么要 bbox 而不只是文本：证据链要求"文件 + 页 + 位置"，没有坐标就只能给页码，
人审时还得自己在页里找那句话。

为什么要缓存：41 份资料重复跑时，OCR 与版式解析是最贵的两段；按 sha256 命中缓存，
保证"同一份文件解析结果稳定"，也让重跑只处理变化的部分。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pymupdf as fitz  # 新版包名；fitz 别名已废弃

from ledger import log, now_iso
from paths import PathDenied, resolve_under_base, task_dir

PDF_SUFFIXES = {".pdf"}
# 页面文本少于这个字数就当"没有文本层"，转 OCR
MIN_TEXT_CHARS = 10
# 行平均长度低于此值时告警：说明版式解析退化成"一行一字"（实测坑）
MIN_AVG_LINE_CHARS = 5
IMAGE_DPI = 150

_ocr_engine = None


def _ocr():
    """RapidOCR 首次加载要几秒，进程内复用。"""
    global _ocr_engine
    if _ocr_engine is None:
        from rapidocr import RapidOCR
        _ocr_engine = RapidOCR()
    return _ocr_engine


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def doc_id_of(rel: str) -> str:
    return hashlib.sha1(rel.encode("utf-8")).hexdigest()[:12]


def extract_lines(page: fitz.Page) -> list[dict]:
    """按 pymupdf 的 block→line 结构取行文本与 bbox（页坐标系）。"""
    out: list[dict] = []
    for block in page.get_text("dict").get("blocks", []):
        if block.get("type") != 0:      # 0=文本块，1=图片块
            continue
        for line in block.get("lines", []):
            text = "".join(span.get("text", "") for span in line.get("spans", []))
            text = text.strip()
            if not text:
                continue
            x0, y0, x1, y1 = line.get("bbox", (0, 0, 0, 0))
            out.append({"text": text, "bbox": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)]})
    return out


def ocr_page(page: fitz.Page, tmp_dir: Path) -> tuple[str, list[dict]]:
    """整页渲染后 OCR，把像素坐标按比例映射回页面坐标。"""
    pix = page.get_pixmap(dpi=IMAGE_DPI)
    tmp = tmp_dir / f"p{page.number}.png"
    pix.save(str(tmp))
    try:
        res = _ocr()(str(tmp))
    finally:
        tmp.unlink(missing_ok=True)

    txts = list(getattr(res, "txts", ()) or ())
    boxes = getattr(res, "boxes", None)
    sx = page.rect.width / pix.width if pix.width else 1.0
    sy = page.rect.height / pix.height if pix.height else 1.0

    lines: list[dict] = []
    for i, text in enumerate(txts):
        text = str(text).strip()
        if not text:
            continue
        bbox = [0.0, 0.0, 0.0, 0.0]
        if boxes is not None and i < len(boxes):
            pts = boxes[i]
            xs = [float(p[0]) for p in pts]
            ys = [float(p[1]) for p in pts]
            bbox = [round(min(xs) * sx, 2), round(min(ys) * sy, 2),
                    round(max(xs) * sx, 2), round(max(ys) * sy, 2)]
        lines.append({"text": text, "bbox": bbox})
    return "\n".join(l["text"] for l in lines), lines


def parse_pdf(path: Path, task_root: Path, doc_id: str) -> list[dict]:
    pages: list[dict] = []
    tmp_dir = task_root / "_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    with fitz.open(str(path)) as doc:
        for page in doc:
            lines = extract_lines(page)
            text = "\n".join(l["text"] for l in lines)
            source = "text"
            if len(text.strip()) < MIN_TEXT_CHARS:
                text, lines = ocr_page(page, tmp_dir)
                source = "ocr"
            pages.append({
                "doc_id": doc_id,
                "page": page.number + 1,
                "text": text,
                "lines": lines,
                "source": source,
            })
    return pages


def expand_zip(zip_path: Path, dest: Path) -> list[Path]:
    """解压到任务目录内，挡住 `../` 之类的路径穿越。"""
    out: list[Path] = []
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename
            # Windows 打的 zip 文件名是 GBK 且未置 UTF-8 标志位，zipfile 会按 cp437 解成乱码。
            # 证据链里要引用文件名，乱码等于引用不可读，必须在入口修掉。
            if not (info.flag_bits & 0x800):
                try:
                    name = name.encode("cp437").decode("gbk")
                except (UnicodeEncodeError, UnicodeDecodeError):
                    pass
            name = Path(name).name                   # 只取文件名，丢弃目录结构
            if not name or name.startswith("."):
                continue
            target = (dest / name).resolve()
            if dest.resolve() not in target.parents:
                continue
            with zf.open(info) as src, target.open("wb") as dst:
                dst.write(src.read())
            out.append(target)
    return out


def collect_files(root: Path, task_root: Path) -> tuple[list[tuple[Path, str | None]], list[str], dict]:
    """返回 [(可解析文件, 来源zip 或 None)]、告警、来源统计。

    来源统计与可解析清单分开：41 份来源文件（38 PDF + 3 ZIP）展开后是 53 份可解析件，
    报告里要的是「41 份来源、其中 3 个包展开出 15 份」——混成一个数字就说不清了。
    """
    found: list[tuple[Path, str | None]] = []
    warnings: list[str] = []
    stats = {"source_files": 0, "source_pdfs": 0, "source_zips": 0, "expanded": 0}
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.name.startswith("."):
            continue
        stats["source_files"] += 1
        if p.suffix.lower() == ".zip":
            stats["source_zips"] += 1
            try:
                inner = expand_zip(p, task_root / "_unzipped" / p.stem)
                stats["expanded"] += len(inner)
                found.extend((f, p.name) for f in inner)
            except zipfile.BadZipFile:
                warnings.append(f"{p.name}：压缩包损坏，已跳过")
        else:
            if p.suffix.lower() in PDF_SUFFIXES:
                stats["source_pdfs"] += 1
            found.append((p, None))
    return found, warnings, stats


def main() -> int:
    ap = argparse.ArgumentParser(description="资料登记与解析")
    ap.add_argument("--task", required=True)
    ap.add_argument("--dir", required=True, help="资料目录（须在白名单内）")
    ap.add_argument("--force", action="store_true", help="忽略缓存重解析")
    args = ap.parse_args()

    try:
        root = resolve_under_base(args.dir)
    except PathDenied as exc:
        # 越界也要留痕：留痕断了比拒了更糟（T-01 日志断言要求 path_denied）
        try:
            log(task_dir(args.task), "path_denied", level="WARN",
                script="parse.py", path=str(args.dir))
        except PathDenied:
            pass          # 连任务号都非法时，无处可记，只拒
        print(f"E-PATH {exc}", file=sys.stderr)
        return 2
    if not root.is_dir():
        print(f"E-DIR 目录不存在：{root}", file=sys.stderr)
        return 3

    task_root = task_dir(args.task)
    t0 = time.time()

    files, warnings, stats = collect_files(root, task_root)
    if not files:
        print("E-EMPTY 目录下没有可用文件", file=sys.stderr)
        return 3

    log(task_root, "task_create", task_id=args.task,
        corpus_root=str(root), source_files=stats["source_files"],
        doc_count=len(files))

    cache_dir = task_root / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    docs: list[dict] = []
    project_name: str | None = None
    ocr_pages = 0
    text_docs = 0
    pages_fh = (task_root / "pages.jsonl").open("w", encoding="utf-8")

    try:
        for path, from_zip in files:
            rel = path.name if from_zip else str(path.relative_to(root))
            doc_id = doc_id_of(rel)
            digest = sha256_of(path)
            entry = {
                "doc_id": doc_id,
                "path": rel,
                "suffix": path.suffix.lower(),
                "bytes": path.stat().st_size,
                "sha256": digest,
                "from_zip": from_zip,
                "pages": 0,
                "has_text_layer": None,
                "ocr_pages": 0,
            }

            if path.suffix.lower() in PDF_SUFFIXES:
                cache_file = cache_dir / f"{doc_id}-{digest[:8]}.json"
                if cache_file.exists() and not args.force:
                    pages = json.loads(cache_file.read_text(encoding="utf-8"))
                    entry["cached"] = True
                else:
                    pages = parse_pdf(path, task_root, doc_id)
                    cache_file.write_text(json.dumps(pages, ensure_ascii=False), encoding="utf-8")

                entry["pages"] = len(pages)
                entry["ocr_pages"] = sum(1 for p in pages if p["source"] == "ocr")
                entry["has_text_layer"] = entry["ocr_pages"] < len(pages)
                ocr_pages += entry["ocr_pages"]
                if entry["has_text_layer"]:
                    text_docs += 1

                for p in pages:
                    pages_fh.write(json.dumps(p, ensure_ascii=False) + "\n")

                # 取项目名：公告首段形如「XX项目 施工招标 资格预审公告」
                if project_name is None:
                    for _pg in pages:
                        _t = _pg["text"]
                        m = (re.search(r"([\u4e00-\u9fa5A-Za-z0-9（）()·]{4,30}?项目)\s*施工招标", _t)
                             or re.search(r"工程名称[:：]\s*([\u4e00-\u9fa5A-Za-z0-9（）()·]{4,30})", _t))
                        if m:
                            project_name = m.group(1).strip()
                            break

                # 版式自检：文本层页的行平均长度过短，说明解析退化成"一行一字"
                text_lines = [l for p in pages if p["source"] == "text" for l in p["lines"]]
                if text_lines:
                    avg = sum(len(l["text"]) for l in text_lines) / len(text_lines)
                    if avg < MIN_AVG_LINE_CHARS:
                        entry["warn"] = f"平均行长 {avg:.1f} 字符，疑似版式异常"
                        log(task_root, "parse_warn", level="WARN",
                            doc=rel, page="all", reason=entry["warn"])
                        warnings.append(f"{rel}：{entry['warn']}")
            docs.append(entry)
    finally:
        pages_fh.close()

    meta = {
        "task_id": args.task,
        "source_summary": stats,
        "project": {"name": project_name or root.name},
        "corpus_root": str(root),
        "created_at": now_iso(),
        "docs": docs,
        "executed_items": [],
    }
    (task_root / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    elapsed = int((time.time() - t0) * 1000)
    pdfs = sum(1 for d in docs if d["suffix"] in PDF_SUFFIXES)
    log(task_root, "parse_done", docs=len(docs), pdfs=pdfs,
        ocr_pages=ocr_pages, elapsed_ms=elapsed)

    print(f"登记 {stats['source_files']} 份来源（PDF {stats['source_pdfs']} / ZIP {stats['source_zips']}），"
          f"包内展开 {stats['expanded']} 份 → 共 {len(docs)} 份可解析；"
          f"{text_docs} 份有文本层，OCR {ocr_pages} 页，耗时 {elapsed / 1000:.1f}s")
    if warnings:
        print(f"WARN {len(warnings)} 条：")
        for w in warnings[:5]:
            print(f"  - {w}")
    print(f"产物：{task_root}/meta.json、pages.jsonl")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
