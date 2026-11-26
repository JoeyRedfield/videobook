#!/usr/bin/env python3
"""重渲染 output/ 下所有书，让它们带上当前 HTML 模板（上游同步后必做）。

发布脚本 publish.py 只复制生成物，不会重新渲染。上游改了模板/CSS/字体/图片格式后，
旧 book.html 会保持旧样式，必须在发布前用 post_process.py 重跑一遍。

用法（仓库根目录执行）：
    .venv/bin/python skills/upstream-sync/scripts/rerender_books.py --dry-run
    .venv/bin/python skills/upstream-sync/scripts/rerender_books.py
    .venv/bin/python skills/upstream-sync/scripts/rerender_books.py --only BV1g6sf67Edz

视频 URL 从已有 book.html 提取，取不到再读 book.md；不用重新抓视频。
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

VIDEO_URL_RE = re.compile(
    r"https://www\.bilibili\.com/video/BV[0-9A-Za-z]+"
    r"|https://www\.youtube\.com/watch\?v=[-\w]+"
    r"|https://youtu\.be/[-\w]+"
)
TEMPLATE_MARKER = "prefers-color-scheme"


def find_video_url(book_dir: Path) -> str | None:
    for name in ("book.html", "book.md"):
        path = book_dir / name
        if not path.exists():
            continue
        match = VIDEO_URL_RE.search(path.read_text(encoding="utf-8", errors="replace"))
        if match:
            return match.group(0)
    return None


def check_output(book_dir: Path) -> list[str]:
    """返回产物问题列表；空列表表示 OK。"""
    problems: list[str] = []
    html = book_dir / "book.html"
    if not html.exists():
        return ["book.html 不存在"]
    text = html.read_text(encoding="utf-8", errors="replace")
    if TEMPLATE_MARKER not in text:
        problems.append("book.html 缺少新模板标记 prefers-color-scheme")
    fonts = book_dir / "fonts"
    woff2 = list(fonts.glob("*.woff2")) if fonts.is_dir() else []
    if not woff2:
        problems.append("fonts/ 下没有 woff2 字体")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default=".", help="仓库根目录，默认当前目录")
    parser.add_argument("--only", action="append", default=[], help="只处理指定 video_id，可重复")
    parser.add_argument("--dry-run", action="store_true", help="只检查 URL 识别与产物现状，不重新渲染")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    post_process = root / "src" / "post_process.py"
    if not post_process.exists():
        print(f"[ERR] 找不到 {post_process}，请在仓库根目录运行", file=sys.stderr)
        return 2

    books = sorted(
        p for p in (root / "output").glob("*/") if (p / "book.html").exists() or (p / "book.md").exists()
    )
    if args.only:
        wanted = set(args.only)
        books = [b for b in books if b.name in wanted]
    if not books:
        print("[WARN] output/ 下没有可处理的书")
        return 0

    failures = 0
    skipped: list[str] = []
    for book in books:
        url = find_video_url(book)
        md = book / "book.md"
        if not url or not md.exists():
            skipped.append(f"{book.name}: {'缺 book.md' if not md.exists() else '识别不到视频 URL'}")
            continue

        before = check_output(book)
        if args.dry_run:
            status = "OK" if not before else "需重渲染：" + "；".join(before)
            print(f"[DRY] {book.name}: {url} -> {status}")
            continue

        print(f"[RUN] {book.name}: {url}")
        result = subprocess.run(
            [sys.executable, str(post_process), url, str(md)],
            cwd=root,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            failures += 1
            print(f"[FAIL] {book.name}: post_process 退出码 {result.returncode}")
            tail = (result.stderr or result.stdout).strip().splitlines()[-5:]
            for line in tail:
                print(f"       {line}")
            continue

        after = check_output(book)
        if after:
            failures += 1
            print(f"[FAIL] {book.name}: " + "；".join(after))
        else:
            print(f"[OK]   {book.name}")

    if args.dry_run:
        print(f"\n共 {len(books)} 本，跳过 {len(skipped)} 本")
    else:
        print(f"\n完成 {len(books) - len(skipped) - failures}/{len(books)} 本，失败 {failures} 本")
    for line in skipped:
        print(f"[SKIP] {line}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
