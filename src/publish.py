"""将成品电子书发布到独立 orphan 分支 pages（目录名 = 视频标题）。

只发布 book.html / book.md / images/*（AVIF/WebP 为主，旧书会是 PNG）/ fonts/*；
不发布 transcript、srt、tagged 稿等中间物。全程使用 git plumbing + 临时 index/工作树，不切换分支、
不触碰 main 工作区与 output/ 目录。脚本只写本地 ref，推送由执行者显式完成。

用法:
    python publish.py <video_id> [<video_id> ...]
    python publish.py --all
"""
import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone, timedelta
from urllib.parse import quote

from image_export import IMG_EXTS as IMAGE_EXTS

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GD = os.path.join(BASE, ".git")
PAGES = "pages"
CORRECTED = "transcript.corrected.txt"
SITE_CONFIG = os.path.join(BASE, "site.json")


def run(args, env=None, cwd=BASE, check=True):
    e = os.environ.copy()
    if env:
        e.update(env)
    r = subprocess.run(["git"] + args, cwd=cwd, env=e,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r


def safe_folder(title, bvid):
    """标题 → 文件系统安全目录名：/ → ／，其余非法字符删除，空白折叠。"""
    name = (title or "").strip()
    name = name.replace("/", "／")
    name = re.sub(r'[\\:*?"<>|]', "", name)
    name = re.sub(r"\s+", " ", name).strip().strip(".")
    return name or bvid


def is_publishable_image(name):
    """images/ 里该发布的文件。.tmp.png 这类中间产物（编码中断的残留）不算：
    它以 .png 结尾，仅按扩展名过滤会被当成成品一起发出去。"""
    return name.lower().endswith(IMAGE_EXTS) and ".tmp." not in name


def _src_blob_map(src):
    """源目录三件套 -> blob sha（与 add 相同过滤标准）。"""
    rels = ["book.html", "book.md"]
    if os.path.isfile(os.path.join(src, CORRECTED)):
        rels.append(CORRECTED)
    img = os.path.join(src, "images")
    rels += ["images/" + f for f in sorted(os.listdir(img))
             if is_publishable_image(f)]
    fonts = os.path.join(src, "fonts")
    if os.path.isdir(fonts):
        rels += ["fonts/" + f for f in sorted(os.listdir(fonts))]
    out = {}
    for rel in rels:
        r = run(["hash-object", "--", os.path.join(src, *rel.split("/"))])
        out[rel] = r.stdout.strip()
    return out


def _pages_blob_map(folder, ref=PAGES):
    """pages 分支中某目录的 relpath -> blob sha；不存在返回 {}。"""
    if not folder:
        return {}
    r = run(["-c", "core.quotePath=false", "ls-tree", "-r", ref, "--", folder], check=False)
    if r.returncode != 0:
        return {}
    m = {}
    for line in r.stdout.splitlines():
        meta, _, path = line.partition("\t")
        m[path[len(folder) + 1:]] = meta.split()[2]
    return m


def pages_tip():
    ref = pages_source_ref()
    r = run(["rev-parse", "--verify", "--quiet", ref], check=False)
    return r.stdout.strip() if r.returncode == 0 else None

def pages_source_ref():
    """优先使用本地 pages；新 clone 则基于已抓取的 origin/pages。"""
    local = f"refs/heads/{PAGES}"
    remote = f"refs/remotes/origin/{PAGES}"
    if run(["show-ref", "--verify", "--quiet", local], check=False).returncode == 0:
        return local
    if run(["show-ref", "--verify", "--quiet", remote], check=False).returncode == 0:
        return remote
    return PAGES

def read_title(video_id):
    p = os.path.join(BASE, "output", video_id, "transcript.json")
    try:
        with open(p, encoding="utf-8") as f:
            t = json.load(f).get("title", "")
        return (t or "").strip()
    except (OSError, json.JSONDecodeError):
        return ""

def _seq(meta):
    m = re.search(r"\[(\d+)[-－]", meta.get("title", ""))
    return int(m.group(1)) if m else 10**9

def read_site_config():
    """读取个人站点配置；缺失或损坏时使用通用默认值。"""
    defaults = {
        "title": "我的知识书架",
        "description": "把视频、课程和笔记整理成可搜索、可持续阅读的知识库。",
        "footer": "由 VideoBook 流水线自动生成",
        "github_url": "",
    }
    try:
        with open(SITE_CONFIG, encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            defaults.update({k: str(v) for k, v in raw.items() if k in defaults})
    except (OSError, json.JSONDecodeError):
        pass
    return defaults


def build_index_html(manifest, site=None):
    """生成纯静态知识书架首页。"""
    site = site or read_site_config()
    rows = sorted(manifest.items(), key=lambda kv: (_seq(kv[1]), kv[1].get("updated", "")))
    cards = []
    for i, (vid, meta) in enumerate(rows):
        href = quote(meta["folder"]) + "/book.html"
        title = html.escape(meta.get("title") or vid)
        safe_vid = html.escape(vid)
        txt = (f'<a class="btn" href="{quote(meta["folder"])}/{CORRECTED}">字幕对照</a>'
               if meta.get("corrected") else "")
        cards.append(
            f'      <div class="card">\n'
            f'        <a class="stretch" href="{href}" aria-label="开始阅读"></a>\n'
            f'        <div class="badge b{i % 4}">{i + 1:02d}</div>\n'
            f'        <h2>{title}</h2>\n'
            f'        <p class="meta">{safe_vid} · 更新于 {html.escape(meta.get("updated", "")[:10])}</p>\n'
            f'        <div class="grow"></div>\n'
            f'        <div class="actions">{txt}<a class="btn read hb{i % 4}" href="{href}">开始阅读</a></div>\n'
            f'      </div>')
    body = "\n".join(cards) or '      <p class="empty">暂无成品</p>'
    site_title = html.escape(site["title"])
    site_description = html.escape(site["description"])
    site_footer = html.escape(site["footer"])
    github_url = site["github_url"].strip() or "https://github.com/Luke-Evan/videobook"
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{site_title}</title>
<style>
  :root {{
    color-scheme: light dark;
    --bg-page: #f6f7f9;
    --bg-card: #ffffff;
    --text-primary: #1f2328;
    --text-secondary: #57606a;
    --text-muted: #6e7781;
    --text-faint: #8b949e;
    --btn-bg: #f0f1f3;
    --btn-bg-hover: #e4e6ea;
    --btn-text: #1f2328;
    --shadow-card: 0 1px 2px rgba(15,23,42,.04), 0 8px 24px rgba(15,23,42,.06);
    --shadow-card-hover: 0 2px 4px rgba(15,23,42,.05), 0 14px 34px rgba(15,23,42,.10);
    --grad-0: linear-gradient(135deg,#dbeafe,#e0e7ff);
    --grad-1: linear-gradient(135deg,#ede9fe,#fce7f3);
    --grad-2: linear-gradient(135deg,#dcfce7,#dbeafe);
    --grad-3: linear-gradient(135deg,#fef3c7,#fce7f3);
    --fg-0: #1d4ed8; --fg-1: #6d28d9; --fg-2: #15803d; --fg-3: #b45309;
    --corner-bg: #151513;
    --corner-fg: #ffffff;
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      --bg-page: #0d1117;
      --bg-card: #161b22;
      --text-primary: #e6edf3;
      --text-secondary: #b1bac4;
      --text-muted: #8b949e;
      --text-faint: #6e7681;
      --btn-bg: #21262d;
      --btn-bg-hover: #30363d;
      --btn-text: #e6edf3;
      --shadow-card: 0 1px 2px rgba(0,0,0,.4), 0 8px 24px rgba(0,0,0,.45);
      --shadow-card-hover: 0 2px 4px rgba(0,0,0,.5), 0 14px 34px rgba(0,0,0,.6);
      --grad-0: linear-gradient(135deg,#1e3a8a,#172554);
      --grad-1: linear-gradient(135deg,#3b0764,#500724);
      --grad-2: linear-gradient(135deg,#14532d,#172554);
      --grad-3: linear-gradient(135deg,#451a03,#500724);
      --fg-0: #93c5fd; --fg-1: #c4b5fd; --fg-2: #86efac; --fg-3: #fcd34d;
      --corner-bg: #30363d;
      --corner-fg: #f0f6fc;
    }}
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    background: var(--bg-page); color: var(--text-primary);
    font-family: "Inter", "Noto Sans SC", system-ui, -apple-system, "Segoe UI", sans-serif;
    -webkit-font-smoothing: antialiased; line-height: 1.7;
  }}
  .wrap {{ max-width: 1080px; margin: 0 auto; padding: 64px 24px 48px; }}
  header h1 {{ font-size: 1.9em; font-weight: 700; letter-spacing: -0.02em; margin-bottom: 32px; }}
  header p {{ color: var(--text-secondary); margin: 6px 0 36px; font-size: .95em; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 22px; }}
  .card {{
    display: flex; flex-direction: column; gap: 10px;
    background: var(--bg-card); border-radius: 16px; padding: 24px 22px 18px;
    box-shadow: var(--shadow-card);
    text-decoration: none; color: inherit;
    transition: transform .18s ease, box-shadow .18s ease;
  }}
  .card:hover {{
    transform: translateY(-3px);
    box-shadow: var(--shadow-card-hover);
  }}
  .badge {{
    width: 44px; height: 44px; border-radius: 12px;
    display: flex; align-items: center; justify-content: center;
    font-weight: 700; font-size: .95em;
  }}
  .b0 {{ background: var(--grad-0); color: var(--fg-0); }}
  .b1 {{ background: var(--grad-1); color: var(--fg-1); }}
  .b2 {{ background: var(--grad-2); color: var(--fg-2); }}
  .b3 {{ background: var(--grad-3); color: var(--fg-3); }}
  .card h2 {{ font-size: 1.06em; font-weight: 600; line-height: 1.5; }}
  .meta {{ color: var(--text-muted); font-size: .82em; }}
  .grow {{ flex: 1; }}
  .card {{ position: relative; }}
  .stretch {{ position: absolute; inset: 0; z-index: 1; }}
  .actions {{ position: relative; z-index: 2; display: flex; justify-content: flex-end; align-items: center; gap: 14px; }}
  .txt:hover {{ text-decoration: underline; }}
  .btn {{
    display: inline-block; background: var(--btn-bg); color: var(--btn-text); border-radius: 10px;
    padding: 7px 14px; font-size: .82em; font-weight: 500; text-decoration: none;
  }}
  .btn:hover {{ background: var(--btn-bg-hover); }}
  .read.hb0:hover {{ background: var(--grad-0); }}
  .read.hb1:hover {{ background: var(--grad-1); }}
  .read.hb2:hover {{ background: var(--grad-2); }}
  .read.hb3:hover {{ background: var(--grad-3); }}
  .empty {{ color: var(--text-muted); }}
  footer {{ margin-top: 44px; color: var(--text-faint); font-size: .8em; text-align: center; }}
  .github-corner {{ position: absolute; top: 0; right: 0; fill: var(--corner-bg); color: var(--corner-fg); }}
  .github-corner:hover .octo-arm {{ animation: octocat-wave 560ms ease-in-out; }}
  @keyframes octocat-wave {{ 0%, 100% {{ transform: rotate(0); }} 20%, 60% {{ transform: rotate(-25deg); }} 40%, 80% {{ transform: rotate(10deg); }} }}
  @media (max-width: 500px) {{ .github-corner:hover .octo-arm {{ animation: none; }} .github-corner .octo-arm {{ animation: octocat-wave 560ms ease-in-out; }} }}
</style>
</head>
<body>
  <a href="{html.escape(github_url, quote=True)}" target="_blank" rel="noopener" class="github-corner" aria-label="打开项目仓库"><svg width="80" height="80" viewBox="0 0 250 250" style="fill:var(--corner-bg); color:var(--corner-fg); position: absolute; top: 0; border: 0; right: 0; z-index: 5;" aria-hidden="true"><path d="M0,0 L115,115 L130,115 L142,142 L250,250 L250,0 Z"/><path d="M128.3,109.0 C113.8,99.7 119.0,89.6 119.0,89.6 C122.0,82.7 120.5,78.6 120.5,78.6 C119.2,72.0 123.4,76.3 123.4,76.3 C127.3,80.9 125.5,87.3 125.5,87.3 C122.9,97.6 130.6,101.9 134.4,103.2" fill="currentColor" style="transform-origin: 130px 106px;" class="octo-arm"/><path d="M115.0,115.0 C114.9,115.1 118.7,116.5 119.8,115.4 L133.7,101.6 C136.9,99.2 139.9,98.4 142.2,98.6 C133.8,88.0 127.5,74.4 143.8,58.0 C148.5,53.4 154.0,51.2 159.7,51.0 C160.3,49.4 163.2,43.6 171.4,40.1 C171.4,40.1 176.1,42.5 178.8,56.2 C183.1,58.6 187.2,61.8 190.9,65.4 C194.5,69.0 197.7,73.2 200.1,77.6 C213.8,80.2 216.3,84.9 216.3,84.9 C212.7,93.1 206.9,96.0 205.4,96.6 C205.1,102.4 203.0,107.8 198.3,112.5 C181.9,128.9 168.3,122.5 157.7,114.1 C157.9,116.9 156.7,120.9 152.7,124.9 L141.0,136.5 C139.8,137.7 141.6,141.9 141.8,141.8 Z" fill="currentColor" class="octo-body"/></svg></a>
  <div class="wrap">
    <header>
      <h1>{site_title}</h1>
      <p>{site_description}</p>
    </header>
    <div class="grid">
{body}
    </div>
    <footer>{site_footer}</footer>
  </div>
</body>
</html>
"""

def main():
    ap = argparse.ArgumentParser(description="发布成品电子书到 pages 分支")
    ap.add_argument("video_id", nargs="*", help="要发布的视频 ID（output/ 下的目录名）")
    ap.add_argument("--all", action="store_true", help="发布 output/ 下所有含 book.html 的视频")
    args = ap.parse_args()

    if args.all:
        out = os.path.join(BASE, "output")
        ids = [d for d in sorted(os.listdir(out))
               if os.path.isfile(os.path.join(out, d, "book.html"))]
    else:
        ids = args.video_id
    if not ids:
        sys.exit("没有可发布的视频：请提供 video_id 或使用 --all")

    for vid in ids:
        if not os.path.isfile(os.path.join(BASE, "output", vid, "book.html")):
            sys.exit(f"output/{vid}/book.html 不存在，先完成渲染步骤")

    source_ref = pages_source_ref()
    tip = pages_tip()
    tmp = tempfile.mkdtemp(prefix="videobook_publish_")
    env = {"GIT_INDEX_FILE": tmp + ".index"}  # 索引文件必须在工作树之外，否则会被 add 进提交
    g = lambda *a, **k: run(list(a), env=env, **k)

    try:
        # 1) 临时 index 装载旧 pages 树（若有），并物化到临时工作树
        if tip:
            g("--git-dir", GD, "--work-tree", tmp, "read-tree", source_ref)
            g("--git-dir", GD, "--work-tree", tmp, "checkout-index", "-a", check=False)
        else:
            g("--git-dir", GD, "--work-tree", tmp, "read-tree", "--empty")
        # 清理历史误提交进树的索引残留文件
        for stray in ("index", "index.lock"):
            p = os.path.join(tmp, stray)
            if os.path.isfile(p):
                os.remove(p)

        # 2) 读旧 manifest
        manifest = {}
        if tip:
            r = run(["show", f"{source_ref}:manifest.json"], check=False)
            if r.returncode == 0:
                try:
                    manifest = json.loads(r.stdout)
                except json.JSONDecodeError:
                    manifest = {}

        now = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")

        # 3) 规划目录名、处理改名与冲突
        for vid in ids:
            title = read_title(vid)
            folder = safe_folder(title, vid)
            others = {k: v.get("folder") for k, v in manifest.items() if k != vid}
            if folder in others.values():
                folder = f"{folder} ({vid})"
            old = manifest.get(vid, {}).get("folder")
            src = os.path.join(BASE, "output", vid)
            dst = os.path.join(tmp, folder)

            # 4) 内容未变且目录未改名：保持原发布（含原 updated），保证幂等
            if old == folder and _pages_blob_map(old, source_ref) == _src_blob_map(src):
                manifest[vid] = {"folder": folder, "title": title,
                                 "updated": manifest[vid].get("updated", now),
                                 "corrected": os.path.isfile(os.path.join(src, CORRECTED))}
                print(f">> {vid}: 内容无变化，保持原发布")
                continue

            if old and old != folder:
                shutil.rmtree(os.path.join(tmp, old), ignore_errors=True)
                print(f">> {vid}: 目录改名 {old} -> {folder}")
            manifest[vid] = {"folder": folder, "title": title, "updated": now,
                             "corrected": os.path.isfile(os.path.join(src, CORRECTED))}

            # 5) 复制三件套到临时工作树
            shutil.rmtree(dst, ignore_errors=True)
            os.makedirs(os.path.join(dst, "images"))
            shutil.copyfile(os.path.join(src, "book.html"), os.path.join(dst, "book.html"))
            shutil.copyfile(os.path.join(src, "book.md"), os.path.join(dst, "book.md"))
            if os.path.isfile(os.path.join(src, CORRECTED)):
                shutil.copyfile(os.path.join(src, CORRECTED), os.path.join(dst, CORRECTED))
            n = 0
            for fn in sorted(os.listdir(os.path.join(src, "images"))):
                if is_publishable_image(fn):
                    shutil.copyfile(os.path.join(src, "images", fn),
                                    os.path.join(dst, "images", fn))
                    n += 1
            fonts_src = os.path.join(src, "fonts")
            if os.path.isdir(fonts_src):
                os.makedirs(os.path.join(dst, "fonts"), exist_ok=True)
                for fn in sorted(os.listdir(fonts_src)):
                    shutil.copyfile(os.path.join(fonts_src, fn),
                                    os.path.join(dst, "fonts", fn))
            print(f">> {vid}: {n} 张截图 + 字体 -> {folder}/")

        # 5) 写 manifest 与落地页
        with open(os.path.join(tmp, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        with open(os.path.join(tmp, "index.html"), "w", encoding="utf-8") as f:
            f.write(build_index_html(manifest))

        # 6) 收拢为新树；树未变则跳过提交
        g("-C", tmp, "--git-dir", GD, "--work-tree", tmp, "add", "-A")
        tree = g("--git-dir", GD, "--work-tree", tmp, "write-tree").stdout.strip()
        if tip:
            old_tree = run(["rev-parse", f"{source_ref}^{{tree}}"]).stdout.strip()
            if tree == old_tree:
                print(">> 内容无变化，跳过提交")
                return
        parent = ["-p", tip] if tip else []
        commit = run(["commit-tree", tree] + parent +
                     ["-m", f"publish: {', '.join(ids)}"]).stdout.strip()
        run(["update-ref", f"refs/heads/{PAGES}", commit])
        print(f">> pages 分支已更新: {commit[:8]}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            os.remove(tmp + ".index")
        except OSError:
            pass

    print(f"\n完成。推送请执行: git push origin {PAGES}")


if __name__ == "__main__":
    main()







