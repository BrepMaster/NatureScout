# 🔬 NatureScout

**批量搜索与下载 Nature 系列期刊论文的一站式工具**

**A one-stop tool for batch searching and downloading Nature portfolio journal papers**

---

[中文](#chinese) | [English](#english)

---

![Python](https://img.shields.io/badge/Python-3.10+-blue.svg)
![Flask](https://img.shields.io/badge/Flask-3.0+-green.svg)
![License](https://img.shields.io/badge/License-MIT-yellow.svg)

---

<a id="chinese"></a>
## 🇨🇳 中文说明

### ✨ 功能特性

#### 核心功能
- **批量搜索** — 按关键词、年份范围、文章类型搜索 Nature 系列期刊论文
- **批量下载** — 一键搜索并下载全部结果，或手动勾选下载
- **Sci-Hub 支持** — 自动通过 Sci-Hub 镜像下载付费论文 PDF
- **DOI 直下载** — 输入 DOI 即可直接解析并下载指定论文
- **自动翻译** — 英文标题和摘要自动翻译为中文（Yandex + Google 双引擎）
- **断点续传** — 已下载的论文自动标记"已存在"，跳过避免重复

#### 数据分析
- **期刊影响因子** — 自动从 LetPub 获取 JCR 影响因子和分区
- **论文被引次数** — 通过 OpenAlex API 获取每篇论文的被引统计
- **统计图表** — 年份/期刊/关键词/JCR 分区/下载状态多维度可视化
- **CSV/PNG 导出** — 统计数据一键导出

#### 用户体验
- **多用户隔离** — 每个浏览器独立会话，互不干扰
- **会话持久化** — 刷新页面自动恢复搜索结果和任务状态
- **实时进度** — 搜索页数、下载速度、预计剩余时间实时显示
- **暂停/恢复/停止** — 任务控制灵活，支持断点操作
- **新手引导** — 首次使用自动弹出 6 步功能介绍
- **关键词集合** — 保存/加载/管理多组关键词预设
- **搜索历史** — 自动记录搜索记录，一键恢复
- **任务完成通知** — 搜索+下载完成后页面内弹窗提示，附完成音效和标题栏闪烁

### 📖 使用说明

#### 搜索论文

1. 在左侧面板添加搜索关键词（支持手动输入或点击快捷标签）
2. 设置年份范围、最大页数、文章类型等参数
3. 选择搜索模式：**任意关键词命中 (OR)** 或 **全部关键词命中 (AND)**
4. 点击 **搜索** 查看结果，或 **一键搜索并下载** 自动完成全流程

#### 下载论文

- **下载选中** — 勾选需要的论文后点击下载
- **一键下载** — 搜索完成后自动下载全部结果
- **重试失败** — 对下载失败的论文重新尝试
- **ZIP 打包** — 将所有已下载论文打包为 ZIP

#### 代理配置

如果 Sci-Hub 下载失败，可在左侧"网络代理"栏填入代理地址：

```
http://127.0.0.1:7890
```

### 🏗️ 技术栈

| 组件 | 技术 |
|------|------|
| 后端框架 | Flask 3.0 + Flask-SocketIO |
| 前端 | Vanilla JavaScript（原生 ES6+，无框架） |
| 实时通信 | Socket.IO 4.7 |
| HTML 解析 | BeautifulSoup4 |
| 数据源 | Nature Search API, LetPub, OpenAlex |
| 翻译 | Yandex Translate + Google Translate |

### 📁 项目结构

```
.
├── app.py                    # Flask 主应用（API 路由 + SocketIO）
├── core.py                   # PaperEngine 核心引擎（搜索/下载/翻译）
├── config.py                 # 配置文件（常量、默认关键词、期刊映射）
├── requirements.txt          # Python 依赖
├── static/
│   ├── css/
│   │   └── style.css         # 样式表（CSS 变量主题）
│   └── js/
│       ├── app.js            # 前端主逻辑（UI 交互 + 状态管理）
│       ├── socket.js         # SocketIO 客户端封装
│       └── charts.js         # 统计图表渲染与导出
├── templates/
│   └── index.html            # 单页面模板
├── sessions/                 # 用户会话数据（运行时生成）
├── papers/                   # 下载的 PDF 文件（运行时生成）
├── downloader_config.json    # 全局配置
├── download_history.json     # 下载历史记录
├── translation_cache.json    # 翻译缓存
├── search_history.json       # 搜索历史
├── keyword_sets.json         # 关键词集合预设
└── journal_metrics_cache.json # 期刊指标缓存
```

### ⚙️ 配置说明

首次运行后会自动生成 `downloader_config.json`，可通过 Web 界面修改并保存为每个用户的独立配置。

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `start_year` | 2021 | 搜索起始年份 |
| `end_year` | 2026 | 搜索结束年份 |
| `max_pages` | 5 | 最大搜索页数 |
| `delay` | 2 | 请求间隔（秒） |
| `save_dir` | papers | PDF 保存目录 |
| `auto_translate` | true | 自动翻译标题和摘要 |
| `use_scihub` | false | 启用 Sci-Hub 下载 |
| `search_mode` | any | 搜索模式：any(OR) / all(AND) |
| `keyword_filter` | true | 严格关键词过滤 |

### 👥 多用户支持

- 每个浏览器通过 Flask session cookie 获得独立的 `user_id`
- 独立的 PaperEngine 实例、文章数据、下载状态
- SocketIO 通过 room 机制隔离事件推送
- 用户专属配置文件 `sessions/config_{uid}.json`
- 会话数据自动持久化到 `sessions/session_{uid}.json`
- 2 小时不活跃的会话自动清理

### 📄 数据文件

| 文件 | 作用域 | 说明 |
|------|--------|------|
| `downloader_config.json` | 全局 | 默认配置（新用户继承） |
| `download_history.json` | 全局 | 下载历史记录（最多 200 条） |
| `translation_cache.json` | 全局 | 翻译结果缓存（90 天有效期） |
| `search_history.json` | 全局 | 搜索关键词历史（最多 20 条） |
| `keyword_sets.json` | 全局 | 保存的关键词集合 |
| `journal_metrics_cache.json` | 全局 | LetPub 期刊指标缓存 |

### ⚠️ 已知限制

- LetPub 和 OpenAlex 的查询请求不走用户配置的代理（使用裸 requests）
- 翻译服务在连续 3 次失败后会在当前任务中自动禁用该服务
- Sci-Hub 镜像可用性随时间变化，可能需要手动更新镜像列表
- Nature CDN 可能对高频请求 IP 进行限流，表现为搜索结果减少；等待 5–15 分钟或切换代理可恢复

### 📝 更新日志

#### v1.0 (2026-06)

- 初始版本
- 支持批量搜索和下载 Nature 系列期刊论文
- 集成 Sci-Hub 自动下载
- 期刊影响因子和论文被引次数查询
- 多用户会话隔离
- 实时进度显示和任务控制
- 统计图表和数据导出
- 新手引导和关键词管理
- 任务完成页面内通知（弹窗 + 音效 + 标题栏闪烁）
- Nature CDN 反限流策略（会话预热 + UA 轮换 + 4 层解析回退）

---

<a id="english"></a>
## 🇬🇧 English

### ✨ Features

#### Core
- **Batch Search** — Search Nature portfolio journals by keywords, year range, and article type
- **Batch Download** — One-click search-and-download, or manually select papers
- **Sci-Hub Integration** — Automatically download paywalled PDFs via Sci-Hub mirrors
- **DOI Direct Download** — Enter a DOI to resolve and download a specific paper instantly
- **Auto Translation** — Translate English titles and abstracts to Chinese (Yandex + Google dual-engine)
- **Resume Support** — Already-downloaded papers are auto-marked and skipped

#### Analytics
- **Journal Impact Factor** — JCR impact factor and quartile fetched from LetPub
- **Citation Counts** — Per-paper citation stats via the OpenAlex API
- **Statistical Charts** — Multi-dimensional visualization by year, journal, keyword, JCR quartile, and download status
- **CSV/PNG Export** — One-click export for all statistics

#### User Experience
- **Multi-User Isolation** — Each browser gets an independent session with no interference
- **Session Persistence** — Refresh the page to auto-restore search results and task state
- **Real-Time Progress** — Live display of page count, download speed, and estimated time remaining
- **Pause / Resume / Stop** — Flexible task control with breakpoint support
- **Onboarding Tour** — 6-step guided introduction on first use
- **Keyword Sets** — Save, load, and manage multiple keyword presets
- **Search History** — Auto-recorded search history with one-click restore
- **Completion Notification** — In-page modal, sound effect, and title-bar blinking when a task finishes

### 📖 Usage

#### Searching Papers

1. Add keywords in the left panel (type manually or click quick-tag buttons)
2. Set year range, max pages, article type, and other parameters
3. Choose a search mode: **Any keyword (OR)** or **All keywords (AND)**
4. Click **Search** to view results, or **Search & Download All** to run the full pipeline automatically

#### Downloading Papers

- **Download Selected** — Check the papers you want, then click Download
- **Download All** — Automatically download every result after search completes
- **Retry Failed** — Re-attempt papers that failed to download
- **ZIP Archive** — Bundle all downloaded PDFs into a single ZIP file

#### Proxy Configuration

If Sci-Hub downloads fail, enter a proxy address in the "Network Proxy" field on the left panel:

```
http://127.0.0.1:7890
```

### 🏗️ Tech Stack

| Component | Technology |
|-----------|-----------|
| Backend | Flask 3.0 + Flask-SocketIO |
| Frontend | Vanilla JavaScript (ES6+, no framework) |
| Real-Time | Socket.IO 4.7 |
| HTML Parsing | BeautifulSoup4 |
| Data Sources | Nature Search API, LetPub, OpenAlex |
| Translation | Yandex Translate + Google Translate |

### 📁 Project Structure

```
.
├── app.py                    # Flask main app (API routes + SocketIO)
├── core.py                   # PaperEngine core (search / download / translate)
├── config.py                 # Constants, default keywords, journal mappings
├── requirements.txt          # Python dependencies
├── static/
│   ├── css/
│   │   └── style.css         # Stylesheet (CSS variable theme)
│   └── js/
│       ├── app.js            # Frontend main logic (UI + state management)
│       ├── socket.js         # SocketIO client wrapper
│       └── charts.js         # Chart rendering & export
├── templates/
│   └── index.html            # Single-page template
├── sessions/                 # Per-user session data (generated at runtime)
├── papers/                   # Downloaded PDFs (generated at runtime)
├── downloader_config.json    # Global configuration
├── download_history.json     # Download history
├── translation_cache.json    # Translation cache
├── search_history.json       # Search history
├── keyword_sets.json         # Saved keyword sets
└── journal_metrics_cache.json # Journal metrics cache
```

### ⚙️ Configuration

A `downloader_config.json` file is auto-generated on first run. Settings can be modified via the web UI and saved per-user.

| Parameter | Default | Description |
|-----------|---------|-------------|
| `start_year` | 2021 | Search start year |
| `end_year` | 2026 | Search end year |
| `max_pages` | 5 | Maximum search pages |
| `delay` | 2 | Request interval (seconds) |
| `save_dir` | papers | PDF save directory |
| `auto_translate` | true | Auto-translate titles and abstracts |
| `use_scihub` | false | Enable Sci-Hub downloads |
| `search_mode` | any | Search mode: any (OR) / all (AND) |
| `keyword_filter` | true | Strict keyword filtering |

### 👥 Multi-User Support

- Each browser receives a unique `user_id` via Flask session cookie
- Independent PaperEngine instance, article data, and download state per user
- SocketIO room-based event isolation
- Per-user config file at `sessions/config_{uid}.json`
- Session data auto-persisted to `sessions/session_{uid}.json`
- Inactive sessions auto-cleaned after 2 hours

### 📄 Data Files

| File | Scope | Description |
|------|-------|-------------|
| `downloader_config.json` | Global | Default config (inherited by new users) |
| `download_history.json` | Global | Download history (max 200 entries) |
| `translation_cache.json` | Global | Translation cache (90-day TTL) |
| `search_history.json` | Global | Keyword search history (max 20 entries) |
| `keyword_sets.json` | Global | Saved keyword sets |
| `journal_metrics_cache.json` | Global | LetPub journal metrics cache |

### ⚠️ Known Limitations

- LetPub and OpenAlex queries do not use the user-configured proxy (bare `requests`)
- Translation services are auto-disabled for the current task after 3 consecutive failures
- Sci-Hub mirror availability changes over time; manual mirror list updates may be required
- Nature CDN may rate-limit high-frequency IPs, resulting in fewer search results; wait 5–15 minutes or switch proxy to recover

### 📝 Changelog

#### v1.0 (2026-06)

- Initial release
- Batch search and download for Nature portfolio journal papers
- Sci-Hub automatic download integration
- Journal impact factor and citation count queries
- Multi-user session isolation
- Real-time progress display and task control
- Statistical charts and data export
- Onboarding tour and keyword management
- In-page task completion notification (modal + sound + title-bar blink)
- Nature CDN anti-rate-limit strategies (session warmup + UA rotation + 4-tier parsing fallback)

---

## 📜 License

MIT License

---

**Disclaimer / 声明**: This tool is intended for academic research and educational purposes only. Please comply with your institution's copyright policies. Verify that you have the right to access the relevant paper content before use.
