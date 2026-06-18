"""
核心业务逻辑模块 - 搜索、下载、翻译（无 GUI 依赖）
从 worker.py 迁移，信号改为回调函数
"""
import os
import re
import json
import time
import threading
import traceback
import requests
from urllib.parse import quote

from config import NATURE_JOURNAL_MAP, COMMON_JOURNALS, SCIHUB_MIRRORS, TRANSLATION_CACHE_FILE

# 翻译缓存文件锁（多引擎实例共享同一文件）
_translation_cache_file_lock = threading.Lock()

class PaperEngine:
    """
    论文搜索/下载/翻译引擎。
    支持三种模式:
      - search: 仅搜索
      - download: 仅下载（给定文章列表）
      - search_and_download: 搜索并下载全部
    通过回调函数向外部推送进度。
    """

    def __init__(self):
        self._is_running = False
        self._is_paused = False
        self._pause_event = threading.Event()
        self._pause_event.set()  # 初始不阻塞
        self._thread = None

        # 统计
        self.found_count = 0
        self.downloaded_count = 0
        self.failed_count = 0
        self.skipped_count = 0
        self.all_found_articles = []

        # ETA
        self._phase_start_time = None
        self._phase_completed = 0
        self._phase_total = 0

        # HTTP
        self.BASE_URL = "https://www.nature.com"
        self.SEARCH_URL = "https://www.nature.com/search"
        self.HEADERS = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8,zh;q=0.7",
            # 不设置 Accept-Encoding，让 requests 根据已安装的解压库自动设置
            # 避免声明 br(Brotli) 但未安装 brotli 包导致响应无法解压
            "Connection": "keep-alive",
        }
        self.session = requests.Session()
        self.session.headers.update(self.HEADERS)

        # 翻译缓存
        self._translation_cache = self._load_translation_cache()
        self._cache_dirty = False
        self._last_translate_time = 0  # 翻译请求间隔控制

        # 翻译服务失败跟踪（连续失败 3 次则当前任务内跳过该服务）
        self._translate_fail_counts = {'google': 0}
        self._translate_disabled = set()

        # 回调函数 (由外部设置)
        self.on_log = None              # (msg, level)
        self.on_progress = None         # (current, total, filename)
        self.on_progress_detail = None  # (speed, downloaded, total_size)
        self.on_phase = None            # (phase_name)
        self.on_article_found = None    # (article_dict)
        self.on_download_result = None  # (article_dict, status_str)
        self.on_stats = None            # (found, downloaded, failed, skipped)
        self.on_eta = None              # (eta_str)
        self.on_finished = None         # (summary_dict)
        self.on_current_file = None     # (index, total, title) - 当前正在下载的论文

    # ==================== 控制 ====================
    def start_task(self, mode, keywords=None, start_year=2021, end_year=2026,
                   save_dir="papers", delay=2, max_pages=5,
                   auto_translate=False, articles_to_download=None,
                   use_scihub=False, proxy="", search_mode="any",
                   keyword_filter=True, article_type=""):
        """在后台线程中启动任务"""
        if self._thread and self._thread.is_alive():
            return False
        self._is_running = True
        self._is_paused = False
        self._pause_event.set()
        self.found_count = 0
        self.downloaded_count = 0
        self.failed_count = 0
        self.skipped_count = 0
        self.all_found_articles = []
        self._translate_fail_counts = {'google': 0}
        self._translate_disabled = set()

        # 代理
        if proxy:
            self.session.proxies = {"http": proxy, "https": proxy}
        else:
            self.session.proxies = {}

        self._thread = threading.Thread(
            target=self._run,
            args=(mode, keywords or [], start_year, end_year,
                  save_dir, delay, max_pages, auto_translate,
                  articles_to_download or [], use_scihub, search_mode,
                  keyword_filter, article_type),
            daemon=True
        )
        self._thread.start()
        return True

    def stop(self):
        self._is_running = False

    def pause(self):
        self._is_paused = True
        self._pause_event.clear()

    def resume(self):
        self._is_paused = False
        self._pause_event.set()

    @property
    def is_running(self):
        return self._is_running and self._thread is not None and self._thread.is_alive()

    # ==================== 回调发射 ====================
    def _emit(self, callback, *args):
        if callback:
            try:
                callback(*args)
            except Exception:
                pass

    def flush_translation_cache(self):
        """将翻译缓存批量刷新到磁盘（任务结束时调用）"""
        self._save_translation_cache()

    def _warmup_session(self):
        """预热会话：先访问 Nature 首页建立 Cookie，使 CDN 更可能返回服务端渲染的 HTML"""
        try:
            resp = self.session.get(self.BASE_URL, timeout=10)
            if resp.cookies:
                for cookie in resp.cookies:
                    self.session.cookies.set_cookie(cookie)
            self._emit(self.on_log, "会话预热完成", "info")
        except Exception as e:
            self._emit(self.on_log, f"会话预热失败（不影响搜索）: {e}", "warning")

    # ==================== 主运行逻辑 ====================
    def _run(self, mode, keywords, start_year, end_year,
             save_dir, delay, max_pages, auto_translate,
             articles_to_download, use_scihub, search_mode,
             keyword_filter, article_type):
        try:
            if mode == "search":
                self._run_search(keywords, start_year, end_year, save_dir,
                                 delay, max_pages, auto_translate, search_mode,
                                 keyword_filter, article_type)
            elif mode == "download":
                self._run_download(articles_to_download, start_year, end_year,
                                   save_dir, delay, use_scihub)
            elif mode == "search_and_download":
                self._run_search(keywords, start_year, end_year, save_dir,
                                 delay, max_pages, auto_translate, search_mode,
                                 keyword_filter, article_type)
                if self._is_running and self.all_found_articles:
                    self._run_download(self.all_found_articles, start_year,
                                       end_year, save_dir, delay, use_scihub)
        except Exception:
            err_msg = traceback.format_exc()
            self._emit(self.on_log, f"任务异常终止:\n{err_msg}", "danger")
        finally:
            summary = {
                "found": self.found_count,
                "downloaded": self.downloaded_count,
                "failed": self.failed_count,
                "skipped": self.skipped_count,
            }
            self._is_running = False  # 必须在 emit finished 之前，否则客户端状态检查会误判为过期事件
            self._emit(self.on_finished, summary)
            self.flush_translation_cache()  # 任务结束时批量保存翻译缓存

    # ==================== 搜索阶段 ====================
    def _run_search(self, keywords, start_year, end_year, save_dir,
                    delay, max_pages, auto_translate, search_mode,
                    keyword_filter, article_type=""):
        self._emit(self.on_log, "搜索任务已启动", "info")
        self._phase_start_time = time.time()
        self._phase_completed = 0
        self._phase_total = max_pages

        # 保存年份范围供 _search_articles 使用
        self._start_year = start_year
        self._end_year = end_year
        self._article_type = article_type

        # 预热会话：访问首页建立 Cookie，帮助 CDN 返回 SSR 页面
        self._warmup_session()

        query = self._build_query(keywords, search_mode)
        mode_label = "全部命中(AND)" if search_mode == "all" else "任意命中(OR)"
        self._emit(self.on_log, f"搜索关键词: {query}", "info")
        self._emit(self.on_log, f"匹配模式: {mode_label}", "info")
        if keyword_filter:
            self._emit(self.on_log, "严格关键词过滤: 已启用（仅保留标题/摘要包含关键词的论文）", "info")
        self._emit(self.on_log, f"年份范围: {start_year}-{end_year}", "info")
        _article_type_labels = {
            "": "全部", "research": "研究论文", "review": "综述",
            "news": "新闻", "editorial": "社论", "correspondence": "通讯",
            "comment": "评论", "letter": "信函",
        }
        _at_label = _article_type_labels.get(article_type, article_type)
        self._emit(self.on_log, f"文章类型: {_at_label}", "info")
        self._emit(self.on_phase, "search")

        # 预编译关键词正则用于客户端过滤（单词边界匹配）
        kw_lower = [kw.lower() for kw in keywords] if keyword_filter else []
        kw_patterns = [re.compile(r'\b' + re.escape(kw) + r'\b', re.IGNORECASE)
                        for kw in kw_lower] if kw_lower else []

        page = 1
        while self._is_running and page <= max_pages:
            self._pause_event.wait()

            self._emit(self.on_log, f"===== 搜索第 {page}/{max_pages} 页 =====", "info")
            articles = self._search_articles(page, query)

            if articles is None:
                self._emit(self.on_log, "已无更多搜索结果。", "info")
                break
            if not articles:
                self._emit(self.on_log, "本页未找到文章，尝试下一页...", "warning")
                page += 1
                time.sleep(delay)
                continue

            in_range = []
            out_range_count = 0
            for art in articles:
                year = art.get("year")
                if year is None or (start_year <= year <= end_year):
                    in_range.append(art)
                else:
                    out_range_count += 1

            # 严格关键词过滤：根据搜索模式决定匹配逻辑（单词边界匹配）
            kw_filtered_count = 0
            if keyword_filter and kw_patterns:
                match_fn = all if search_mode == "all" else any
                filtered = []
                for art in in_range:
                    title = art.get("title") or ""
                    snippet = art.get("snippet") or ""
                    combined = title + " " + snippet
                    matched = [keywords[i] for i, p in enumerate(kw_patterns) if p.search(combined)]
                    if search_mode == "all":
                        passes = len(matched) == len(kw_patterns)
                    else:
                        passes = len(matched) > 0
                    if passes:
                        art["matched_keywords"] = matched
                        filtered.append(art)
                    else:
                        kw_filtered_count += 1
                in_range = filtered

            msg = f"本页找到 {len(articles)} 篇，年份范围内 {len(in_range) + kw_filtered_count} 篇"
            if out_range_count > 0:
                msg += f"，{out_range_count} 篇年份不符已过滤"
            if kw_filtered_count > 0:
                msg += f"，{kw_filtered_count} 篇不含关键词已过滤"
            self._emit(self.on_log, msg, "success")

            for art in in_range:
                if not self._is_running:
                    break
                self._pause_event.wait()

                if auto_translate:
                    art["translated_title"] = self._translate_text(art.get("title", ""))
                    snippet = art.get("snippet", "")
                    if snippet and len(snippet) > 10:
                        art["translated_snippet"] = self._translate_text(snippet)
                    else:
                        art["translated_snippet"] = ""

                self.found_count += 1
                self.all_found_articles.append(art)
                self._emit(self.on_article_found, art)

            self._phase_completed = page
            if page % 2 == 0 or page == max_pages:
                self._emit(self.on_progress, page, max_pages, "")
                self._emit_eta()
            self._emit(self.on_stats, self.found_count, self.downloaded_count,
                       self.failed_count, self.skipped_count)

            page += 1
            time.sleep(delay)

        self._emit(self.on_log, f"搜索完成，共发现 {self.found_count} 篇符合条件的文章", "success")

    # ==================== 下载阶段 ====================
    def _run_download(self, to_download, start_year, end_year, save_dir,
                      delay, use_scihub):
        if not to_download:
            self._emit(self.on_log, "没有需要下载的文章", "warning")
            return

        # 预检：用 HEAD 请求批量检查 PDF 可访问性
        accessible_count = 0
        no_access_count = 0
        self._emit(self.on_log, f"正在预检 {len(to_download)} 篇文章的 PDF 可访问性...", "info")
        for i, art in enumerate(to_download):
            if not self._is_running:
                return
            article_id = art.get("href", "").split("/")[-1].split("?")[0].split("#")[0]
            pdf_url = f"https://www.nature.com/articles/{article_id}.pdf"
            try:
                dl_headers = self.HEADERS.copy()
                dl_headers["Referer"] = f"https://www.nature.com/articles/{article_id}"
                head_resp = self.session.head(pdf_url, headers=dl_headers, timeout=15, allow_redirects=True)
                ct = head_resp.headers.get("Content-Type", "")
                if head_resp.status_code == 200 and "application/pdf" in ct:
                    art["_pdf_accessible"] = True
                    accessible_count += 1
                elif head_resp.status_code in (401, 403):
                    art["_pdf_accessible"] = False
                    art["_precheck_reason"] = f"HTTP {head_resp.status_code}: 需订阅/登录"
                    no_access_count += 1
                else:
                    # 不确定，不标记，实际下载时再判断
                    pass
            except Exception:
                pass  # HEAD 失败不阻塞，实际下载时重试
            # 每20篇报告一次进度
            if (i + 1) % 20 == 0:
                self._emit(self.on_log,
                    f"  预检进度: {i + 1}/{len(to_download)}，可访问 {accessible_count}，需订阅 {no_access_count}",
                    "info")

        if accessible_count > 0 or no_access_count > 0:
            self._emit(self.on_log,
                f"预检完成: 可访问 {accessible_count} 篇，需订阅 {no_access_count} 篇",
                "success" if accessible_count > 0 else "warning")

        self._phase_start_time = time.time()
        self._phase_completed = 0
        self._phase_total = len(to_download)

        self._emit(self.on_phase, "download")
        self._emit(self.on_log, f"开始下载 {self._phase_total} 篇文章", "info")

        for i, art in enumerate(to_download):
            if not self._is_running:
                break
            self._pause_event.wait()

            year = art.get("year")
            title = art.get("title", "")

            # 通知前端当前正在处理的论文
            self._emit(self.on_current_file, i + 1, len(to_download), title)

            if self._is_already_downloaded(art, save_dir, start_year, end_year):
                self.skipped_count += 1
                self._emit(self.on_download_result, art, "exists")
                self._emit(self.on_log, f"  跳过(已存在): {title[:60]}", "info")
                self._advance_progress(i + 1, self._phase_total)
                continue

            if year and (year < start_year or year > end_year):
                self.skipped_count += 1
                self._emit(self.on_download_result, art, "skipped")
                self._emit(self.on_log, f"  跳过(年份不符 {year}): {title[:60]}", "warning")
                self._advance_progress(i + 1, self._phase_total)
                continue

            # 预检标记为不可访问且未启用 Sci-Hub，直接跳过
            if art.get("_pdf_accessible") is False and not use_scihub:
                self.failed_count += 1
                art["fail_reason"] = art.get("_precheck_reason", "需订阅")
                self._emit(self.on_download_result, art, "failed")
                self._emit(self.on_log, f"  跳过(预检无权限): {title[:60]}", "warning")
                self._advance_progress(i + 1, self._phase_total)
                continue

            clean_title = self._sanitize_filename(title)
            success = self._download_pdf(art, save_dir, start_year, end_year, use_scihub)
            if success:
                self.downloaded_count += 1
                self._emit(self.on_download_result, art, "success")
            else:
                self.failed_count += 1
                self._emit(self.on_download_result, art, "failed")

            self._advance_progress(i + 1, self._phase_total, clean_title)
            time.sleep(delay)

        self._emit(self.on_log,
                   f"下载完成: 成功 {self.downloaded_count}, 失败 {self.failed_count}, 跳过 {self.skipped_count}",
                   "info")

    def _advance_progress(self, completed, total, current_file=""):
        self._phase_completed = completed
        self._phase_total = total
        self._emit(self.on_progress, completed, total, current_file)
        self._emit_eta()
        self._emit(self.on_stats, self.found_count, self.downloaded_count,
                   self.failed_count, self.skipped_count)

    # ==================== ETA ====================
    def _emit_eta(self):
        if self._phase_start_time is None or self._phase_completed <= 0:
            self._emit(self.on_eta, "计算中...")
            return
        elapsed = time.time() - self._phase_start_time
        if elapsed < 1:
            self._emit(self.on_eta, "计算中...")
            return
        avg_time = elapsed / self._phase_completed
        remaining = avg_time * (self._phase_total - self._phase_completed)
        if remaining < 60:
            s = f"约 {int(remaining)} 秒"
        elif remaining < 3600:
            s = f"约 {int(remaining / 60)} 分钟"
        else:
            s = f"约 {remaining / 3600:.1f} 小时"
        self._emit(self.on_eta, s)

    # ==================== 检测已下载 ====================
    def _is_already_downloaded(self, article_info, save_dir, start_year, end_year):
        """检查文件是否已下载，如已存在则设置 local_path"""
        title = article_info.get("title", "unknown")
        clean_title = self._sanitize_filename(title)
        filename = f"{clean_title}.pdf"
        year = article_info.get("year")
        journal = article_info.get("journal", "").strip()
        journal_name = self._sanitize_filename(journal) if journal else "未知期刊"

        # 与 _download_pdf 一致的目录结构
        if year and start_year <= year <= end_year:
            journal_dir = os.path.join(save_dir, str(year), journal_name)
        else:
            journal_dir = os.path.join(save_dir, "unknown_year", journal_name)

        # 检查原始文件名
        fp = os.path.join(journal_dir, filename)
        if os.path.exists(fp):
            article_info["local_path"] = fp
            return True

        # 检查带 _1, _2 后缀的文件（精确匹配：stem 或 stem_数字）
        if os.path.isdir(journal_dir):
            stem, ext = os.path.splitext(clean_title)
            suffix_pattern = re.compile(r'^_\d+$')
            for existing_file in os.listdir(journal_dir):
                if not existing_file.endswith(ext):
                    continue
                file_stem = existing_file[:-len(ext)] if ext else existing_file
                # 精确匹配：完全相同 或 stem + _数字
                if file_stem == stem or (file_stem.startswith(stem) and suffix_pattern.match(file_stem[len(stem):])):
                    existing_path = os.path.join(journal_dir, existing_file)
                    article_info["local_path"] = existing_path
                    return True

        return False

    # ==================== 翻译 ====================
    # Yandex 公共翻译 API（无需 API Key，国内可直连）
    _YANDEX_TRANSLATE_URL = "https://translate.yandex.net/api/v1/tr.json/translate"
    _YANDEX_UA = "ru.yandex.translate/3.20.2024"

    @staticmethod
    def _generate_ucid():
        """生成 Yandex 翻译 API 需要的 UCID（UUID4 去掉连字符）"""
        import uuid as _uuid
        return str(_uuid.uuid4()).replace("-", "")

    def _translate_text(self, title):
        if not title or len(title.strip()) < 3:
            return ""
        if len(title) > 450:
            title = title[:450]

        # 请求间隔防限流（至少间隔 0.5 秒）
        now = time.time()
        if self._last_translate_time > 0 and now - self._last_translate_time < 0.5:
            time.sleep(0.5 - (now - self._last_translate_time))
        self._last_translate_time = time.time()

        cache_key = title.strip().lower()
        if cache_key in self._translation_cache:
            cached = self._translation_cache[cache_key]
            cached_text = cached if isinstance(cached, str) else cached.get('text', '') if isinstance(cached, dict) else ''
            if cached_text and self._is_valid_translation(cached_text, title):
                return cached_text

        result = ""

        # 方案1: Yandex 公共翻译 API（POST + ucid + srv=android，国内可直连）
        try:
            resp = self.session.post(
                self._YANDEX_TRANSLATE_URL,
                params={'ucid': self._generate_ucid(),
                        'srv': 'android', 'format': 'text'},
                data={'text': title, 'lang': 'en-zh'},
                headers={'User-Agent': self._YANDEX_UA},
                timeout=15
            )
            if resp.status_code == 200:
                data = resp.json()
                if data.get('code') == 200 and data.get('text'):
                    t = data['text'][0]
                    if self._is_valid_translation(t, title):
                        result = t
        except Exception:
            pass

        # 方案2: Google Translate 作为备用（部分网络环境可用）
        if not result and 'google' not in self._translate_disabled:
            try:
                url = (f"https://translate.googleapis.com/translate_a/single"
                       f"?client=gtx&sl=en&tl=zh-CN&dt=t&q={quote(title)}")
                resp = self.session.get(url, timeout=10)
                if resp.status_code == 200:
                    self._translate_fail_counts['google'] = 0
                    data = resp.json()
                    if data and len(data) > 0 and len(data[0]) > 0:
                        t = data[0][0][0]
                        if self._is_valid_translation(t, title):
                            result = t
                else:
                    self._mark_translate_failed('google')
            except Exception:
                self._mark_translate_failed('google')

        if result:
            self._translation_cache[cache_key] = {'text': result, 'ts': time.time()}
            self._cache_dirty = True
        return result

    def _mark_translate_failed(self, service):
        """记录翻译服务连续失败，连续 3 次后在当前任务中跳过该服务"""
        self._translate_fail_counts[service] = self._translate_fail_counts.get(service, 0) + 1
        if self._translate_fail_counts[service] >= 3:
            self._translate_disabled.add(service)
            self._emit(self.on_log, f"翻译服务 {service} 连续失败 3 次，已跳过", "warning")

    @staticmethod
    def _is_valid_translation(translated, original):
        if not translated or not translated.strip():
            return False
        if translated.upper() == original.upper():
            return False
        # 只检查明确的 API 错误短语，避免误杀正常翻译
        # 这些短语只会在 API 返回错误信息时成组出现
        bad_phrases = [
            "quota exceeded", "rate limit", "too many requests",
            "daily limit", "translation quota", "usage limit",
            "you have used all", "free translations for today",
            "mymemory warning", "limit exceeded",
        ]
        low = translated.lower()
        for phrase in bad_phrases:
            if phrase in low:
                return False
        # 如果翻译结果很短且全是英文大写，可能是 API 错误码
        if len(translated.strip()) < 15 and translated.strip().isupper():
            return False
        return True

    # ==================== 翻译缓存 ====================
    # 缓存过期天数（超过此天数的翻译结果将被丢弃）
    TRANSLATION_CACHE_TTL_DAYS = 90

    @staticmethod
    def _load_translation_cache():
        with _translation_cache_file_lock:
            try:
                if os.path.exists(TRANSLATION_CACHE_FILE):
                    with open(TRANSLATION_CACHE_FILE, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                    if isinstance(data, dict):
                        # 兼容旧格式（无时间戳的纯文本值）和迁移到新格式
                        now = time.time()
                        ttl_seconds = PaperEngine.TRANSLATION_CACHE_TTL_DAYS * 86400
                        migrated = {}
                        expired_count = 0
                        for key, val in data.items():
                            if isinstance(val, dict) and 'text' in val:
                                ts = val.get('ts', 0)
                                if now - ts < ttl_seconds:
                                    migrated[key] = val
                                else:
                                    expired_count += 1
                            elif isinstance(val, str):
                                # 旧格式：纯文本，迁移为新格式（使用当前时间戳）
                                migrated[key] = {'text': val, 'ts': now}
                        if expired_count > 0:
                            print(f"  翻译缓存: 已清理 {expired_count} 条过期记录")
                        if len(migrated) != len(data):
                            # 有迁移或清理，立即回写到磁盘
                            try:
                                with open(TRANSLATION_CACHE_FILE, 'w', encoding='utf-8') as f:
                                    json.dump(migrated, f, ensure_ascii=False, indent=2)
                            except Exception:
                                pass
                        return migrated
            except Exception:
                pass
        return {}

    def _save_translation_cache(self):
        if not self._cache_dirty:
            return
        with _translation_cache_file_lock:
            try:
                # 写入前再次清理过期条目
                now = time.time()
                ttl_seconds = self.TRANSLATION_CACHE_TTL_DAYS * 86400
                clean = {}
                for key, val in self._translation_cache.items():
                    if isinstance(val, dict) and 'text' in val:
                        if now - val.get('ts', 0) < ttl_seconds:
                            clean[key] = val
                    elif isinstance(val, str):
                        clean[key] = {'text': val, 'ts': now}
                with open(TRANSLATION_CACHE_FILE, 'w', encoding='utf-8') as f:
                    json.dump(clean, f, ensure_ascii=False, indent=2)
                self._translation_cache = clean
                self._cache_dirty = False
            except Exception:
                pass

    # ==================== 搜索逻辑 ====================
    @staticmethod
    def _build_query(keywords, search_mode="any"):
        parts = []
        for kw in keywords:
            if " " in kw:
                parts.append(f'"{kw}"')
            else:
                parts.append(kw)
        if search_mode == "all":
            return " AND ".join(parts)
        return " OR ".join(parts)

    def _search_articles(self, page, query):
        from bs4 import BeautifulSoup
        params = {"q": query, "order": "relevance", "page": page}
        # 添加年份范围过滤（减少无关结果，提高搜索效率）
        if hasattr(self, '_start_year') and hasattr(self, '_end_year'):
            params["date_range"] = f"{self._start_year}-{self._end_year}"
        # 添加文章类型过滤（空字符串表示不限制，返回所有类型）
        if hasattr(self, '_article_type') and self._article_type:
            params["article_type"] = self._article_type
        # UA 列表：首次用 Chrome，若返回 JS 依赖页面则换 Googlebot 重试
        ua_list = [self.HEADERS.get("User-Agent", ""),
                   "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"]
        resp = None
        html = ""
        soup = None
        for ua_idx, ua in enumerate(ua_list):
            req_headers = {}
            if ua:
                req_headers["User-Agent"] = ua
            try:
                resp = self.session.get(self.SEARCH_URL, params=params, timeout=20, headers=req_headers)
                resp.raise_for_status()
            except Exception as e:
                self._emit(self.on_log, f"  搜索请求失败: {e}", "danger")
                return []
            html = resp.text
            page_size = len(html)
            is_js_page = page_size < 15000 and ('noscript-container' in html or 'id="app"' in html)
            if not is_js_page:
                break
            if ua_idx < len(ua_list) - 1:
                self._emit(self.on_log, f"  页面可能需要 JS 渲染（{page_size} 字节），尝试备用 UA...", "warning")
                time.sleep(1)
            else:
                self._emit(self.on_log,
                    f"  警告: 页面可能需要 JS 渲染（{page_size} 字节），所有 UA 均已尝试", "warning")

        soup = BeautifulSoup(html, "html.parser")

        # 第1页时尝试提取总结果数（Nature 搜索页通常有 "Showing 1–50 of X results" 或类似元素）
        if page == 1:
            total_hits = None
            # 尝试多种可能的选择器
            for sel in [
                'span[data-test="results-count"]',
                '.c-search-results__count',
                'p[data-test="results-message"]',
            ]:
                elem = soup.select_one(sel)
                if elem:
                    text = elem.get_text(strip=True)
                    m = re.search(r'(\d[\d,]*)\s*results?', text, re.I)
                    if m:
                        total_hits = int(m.group(1).replace(',', ''))
                        break
            # 回退：查找包含 "results" 的任意文本
            if total_hits is None:
                for elem in soup.find_all(['span', 'p', 'div']):
                    text = elem.get_text(strip=True)
                    m = re.search(r'of\s+(\d[\d,]*)\s+results?', text, re.I)
                    if m:
                        total_hits = int(m.group(1).replace(',', ''))
                        break
            if total_hits is not None:
                total_pages = (total_hits + 49) // 50  # 每页约50篇
                self._emit(self.on_log,
                    f"Nature 搜索匹配约 {total_hits:,} 篇结果（约 {total_pages} 页），将搜索前 {min(self._phase_total, total_pages)} 页",
                    "info")

        articles = []

        cards = soup.select("article, div.c-card, li.c-search-result")
        if cards:
            for card in cards:
                link = card.find("a", href=True)
                if not link:
                    continue
                href = link["href"]
                if not href.startswith("/articles/"):
                    continue
                title_elem = card.find("h2") or card.find("h3") or card.find("h4")
                title = title_elem.get_text(strip=True) if title_elem else href
                year = self._extract_year_from_card(card)
                journal = self._extract_journal_from_card(card) or self._extract_journal_from_url(href)
                authors = self._extract_authors_from_card(card)
                snippet = self._extract_snippet_from_card(card)
                articles.append({"href": href, "title": title, "year": year,
                                 "journal": journal, "authors": authors, "snippet": snippet})

        if not articles:
            # ===== 调试日志：帮助诊断为何无法解析文章 =====
            if page == 1:
                self._emit(self.on_log,
                    f"  [调试] 响应大小: {len(html)} 字节, URL: {resp.url}", "warning")
                preview = html[:500].replace('\n', ' ').replace('\r', '')
                self._emit(self.on_log,
                    f"  [调试] 页面开头: {preview}", "warning")
                # 保存原始 HTML 供离线分析
                try:
                    debug_path = os.path.join(os.path.dirname(__file__),
                                              f'debug_search_p{page}.html')
                    with open(debug_path, 'w', encoding='utf-8') as f:
                        f.write(html)
                    self._emit(self.on_log,
                        f"  [调试] 已保存原始 HTML 到 {debug_path}", "info")
                except Exception:
                    pass

            # 策略二：备选 CSS 选择器
            for a in soup.select("h3.c-card__title a[href], a[data-track-action='view article']"):
                href = a.get("href", "")
                if href and href.startswith("/articles/"):
                    title_elem = a.find_parent("h3") or a.find_parent("h2")
                    title = title_elem.get_text(strip=True) if title_elem else a.get_text(strip=True)
                    if not title or title == href:
                        title = a.get_text(strip=True)
                    year = self._extract_year(soup, href)
                    journal = self._extract_journal_from_url(href)
                    snippet = ""
                    parent = a.find_parent(["article", "li", "div"])
                    if parent:
                        snippet = self._extract_snippet_from_card(parent)
                    articles.append({"href": href, "title": title, "year": year,
                                     "journal": journal, "authors": "", "snippet": snippet})
            if articles:
                self._emit(self.on_log,
                    f"  [解析] 备选选择器找到 {len(articles)} 篇文章", "info")

        # 策略三：广泛匹配所有 /articles/ 链接（应对页面结构差异）
        if not articles:
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if (href.startswith("/articles/")
                        and not href.endswith("/articles/")
                        and len(href) > 15):
                    title = a.get_text(strip=True) or href.split("/")[-1].replace("-", " ")
                    if not title or len(title) < 5:
                        continue
                    year = self._extract_year(soup, href)
                    journal = self._extract_journal_from_url(href)
                    articles.append({"href": href, "title": title, "year": year,
                                     "journal": journal, "authors": "", "snippet": ""})
            if articles:
                self._emit(self.on_log,
                    f"  [解析] 广泛链接匹配找到 {len(articles)} 篇文章", "info")

        # 策略四：从 HTML 源码中用正则提取 /articles/ 路径（最后手段）
        if not articles:
            href_matches = re.findall(r'href="(/articles/[^"?#]+)"', html)
            seen_hrefs = set()
            for href in href_matches:
                if href in seen_hrefs or len(href) <= 15:
                    continue
                seen_hrefs.add(href)
                title = href.split("/")[-1].replace("-", " ")
                year = self._extract_year(soup, href)
                journal = self._extract_journal_from_url(href)
                articles.append({"href": href, "title": title, "year": year,
                                 "journal": journal, "authors": "", "snippet": ""})
            if articles:
                self._emit(self.on_log,
                    f"  [解析] 正则提取找到 {len(articles)} 篇文章（仅基本信息）", "info")

        seen = set()
        unique = [a for a in articles if a["href"] not in seen and not seen.add(a["href"])]
        if not unique and page > 1:
            return None
        return unique

    # ==================== 元数据提取 ====================
    @staticmethod
    def _extract_year_from_card(card):
        time_elem = card.find("time")
        if time_elem:
            dt = time_elem.get("datetime", "")
            if dt:
                try:
                    return int(dt.split("-")[0])
                except (ValueError, IndexError):
                    pass
            text = time_elem.get_text(strip=True)
            m = re.search(r"\b(\d{4})\b", text)
            if m:
                return int(m.group(1))
        for span in card.find_all("span", class_=re.compile(r"date", re.I)):
            m = re.search(r"\b(\d{4})\b", span.get_text(strip=True))
            if m:
                return int(m.group(1))
        return None

    def _extract_journal_from_card(self, card):
        # 优先用 URL 提取（最可靠，基于 href 中的期刊标识符）
        link = card.find("a", href=True)
        if link:
            j = self._extract_journal_from_url(link["href"])
            if j:
                return j
        # 其次尝试 Nature 的 meta 标签
        meta_elem = card.find("meta", attrs={"name": "citation_journal_title"})
        if meta_elem:
            return meta_elem.get("content", "")
        # 尝试 c-meta__item 等常见 Nature 样式类
        for cls_pat in [r"c-meta__item", r"c-card__journal", r"journal", r"c-article-identifiers__journal"]:
            elem = card.find(class_=re.compile(cls_pat, re.I))
            if elem:
                text = self._clean_journal_text(elem.get_text(' ', strip=True))
                if text and len(text) > 2:
                    return text
        # data-track-label 属性匹配
        for a in card.find_all("a", attrs={"data-track-label": True}):
            label = a.get("data-track-label", "")
            if label and re.search(r"journal", str(a.get("class", [])), re.I):
                text = self._clean_journal_text(label)
                if text:
                    return text
        # badge/tag 样式
        badge = card.find(class_=re.compile(r"badge|tag", re.I))
        if badge:
            text = self._clean_journal_text(badge.get_text(' ', strip=True))
            if text and 3 < len(text) < 80:
                if any(j.lower() in text.lower() for j in COMMON_JOURNALS):
                    return text
        # 全卡片文本匹配常见期刊名
        card_text = card.get_text(' ', strip=True)
        for journal in COMMON_JOURNALS:
            if journal.lower() in card_text.lower():
                return journal
        # header/meta 区域查找：优先找包含期刊特征关键词的文本
        header = card.find("header") or card.find("div", class_=re.compile(r"header|meta", re.I))
        if header:
            for child in header.find_all(["span", "a", "p"]):
                text = self._clean_journal_text(child.get_text(' ', strip=True))
                if text and 5 < len(text) < 80 and not re.match(r"^\d+$", text):
                    if self._is_likely_journal_name(text):
                        return text
            # 如果 header 中没找到特征关键词，回退取第一个看起来像期刊名的文本
            for child in header.find_all(["span", "a", "p"]):
                text = self._clean_journal_text(child.get_text(' ', strip=True))
                if text and 5 < len(text) < 80 and not re.match(r"^\d+$", text):
                    if not re.search(r'\b(?:19|20)\d{2}\b', text) and \
                       not re.match(r'^[\d,\s]+$', text) and \
                       not re.match(r'^[A-Z][a-z]+ \d+', text) and \
                       not re.match(r'^(?:Research|Article|Review|Letter|Comment|News|Editorial|Open Access|Published|Volume)\b', text, re.I):
                        return text
        # 遍历所有 span/a/div 匹配已知期刊特征
        for elem in card.find_all(["span", "a", "div"]):
            text = self._clean_journal_text(elem.get_text(' ', strip=True))
            if text and 4 < len(text) < 100:
                if self._is_likely_journal_name(text):
                    if not re.match(r"^\d{4}$", text) and not re.match(r"^\d+-\d+$", text):
                        return text
        # 最后回退：从所有可见文本中找包含 "&" 的学术期刊名（如 Microsystems & Nanoengineering）
        for elem in card.find_all(["span", "a", "div", "p", "li"]):
            text = elem.get_text(' ', strip=True)
            if text and 8 < len(text) < 100 and '&' in text:
                clean = self._clean_journal_text(text)
                if clean and 5 < len(clean) < 80 and not re.search(r'\b(?:19|20)\d{2}\b', clean):
                    if self._is_likely_journal_name(clean) or re.search(r'[A-Z][a-z]+ & [A-Z]', clean):
                        return clean
        return ""

    @staticmethod
    def _is_likely_journal_name(text):
        """判断文本是否像一个期刊名（而非作者、日期、文章类型、标题等）"""
        if not text:
            return False
        # 排除明显的文章标题特征
        if len(text) > 70:
            return False
        # 以小写冠词/介词开头 → 很可能是标题
        if re.match(r'^(a|an|the|on|in|to|for|of|with|from|by|and|or)\b', text, re.I):
            return False
        # 期刊名常见特征关键词（必须是期刊名中出现的组合，而非泛词）
        journal_keywords = [
            "nature", "science", "journal", "proceedings", "letters",
            "communications", "reports", "engineering", "medicine", "biology",
            "chemistry", "physics", "materials", "cell", "cancer",
            "genetics", "immunology", "neuroscience", "oncology", "biotechnology",
            "nanotechnology", "microbiology", "ecology", "evolution", "photonics",
            "electronics", "protocols", "methods", "biophysics", "informatics",
            "sustainability", "climate", "psychology", "microsystems", "nanoengineering",
            "dental", "dentistry", "surgery", "radiology", "pathology",
        ]
        low = text.lower()
        if any(kw in low for kw in journal_keywords):
            return True
        # 包含 & 符号的通常是期刊名（如 Microsystems & Nanoengineering）
        if '&' in text and 8 < len(text) < 60:
            return True
        # 首字母大写的多词组合（至少2个大写单词，且总词数不超过6个）
        words = text.split()
        cap_words = [w for w in words if w and w[0].isupper()]
        if 2 <= len(words) <= 6 and len(cap_words) >= 2:
            return True
        return False

    @staticmethod
    def _clean_journal_text(text):
        """清洗期刊名文本，去掉常见的元数据噪声"""
        if not text:
            return ""
        # 去掉常见前缀标签（循环处理，每次 trim 以支持连续多个前缀）
        prefixes = ["Research", "Open Access", "Article", "Review",
                    "Original", "Correspondence", "Comment", "Editorial",
                    "Perspective", "News", "Letter"]
        changed = True
        while changed:
            changed = False
            text = text.strip()
            for prefix in prefixes:
                if text.startswith(prefix):
                    text = text[len(prefix):]
                    changed = True
        # 去掉日期模式（如 "10 Jun 2026"、"June 2026"、"2026"）
        text = re.sub(r'\b\d{1,2}\s+\w{3,9}\s+\d{4}\b', '', text)
        text = re.sub(r'\b\w{3,9}\s+\d{4}\b', '', text)
        text = re.sub(r'\b\d{4}\b', '', text)
        # 去掉卷号/页码（如 "Volume: 5"、"P: 1-17"、"Vol.5"）
        text = re.sub(r'Volume:?\s*\d+', '', text, flags=re.I)
        text = re.sub(r'Vol\.?\s*\d+', '', text, flags=re.I)
        text = re.sub(r'P:\s*[\d\-]+', '', text)
        text = re.sub(r'pp?\.\s*[\d\-]+', '', text, flags=re.I)
        # 清理多余空白
        text = re.sub(r'\s+', ' ', text).strip()
        # 去掉首尾标点
        text = text.strip('·•,;:|- ')
        return text

    @staticmethod
    def _extract_journal_from_url(href):
        if not href:
            return ""
        # 1. 精确匹配映射表中的 key
        for key, journal in NATURE_JOURNAL_MAP.items():
            if f"/{key}/" in href or f"/articles/{key}-" in href:
                return journal
        # 2. 从文章ID前缀反查
        if "/articles/" in href:
            parts = href.split("/articles/")
            if len(parts) > 1:
                article_id = parts[1].split("/")[0]
                for key, journal in NATURE_JOURNAL_MAP.items():
                    if article_id.startswith(f"{key}-"):
                        return journal
                # 3. 回退：从文章ID前缀猜测（如 s44172-xxx-xxx → 尝试匹配 s44172）
                m = re.match(r'(s\d+)-', article_id)
                if m:
                    prefix = m.group(1)
                    for key, journal in NATURE_JOURNAL_MAP.items():
                        if key == prefix:
                            return journal
        # 4. 从URL路径提取期刊名slug（如 /natrevmats/ → Nature Reviews Materials）
        path_match = re.search(r'/([a-z]+)/', href)
        if path_match:
            slug = path_match.group(1)
            for key, journal in NATURE_JOURNAL_MAP.items():
                if key == slug:
                    return journal
        return ""

    @staticmethod
    def _extract_authors_from_card(card):
        elem = card.find(class_=re.compile(r"author", re.I))
        if elem:
            text = elem.get_text(strip=True)
            return text[:100] + "…" if len(text) > 100 else text
        return ""

    @staticmethod
    def _extract_snippet_from_card(card):
        # 尝试多种 class 名匹配（Nature 的 HTML 结构可能有多种命名）
        for cls_pattern in [r"excerpt", r"snippet", r"abstract",
                            r"description", r"summary", r"content"]:
            elem = card.find(class_=re.compile(cls_pattern, re.I))
            if elem:
                text = elem.get_text(strip=True)
                if len(text) > 10:
                    return text
        # 回退：取卡片内第一个 <p> 标签的文本（通常是摘要）
        for p in card.find_all("p"):
            text = p.get_text(strip=True)
            if len(text) > 30:
                return text
        return ""

    def _fetch_full_abstract(self, href, session=None):
        """访问文章详情页获取完整摘要和作者信息，返回 (abstract, authors) 元组"""
        from bs4 import BeautifulSoup
        if not href:
            return "", ""
        sess = session or self.session
        url = href if href.startswith("http") else self.BASE_URL + href
        try:
            resp = sess.get(url, timeout=20)
            if resp.status_code != 200:
                return "", ""
        except Exception:
            return "", ""

        soup = BeautifulSoup(resp.text, "html.parser")

        # 提取作者（从 meta 标签）
        authors = ""
        author_metas = soup.find_all('meta', attrs={'name': 'citation_author'})
        if author_metas:
            authors = ', '.join(m.get('content', '') for m in author_metas[:20])
            if len(author_metas) > 20:
                authors += ' et al.'

        # 尝试多种选择器匹配 Nature 文章页面的摘要区域
        abstract = ""
        abstract_selectors = [
            {'attrs': {'data-test': 'abstract'}},
            {'class_': re.compile(r'c-article-section__content', re.I)},
            {'id': re.compile(r'Abs\d+', re.I)},
            {'class_': re.compile(r'abstract', re.I)},
        ]
        for sel in abstract_selectors:
            elem = soup.find('div', **sel)
            if elem:
                # 取所有段落文本拼接
                paragraphs = elem.find_all('p')
                if paragraphs:
                    abstract = ' '.join(p.get_text(strip=True) for p in paragraphs)
                    if len(abstract) > 30:
                        break
                # 回退：直接取整个 div 的文本
                abstract = elem.get_text(' ', strip=True)
                if len(abstract) > 30:
                    break
                abstract = ""

        # 回退：查找 <h2>Abstract</h2> 后的兄弟元素
        if not abstract:
            for h2 in soup.find_all(['h2', 'h3']):
                if h2.get_text(strip=True).lower().startswith('abstract'):
                    parts = []
                    sibling = h2.find_next_sibling()
                    while sibling:
                        if sibling.name in ['h2', 'h3']:
                            break
                        t = sibling.get_text(' ', strip=True)
                        if t:
                            parts.append(t)
                        sibling = sibling.find_next_sibling()
                    if parts:
                        abstract = ' '.join(parts)
                    break

        return abstract, authors

    @staticmethod
    def _extract_year(soup, article_href):
        article_card = soup.find("a", href=article_href)
        if article_card:
            parent = article_card.find_parent()
            if parent:
                time_elem = parent.find("time")
                if time_elem:
                    dt = time_elem.get("datetime", "")
                    if dt:
                        try:
                            return int(dt.split("-")[0])
                        except (ValueError, IndexError):
                            pass
                    text = time_elem.get_text(strip=True)
                    m = re.search(r"\b(\d{4})\b", text)
                    if m:
                        return int(m.group(1))
        for card in soup.select("article, div.c-card, div[data-test='article-item']"):
            link = card.find("a", href=article_href)
            if link:
                time_elem = card.find("time")
                if time_elem:
                    dt = time_elem.get("datetime", "")
                    if dt:
                        try:
                            return int(dt.split("-")[0])
                        except (ValueError, IndexError):
                            pass
                    text = time_elem.get_text(strip=True)
                    m = re.search(r"\b(\d{4})\b", text)
                    if m:
                        return int(m.group(1))
        return None

    # ==================== 下载逻辑 ====================
    # 下载失败原因分类
    FAIL_REASON = {
        # HTTP 状态码类
        "403": "需机构订阅(403)",        # Forbidden - 机构未订阅
        "401": "需登录认证(401)",         # Unauthorized
        "404": "PDF链接不存在(404)",      # Not Found
        "429": "请求过于频繁(429)",       # Rate Limited
        "500": "服务器内部错误(500)",     # Server Error
        "503": "服务暂不可用(503)",       # Service Unavailable
        # 网络类
        "timeout": "网络请求超时",
        "connection": "网络连接错误",
        "dns": "DNS解析失败",
        # 内容类
        "not_pdf": "返回内容非PDF",
        "html_redirect": "被重定向到HTML页面",
        "too_small": "下载文件过小(无效PDF)",
        "write_failed": "文件写入失败",
        # Sci-Hub 类
        "scihub_all_failed": "Sci-Hub所有镜像均失败",
        "scihub_no_doi": "无法提取DOI",
        # 其他
        "unknown": "未知错误",
        "cancelled": "任务已取消",
    }

    @staticmethod
    def _classify_http_error(status_code):
        """根据 HTTP 状态码返回分类失败原因"""
        code_map = {
            401: "需登录认证(401)",
            403: "需机构订阅(403)",
            404: "PDF链接不存在(404)",
            429: "请求过于频繁(429)",
            500: "服务器内部错误(500)",
            502: "网关错误(502)",
            503: "服务暂不可用(503)",
        }
        if status_code in code_map:
            return code_map[status_code]
        if 400 <= status_code < 500:
            return f"客户端错误({status_code})"
        if 500 <= status_code < 600:
            return f"服务器错误({status_code})"
        return f"HTTP错误({status_code})"

    @staticmethod
    def _classify_fail_reason(status_code, content_type, exception_type, exception_msg):
        """
        统一分类失败原因，返回 (short_reason, long_reason)
        short_reason: 简短标签，用于表格显示
        long_reason: 详细原因，用于日志和导出
        """
        # 优先处理异常类型
        if exception_type:
            if exception_type == "Timeout":
                return ("网络请求超时", "请求超时，服务器未在60秒内响应")
            if exception_type == "ConnectionError":
                return ("网络连接错误", "连接Nature服务器失败，请检查网络或代理设置")
            if exception_type == "SSLError":
                return ("SSL证书错误", "SSL/TLS连接失败，请检查代理设置")
            if exception_type == "ProxyError":
                return ("代理连接失败", f"通过代理连接失败，请检查代理地址和端口")
            if exception_type == "DNSLookupError":
                return ("DNS解析失败", "域名解析失败，请检查DNS设置或网络连接")
            if exception_type == "TooManyRedirects":
                return ("重定向次数过多", "Nature页面重定向次数超限")
            if exception_type == "ChunkedEncodingError":
                return ("传输中断", "下载过程中网络连接中断")
            return ("网络错误", f"网络异常: {exception_msg[:80]}")

        # HTTP 状态码分类
        if status_code is not None:
            if status_code == 200:
                if content_type and "application/pdf" not in content_type:
                    if "text/html" in content_type:
                        return ("返回HTML页面", "Nature返回了HTML页面而非PDF，可能需要登录或订阅")
                    return ("返回非PDF内容", f"内容类型为 {content_type}，非PDF文件")
            if status_code in (401, 403):
                return ("需机构订阅", f"HTTP {status_code}: 该论文需要机构订阅或登录才能下载")
            if status_code == 404:
                return ("PDF不存在(404)", "该论文的PDF链接不存在，可能已被移除")
            if status_code == 429:
                return ("请求频繁被限(429)", "Nature检测到请求过于频繁，建议增加延迟时间")
            if 500 <= status_code < 600:
                return (f"服务器错误({status_code})", f"Nature服务器返回 {status_code} 错误，可能暂时不可用")
            return (f"HTTP {status_code}", f"Nature返回HTTP {status_code}，内容类型: {content_type or '未知'}")

        # 无状态码但有内容类型信息
        if content_type and "text/html" in content_type:
            return ("返回HTML页面", "Nature返回了HTML页面而非PDF，可能需要登录")

        return ("未知错误", exception_msg or "下载失败，原因未知")

    def _download_pdf(self, article_info, save_dir, start_year, end_year,
                      use_scihub, max_retries=2):
        article_url = article_info["href"]
        year = article_info.get("year")
        title = article_info.get("title", "unknown")
        article_id = article_url.split("/")[-1]
        pdf_url = f"https://www.nature.com/articles/{article_id}.pdf"

        clean_title = self._sanitize_filename(title)
        filename = f"{clean_title}.pdf"

        if year and start_year <= year <= end_year:
            year_dir = os.path.join(save_dir, str(year))
            journal_name = article_info.get("journal", "").strip()
            journal_name = self._sanitize_filename(journal_name) if journal_name else "未知期刊"
            journal_dir = os.path.join(year_dir, journal_name)
        else:
            journal_name = article_info.get("journal", "").strip()
            journal_name = self._sanitize_filename(journal_name) if journal_name else "未知期刊"
            journal_dir = os.path.join(save_dir, "unknown_year", journal_name)

        os.makedirs(journal_dir, exist_ok=True)
        filepath = os.path.join(journal_dir, filename)

        counter = 1
        original = filepath
        while os.path.exists(filepath):
            name, ext = os.path.splitext(original)
            filepath = f"{name}_{counter}{ext}"
            counter += 1

        last_short = None  # 简短原因（表格显示）
        last_long = None   # 详细原因（日志/导出）

        for attempt in range(max_retries + 1):
            if not self._is_running:
                article_info["fail_reason"] = "任务已取消"
                return False
            if attempt > 0:
                self._emit(self.on_log, f"  重试 ({attempt}/{max_retries}): {title[:60]}", "warning")
                time.sleep(3)
            try:
                self._emit(self.on_log, f"  下载: {pdf_url}", "info")
                article_page_url = pdf_url.replace(".pdf", "")

                dl_headers = self.HEADERS.copy()
                dl_headers["Referer"] = article_page_url
                pdf_resp = self.session.get(pdf_url, headers=dl_headers, timeout=60,
                                            allow_redirects=True, stream=True)
                content_type = pdf_resp.headers.get("Content-Type", "")
                self._emit(self.on_log, f"    状态码: {pdf_resp.status_code}, 类型: {content_type[:50]}", "info")

                if "application/pdf" in content_type and pdf_resp.status_code == 200:
                    result = self._save_pdf_stream(pdf_resp, filepath, article_info)
                    pdf_resp.close()
                    if result:
                        article_info["local_path"] = filepath
                        return True
                    last_short = "文件过小"
                    last_long = "下载的文件小于1KB，可能是无效PDF"
                    continue
                else:
                    # 尝试从 HTML 页面提取真实 PDF URL
                    if "text/html" in content_type:
                        real_url = self._try_extract_pdf_from_html(pdf_resp.content, pdf_url)
                        pdf_resp.close()
                        if real_url:
                            self._emit(self.on_log, f"    从HTML提取到PDF链接，尝试下载...", "info")
                            pdf_resp2 = self.session.get(real_url, headers=dl_headers, timeout=60,
                                                         allow_redirects=True, stream=True)
                            ct2 = pdf_resp2.headers.get("Content-Type", "")
                            if "application/pdf" in ct2 and pdf_resp2.status_code == 200:
                                result = self._save_pdf_stream(pdf_resp2, filepath, article_info)
                                pdf_resp2.close()
                                if result:
                                    article_info["local_path"] = filepath
                                    return True
                                last_short = "文件过小"
                                last_long = "从HTML提取的PDF文件小于1KB"
                                continue
                            else:
                                pdf_resp2.close()
                                last_short, last_long = self._classify_fail_reason(
                                    pdf_resp2.status_code, ct2, None, None)
                    else:
                        pdf_resp.close()

                    # 非 HTML 或无法提取 PDF
                    if last_short is None:
                        last_short, last_long = self._classify_fail_reason(
                            pdf_resp.status_code, content_type, None, None)

                    self._emit(self.on_log,
                               f"  无法下载: {last_short} - {last_long}", "warning")

            except requests.exceptions.Timeout:
                last_short, last_long = "网络请求超时", "连接Nature服务器超时(60秒)，请检查网络或使用代理"
                self._emit(self.on_log, f"  下载超时 (attempt {attempt + 1})", "danger")
            except requests.exceptions.ConnectionError as e:
                last_short, last_long = self._classify_fail_reason(
                    None, None, "ConnectionError", str(e))
                self._emit(self.on_log, f"  连接错误 (attempt {attempt + 1}): {last_long}", "danger")
            except requests.exceptions.SSLError:
                last_short, last_long = "SSL证书错误", "SSL/TLS连接失败，请检查代理或证书设置"
                self._emit(self.on_log, f"  SSL错误 (attempt {attempt + 1})", "danger")
            except requests.exceptions.TooManyRedirects:
                last_short, last_long = "重定向过多", "页面重定向次数超限，可能是反爬虫机制"
                self._emit(self.on_log, f"  重定向过多 (attempt {attempt + 1})", "danger")
            except requests.exceptions.ChunkedEncodingError:
                last_short, last_long = "传输中断", "下载过程中连接被中断"
                self._emit(self.on_log, f"  传输中断 (attempt {attempt + 1})", "danger")
            except Exception as e:
                last_short, last_long = self._classify_fail_reason(
                    None, None, type(e).__name__, str(e))
                self._emit(self.on_log, f"  下载出错 ({type(e).__name__}): {e}", "danger")

        # 设置失败原因
        article_info["fail_reason"] = last_short or "未知错误"
        article_info["fail_reason_detail"] = last_long or "下载失败，原因未知"

        if use_scihub:
            self._emit(self.on_log, "  直连失败，尝试 Sci-Hub...", "info")
            if self._download_from_scihub(article_info, filepath):
                article_info.pop("fail_reason", None)
                article_info.pop("fail_reason_detail", None)
                article_info["local_path"] = filepath
                return True
            else:
                # Sci-Hub 也失败了，恢复 Nature 直连的失败原因
                article_info["fail_reason"] = last_short or "未知错误"
                article_info["fail_reason_detail"] = (last_long or "下载失败") + " (Sci-Hub也失败)"

        self._log_failed(article_info, save_dir)
        return False

    def _save_pdf_stream(self, pdf_resp, filepath, article_info):
        """流式写入 PDF，返回是否成功"""
        total_size = int(pdf_resp.headers.get('Content-Length', 0))
        downloaded = 0
        t0 = time.time()
        with open(filepath, "wb") as f:
            for chunk in pdf_resp.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
                    downloaded += len(chunk)
                    elapsed = time.time() - t0
                    if elapsed > 0:
                        self._emit(self.on_progress_detail,
                                   self._format_speed(downloaded / elapsed),
                                   downloaded,
                                   total_size)
        if downloaded < 1024:
            if os.path.exists(filepath):
                os.remove(filepath)
            return False
        article_info["file_size"] = downloaded
        self._emit(self.on_log,
                   f"  下载成功: {os.path.basename(filepath)} ({downloaded / 1024:.1f} KB)",
                   "success")
        return True

    def _try_extract_pdf_from_html(self, content_bytes, original_pdf_url):
        html = content_bytes.decode('utf-8', errors='ignore')
        patterns = [r'href="([^"]*\.pdf[^"]*)"', r'data-pdf-url="([^"]+)"',
                    r'pdfUrl\s*=\s*["\']([^"\']+)["\']']
        for pat in patterns:
            matches = re.findall(pat, html)
            if matches:
                url = matches[0]
                if url.startswith('/'):
                    url = f"https://www.nature.com{url}"
                elif not url.startswith('http'):
                    url = f"https://www.nature.com/{url}"
                if url != original_pdf_url:
                    return url
        return None

    # ==================== Sci-Hub ====================
    def _extract_doi(self, article_info):
        href = article_info.get("href", "")
        if not href or "/articles/" not in href:
            return ""
        article_id = href.split("/articles/")[-1].split("?")[0].split("#")[0]
        if article_id.endswith(".pdf"):
            article_id = article_id[:-4]
        return f"10.1038/{article_id}" if article_id else ""

    def _download_from_scihub(self, article_info, filepath):
        from bs4 import BeautifulSoup
        doi = self._extract_doi(article_info)
        if not doi:
            self._emit(self.on_log, "    [Sci-Hub] 无法提取 DOI", "warning")
            return False
        self._emit(self.on_log, f"    [Sci-Hub] DOI: {doi}", "info")

        for mirror in SCIHUB_MIRRORS:
            if not self._is_running:
                return False
            resp = None
            try:
                self._emit(self.on_log, f"    [Sci-Hub] 尝试: {mirror}", "info")
                resp = self.session.get(f"{mirror}/{doi}", timeout=30, allow_redirects=True, stream=True)
                if resp.status_code != 200:
                    continue
                ct = resp.headers.get("Content-Type", "")

                if "application/pdf" in ct:
                    # 先检查 Content-Length，避免下载过大文件
                    content_length = resp.headers.get("Content-Length")
                    if content_length and int(content_length) < 1024:
                        continue
                    # 流式写入，避免大文件占满内存
                    total = 0
                    with open(filepath, "wb") as f:
                        for chunk in resp.iter_content(chunk_size=8192):
                            if chunk:
                                f.write(chunk)
                                total += len(chunk)
                    if total < 1024:
                        try:
                            os.remove(filepath)
                        except Exception:
                            pass
                        continue
                    article_info["file_size"] = total
                    self._emit(self.on_log, f"    [Sci-Hub] 成功 ({total / 1024:.1f} KB)", "success")
                    return True

                if "text/html" in ct:
                    soup = BeautifulSoup(resp.text, "html.parser")
                    pdf_url = None
                    embed = soup.find("embed", id="pdf")
                    if embed and embed.get("src"):
                        pdf_url = embed["src"]
                    if not pdf_url:
                        iframe = soup.find("iframe", id="pdf")
                        if iframe and iframe.get("src"):
                            pdf_url = iframe["src"]
                    if not pdf_url:
                        for a in soup.find_all("a", href=True):
                            if ".pdf" in a["href"].lower():
                                pdf_url = a["href"]
                                break
                    if not pdf_url:
                        continue
                    if pdf_url.startswith("//"):
                        pdf_url = "https:" + pdf_url
                    elif pdf_url.startswith("/"):
                        pdf_url = mirror + pdf_url

                    pdf_resp = self.session.get(pdf_url, timeout=60, allow_redirects=True, stream=True)
                    if pdf_resp.status_code != 200:
                        pdf_resp.close()
                        continue
                    result = self._save_pdf_stream(pdf_resp, filepath, article_info)
                    pdf_resp.close()
                    if result:
                        return True
            except Exception as e:
                self._emit(self.on_log, f"    [Sci-Hub] {mirror} 出错: {e}", "warning")
                continue
            finally:
                if resp is not None:
                    try:
                        resp.close()
                    except Exception:
                        pass

        self._emit(self.on_log, "    [Sci-Hub] 所有镜像均失败", "danger")
        return False

    # ==================== 工具方法 ====================
    @staticmethod
    def _sanitize_filename(title):
        for c in '<>:"/\\|?*':
            title = title.replace(c, '')
        title = title.strip()
        return title[:200] if len(title) > 200 else title

    @staticmethod
    def _format_speed(bps):
        if bps < 1024:
            return f"{bps:.0f} B/s"
        elif bps < 1024 * 1024:
            return f"{bps / 1024:.1f} KB/s"
        return f"{bps / (1024 * 1024):.2f} MB/s"

    @staticmethod
    def _format_size(b):
        if b < 1024:
            return f"{b} B"
        elif b < 1024 * 1024:
            return f"{b / 1024:.1f} KB"
        return f"{b / (1024 * 1024):.2f} MB"

    def _log_failed(self, article_info, save_dir):
        log_path = os.path.join(save_dir, "无法下载的论文.txt")
        with open(log_path, "a", encoding="utf-8") as f:
            title = article_info.get("title", "未知标题")
            year = article_info.get("year", "未知年份")
            url = self.BASE_URL + article_info["href"]
            f.write(f"【{year}】{title}\n{url}\n\n")
