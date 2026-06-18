"""
Nature 论文下载器 - Flask Web 应用（多用户会话隔离版）
"""
import os
import re
import json
import time
import uuid
import threading
import zipfile
import tempfile
import requests
from datetime import datetime
from flask import Flask, render_template, request, jsonify, send_from_directory, Response, session as flask_session
from flask_socketio import SocketIO, join_room

from config import (CONFIG_FILE, HISTORY_FILE, SEARCH_HISTORY_FILE,
                    KEYWORD_SETS_FILE, DEFAULT_KEYWORDS, JOURNAL_METRICS_CACHE_FILE)
from core import PaperEngine

# ===================== App 初始化 =====================
app = Flask(__name__)
app.config['TEMPLATES_AUTO_RELOAD'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

# ===================== 会话目录 =====================
SESSIONS_DIR = "sessions"
os.makedirs(SESSIONS_DIR, exist_ok=True)

# SECRET_KEY 持久化：重启后已有 session cookie 仍然有效
_secret_file = os.path.join(SESSIONS_DIR, ".secret_key")
try:
    if os.path.exists(_secret_file):
        with open(_secret_file, 'r') as _f:
            app.config['SECRET_KEY'] = _f.read().strip()
    else:
        app.config['SECRET_KEY'] = os.urandom(24).hex()
        with open(_secret_file, 'w') as _f:
            _f.write(app.config['SECRET_KEY'])
except Exception:
    app.config['SECRET_KEY'] = os.urandom(24).hex()

socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading',
                    manage_session=False)

# ===================== 共享资源（所有用户共用） =====================
download_history = []
_journal_metrics_cache = {}

# 共享资源线程锁
_history_lock = threading.Lock()
_metrics_lock = threading.Lock()
_sessions_lock = threading.Lock()


# ===================== JSON 工具 =====================
def _load_json(path, default=None):
    try:
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)
    except Exception:
        pass
    return default


def _save_json(path, data):
    try:
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# ===================== 共享资源管理 =====================
def _load_journal_metrics():
    global _journal_metrics_cache
    try:
        if os.path.exists(JOURNAL_METRICS_CACHE_FILE):
            with open(JOURNAL_METRICS_CACHE_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, dict):
                with _metrics_lock:
                    _journal_metrics_cache = data
    except Exception:
        pass


def _save_journal_metrics():
    try:
        with _metrics_lock:
            with open(JOURNAL_METRICS_CACHE_FILE, 'w', encoding='utf-8') as f:
                json.dump(_journal_metrics_cache, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def _load_history():
    global download_history
    with _history_lock:
        download_history = _load_json(HISTORY_FILE, [])


def _save_to_history(article):
    """将下载记录追加到共享历史（线程安全）"""
    file_path = article.get('local_path', '')
    if not file_path:
        save_dir = _load_json(CONFIG_FILE, {}).get('save_dir', 'papers')
        year = article.get('year', 'unknown_year')
        journal = article.get('journal', '未知期刊')
        title = article.get('title', 'unknown')
        for c in '<>:"/\\|?*':
            title = title.replace(c, '')
        title = title.strip()[:200]
        file_path = os.path.join(save_dir, str(year), journal, f"{title}.pdf")

    record = {
        'title': article.get('title', ''),
        'year': article.get('year', ''),
        'journal': article.get('journal', ''),
        'download_time': time.strftime('%Y-%m-%d %H:%M:%S'),
        'file_size': article.get('file_size', 0),
        'file_path': file_path,
        'href': article.get('href', ''),
    }
    with _history_lock:
        download_history.append(record)
        _save_json(HISTORY_FILE, download_history)


# ===================== 用户会话容器 =====================
class UserSession:
    """每个浏览器用户的独立会话容器"""

    def __init__(self, user_id):
        self.user_id = user_id
        self.engine = PaperEngine()
        self.articles_data = []
        self.stats = {'found': 0, 'downloaded': 0, 'failed': 0, 'skipped': 0}
        self._session_timer = None
        self._last_active = time.time()
        self._setup_callbacks()

    def _setup_callbacks(self):
        """为该用户的引擎注册回调，所有 emit 都发送到用户的 room"""
        uid = self.user_id
        us = self  # 闭包捕获 self 引用

        def on_log(msg, level):
            socketio.emit('log', {'msg': msg, 'level': level}, room=uid)

        def on_progress(current, total, filename):
            socketio.emit('progress', {'current': current, 'total': total, 'filename': filename}, room=uid)

        def on_progress_detail(speed, downloaded, total_size):
            socketio.emit('progress_detail', {'speed': speed, 'downloaded': downloaded, 'total_size': total_size}, room=uid)

        def on_phase(phase):
            socketio.emit('phase', {'phase': phase}, room=uid)

        def on_article_found(article):
            # 自动派生 DOI
            href = article.get('href', '')
            if '/articles/' in href and not article.get('doi'):
                article_id = href.split('/articles/')[-1].split('?')[0].split('#')[0]
                if article_id:
                    article['doi'] = f'10.1038/{article_id}'
            # 附加期刊指标
            journal = (article.get('journal') or '').strip()
            if journal:
                with _metrics_lock:
                    if journal in _journal_metrics_cache:
                        article['_journal_metrics'] = _journal_metrics_cache[journal]
            us.articles_data.append(article)
            us.stats['found'] = len(us.articles_data)
            socketio.emit('article_found', article, room=uid)
            socketio.emit('stats', us.stats, room=uid)
            us._throttled_save()

        def on_download_result(article, status):
            href = article.get('href', '')
            for a in us.articles_data:
                if a.get('href') == href:
                    a['download_status'] = status
                    if article.get('file_size'):
                        a['file_size'] = article['file_size']
                    if article.get('fail_reason'):
                        a['fail_reason'] = article['fail_reason']
                    if article.get('fail_reason_detail'):
                        a['fail_reason_detail'] = article['fail_reason_detail']
                    if article.get('local_path'):
                        a['local_path'] = article['local_path']
                    break
            if status == 'success':
                us.stats['downloaded'] = us.stats.get('downloaded', 0) + 1
                _save_to_history(article)
            elif status == 'failed':
                us.stats['failed'] = us.stats.get('failed', 0) + 1
            elif status in ('exists', 'skipped'):
                us.stats['skipped'] = us.stats.get('skipped', 0) + 1
            socketio.emit('download_result', {'article': article, 'status': status}, room=uid)
            socketio.emit('stats', us.stats, room=uid)
            us._throttled_save()

        def on_stats(found, downloaded, failed, skipped):
            us.stats.update({'found': found, 'downloaded': downloaded, 'failed': failed, 'skipped': skipped})
            socketio.emit('stats', us.stats, room=uid)

        def on_eta(eta_str):
            socketio.emit('eta', {'eta': eta_str}, room=uid)

        def on_current_file(index, total, title):
            socketio.emit('current_file', {'index': index, 'total': total, 'title': title}, room=uid)

        def on_finished(summary):
            socketio.emit('finished', summary, room=uid)
            us._save()  # 任务结束时立即保存

        self.engine.on_log = on_log
        self.engine.on_progress = on_progress
        self.engine.on_progress_detail = on_progress_detail
        self.engine.on_phase = on_phase
        self.engine.on_article_found = on_article_found
        self.engine.on_download_result = on_download_result
        self.engine.on_stats = on_stats
        self.engine.on_eta = on_eta
        self.engine.on_current_file = on_current_file
        self.engine.on_finished = on_finished

    # --- 会话持久化 ---
    @property
    def _session_file(self):
        return os.path.join(SESSIONS_DIR, f"session_{self.user_id}.json")

    def _save(self):
        """将当前文章数据和统计持久化到用户专属文件"""
        try:
            _save_json(self._session_file, {
                'articles': self.articles_data,
                'stats': self.stats,
                'timestamp': datetime.now().isoformat(),
            })
        except Exception:
            pass

    def _load(self):
        """从用户专属文件恢复会话数据"""
        try:
            if os.path.exists(self._session_file):
                with open(self._session_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                self.articles_data = data.get('articles', [])
                saved_stats = data.get('stats', {})
                if saved_stats:
                    self.stats.update(saved_stats)
                if self.articles_data:
                    print(f"  用户 {self.user_id[:8]} 已恢复会话: {len(self.articles_data)} 篇文章")
        except Exception:
            pass

    def _throttled_save(self):
        """节流保存会话，1秒内多次调用只保存一次"""
        if self._session_timer is not None:
            self._session_timer.cancel()
        self._session_timer = threading.Timer(1.0, self._save)
        self._session_timer.daemon = True
        self._session_timer.start()


# ===================== 会话管理器 =====================
_user_sessions = {}


def get_or_create_session():
    """从 Flask session cookie 获取 user_id，不存在则创建"""
    uid = flask_session.get('user_id')
    if not uid:
        uid = uuid.uuid4().hex[:12]
        flask_session['user_id'] = uid
    with _sessions_lock:
        if uid not in _user_sessions:
            us = UserSession(uid)
            us._load()  # 从磁盘恢复
            _user_sessions[uid] = us
            print(f"  新用户会话: {uid[:8]}")
    _user_sessions[uid]._last_active = time.time()
    return _user_sessions[uid]


def _reap_stale_sessions():
    """清理超过 2 小时不活跃且引擎未运行的会话"""
    now = time.time()
    with _sessions_lock:
        stale = [uid for uid, us in _user_sessions.items()
                 if now - us._last_active > 7200 and not us.engine.is_running]
        for uid in stale:
            _user_sessions.pop(uid, None)
            print(f"  清理过期会话: {uid[:8]}")


# 定期清理（每 30 分钟）
def _schedule_reaper():
    _reap_stale_sessions()
    t = threading.Timer(1800, _schedule_reaper)
    t.daemon = True
    t.start()


# ===================== Flask 钩子 =====================
@app.before_request
def ensure_user_id():
    if 'user_id' not in flask_session:
        flask_session['user_id'] = uuid.uuid4().hex[:12]


# ===================== SocketIO 事件 =====================
@socketio.on('connect')
def handle_connect():
    # 优先从 query parameter 获取 user_id（解决 cookie 时序问题）
    query_uid = request.args.get('user_id')
    cookie_uid = flask_session.get('user_id')

    # 以 query param 为准，同步到 flask_session
    if query_uid:
        uid = query_uid
        if uid != cookie_uid:
            flask_session['user_id'] = uid
    elif cookie_uid:
        uid = cookie_uid
    else:
        uid = uuid.uuid4().hex[:12]
        flask_session['user_id'] = uid

    join_room(uid)
    get_or_create_session()
    print(f"  客户端连接: {uid[:8]}")


# ===================== 路由 =====================
@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/session-id', methods=['GET'])
def api_session_id():
    """返回当前用户的 session ID（供 SocketIO 连接使用）"""
    get_or_create_session()  # 确保 user_id 已生成
    return jsonify({'user_id': flask_session.get('user_id', '')})


@app.route('/papers/<path:filepath>')
def serve_paper(filepath):
    us = get_or_create_session()
    save_dir = _get_user_save_dir(us.user_id)
    save_dir_abs = os.path.abspath(save_dir)
    requested_path = os.path.abspath(os.path.join(save_dir_abs, filepath))
    if not requested_path.startswith(save_dir_abs + os.sep) and requested_path != save_dir_abs:
        return jsonify({'ok': False, 'error': '禁止访问'}), 403
    filename = os.path.basename(filepath)
    return send_from_directory(save_dir_abs, filepath, as_attachment=True, download_name=filename)


# --- 搜索/下载 API ---
@app.route('/api/search', methods=['POST'])
def api_search():
    us = get_or_create_session()
    if us.engine.is_running:
        return jsonify({'ok': False, 'error': '任务正在运行中'})

    data = request.json or {}
    us.articles_data = []
    us.stats = {'found': 0, 'downloaded': 0, 'failed': 0, 'skipped': 0}

    keywords = data.get('keywords', [])
    _add_to_search_history(keywords)

    ok = us.engine.start_task(
        mode='search',
        keywords=keywords,
        start_year=data.get('start_year', 2021),
        end_year=data.get('end_year', 2026),
        save_dir=data.get('save_dir', 'papers'),
        delay=data.get('delay', 2),
        max_pages=data.get('max_pages', 5),
        auto_translate=data.get('auto_translate', True),
        use_scihub=data.get('use_scihub', False),
        proxy=data.get('proxy', ''),
        search_mode=data.get('search_mode', 'any'),
        keyword_filter=data.get('keyword_filter', True),
        article_type=data.get('article_type', ''),
    )
    return jsonify({'ok': ok})


@app.route('/api/download', methods=['POST'])
def api_download():
    us = get_or_create_session()
    if us.engine.is_running:
        return jsonify({'ok': False, 'error': '任务正在运行中'})

    data = request.json or {}
    selected = data.get('articles', [])
    if not selected:
        return jsonify({'ok': False, 'error': '未选择文章'})

    us.stats['downloaded'] = 0
    us.stats['failed'] = 0
    us.stats['skipped'] = 0

    for sel in selected:
        href = sel.get('href', '')
        for a in us.articles_data:
            if a.get('href') == href:
                a['download_status'] = 'pending'
                break

    ok = us.engine.start_task(
        mode='download',
        start_year=data.get('start_year', 2021),
        end_year=data.get('end_year', 2026),
        save_dir=data.get('save_dir', 'papers'),
        delay=data.get('delay', 2),
        articles_to_download=selected,
        use_scihub=data.get('use_scihub', False),
        proxy=data.get('proxy', ''),
    )
    return jsonify({'ok': ok})


@app.route('/api/download-all', methods=['POST'])
def api_download_all():
    us = get_or_create_session()
    if us.engine.is_running:
        return jsonify({'ok': False, 'error': '任务正在运行中'})

    data = request.json or {}
    us.articles_data = []
    us.stats = {'found': 0, 'downloaded': 0, 'failed': 0, 'skipped': 0}

    keywords = data.get('keywords', [])
    _add_to_search_history(keywords)

    ok = us.engine.start_task(
        mode='search_and_download',
        keywords=keywords,
        start_year=data.get('start_year', 2021),
        end_year=data.get('end_year', 2026),
        save_dir=data.get('save_dir', 'papers'),
        delay=data.get('delay', 2),
        max_pages=data.get('max_pages', 5),
        auto_translate=data.get('auto_translate', True),
        use_scihub=data.get('use_scihub', False),
        proxy=data.get('proxy', ''),
        search_mode=data.get('search_mode', 'any'),
        keyword_filter=data.get('keyword_filter', True),
        article_type=data.get('article_type', ''),
    )
    return jsonify({'ok': ok})


@app.route('/api/stop', methods=['POST'])
def api_stop():
    us = get_or_create_session()
    us.engine.stop()
    return jsonify({'ok': True})


@app.route('/api/force-stop', methods=['POST'])
def api_force_stop():
    us = get_or_create_session()
    us.engine.stop()
    # 如果处于暂停状态，先解除暂停让线程能退出循环
    us.engine._is_paused = False
    us.engine._pause_event.set()
    try:
        us.engine.flush_translation_cache()
    except Exception:
        pass
    # 等待线程结束（最多3秒）
    if us.engine._thread and us.engine._thread.is_alive():
        us.engine._thread.join(timeout=3)
        # join 超时后清除线程引用，允许 start_task 创建新线程
        # 旧线程会在下次检查 _is_running 时自行退出
        if us.engine._thread and us.engine._thread.is_alive():
            us.engine._thread = None
    return jsonify({'ok': True})


@app.route('/api/pause', methods=['POST'])
def api_pause():
    us = get_or_create_session()
    data = request.json or {}
    if data.get('resume'):
        us.engine.resume()
    else:
        us.engine.pause()
    return jsonify({'ok': True})


@app.route('/api/status', methods=['GET'])
def api_status():
    us = get_or_create_session()
    return jsonify({
        'running': us.engine.is_running,
        'paused': us.engine._is_paused,
        'stats': us.stats,
        'article_count': len(us.articles_data),
        'user_id': us.user_id[:8],
    })


# --- 配置 API（per-user，首次从全局默认继承）---
def _user_config_file(user_id):
    return os.path.join(SESSIONS_DIR, f"config_{user_id}.json")


def _get_user_save_dir(user_id):
    """获取用户的保存目录：先查用户专属配置，再查全局配置"""
    cfg = _load_json(_user_config_file(user_id), None)
    if cfg is None:
        cfg = _load_json(CONFIG_FILE, {})
    return cfg.get('save_dir', 'papers')


# 搜索历史文件锁
_search_history_lock = threading.Lock()


@app.route('/api/config', methods=['GET'])
def api_get_config():
    us = get_or_create_session()
    # 先尝试加载用户专属配置，不存在则从全局默认继承
    cfg = _load_json(_user_config_file(us.user_id), None)
    if cfg is None:
        cfg = _load_json(CONFIG_FILE, None)
    if cfg is None:
        cfg = {}
    cfg.setdefault('keywords', list(DEFAULT_KEYWORDS))
    cfg.setdefault('start_year', 2021)
    cfg.setdefault('end_year', 2026)
    cfg.setdefault('max_pages', 5)
    cfg.setdefault('delay', 2)
    cfg.setdefault('save_dir', 'papers')
    cfg.setdefault('auto_translate', True)
    cfg.setdefault('use_scihub', False)
    cfg.setdefault('proxy', '')
    cfg.setdefault('search_mode', 'any')
    cfg.setdefault('keyword_filter', True)
    cfg.setdefault('article_type', '')
    return jsonify(cfg)


@app.route('/api/config', methods=['POST'])
def api_save_config():
    us = get_or_create_session()
    data = request.json or {}
    # 保存到用户专属配置文件
    _save_json(_user_config_file(us.user_id), data)
    return jsonify({'ok': True})


# --- 关键词集合 API（共享）---
@app.route('/api/keywords', methods=['GET'])
def api_get_keywords():
    return jsonify(_load_json(KEYWORD_SETS_FILE, {}))


@app.route('/api/keywords', methods=['POST'])
def api_save_keywords():
    data = request.json or {}
    _save_json(KEYWORD_SETS_FILE, data)
    return jsonify({'ok': True})


# --- 历史 API（共享）---
@app.route('/api/history', methods=['GET'])
def api_get_history():
    _load_history()
    with _history_lock:
        return jsonify(download_history[-200:])


@app.route('/api/history/clear', methods=['POST'])
def api_clear_history():
    global download_history
    with _history_lock:
        download_history = []
        _save_json(HISTORY_FILE, [])
    return jsonify({'ok': True})


# --- 文章数据 API（per-user，恢复会话）---
@app.route('/api/articles', methods=['GET'])
def api_get_articles():
    us = get_or_create_session()
    enriched = []
    for a in us.articles_data:
        article = dict(a)
        journal = (a.get('journal') or '').strip()
        if journal:
            with _metrics_lock:
                if journal in _journal_metrics_cache:
                    article['_journal_metrics'] = _journal_metrics_cache[journal]
        enriched.append(article)
    return jsonify({
        'articles': enriched,
        'stats': us.stats,
    })


# --- 预检已存在文件 ---
@app.route('/api/check-existing', methods=['POST'])
def api_check_existing():
    us = get_or_create_session()
    data = request.json or {}
    article_list = data.get('articles', [])
    save_dir = _get_user_save_dir(us.user_id)
    start_year = data.get('start_year', 2021)
    end_year = data.get('end_year', 2026)

    existing_hrefs = []
    for art in article_list:
        title = art.get('title', 'unknown')
        clean_title = us.engine._sanitize_filename(title)
        filename = clean_title + '.pdf'
        year = art.get('year')
        journal = art.get('journal', '').strip()
        journal_name = us.engine._sanitize_filename(journal) if journal else '未知期刊'

        if year and start_year <= year <= end_year:
            journal_dir = os.path.join(save_dir, str(year), journal_name)
        else:
            journal_dir = os.path.join(save_dir, 'unknown_year', journal_name)

        fp = os.path.join(journal_dir, filename)
        if os.path.exists(fp):
            existing_hrefs.append(art.get('href', ''))
            continue

        if os.path.isdir(journal_dir):
            stem, ext = os.path.splitext(clean_title)
            suffix_pattern = re.compile(r'^_\d+$')
            found = False
            for existing_file in os.listdir(journal_dir):
                if not existing_file.endswith(ext):
                    continue
                file_stem = existing_file[:-len(ext)] if ext else existing_file
                if file_stem == stem or (file_stem.startswith(stem) and suffix_pattern.match(file_stem[len(stem):])):
                    found = True
                    break
            if found:
                existing_hrefs.append(art.get('href', ''))

    return jsonify({'ok': True, 'existing': existing_hrefs})


# --- 文件下载 API ---
@app.route('/api/download-file', methods=['POST'])
def api_download_file():
    us = get_or_create_session()
    data = request.json or {}
    href = data.get('href', '')
    if not href:
        return jsonify({'ok': False, 'error': '缺少 href'})

    # 1. 在当前会话数据中查找 local_path
    save_dir = _get_user_save_dir(us.user_id)
    for a in us.articles_data:
        if a.get('href') == href:
            local_path = a.get('local_path', '')
            if local_path and os.path.isfile(local_path):
                save_dir_abs = os.path.abspath(save_dir)
                local_path_abs = os.path.abspath(local_path)
                if local_path_abs.startswith(save_dir_abs + os.sep) or local_path_abs == save_dir_abs:
                    rel = os.path.relpath(local_path_abs, save_dir_abs).replace('\\', '/')
                    return jsonify({'ok': True, 'url': '/papers/' + rel})
            break

    # 2. 回退: 根据参数在磁盘上搜索
    year = data.get('year')
    journal = data.get('journal', '').strip()
    title = data.get('title', '')
    for c in '<>:"/\\|?*':
        title = title.replace(c, '')
    title = title.strip()[:200]
    if not title:
        return jsonify({'ok': False, 'error': '缺少标题'})

    filename = f"{title}.pdf"
    journal_name = journal if journal else "未知期刊"
    if year:
        journal_dir = os.path.join(save_dir, str(year), journal_name)
    else:
        journal_dir = os.path.join(save_dir, "unknown_year", journal_name)

    if os.path.isfile(os.path.join(journal_dir, filename)):
        rel = os.path.join(str(year) if year else "unknown_year", journal_name, filename)
        return jsonify({'ok': True, 'url': '/papers/' + rel.replace('\\', '/')})

    if os.path.isdir(journal_dir):
        stem, ext = os.path.splitext(filename)
        try:
            for existing_file in os.listdir(journal_dir):
                if existing_file.startswith(stem) and existing_file.endswith(ext):
                    rel = os.path.join(str(year) if year else "unknown_year", journal_name, existing_file)
                    return jsonify({'ok': True, 'url': '/papers/' + rel.replace('\\', '/')})
        except OSError:
            pass

    return jsonify({'ok': False, 'error': '文件未找到'})


# --- 获取完整摘要 ---
@app.route('/api/fetch-abstract', methods=['POST'])
def api_fetch_abstract():
    us = get_or_create_session()
    data = request.json or {}
    href = data.get('href', '')
    if not href:
        return jsonify({'ok': False, 'error': '缺少 href'})

    proxy = data.get('proxy', '')
    s = requests.Session()
    s.headers.update(us.engine.HEADERS)
    if proxy:
        s.proxies = {"http": proxy, "https": proxy}

    abstract, authors = us.engine._fetch_full_abstract(href, session=s)

    result = {'ok': True}
    if abstract:
        result['abstract'] = abstract
    if authors:
        result['authors'] = authors
    if abstract or authors:
        return jsonify(result)
    return jsonify({'ok': False, 'error': '无法获取摘要'})


# --- DOI 解析 ---
def _resolve_doi_metadata(doi, proxy='', engine_ref=None):
    """解析 DOI 并提取文章元数据"""
    from bs4 import BeautifulSoup
    doi = doi.strip()
    if not doi:
        return False, {'error': '请输入 DOI'}
    if doi.startswith('http'):
        pass
    elif doi.startswith('10.'):
        doi = 'https://doi.org/' + doi
    else:
        return False, {'error': 'DOI 格式不正确，应为 10.xxxx/... 格式'}

    s = requests.Session()
    if engine_ref:
        s.headers.update(engine_ref.HEADERS)
    else:
        s.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
        })
    if proxy:
        s.proxies = {"http": proxy, "https": proxy}

    try:
        resp = s.get(doi, timeout=20, allow_redirects=True)
        real_url = resp.url
    except Exception as e:
        return False, {'error': f'DOI 解析失败: {e}'}

    if 'nature.com' not in real_url:
        return False, {'error': '当前仅支持 Nature 系列期刊的 DOI'}

    try:
        if resp.status_code != 200 or 'text/html' not in resp.headers.get('Content-Type', ''):
            resp = s.get(real_url, timeout=20)
        soup = BeautifulSoup(resp.text, "html.parser")

        title = ''
        h1 = soup.find('h1')
        if h1:
            title = h1.get_text(strip=True)
        if not title:
            meta = soup.find('meta', attrs={'name': 'citation_title'})
            if meta:
                title = meta.get('content', '')

        year = None
        meta_date = soup.find('meta', attrs={'name': 'citation_online_date'})
        if not meta_date:
            meta_date = soup.find('meta', attrs={'name': 'citation_publication_date'})
        if meta_date:
            try:
                year = int(meta_date.get('content', '').split('/')[0])
            except (ValueError, IndexError):
                pass

        href_path = '/' + '/'.join(real_url.split('nature.com/')[-1].split('/')[:3]) if 'nature.com/' in real_url else ''
        journal = ''
        if engine_ref:
            journal = engine_ref._extract_journal_from_url(href_path)
        if not journal:
            meta_j = soup.find('meta', attrs={'name': 'citation_journal_title'})
            if meta_j:
                journal = meta_j.get('content', '')

        authors = ''
        author_metas = soup.find_all('meta', attrs={'name': 'citation_author'})
        if author_metas:
            authors = ', '.join(m.get('content', '') for m in author_metas[:10])
            if len(author_metas) > 10:
                authors += ' et al.'

        abstract = ''
        for sel in [{'attrs': {'data-test': 'abstract'}},
                    {'class_': re.compile(r'c-article-section__content', re.I)},
                    {'id': re.compile(r'Abs\d+', re.I)},
                    {'class_': re.compile(r'abstract', re.I)}]:
            elem = soup.find('div', **sel)
            if elem:
                paragraphs = elem.find_all('p')
                if paragraphs:
                    abstract = ' '.join(p.get_text(strip=True) for p in paragraphs)
                else:
                    abstract = elem.get_text(' ', strip=True)
                if len(abstract) > 30:
                    break
                abstract = ''
        if not abstract:
            for h in soup.find_all(['h2', 'h3']):
                if h.get_text(strip=True).lower().startswith('abstract'):
                    parts = []
                    sib = h.find_next_sibling()
                    while sib and sib.name not in ['h2', 'h3']:
                        t = sib.get_text(' ', strip=True)
                        if t:
                            parts.append(t)
                        sib = sib.find_next_sibling()
                    if parts:
                        abstract = ' '.join(parts)
                    break
        if len(abstract) > 2000:
            abstract = abstract[:2000]

        article = {
            'href': href_path,
            'title': title,
            'year': year,
            'journal': journal,
            'authors': authors,
            'snippet': abstract,
            'doi': doi.replace('https://doi.org/', ''),
        }
        return True, article
    except Exception as e:
        return False, {'error': f'元数据提取失败: {e}'}


@app.route('/api/resolve-doi', methods=['POST'])
def api_resolve_doi():
    us = get_or_create_session()
    data = request.json or {}
    doi = data.get('doi', '').strip()
    proxy = data.get('proxy', '')
    ok, result = _resolve_doi_metadata(doi, proxy, engine_ref=us.engine)
    if ok:
        socketio.emit('log', {'msg': f'DOI 解析成功: {result["title"][:60]}', 'level': 'success'},
                      room=us.user_id)
        return jsonify({'ok': True, 'article': result})
    return jsonify({'ok': False, 'error': result.get('error', '未知错误')})


@app.route('/api/download-doi', methods=['POST'])
def api_download_doi():
    us = get_or_create_session()
    if us.engine.is_running:
        return jsonify({'ok': False, 'error': '任务正在运行中'})

    data = request.json or {}
    doi = data.get('doi', '').strip()
    if not doi:
        return jsonify({'ok': False, 'error': '请输入 DOI'})

    proxy = data.get('proxy', '')
    ok, result = _resolve_doi_metadata(doi, proxy, engine_ref=us.engine)
    if not ok:
        return jsonify({'ok': False, 'error': result.get('error', 'DOI 解析失败')})

    article = result
    if not article.get('href'):
        doi_clean = doi.replace('https://doi.org/', '')
        article_id = doi_clean.split('/')[-1] if '/' in doi_clean else doi_clean
        article['href'] = f'/articles/{article_id}'

    if data.get('auto_translate', False):
        translated = us.engine._translate_text(article.get('title', ''))
        if translated:
            article['translated_title'] = translated
        snippet = article.get('snippet', '')
        if snippet and len(snippet) > 10:
            article['translated_snippet'] = us.engine._translate_text(snippet)
        else:
            article['translated_snippet'] = ''
    else:
        article['translated_title'] = ''
        article['translated_snippet'] = ''

    us.articles_data.append(article)
    socketio.emit('article_found', article, room=us.user_id)
    socketio.emit('log', {'msg': f'DOI 解析成功: {article["title"][:60]}', 'level': 'success'},
                  room=us.user_id)
    us._save()

    ok = us.engine.start_task(
        mode='download',
        start_year=data.get('start_year', 2021),
        end_year=data.get('end_year', 2026),
        save_dir=data.get('save_dir', 'papers'),
        delay=data.get('delay', 2),
        articles_to_download=[article],
        use_scihub=data.get('use_scihub', False),
        proxy=proxy,
    )
    return jsonify({'ok': ok, 'article': article})


# --- 期刊指标查询（共享缓存）---
_LETPUB_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Referer': 'https://www.letpub.com.cn/index.php?page=journalapp',
}


def _query_letpub(journal):
    """从 LetPub 获取 JCR 影响因子和分区"""
    ac_url = 'https://www.letpub.com.cn/journalappAjaxXS.php'
    ac_data = None
    search_names = [journal]
    for prefix in ['npj ', 'Nature ']:
        if journal.startswith(prefix):
            search_names.append(journal[len(prefix):])
            break

    for name in search_names:
        try:
            ac_resp = requests.get(ac_url,
                params={'querytype': 'autojournal', 'term': name},
                headers=_LETPUB_HEADERS, timeout=10)
            ac_data = ac_resp.json()
            if ac_data:
                break
        except Exception:
            continue

    if not ac_data:
        return None, 'LetPub 未找到匹配期刊'

    journal_id = None
    for item in ac_data:
        if item.get('label', '').lower() == journal.lower():
            journal_id = item.get('id')
            break
    if journal_id is None:
        journal_id = ac_data[0].get('id')

    try:
        detail_url = f'https://www.letpub.com.cn/index.php?journalid={journal_id}&page=journalapp&view=detail'
        detail_resp = requests.get(detail_url, headers=_LETPUB_HEADERS, timeout=15)
        html = detail_resp.content.decode('utf-8', errors='replace')
    except Exception as e:
        return None, f'LetPub 详情页失败: {e}'

    if '您请求页面的速度过快' in html:
        return None, 'LetPub 频率限制'

    title_match = re.search(r'影响因子([\d.]+)分', html)
    if not title_match:
        return None, 'LetPub 页面未包含影响因子'

    if_value = float(title_match.group(1))

    chart_match = re.findall(r"name:'IF.*?data\s*:\s*\[([\d.,\s]+)\]", html, re.DOTALL)
    if chart_match:
        vals = [v.strip() for v in chart_match[0].split(',') if v.strip()]
        if vals:
            chart_current = float(vals[-1])
            if abs(if_value - chart_current) > 0.5:
                if_value = chart_current

    jcr_zone = None
    jif_rows = re.findall(
        r'<td[^>]*>([^<]+)</td>\s*'
        r'<td[^>]*>[^<]*(?:SCIE|SSCI|AHCI|ESCI|ESC)[^<]*</td>\s*'
        r'<td[^>]*>\s*(Q[1-4])\s*</td>',
        html
    )
    if jif_rows:
        jcr_zone = jif_rows[0][1]

    return {'if': if_value, 'jcr_zone': jcr_zone}, None


@app.route('/api/journal-metrics', methods=['POST'])
def api_journal_metrics():
    global _journal_metrics_cache
    data = request.json or {}
    journal = (data.get('journal') or '').strip()
    if not journal:
        return jsonify({'ok': False, 'error': '缺少期刊名称'})

    with _metrics_lock:
        if journal in _journal_metrics_cache:
            return jsonify({'ok': True, 'metrics': _journal_metrics_cache[journal]})

    letpub_data, letpub_err = _query_letpub(journal)

    if not letpub_data:
        return jsonify({'ok': False, 'error': letpub_err or 'LetPub 未找到该期刊'})

    metrics = {
        'name': journal,
        'jcr_if': letpub_data['if'],
        'jcr_zone': letpub_data.get('jcr_zone'),
    }

    with _metrics_lock:
        _journal_metrics_cache[journal] = metrics
    _save_journal_metrics()

    return jsonify({'ok': True, 'metrics': metrics})


# --- 论文被引次数（OpenAlex）---
@app.route('/api/paper-citations', methods=['POST'])
def api_paper_citations():
    data = request.json or {}
    dois = data.get('dois', [])
    if not dois:
        single_doi = (data.get('doi') or '').strip()
        if single_doi:
            dois = [single_doi]
    if not dois:
        return jsonify({'ok': False, 'error': '缺少 DOI'})

    results = {}
    for doi in dois:
        doi = doi.strip()
        if not doi:
            continue
        try:
            url = 'https://api.openalex.org/works'
            params = {
                'filter': f'doi:{doi}',
                'per_page': 1,
                'mailto': 'nature-downloader@example.com',
            }
            resp = requests.get(url, params=params, timeout=10)
            if resp.status_code == 200:
                resp_data = resp.json()
                works = resp_data.get('results', [])
                if works:
                    w = works[0]
                    results[doi] = {
                        'cited_by_count': w.get('cited_by_count', 0),
                        'title': w.get('title', ''),
                    }
                else:
                    results[doi] = {'cited_by_count': 0}
        except Exception:
            results[doi] = {'cited_by_count': -1}

    return jsonify({'ok': True, 'results': results})


# --- ZIP 打包下载 API ---
@app.route('/api/download-zip', methods=['GET'])
def api_download_zip():
    us = get_or_create_session()
    articles = [a for a in us.articles_data
                if a.get('download_status') in ('success', 'exists')]

    if not articles:
        return jsonify({'ok': False, 'error': '没有已下载的文章可以打包'}), 400

    tmp_fd, tmp_path = tempfile.mkstemp(suffix='.zip', prefix='nature_papers_')
    os.close(tmp_fd)

    added_count = 0
    try:
        with zipfile.ZipFile(tmp_path, 'w', zipfile.ZIP_STORED) as zf:
            for a in articles:
                local_path = a.get('local_path', '')
                if not local_path or not os.path.isfile(local_path):
                    continue

                year = str(a.get('year', 'unknown_year'))
                journal = a.get('journal', '').strip() or '未知期刊'
                for c in '<>:"/\\|?*':
                    journal = journal.replace(c, '')
                journal = journal.strip()[:100]

                original_name = os.path.basename(local_path)
                arcname = f"{year}/{journal}/{original_name}"

                counter = 1
                while arcname in zf.namelist():
                    stem, ext = os.path.splitext(original_name)
                    arcname = f"{year}/{journal}/{stem}_{counter}{ext}"
                    counter += 1

                zf.write(local_path, arcname)
                added_count += 1
    except Exception as e:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        return jsonify({'ok': False, 'error': f'打包失败: {e}'}), 500

    if added_count == 0:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        return jsonify({'ok': False, 'error': '没有找到可打包的 PDF 文件'}), 400

    def generate():
        chunk_size = 65536
        try:
            with open(tmp_path, 'rb') as f:
                while True:
                    chunk = f.read(chunk_size)
                    if not chunk:
                        break
                    yield chunk
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    filename = f'nature_papers_{added_count}_papers.zip'
    return Response(
        generate(),
        mimetype='application/zip',
        headers={
            'Content-Disposition': f'attachment; filename="{filename}"',
            'Content-Length': str(os.path.getsize(tmp_path)),
        }
    )


# --- 统计 API ---
@app.route('/api/stats', methods=['GET'])
def api_get_stats():
    us = get_or_create_session()
    year_counts = {}
    journal_counts = {}
    for a in us.articles_data:
        y = a.get('year')
        if y:
            year_counts[y] = year_counts.get(y, 0) + 1
        j = a.get('journal', '未知').strip()
        if j:
            journal_counts[j] = journal_counts.get(j, 0) + 1
    return jsonify({
        'stats': us.stats,
        'year_counts': year_counts,
        'journal_counts': journal_counts,
        'total': len(us.articles_data),
    })


# --- 搜索历史（共享）---
def _add_to_search_history(keywords):
    if not keywords:
        return
    with _search_history_lock:
        history = _load_json(SEARCH_HISTORY_FILE, [])
        keywords_str = ",".join(sorted(keywords))
        history = [h for h in history if h.get('keywords') != keywords_str]
        history.append({
            'keywords': keywords_str,
            'timestamp': datetime.now().isoformat(),
            'count': len(keywords),
        })
        _save_json(SEARCH_HISTORY_FILE, history[-20:])


@app.route('/api/search-history', methods=['GET'])
def api_get_search_history():
    return jsonify(_load_json(SEARCH_HISTORY_FILE, []))


@app.route('/api/search-history/clear', methods=['POST'])
def api_clear_search_history():
    with _search_history_lock:
        _save_json(SEARCH_HISTORY_FILE, [])
    return jsonify({'ok': True})


# ===================== 启动 =====================
if __name__ == '__main__':
    _load_history()
    _load_journal_metrics()
    os.makedirs('papers', exist_ok=True)
    _schedule_reaper()  # 启动会话清理定时器
    print("=" * 50)
    print("  Nature 论文下载器 Web 版（多用户模式）")
    print("  打开浏览器访问: http://127.0.0.1:5000")
    print("=" * 50)
    socketio.run(app, host='0.0.0.0', port=5000, debug=False)
