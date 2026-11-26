---
name: upstream-sync
description: 把个人 fork 同步到上游项目并重新发布 GitHub Pages 静态站点：fetch upstream、合并 main、解决冲突与“合并后才暴露的下游不一致”、跑测试、推送、用模板重渲染成品书、发布 pages、线上核验。当用户说「同步上游」「拉一下 upstream」「更新到最新版」「合并 upstream 后重新发布」「站点还是旧样式/旧图片」「发布 pages」时使用；fork 仓库合并上游后静态产物没有自动更新、或合并冲突需要判断保留哪一侧时也适用。不要用它替代普通的单次 git commit/push，也不要把 upstream/pages 直接合进个人 pages。
metadata:
  short-description: 同步上游并重建/发布静态站点
---

# 同步上游并重新发布站点

适用场景：仓库是某个开源项目的个人 fork，日常在 `main` 上维护自己的增量（本仓库：`skills/`、个人文档、局部修正），
上游 `upstream/main` 持续演进；需要把上游改动合进 `main`，再据此**重新生成**静态站点（`pages` 分支）并上线。

视频电子书项目的具体命令在 `skills/videobook/references/publish.md`；本 skill 负责“同步 → 验证 → 重渲染 → 发布 → 核验”这条链路本身，
换一个 fork 仓库时把具体的构建命令替换掉即可，步骤与坑位不变。

## 0. 先看清这次同步要面对什么

不要上来就 merge。先建立三件事：差多少、改了哪些区域、冲突可能落在哪。

```bash
git fetch upstream --prune
git switch main
git status --short                 # 工作区必须干净；有未完成 merge 时先确认 MERGE_HEAD 是哪次
git log --oneline main..upstream/main
git diff --stat main...upstream/main
git merge-tree "$(git merge-base main upstream/main)" main upstream/main | grep -c '^<<<<<<<'
# 上面若几乎没输出：说明已同步过，直接跳到第 3 步确认下游一致性与发布状态即可
```

- 有未完成的 merge（`git status` 显示 `All conflicts fixed but you are still merging` 或 `MERGE_HEAD` 存在）时，
  先确认上一轮停在哪：冲突是否已解决、`git diff --check` 是否干净、测试是否跑过，再决定继续还是 `git merge --abort` 重来。
- `git merge-tree` 报的冲突数只是预估；真正要判断的是“这块上游改了、我们本地也改过”的语义冲突。

## 1. 合并与冲突取舍

```bash
git merge upstream/main
```

取舍原则，按优先级：

1. **上游的功能实现取上游**：上游改过的代码、配置、依赖声明，默认整块接受，不要为了“保持自己写法”而回退。
2. **fork 的增量要守住**：本地独有的文件（上游仓库根本没有的目录，例如本仓库的 `skills/videobook/`）合并不冲突，
   但**可能被合并后的语义变化打破**，见第 3 步。本地特有的增强（可配置项、隐私边界、匿名化说明）在冲突处保留。
3. **冲突文件逐个读双方意图**，先看 `git log -1 --stat upstream/main` 与上游该文件的改动说明（commit message 常解释了为什么改），
   再决定取哪边或合并两侧用例/断言。双方测试都覆盖不同行为时，保留双方用例比删掉一侧更安全。
4. 解决后必须确认没有残留标记：`git grep -nE '^(<<<<<<<|>>>>>>>|=======)$'`，并跑 `git diff --check`
   （注意：上游 vendor 的许可文本常有行尾空格，别去“修复”上游文件，只保证自己写的内容干净）。

## 2. 提交合并

- 合并提交信息写清：取了上游什么能力、冲突怎么取舍（为什么）、下游做了哪些修正。下一次同步的人靠它判断。
- 提交前：`git diff --cached --stat` 里不该出现被忽略的本机文件（`local-notes/`、`output/`、`.venv/`、cookies 等）。

## 3. 合并后才暴露的“下游不一致”（最容易被漏掉的一步）

上游重构不会自动修 fork 独有的文件。用上游的 diff 当清单，逐个反查本地是否硬编码了旧假设：

```bash
git diff --stat main...upstream/main | tail -40        # 看改了哪些区域：依赖、配置、产物格式、模板
git grep -n 'requirements\.txt\|\.png\b\|旧函数名\|旧字段名' -- ':!output' ':!.venv'
```

典型的连锁反应（都真实发生过）：

- **依赖声明换了文件/版本**（`requirements.txt` → `pyproject.toml` + `uv.lock`）：README、SKILL、CI、文档里所有安装命令要一起改，
  并且确认旧文件确实已删、`git grep requirements.txt` 无残留。
- **产物图片格式变了**（PNG → AVIF，带 WebP 降级）：所有拼 `shot_*.png` 路径的脚本、正则、文档、占位符匹配都要改成
  扩展名无关（优先查 `*.avif` → `*.webp` → `*.png`），否则旧书仍能跑、新书全部误报缺图。
- **模板/CSS 改了**：成品 HTML 只有在重渲染后才会带上新样式，见第 6 步。
- **字段/函数改名**：本地脚本调用上游 API 的地方要跟着改，别只改调用点、漏掉测试夹具。

改完后至少做一次“单测式”验证：把新格式的样本（例如 avif 占位符）喂给解析函数，确认解析到真实文件。

## 4. 跑测试

```bash
.venv/bin/python -m pytest -q            # Windows: .venv/Scripts/python.exe -m pytest -q
```

- `uv run ...` 每次都会先同步环境，网络差时会卡在下载大 wheel（playwright driver、onnxruntime 等），一卡几十分钟。
  依赖已经装好时直接用 venv 的解释器验证；`uv sync` 单独放后台跑，别让它阻塞判定。
- 如果 `uv sync` 没跑完，venv 里的版本可能和 lock 不一致（例如 `av` 仍高于 `pyproject` 上限）。测试与发布能过就先继续，
  但在总结里明确写出“环境待对齐”，不要让下一个人以为 lock 已经生效。

## 5. 推送 main（分叉处理）

```bash
git push origin main
```

被拒且提示 non-fast-forward，说明**另一台机器/另一个 clone 也做过同步**。处理方式是合并而不是强推：

```bash
git fetch origin
git merge origin/main        # 双方改动通常是同一批上游变更的子集，一般自动合并
git push origin main
```

`main` 通常有分支保护（禁止强推/删除）。真需要改写历史时先临时停用规则，改完立刻恢复。

## 6. 重新生成成品（模板变化时必做）

**发布脚本只复制生成物，不会重新渲染。** 上游改了 HTML 模板、CSS、字体或图片导出逻辑后，旧书会保持旧样式。
所以发布前把每本书用当前的 `post_process.py` 重跑一遍（视频 URL 从已有 `book.html` 里提取即可，不必重新抓视频）：

```bash
.venv/bin/python skills/upstream-sync/scripts/rerender_books.py --dry-run   # 先看要处理哪些书、URL 是否都识别到
.venv/bin/python skills/upstream-sync/scripts/rerender_books.py
```

脚本对 `output/*/book.html` 逐本提取视频 URL（B 站 / YouTube），调用 `src/post_process.py <url> output/<id>/book.md`，
然后校验产物：HTML 里出现新模板标记（`prefers-color-scheme`）、`fonts/` 下有字体文件。失败会非零退出并列出原因。
识别不到 URL 的书会跳过并提示——这类书要么手工补 URL，要么确认它确实是废弃产物。

`output/` 未被 git 跟踪，没法用 `git diff` 对比。抽查一本时先把旧产物留底：
`cp output/<id>/book.html /tmp/old.html`，重渲染后 `diff /tmp/old.html output/<id>/book.html`。
差异应集中在 `<style>` 与新引入的资源（字体、变量），正文、卡片、图注不应变化。若正文变了，
说明模板或渲染路径换得太狠，先停下来查原因，不要直接发布。

## 7. 发布 pages

```bash
.venv/bin/python src/publish.py --all
git push origin pages
```

- `pages` 是从当前 `main` + 本地 `output/` **重新生成**的孤儿分支，**不要**把 `upstream/pages` 合进来，
  也不要把 `pages` 合回 `main`。
- `publish.py` 用临时索引/工作树提交，不会改动 main 的工作区与 `output/`；发布后 `git status` 应当仍然干净。

## 8. 线上核验（推送成功 ≠ 发布成功）

Pages 重新部署要 1–3 分钟。等部署完成再核验，否则你看到的是旧文件：

```bash
curl -s https://<owner>.github.io/<repo>/manifest.json | head -5     # 时间戳应变新
curl -sI https://<owner>.github.io/<repo>/<某本书>/book.html | head -1
```

抽查三件事就够暴露绝大多数问题：

1. 新模板标记是否上线（`curl -s .../book.html | grep -c prefers-color-scheme`，或落地页的 CSS）。
2. 新引入的自托管资源是否 200（字体、新格式图片，例如 `fonts/*.woff2`、`images/*.avif`）。
3. 用真实浏览器跑一次页面 QA，别只看 HTTP 200：
   `skills/videobook/scripts/verify_page.py`（先复制到 `/tmp` 再跑，它会把 `qa-*.png`、`qa-report.json` 写进被检查目录，
   直接跑会污染仓库；`output/` 被忽略则无妨）。暗色模式要单独截一张：`color_scheme="dark"`，
   且 Playwright 直接 `launch()` 可能提示未安装浏览器，用 `channel="chrome"` 走本机 Chrome。

## 常见坑速查

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| 新书图片全部“缺失” | 脚本/正则写死 `.png`，新书是 `.avif`/`.webp` | 改成按 stem + 扩展名列表解析 |
| 线上仍是旧样式/旧主题 | 只推了 pages，没重渲染 | 第 6 步重跑 `post_process.py` 再发布 |
| `git push origin main` 被拒 | 另一个 clone 已同步 | `git fetch origin && git merge origin/main` |
| `uv run` 卡住几十分钟 | 首次/重装要下大 wheel | 用 venv 解释器验证，`uv sync` 放后台 |
| `git diff --check` 报上游文件行尾空格 | 上游 vendor 文本本身如此 | 不动上游文件，只清自己写的行 |
| 发布后 `git status` 脏 | 把 `output/` 或本机笔记显式加进了索引 | 撤出索引，确认被 `.gitignore` 覆盖 |
