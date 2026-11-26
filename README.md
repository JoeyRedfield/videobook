# VideoBook Agent

[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

给一段 YouTube 或 Bilibili 的视频链接，AI 助手会整理内容逻辑、把演示操作的时间锚点转成内嵌视频卡片与高画质截图，产出一本可在线阅读的技术图文电子书。

## 环境准备

1. `Python >= 3.12`，克隆本仓库
2. 安装依赖：`uv sync`（依赖声明在 `pyproject.toml`，版本锁定在 `uv.lock`）
3. 一次性登录：`python src/capture_frames.py --setup-profile`，在弹出的 Chrome 里扫码登录 B 站 / YouTube。登录态长期复用，账号档位决定截图清晰度上限。

处理海外视频时，终端与浏览器都需要走代理。

## 两种用法（效果完全一样）

两种方式跑的是同一套 `src/*.py`，产出相同，区别只在于「助手怎么知道该怎么做」。

**① 直接用本仓库**：在仓库根目录唤醒你的 AI 助手（Codex / Claude Code / Antigravity 等），发一句话即可：

> 请接管帮我把这个视频做成电子书：`https://www.bilibili.com/video/BVxxx/`

助手会按 [`instructions.md`](instructions.md) 执行整条流水线。

**② 作为 Skill 使用**：仓库自带 [`skills/videobook/`](skills/videobook/SKILL.md)，装上后助手会**自动识别**这类请求，不必每次提醒它去读指令文档。

- 在 Codex 里说一句：用 skill-installer 从 GitHub 仓库 `Luke-Evan/videobook` 的 `skills/videobook` 路径安装
- 或把 `skills/videobook/` 复制 / 软链到 `~/.codex/skills/`（仅 Codex）或 `~/.agents/skills/`（跨 agent）
- 装好后新开任务发同一句话即可，也可以显式调用 `$videobook`

完成后你会拿到 `output/<视频ID>/book.md`。本地预览需在仓库根目录手动启动 `python -m http.server 12345 --directory output/<视频ID>`，然后打开 `http://localhost:12345/book.html`。

## 原理

完整流水线分为字幕、课程资料、书稿、截帧、渲染和发布阶段，**完整指令与全部细节见 [`instructions.md`](instructions.md)**：

1. **抓字幕**：`src/dump_transcript.py`。平台没有任何字幕时自动用本地 faster-whisper 转写兜底（`src/asr_transcript.py`），产出与平台字幕同构的文件，后续步骤零改动。
2. **课程官方资料增强**：`src/course_assets.py` 抓取课程主页的讲义与幻灯片。讲义用于术语、章节骨架与参考链接校准；幻灯片以 4K 渲染为母版、按 2K AVIF 发布（体积约 4K PNG 的 1/10），比任何视频帧都清晰。每讲都会先确认课程是否有主页，只有确认没有才跳过本步。
3. **改写成书**：大模型按 `prompts/stitcher_system.md` 把字幕重构成结构化 Markdown，并在关键处插入 `SCREENSHOT:` / `SLIDE:` 占位。
4. **截帧**：`src/capture_frames.py` 用已登录的浏览器直接截取平台播放器画面（不下载任何媒体文件），把占位符物化为图片。
5. **渲染与预览**：`src/post_process.py` 把时间锚点换成 B 站 / YouTube 原生轻量 iframe，保留浅色主题并生成 `book.html`；本地服务需要手动启动。

交付前按 [`docs/quality-checklist.md`](docs/quality-checklist.md) 做完整性、截图、Mermaid、移动端和线上发布核验；详细笔记默认覆盖全片，不等同于“提炼核心观点”。

## 测试

```bash
python -m pytest tests -q
```

覆盖视频卡片渲染（B 站分 P `page=`、回链 query 保留、截图/幻灯片卡片）与字幕校订校验层（源哈希锁定、原文逐字匹配、禁删段/多行/大幅修改等）。

## 成品在哪里看

- 在线阅读：<https://joeyredfield.github.io/videobook/>

## 创建自己的知识网站

本仓库已经内置一个适合个人知识库的静态书架。先编辑根目录的 [`site.json`](site.json)，填写站点标题、简介、页脚和项目地址；之后每次生成电子书后运行：

```bash
python src/publish.py <视频ID>   # 或 python src/publish.py --all
git push origin pages
```

在 GitHub 仓库的 Settings → Pages 中选择 `pages` 分支和根目录，部署完成后就是你的在线阅读站点。每个 `output/<视频ID>/book.html` 会成为书架中的一篇可阅读文章，图片和字幕对照会一并发布。

### 同步原项目更新

本仓库使用 `origin` 指向你的仓库，`upstream` 指向原项目。同步原项目的 `main` 更新并合并到自己的仓库：

```bash
git fetch upstream
git switch main
git merge upstream/main
git push origin main
```

更新内容后重新运行 `python src/publish.py --all`，再推送 `pages` 分支即可。

## 开源许可

Apache License 2.0，见 [LICENSE](LICENSE)。生成的电子书中所含课程视频画面、字幕、讲义与幻灯片，版权归各自权利人所有，不在本许可授予范围内。
