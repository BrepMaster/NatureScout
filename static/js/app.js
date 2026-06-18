/**
 * app.js - Nature 论文下载器 前端主逻辑
 */
(function () {
    'use strict';

    // =================== DOM 引用 ===================
    const $ = id => document.getElementById(id);

    // 统计
    const statFound = $('statFound');
    const statDownloaded = $('statDownloaded');
    const statFailed = $('statFailed');
    const statSkipped = $('statSkipped');

    // 进度
    const progressText = $('progressText');
    const progressBarFill = $('progressBarFill');
    const etaText = $('etaText');
    const speedLabel = $('speedLabel');
    const sizeLabel = $('sizeLabel');
    const currentFileLabel = $('currentFileLabel');
    const downloadStatsLabel = $('downloadStatsLabel');

    // 按钮
    const searchBtn = $('searchBtn');
    const downloadSelBtn = $('downloadSelBtn');
    const downloadAllBtn = $('downloadAllBtn');
    const pauseBtn = $('pauseBtn');
    const stopBtn = $('stopBtn');
    const configBtn = $('configBtn');
    const downloadZipBtn = $('downloadZipBtn');
    const retryFailedBtn = $('retryFailedBtn');
    const exportFailedBtn = $('exportFailedBtn');

    // 新增 UI 元素
    const sidebarToggle = $('sidebarToggle');
    const leftPanel = $('leftPanel');
    const quickToggle = $('quickToggle');
    const quickPanel = $('quickPanel');
    const quickArrow = $('quickArrow');
    const taskControls = $('taskControls');
    const moreBtn = $('moreBtn');
    const moreMenu = $('moreMenu');

    // 分页
    const pageFirstBtn = $('pageFirst');
    const pagePrevBtn = $('pagePrev');
    const pageNextBtn = $('pageNext');
    const pageLastBtn = $('pageLast');
    const pageInfo = $('pageInfo');

    // 关键词
    const kwInput = $('kwInput');
    const kwTags = $('kwTags');
    const kwCount = $('kwCount');
    const addKwBtn = $('addKwBtn');
    const clearKwBtn = $('clearKwBtn');
    const kwSetCombo = $('kwSetCombo');
    const saveKwSetBtn = $('saveKwSetBtn');
    const delKwSetBtn = $('delKwSetBtn');

    // 参数
    const startYear = $('startYear');
    const endYear = $('endYear');
    const maxPages = $('maxPages');
    const delay = $('delay');
    const saveDir = $('saveDir');
    const autoTranslate = $('autoTranslate');
    const useScihub = $('useScihub');
    const keywordFilter = $('keywordFilter');
    const proxyInput = $('proxyInput');
    const articleType = $('articleType');

    // 搜索历史
    const searchHistorySection = $('searchHistorySection');
    const searchHistoryChips = $('searchHistoryChips');
    const clearSearchHistoryBtn = $('clearSearchHistoryBtn');

    // DOI 直接下载
    const doiInput = $('doiInput');
    const doiDownloadBtn = $('doiDownloadBtn');
    const doiStatus = $('doiStatus');

    // 文章表格
    const articleBody = $('articleBody');
    const articleCount = $('articleCount');
    const headCheck = $('headCheck');
    const selectAllBtn = $('selectAllBtn');
    const deselectAllBtn = $('deselectAllBtn');
    const sortCombo = $('sortCombo');
    const filterYear = $('filterYear');
    const filterJournal = $('filterJournal');
    const resetFilterBtn = $('resetFilterBtn');

    // 日志
    const logArea = $('logArea');
    const clearLogBtn = $('clearLogBtn');

    // 历史
    const historyBody = $('historyBody');
    const clearHistoryBtn = $('clearHistoryBtn');

    // 模态框
    const detailModal = $('detailModal');
    const modalClose = $('modalClose');
    const modalBody = $('modalBody');

    // =================== 状态 ===================
    let articles = [];          // 全部文章
    let filteredArticles = [];  // 过滤后的
    let selectedSet = new Set(); // 选中的 href
    let keywords = [];          // 当前关键词列表
    let keywordSets = {};       // 关键词集合 {name: [kw1, kw2, ...]}
    let _kwSetSnapshot = '';    // 当前加载集合的快照（用于检测未保存变更）
    let isRunning = false;
    let isPaused = false;
    let currentPhase = '';
    let chartTimer = null;
    let _metricsTimer = null;  // 防抖：文章到达时延迟触发期刊指标获取
    let _fetchingMetrics = false;  // 锁：防止并发调用 fetchJournalMetrics
    let _fetchingCitations = false;  // 锁：防止并发调用 fetchPaperCitations
    let _bgGen = 0;               // 代数计数器：递增时取消所有后台批量请求
    let _stopTimer = null;          // 停止按钮的 setTimeout ID，新任务启动时清除
    const PAGE_SIZE = 50;
    let currentPage = 1;

    // =================== Toast 通知 ===================
    const toastContainer = $('toastContainer');
    function toast(msg, type) {
        type = type || 'info';
        const el = document.createElement('div');
        el.className = 'toast toast-' + type;
        const icons = { success: '✓', error: '✗', warning: '⚠', info: 'ℹ' };
        el.innerHTML = '<span>' + (icons[type] || '') + '</span><span>' + escHtml(msg) + '</span>';
        toastContainer.appendChild(el);
        setTimeout(() => { el.classList.add('toast-out'); setTimeout(() => el.remove(), 300); }, 4000);
    }

    // =================== 任务完成通知 ===================
    const finishOverlay = $('finishOverlay');
    const finishSummary = $('finishSummary');
    const finishStats = $('finishStats');
    const finishOkBtn = $('finishOkBtn');

    // 关闭完成弹窗
    function closeFinishModal() {
        finishOverlay.classList.remove('active');
    }
    finishOkBtn.addEventListener('click', closeFinishModal);
    finishOverlay.addEventListener('click', function (e) {
        if (e.target === finishOverlay) closeFinishModal();
    });

    // 显示页面内完成弹窗
    function showFinishModal(d) {
        var found = 0, downloaded = 0, failed = 0, skipped = 0;
        if (d && typeof d === 'object' && !Array.isArray(d)) {
            found = d.found || 0;
            downloaded = d.downloaded || 0;
            failed = d.failed || 0;
            skipped = d.skipped || 0;
        }
        var total = found || (downloaded + failed + skipped);
        if (total === 0) {
            finishSummary.textContent = '未找到任何符合条件的文章，请检查关键词和筛选条件';
        } else {
            finishSummary.textContent = '共处理 ' + total + ' 篇文章';
        }
        finishStats.innerHTML =
            '<div class="stat-item stat-found"><span class="stat-val">' + found + '</span><span class="stat-label">发现</span></div>' +
            '<div class="stat-item stat-downloaded"><span class="stat-val">' + downloaded + '</span><span class="stat-label">下载成功</span></div>' +
            '<div class="stat-item stat-failed"><span class="stat-val">' + failed + '</span><span class="stat-label">失败</span></div>' +
            '<div class="stat-item stat-skipped"><span class="stat-val">' + skipped + '</span><span class="stat-label">跳过</span></div>';
        finishOverlay.classList.add('active');
    }

    // 完成提示音（使用 Web Audio API，无需外部音频文件）
    function playCompleteSound() {
        try {
            var ctx = new (window.AudioContext || window.webkitAudioContext)();
            // 两声短促的升调提示音
            [0, 0.18].forEach(function (delay, i) {
                var osc = ctx.createOscillator();
                var gain = ctx.createGain();
                osc.connect(gain);
                gain.connect(ctx.destination);
                osc.type = 'sine';
                osc.frequency.value = i === 0 ? 660 : 880;  // E5 → A5
                gain.gain.setValueAtTime(0.25, ctx.currentTime + delay);
                gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + delay + 0.2);
                osc.start(ctx.currentTime + delay);
                osc.stop(ctx.currentTime + delay + 0.2);
            });
        } catch (e) { /* 不支持则静默 */ }
    }

    // 标签页标题闪烁（页面不可见时交替显示完成消息）
    let _titleBlinkTimer = null;
    const _origTitle = document.title;
    function blinkTitle(msg) {
        if (_titleBlinkTimer) clearInterval(_titleBlinkTimer);
        let on = true;
        document.title = '✅ ' + msg;
        _titleBlinkTimer = setInterval(function () {
            document.title = on ? _origTitle : ('✅ ' + msg);
            on = !on;
        }, 1500);
        // 用户切回页面时停止闪烁
        var stopBlink = function () {
            if (_titleBlinkTimer) { clearInterval(_titleBlinkTimer); _titleBlinkTimer = null; }
            document.title = _origTitle;
            document.removeEventListener('visibilitychange', onVisible);
            window.removeEventListener('focus', stopBlink);
        };
        function onVisible() { if (!document.hidden) stopBlink(); }
        document.addEventListener('visibilitychange', onVisible);
        window.addEventListener('focus', stopBlink);
    }

    // 综合通知入口
    function notifyTaskComplete(d, summary) {
        showFinishModal(d);
        playCompleteSound();
        if (document.hidden || !document.hasFocus()) {
            blinkTitle('任务完成 - ' + summary);
        }
    }

    // 按钮加载态
    // 按钮默认文字（在 DOM 加载时捕获，作为 btnLoading 的兜底）
    const _btnDefaults = {
        searchBtn: searchBtn.textContent,
        downloadAllBtn: downloadAllBtn.textContent,
        downloadSelBtn: downloadSelBtn.textContent,
    };

    function btnLoading(btn, loading, text) {
        if (loading) {
            if (!btn.classList.contains('btn-loading')) {
                btn.dataset.origText = btn.textContent;
            }
            btn.classList.add('btn-loading');
            btn.textContent = text || '处理中...';
        } else {
            btn.classList.remove('btn-loading');
            var restore = btn.dataset.origText || _btnDefaults[btn.id] || text || '';
            btn.textContent = restore;
            delete btn.dataset.origText;
        }
    }

    // =================== 自定义对话框（替代原生 confirm/prompt） ===================
    const dialogOverlay = $('dialogOverlay');
    const dialogMsg = $('dialogMsg');
    const dialogInput = $('dialogInput');
    const dialogOkBtn = $('dialogOkBtn');
    const dialogCancelBtn = $('dialogCancelBtn');

    let _dialogResolve = null;  // 存储当前对话框的 resolve，供遮罩点击使用

    function _closeDialog(resolve, value) {
        _dialogResolve = null;
        dialogOverlay.classList.remove('active');
        resolve(value);
    }

    /** 确认对话框，返回 Promise<boolean> */
    function uiConfirm(msg) {
        return new Promise(function (resolve) {
            _dialogResolve = resolve;
            dialogMsg.textContent = msg;
            dialogInput.style.display = 'none';
            dialogOkBtn.textContent = '确定';
            dialogOverlay.classList.add('active');
            dialogOkBtn.onclick = function () { _closeDialog(resolve, true); };
            dialogCancelBtn.onclick = function () { _closeDialog(resolve, false); };
        });
    }

    /** 输入对话框，返回 Promise<string|null>（取消返回 null） */
    function uiPrompt(msg, defaultVal) {
        return new Promise(function (resolve) {
            _dialogResolve = resolve;
            dialogMsg.textContent = msg;
            dialogInput.style.display = '';
            dialogInput.value = defaultVal || '';
            dialogOkBtn.textContent = '确定';
            dialogOverlay.classList.add('active');
            dialogInput.focus();
            dialogOkBtn.onclick = function () { _closeDialog(resolve, dialogInput.value); };
            dialogCancelBtn.onclick = function () { _closeDialog(resolve, null); };
            dialogInput.onkeydown = function (e) { if (e.key === 'Enter') { e.preventDefault(); _closeDialog(resolve, dialogInput.value); } };
        });
    }

    // 点击遮罩关闭对话框（等同取消）
    dialogOverlay.onclick = function (e) {
        if (e.target === dialogOverlay && _dialogResolve) {
            _closeDialog(_dialogResolve, false);
        }
    };

    // =================== API 工具 ===================
    async function api(url, data) {
        const opts = data !== undefined
            ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) }
            : { method: 'GET' };
        try {
            const res = await fetch(url, opts);
            return await res.json();
        } catch (e) {
            console.error('[API]', url, e);
            return { ok: false, error: e.message };
        }
    }

    // =================== 配置加载/保存 ===================
    async function loadConfig() {
        const cfg = await api('/api/config');
        startYear.value = cfg.start_year || 2021;
        endYear.value = cfg.end_year || 2026;
        maxPages.value = cfg.max_pages || 5;
        delay.value = cfg.delay || 2;
        saveDir.value = cfg.save_dir || 'papers';
        autoTranslate.checked = cfg.auto_translate !== false;
        useScihub.checked = !!cfg.use_scihub;
        keywordFilter.checked = cfg.keyword_filter !== false;
        proxyInput.value = cfg.proxy || '';
        articleType.value = cfg.article_type || '';
        keywords = cfg.keywords || [];
        renderKeywords();
        // 恢复搜索模式
        var mode = cfg.search_mode || 'any';
        var radio = document.querySelector('input[name="searchMode"][value="' + mode + '"]');
        if (radio) radio.checked = true;
    }

    async function saveConfig() {
        const cfg = {
            start_year: parseInt(startYear.value) || 2021,
            end_year: parseInt(endYear.value) || 2026,
            max_pages: parseInt(maxPages.value) || 5,
            delay: parseInt(delay.value) || 2,
            save_dir: saveDir.value || 'papers',
            auto_translate: autoTranslate.checked,
            use_scihub: useScihub.checked,
            keyword_filter: keywordFilter.checked,
            proxy: proxyInput.value.trim(),
            keywords: keywords,
            search_mode: getSearchMode(),
            article_type: articleType.value,
        };
        const res = await api('/api/config', cfg);
        if (res.ok) addLog('配置已保存', 'success');
        else addLog('配置保存失败: ' + (res.error || ''), 'error');
    }

    function getSearchMode() {
        var checked = document.querySelector('input[name="searchMode"]:checked');
        return checked ? checked.value : 'any';
    }

    // =================== 关键词管理 ===================
    function renderKeywords() {
        kwTags.innerHTML = '';
        keywords.forEach((kw, idx) => {
            const tag = document.createElement('span');
            tag.className = 'kw-tag';
            tag.innerHTML = `${escHtml(kw)} <span class="kw-remove" data-idx="${idx}">&times;</span>`;
            kwTags.appendChild(tag);
        });
        kwCount.textContent = `共 ${keywords.length} 个关键词`;
        // 委托删除事件
        kwTags.querySelectorAll('.kw-remove').forEach(el => {
            el.onclick = () => {
                const i = parseInt(el.dataset.idx);
                keywords.splice(i, 1);
                renderKeywords();
            };
        });
    }

    function addKeyword(kw) {
        kw = kw.trim();
        if (!kw) return false;
        if (keywords.includes(kw)) {
            toast('关键词 "' + kw + '" 已存在', 'warning');
            return false;
        }
        keywords.push(kw);
        renderKeywords();
        toast('已添加: ' + kw, 'success');
        return true;
    }

    addKwBtn.onclick = () => { addKeyword(kwInput.value); kwInput.value = ''; };
    kwInput.addEventListener('keydown', e => { if (e.key === 'Enter') { addKeyword(kwInput.value); kwInput.value = ''; } });
    clearKwBtn.onclick = async () => { if (keywords.length && !(await uiConfirm('确定清空全部 ' + keywords.length + ' 个关键词？'))) return; keywords = []; renderKeywords(); };

    // 快捷标签
    document.querySelectorAll('.btn-tag[data-kw]').forEach(btn => {
        btn.onclick = () => addKeyword(btn.dataset.kw);
    });

    // =================== 侧边栏折叠 ===================
    sidebarToggle.onclick = () => {
        leftPanel.classList.toggle('collapsed');
    };

    // =================== 搜索历史 ===================
    var _historyList = [];

    async function loadSearchHistory() {
        try {
            _historyList = await api('/api/search-history');
            if (!Array.isArray(_historyList) || _historyList.length === 0) {
                searchHistorySection.style.display = 'none';
                return;
            }
            searchHistorySection.style.display = 'block';
            renderHistoryChips();
        } catch (e) {
            console.error('[SearchHistory]', e);
        }
    }

    function renderHistoryChips() {
        searchHistoryChips.innerHTML = '';
        if (_historyList.length === 0) {
            searchHistoryChips.innerHTML = '<span class="search-history-empty">暂无搜索历史</span>';
            return;
        }
        // 倒序显示（最新的在前）
        _historyList.slice().reverse().forEach(function(h, i) {
            var kws = (h.keywords || '').split(',').filter(Boolean);
            if (!kws.length) return;
            var chip = document.createElement('span');
            chip.className = 'search-history-chip';
            chip.title = kws.join(', ');
            var display = kws.slice(0, 3).join(', ');
            if (kws.length > 3) display += '\u2026';

            var textSpan = document.createElement('span');
            textSpan.className = 'chip-text';
            textSpan.textContent = display;
            chip.appendChild(textSpan);

            var countSpan = document.createElement('span');
            countSpan.className = 'chip-count';
            countSpan.textContent = kws.length;
            chip.appendChild(countSpan);

            chip.onclick = (function(kwsCopy) {
                return async function() {
                    if (keywords.length > 0 && !(await uiConfirm('当前有 ' + keywords.length + ' 个关键词，是否替换为历史关键词？'))) return;
                    keywords = kwsCopy.slice();
                    renderKeywords();
                    toast('已恢复 ' + kwsCopy.length + ' 个历史关键词', 'success');
                };
            })(kws);
            searchHistoryChips.appendChild(chip);
        });
    }

    clearSearchHistoryBtn.onclick = async function() {
        if (!(await uiConfirm('确定清空全部搜索历史？'))) return;
        await api('/api/search-history/clear', {});
        _historyList = [];
        searchHistorySection.style.display = 'none';
        searchHistoryChips.innerHTML = '';
        toast('搜索历史已清空', 'info');
    };

    // =================== 快捷关键词折叠 ===================
    quickToggle.onclick = () => {
        var isOpen = quickPanel.classList.toggle('open');
        quickArrow.classList.toggle('open', isOpen);
    };

    // =================== 更多操作下拉菜单 ===================
    moreBtn.onclick = (e) => {
        e.stopPropagation();
        if (moreMenu.classList.contains('open')) {
            moreMenu.classList.remove('open');
            return;
        }
        // 计算菜单位置（position: fixed）
        var rect = moreBtn.getBoundingClientRect();
        var menuWidth = moreMenu.offsetWidth || 180;
        var menuHeight = moreMenu.scrollHeight || 200;
        // 水平：右对齐按钮，防止超出右侧边界
        var left = rect.right - menuWidth;
        if (left < 8) left = 8; // 左侧保底
        moreMenu.style.left = left + 'px';
        // 垂直：空间不够则向上弹出
        var spaceBelow = window.innerHeight - rect.bottom - 10;
        if (spaceBelow < menuHeight) {
            moreMenu.style.top = (rect.top - menuHeight - 4) + 'px';
        } else {
            moreMenu.style.top = (rect.bottom + 6) + 'px';
        }
        moreMenu.classList.add('open');
    };
    // 点击其他区域关闭下拉菜单
    document.addEventListener('click', (e) => {
        if (!moreMenu.contains(e.target) && e.target !== moreBtn) {
            moreMenu.classList.remove('open');
        }
    });
    // 点击菜单项后自动关闭菜单
    moreMenu.querySelectorAll('.more-menu-item').forEach(item => {
        item.addEventListener('click', () => { moreMenu.classList.remove('open'); });
    });

    // =================== 关键词集合 ===================
    async function loadKeywordSets() {
        keywordSets = await api('/api/keywords');
        refreshKwSetCombo();
    }

    function refreshKwSetCombo() {
        kwSetCombo.innerHTML = '<option value="">--</option>';
        Object.keys(keywordSets).forEach(name => {
            const opt = document.createElement('option');
            opt.value = name;
            opt.textContent = name;
            kwSetCombo.appendChild(opt);
        });
    }

    kwSetCombo.onchange = async () => {
        const name = kwSetCombo.value;
        if (!name) return;
        if (!keywordSets[name]) return;
        // 检测当前关键词是否有未保存的修改
        var currentSnap = JSON.stringify(keywords);
        if (_kwSetSnapshot && currentSnap !== _kwSetSnapshot && keywords.length > 0) {
            if (!(await uiConfirm('当前关键词有未保存的修改，切换将覆盖。确定继续？'))) {
                // 恢复下拉框到之前的值
                kwSetCombo.value = '';
                return;
            }
        }
        keywords = [...keywordSets[name]];
        _kwSetSnapshot = JSON.stringify(keywords);
        renderKeywords();
    };

    saveKwSetBtn.onclick = async () => {
        const name = await uiPrompt('输入配置名称:');
        if (!name) return;
        keywordSets[name] = [...keywords];
        _kwSetSnapshot = JSON.stringify(keywords);
        await api('/api/keywords', keywordSets);
        refreshKwSetCombo();
        kwSetCombo.value = name;
        addLog(`关键词集合 "${name}" 已保存`, 'success');
    };

    delKwSetBtn.onclick = async () => {
        const name = kwSetCombo.value;
        if (!name) return;
        if (!(await uiConfirm(`确定删除配置 "${name}"?`))) return;
        delete keywordSets[name];
        await api('/api/keywords', keywordSets);
        refreshKwSetCombo();
        addLog(`关键词集合 "${name}" 已删除`, 'info');
    };

    // =================== 获取当前参数 ===================
    function getParams() {
        return {
            keywords: keywords,
            start_year: parseInt(startYear.value) || 2021,
            end_year: parseInt(endYear.value) || 2026,
            max_pages: parseInt(maxPages.value) || 5,
            delay: parseInt(delay.value) || 2,
            save_dir: saveDir.value || 'papers',
            auto_translate: autoTranslate.checked,
            use_scihub: useScihub.checked,
            keyword_filter: keywordFilter.checked,
            proxy: proxyInput.value.trim(),
            search_mode: getSearchMode(),
            article_type: articleType.value,
        };
    }

    /** 校验搜索参数，返回 true 表示合法 */
    function validateParams() {
        var sy = parseInt(startYear.value) || 2021;
        var ey = parseInt(endYear.value) || 2026;
        if (sy > ey) {
            toast('起始年份不能大于结束年份', 'warning');
            return false;
        }
        return true;
    }

    // =================== 操作按钮 ===================
    function setRunning(running) {
        isRunning = running;
        searchBtn.disabled = running;
        downloadSelBtn.disabled = running || selectedSet.size === 0;
        downloadAllBtn.disabled = running;
        pauseBtn.disabled = !running;
        stopBtn.disabled = !running;
        pauseBtn.textContent = isPaused ? '恢复' : '暂停';
        // 任务控制按钮组的显隐
        if (taskControls) {
            taskControls.classList.toggle('visible', running);
        }
    }

    searchBtn.onclick = async () => {
        if (!keywords.length) { toast('请先添加关键词', 'warning'); return; }
        if (!validateParams()) return;
        clearArticles();
        btnLoading(searchBtn, true, '搜索中...');
        const res = await api('/api/search', getParams());
        btnLoading(searchBtn, false);
        if (!res.ok) {
            toast('启动搜索失败: ' + (res.error || '未知错误'), 'error');
            addLog('启动搜索失败: ' + (res.error || ''), 'error');
        } else {
            if (_stopTimer) { clearTimeout(_stopTimer); _stopTimer = null; }
            isPaused = false;
            setRunning(true);
            toast('搜索已启动，正在查找论文...', 'info');
        }
    };

    downloadSelBtn.onclick = async () => {
        const selArticles = articles.filter(a => selectedSet.has(a.href));
        if (!selArticles.length) { toast('请先选择文章', 'warning'); return; }
        const params = getParams();
        params.articles = selArticles;
        btnLoading(downloadSelBtn, true, '下载中...');
        const res = await api('/api/download', params);
        btnLoading(downloadSelBtn, false);
        if (!res.ok) {
            toast('启动下载失败: ' + (res.error || '未知错误'), 'error');
            addLog('启动下载失败: ' + (res.error || ''), 'error');
        } else {
            if (_stopTimer) { clearTimeout(_stopTimer); _stopTimer = null; }
            isPaused = false;
            setRunning(true);
            toast(`已开始下载 ${selArticles.length} 篇论文`, 'info');
        }
    };

    downloadAllBtn.onclick = async () => {
        if (!keywords.length) { toast('请先添加关键词', 'warning'); return; }
        if (!validateParams()) return;
        if (!(await uiConfirm('将搜索关键词 "' + keywords.join(', ') + '" 并自动下载全部结果，确定继续？'))) return;
        clearArticles();
        btnLoading(downloadAllBtn, true, '启动中...');
        const res = await api('/api/download-all', getParams());
        btnLoading(downloadAllBtn, false);
        if (!res.ok) {
            toast('启动任务失败: ' + (res.error || '未知错误'), 'error');
            addLog('启动任务失败: ' + (res.error || ''), 'error');
        } else {
            if (_stopTimer) { clearTimeout(_stopTimer); _stopTimer = null; }
            isPaused = false;
            setRunning(true);
            toast('一键搜索下载已启动，请耐心等待...', 'info');
        }
    };

    pauseBtn.onclick = async () => {
        if (isPaused) {
            await api('/api/pause', { resume: true });
            isPaused = false;
            pauseBtn.textContent = '暂停';
            addLog('任务已恢复', 'info');
        } else {
            await api('/api/pause', { resume: false });
            isPaused = true;
            pauseBtn.textContent = '恢复';
            addLog('任务已暂停', 'warn');
        }
    };

    stopBtn.onclick = async () => {
        _bgGen++;  // 立即取消后台批量请求
        stopBtn.disabled = true;
        addLog('正在停止任务...', 'warn');
        toast('正在停止...', 'warning');
        await api('/api/force-stop', {});  // 等待工作线程退出（最多3秒）
        // 引擎已完全停止，立即更新 UI
        setRunning(false);
        isPaused = false;
        btnLoading(searchBtn, false);
        btnLoading(downloadAllBtn, false);
        btnLoading(downloadSelBtn, false);
        toast('任务已停止', 'info');
    };

    configBtn.onclick = saveConfig;

    // =================== DOI 直接下载 ===================
    doiDownloadBtn.onclick = async function() {
        var doi = doiInput.value.trim();
        if (!doi) { toast('请输入 DOI', 'warning'); return; }
        if (!validateParams()) return;
        doiDownloadBtn.disabled = true;
        doiStatus.textContent = '正在解析 DOI...';
        doiStatus.className = 'doi-status doi-status-loading';
        try {
            var params = getParams();
            params.doi = doi;
            var res = await api('/api/download-doi', params);
            if (res.ok) {
                var art = res.article || {};
                doiStatus.textContent = '已解析: ' + (art.title || '').substring(0, 50);
                doiStatus.className = 'doi-status doi-status-success';
                setRunning(true);
                toast('DOI 论文下载已启动', 'success');
                doiInput.value = '';
            } else {
                doiStatus.textContent = res.error || '解析失败';
                doiStatus.className = 'doi-status doi-status-error';
                toast('DOI 下载失败: ' + (res.error || ''), 'error');
            }
        } catch (e) {
            doiStatus.textContent = '请求错误: ' + e.message;
            doiStatus.className = 'doi-status doi-status-error';
            toast('DOI 请求失败: ' + e.message, 'error');
        } finally {
            doiDownloadBtn.disabled = false;
        }
    };
    doiInput.addEventListener('keydown', function(e) {
        if (e.key === 'Enter') doiDownloadBtn.click();
    });

    // =================== 重试失败 ===================
    retryFailedBtn.onclick = async () => {
        const failedArticles = articles.filter(a => a.download_status === 'failed');
        if (!failedArticles.length) { toast('没有失败的论文', 'info'); return; }
        // 重置失败论文的状态
        failedArticles.forEach(a => { a.download_status = 'pending'; a.fail_reason = ''; });
        renderArticles();
        const params = getParams();
        params.articles = failedArticles;
        const res = await api('/api/download', params);
        if (!res.ok) {
            toast('启动重试失败: ' + (res.error || '未知错误'), 'error');
        } else {
            setRunning(true);
            toast('\u6b63\u5728\u91cd\u8bd5 ' + failedArticles.length + ' \u7bc7\u5931\u8d25\u7684\u8bba\u6587', 'info');
        }
    };

    // =================== 导出失败列表 ===================
    exportFailedBtn.onclick = () => {
        const failed = articles.filter(a => a.download_status === 'failed');
        if (!failed.length) { toast('没有失败的论文', 'info'); return; }

        // 按失败原因分组统计
        var reasonStats = {};
        failed.forEach(function(a) {
            var reason = a.fail_reason || '未知';
            if (!reasonStats[reason]) reasonStats[reason] = { count: 0, articles: [] };
            reasonStats[reason].count++;
            reasonStats[reason].articles.push(a);
        });

        let text = '失败论文列表\n' + '='.repeat(60) + '\n\n';
        text += '总计: ' + failed.length + ' 篇失败\n';
        text += '失败原因分布:\n';
        for (var reason in reasonStats) {
            text += '  [' + reasonStats[reason].count + '篇] ' + reason + '\n';
        }
        text += '\n' + '-'.repeat(60) + '\n\n';

        failed.forEach((a, i) => {
            text += (i + 1) + '. ' + a.title + '\n';
            text += '   期刊: ' + (a.journal || '-') + '  年份: ' + (a.year || '-') + '\n';
            text += '   失败原因: ' + (a.fail_reason || '未知') + '\n';
            if (a.fail_reason_detail) {
                text += '   详细信息: ' + a.fail_reason_detail + '\n';
            }
            text += '   链接: https://www.nature.com' + a.href + '\n';
            if (a.doi) {
                text += '   DOI: ' + a.doi + '\n';
            }
            text += '\n';
        });

        // 附加解决方案建议
        text += '-'.repeat(60) + '\n';
        text += '解决建议:\n';
        if (failed.some(function(a) { var r = (a.fail_reason || ''); return r.indexOf('订阅') >= 0 || r.indexOf('403') >= 0 || r.indexOf('401') >= 0; })) {
            text += '  * 部分论文需要机构订阅，请确保所在机构已订阅Nature系列期刊\n';
        }
        if (failed.some(function(a) { var r = (a.fail_reason || ''); return r.indexOf('超时') >= 0 || r.indexOf('连接') >= 0 || r.indexOf('网络') >= 0; })) {
            text += '  * 网络连接问题，建议使用代理或检查网络环境\n';
        }
        if (failed.some(function(a) { var r = (a.fail_reason || ''); return r.indexOf('429') >= 0 || r.indexOf('频繁') >= 0; })) {
            text += '  * 请求过于频繁，建议增加请求延迟时间（当前设置可在左侧面板调整）\n';
        }
        if (failed.some(function(a) { var r = (a.fail_reason || ''); return r.indexOf('404') >= 0; })) {
            text += '  * 部分论文PDF链接可能已失效，建议在Nature网站手动确认\n';
        }

        const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const dl = document.createElement('a');
        dl.href = url;
        dl.download = 'failed_papers.txt';
        document.body.appendChild(dl);
        dl.click();
        document.body.removeChild(dl);
        URL.revokeObjectURL(url);
        toast('失败列表已导出（含原因分类和解决建议）', 'success');
    };

    // =================== 文章表格 ===================
    function clearArticles() {
        _bgGen++;  // 取消所有后台批量请求
        articles = [];
        filteredArticles = [];
        selectedSet.clear();
        currentPage = 1;
        if (_metricsTimer) { clearTimeout(_metricsTimer); _metricsTimer = null; }
        renderArticles();
        updateStatCards({ found: 0, downloaded: 0, failed: 0, skipped: 0 });
        progressText.textContent = '等待开始...';
        progressBarFill.style.width = '0%';
        etaText.textContent = '';
        speedLabel.textContent = '';
        sizeLabel.textContent = '';
        if (currentFileLabel) currentFileLabel.textContent = '';
        if (downloadStatsLabel) downloadStatsLabel.textContent = '';
    }

    // =================== 状态单元格渲染 ===================
    /** 根据失败原因返回合适的 CSS class 和图标 */
    function failReasonMeta(reason) {
        if (!reason) return { cls: 'st-fail', icon: '\u2717' };
        var r = reason.toLowerCase();
        if (r.indexOf('403') >= 0 || r.indexOf('401') >= 0 || r.indexOf('订阅') >= 0 || r.indexOf('登录') >= 0) {
            return { cls: 'st-fail st-fail-auth', icon: '\u{1F512}', tip: '权限/订阅' };
        }
        if (r.indexOf('404') >= 0 || r.indexOf('不存在') >= 0) {
            return { cls: 'st-fail st-fail-404', icon: '\u274C', tip: '链接失效' };
        }
        if (r.indexOf('429') >= 0 || r.indexOf('频繁') >= 0 || r.indexOf('限') >= 0) {
            return { cls: 'st-fail st-fail-rate', icon: '\u23F3', tip: '被限流' };
        }
        if (r.indexOf('超时') >= 0 || r.indexOf('timeout') >= 0) {
            return { cls: 'st-fail st-fail-timeout', icon: '\u231B', tip: '超时' };
        }
        if (r.indexOf('连接') >= 0 || r.indexOf('connection') >= 0 || r.indexOf('网络') >= 0) {
            return { cls: 'st-fail st-fail-net', icon: '\u{1F310}', tip: '网络' };
        }
        if (r.indexOf('html') >= 0 || r.indexOf('非pdf') >= 0) {
            return { cls: 'st-fail st-fail-html', icon: '\u{1F310}', tip: '非PDF' };
        }
        if (r.indexOf('过小') >= 0 || r.indexOf('太小') >= 0) {
            return { cls: 'st-fail st-fail-small', icon: '\u26A0', tip: '文件异常' };
        }
        if (r.indexOf('500') >= 0 || r.indexOf('503') >= 0 || r.indexOf('服务器') >= 0) {
            return { cls: 'st-fail st-fail-server', icon: '\u{1F6A7}', tip: '服务器' };
        }
        return { cls: 'st-fail', icon: '\u2717', tip: '失败' };
    }

    function renderStatusCell(a) {
        var status = a.download_status || '';
        var failReason = a.fail_reason || '';
        var failDetail = a.fail_reason_detail || '';
        var titleAttr = failDetail || failReason || '';

        if (status === 'failed') {
            var meta = failReasonMeta(failReason);
            var displayText = failReason || '失败';
            // 表格中最多显示18个字符的简短原因
            if (displayText.length > 18) displayText = displayText.substring(0, 16) + '...';
            return '<span class="' + meta.cls + '" title="' + escAttr(titleAttr) + '">' + meta.icon + ' ' + escHtml(displayText) + '</span>';
        }

        var statusText = {
            success: '\u2713 \u5df2\u4e0b\u8f7d',
            failed: '\u2717 \u5931\u8d25',
            exists: '\u5df2\u5b58\u5728',
            skipped: '\u5df2\u8df3\u8fc7',
            pending: '\u7b49\u5f85\u4e2d',
            downloading: '\u4e0b\u8f7d\u4e2d...'
        }[status] || '';
        var statusClass = {
            success: 'st-ok',
            failed: 'st-fail',
            exists: 'st-skip',
            skipped: 'st-skip',
            pending: 'st-pending',
            downloading: 'st-dl'
        }[status] || '';
        return '<span class="' + statusClass + '">' + statusText + '</span>';
    }

    function updateRetryBtn() {
        var hasFailed = articles.some(function(a) { return a.download_status === 'failed'; });
        retryFailedBtn.disabled = !hasFailed;
        exportFailedBtn.disabled = !hasFailed;
    }

    /** 共享：构建单篇文章表格行 DOM（renderArticles 和 appendArticleRow 共用） */
    function buildArticleRow(a) {
        var status = a.download_status || '';
        var natureUrl = getNatureUrl(a.href);
        var tr = document.createElement('tr');
        tr.dataset.href = a.href;
        if (status) tr.dataset.status = status;
        // 标题列：标题 + 翻译 + 匹配关键词小标签
        var titleHtml = '<span class="title-text" title="' + escAttr(a.title) + '">' + escHtml(a.title) + '</span>';
        if (a.translated_title) {
            titleHtml += '<span class="title-cn">' + escHtml(a.translated_title) + '</span>';
        }
        // 匹配关键词合并到标题下方
        var matchedKw = a.matched_keywords || [];
        if (matchedKw.length > 0) {
            titleHtml += '<span class="title-kw-row">' +
                matchedKw.map(function(kw) {
                    return '<span class="kw-match-tag">' + escHtml(kw) + '</span>';
                }).join('') +
                '</span>';
        }
        // 期刊列（含指标标签 + 链接箭头）
        var journalHtml = '';
        if (natureUrl) {
            journalHtml += '<a class="link-icon-inline" href="' + escAttr(natureUrl) + '" target="_blank" rel="noopener" title="在 Nature 网站查看原文">\u2197</a> ';
        }
        journalHtml += escHtml(a.journal || '');
        if (a._journal_metrics) {
            var m = a._journal_metrics;
            if (m.jcr_if != null && m.jcr_if >= 0) {
                var ifClass = m.jcr_if > 0 ? 'if-badge' : 'if-badge if-badge-zero';
                var ifTitle = m.jcr_if > 0
                    ? 'JCR 影响因子 (LetPub): ' + m.jcr_if
                    : '新期刊暂无影响因子 (LetPub)';
                journalHtml += ' <span class="' + ifClass + '" title="' + ifTitle + '">IF ' + m.jcr_if + '</span>';
            }
            if (m.jcr_zone) {
                journalHtml += ' <span class="zone-badge zone-' + m.jcr_zone.toLowerCase() + '" title="JCR 分区: ' + m.jcr_zone + '">' + m.jcr_zone + '</span>';
            }
            // 指标已查询但无任何数据时显示占位
            if (m.jcr_if == null && !m.jcr_zone) {
                journalHtml += ' <span class="if-badge if-badge-na" title="LetPub 未收录该期刊指标">IF: -</span>';
            }
        }
        // 论文被引次数标签
        if (a._cited_by_count != null && a._cited_by_count >= 0) {
            journalHtml += ' <span class="cite-badge" title="被引次数 (OpenAlex): ' + a._cited_by_count + '">' + a._cited_by_count + ' 引用</span>';
        }
        tr.innerHTML =
            '<td class="col-check"><input type="checkbox" class="row-check" data-href="' + escAttr(a.href) + '" ' + (selectedSet.has(a.href) ? 'checked' : '') + '></td>' +
            '<td class="col-title">' + titleHtml + '</td>' +
            '<td class="col-journal">' + journalHtml + '</td>' +
            '<td class="col-year">' + (a.year || '') + '</td>' +
            '<td class="col-status">' + renderStatusCell(a) + '</td>';
        // 行点击打开详情
        tr.onclick = function(e) {
            if (e.target.type === 'checkbox' || e.target.tagName === 'A' || e.target.classList.contains('link-icon-inline')) return;
            showDetail(a);
        };
        // checkbox
        tr.querySelector('.row-check').onchange = function () {
            if (this.checked) selectedSet.add(a.href);
            else selectedSet.delete(a.href);
            updateSelCount();
        };
        return tr;
    }

    function renderArticles() {
        applyFilterSort();
        articleBody.innerHTML = '';
        var totalPages = Math.max(1, Math.ceil(filteredArticles.length / PAGE_SIZE));
        if (currentPage > totalPages) currentPage = totalPages;
        if (currentPage < 1) currentPage = 1;
        var startIdx = (currentPage - 1) * PAGE_SIZE;
        var endIdx = Math.min(startIdx + PAGE_SIZE, filteredArticles.length);
        for (var i = startIdx; i < endIdx; i++) {
            articleBody.appendChild(buildArticleRow(filteredArticles[i]));
        }
        articleCount.textContent = '\u5171 ' + filteredArticles.length + ' / ' + articles.length + ' \u7bc7';
        renderPagination();
        updateSelCount();
        updateRetryBtn();
    }

    /** 更新分页控件状态 */
    function renderPagination() {
        var totalPages = Math.max(1, Math.ceil(filteredArticles.length / PAGE_SIZE));
        if (totalPages <= 1) {
            pageFirstBtn.style.display = 'none';
            pagePrevBtn.style.display = 'none';
            pageNextBtn.style.display = 'none';
            pageLastBtn.style.display = 'none';
            pageInfo.textContent = filteredArticles.length > 0 ? ('\u7b2c 1 \u9875') : '';
            return;
        }
        pageFirstBtn.style.display = '';
        pagePrevBtn.style.display = '';
        pageNextBtn.style.display = '';
        pageLastBtn.style.display = '';
        pageInfo.textContent = '\u7b2c ' + currentPage + ' / ' + totalPages + ' \u9875';
        pageFirstBtn.disabled = currentPage <= 1;
        pagePrevBtn.disabled = currentPage <= 1;
        pageNextBtn.disabled = currentPage >= totalPages;
        pageLastBtn.disabled = currentPage >= totalPages;
    }

    function updateSelCount() {
        downloadSelBtn.textContent = `下载选中 (${selectedSet.size})`;
        downloadSelBtn.disabled = isRunning || selectedSet.size === 0;
    }

    // 全选/取消
    selectAllBtn.onclick = () => { filteredArticles.forEach(a => selectedSet.add(a.href)); renderArticles(); };
    deselectAllBtn.onclick = () => { selectedSet.clear(); renderArticles(); };
    headCheck.onchange = () => {
        if (headCheck.checked) filteredArticles.forEach(a => selectedSet.add(a.href));
        else selectedSet.clear();
        renderArticles();
    };

    // 排序和筛选
    function applyFilterSort() {
        let list = [...articles];
        // 年份筛选
        const fy = filterYear.value;
        if (fy && fy !== '全部') list = list.filter(a => String(a.year) === fy);
        // 期刊筛选
        const fj = filterJournal.value;
        if (fj && fj !== '全部') list = list.filter(a => a.journal === fj);
        // 排序
        const sort = sortCombo.value;
        if (sort === '年份 ↓') list.sort((a, b) => (b.year || 0) - (a.year || 0));
        else if (sort === '年份 ↑') list.sort((a, b) => (a.year || 0) - (b.year || 0));
        else if (sort === '期刊 A-Z') list.sort((a, b) => (a.journal || '').localeCompare(b.journal || ''));
        else if (sort === '标题 A-Z') list.sort((a, b) => (a.title || '').localeCompare(b.title || ''));

        filteredArticles = list;
    }

    function updateFilterOptions() {
        const years = new Set(articles.map(a => a.year).filter(Boolean));
        const journals = new Set(articles.map(a => a.journal).filter(Boolean));

        const curY = filterYear.value;
        filterYear.innerHTML = '<option>全部</option>';
        [...years].sort().forEach(y => {
            const opt = document.createElement('option');
            opt.value = y; opt.textContent = y;
            filterYear.appendChild(opt);
        });
        filterYear.value = curY;

        const curJ = filterJournal.value;
        filterJournal.innerHTML = '<option>全部</option>';
        [...journals].sort().forEach(j => {
            const opt = document.createElement('option');
            opt.value = j; opt.textContent = j;
            filterJournal.appendChild(opt);
        });
        filterJournal.value = curJ;
    }

    sortCombo.onchange = function() { currentPage = 1; renderArticles(); };
    filterYear.onchange = function() { currentPage = 1; renderArticles(); };
    filterJournal.onchange = function() { currentPage = 1; renderArticles(); };
    resetFilterBtn.onclick = () => { filterYear.value = '全部'; filterJournal.value = '全部'; sortCombo.value = '默认'; currentPage = 1; renderArticles(); };

    // 分页导航
    pageFirstBtn.onclick = function() { currentPage = 1; renderArticles(); };
    pagePrevBtn.onclick = function() { if (currentPage > 1) { currentPage--; renderArticles(); } };
    pageNextBtn.onclick = function() { var tp = Math.max(1, Math.ceil(filteredArticles.length / PAGE_SIZE)); if (currentPage < tp) { currentPage++; renderArticles(); } };
    pageLastBtn.onclick = function() { currentPage = Math.max(1, Math.ceil(filteredArticles.length / PAGE_SIZE)); renderArticles(); };

    // =================== 模态框 ===================
    function showDetail(a) {
        const natureUrl = getNatureUrl(a.href);
        // 摘要行：显示已有摘要或提示可获取
        var snippetDisplay = a.full_abstract || a.snippet || '';
        var snippetLabel = a.full_abstract ? '摘要(完整)' : '摘要';
        var snippetValue = snippetDisplay || '-';
        // 期刊指标：只显示 LetPub 影响因子
        var metricsValue = '-';
        if (a._journal_metrics && a._journal_metrics.jcr_if != null && a._journal_metrics.jcr_if > 0) {
            metricsValue = 'IF: ' + a._journal_metrics.jcr_if + ' (LetPub)';
        }
        // JCR 分区
        var zoneValue = '-';
        if (a._journal_metrics && a._journal_metrics.jcr_zone) {
            zoneValue = a._journal_metrics.jcr_zone;
        }
        // 被引次数
        var citedValue = '-';
        if (a._cited_by_count != null && a._cited_by_count >= 0) {
            citedValue = a._cited_by_count + ' 次 (OpenAlex)';
        } else if (a._cited_by_count === -1) {
            citedValue = '查询失败';
        }
        const rows = [
            ['标题', a.title],
            ['翻译', a.translated_title || '-'],
            ['期刊', a.journal || '-'],
            ['期刊指标', metricsValue],
            ['期刊分区', zoneValue],
            ['被引次数', citedValue],
            ['年份', a.year || '-'],
            ['作者', a.authors || '-'],
            [snippetLabel, snippetValue],
            ['DOI', a.doi || '-'],
            ['链接', natureUrl ? '<a href="' + natureUrl + '" target="_blank" rel="noopener">' + escHtml(natureUrl) + '</a>' : '-'],
            ['状态', a.download_status || '-'],
            ['本地路径', a.local_path || '-'],
        ];
        modalBody.innerHTML = '<table class="detail-table">' +
            rows.map(r => `<tr><td class="dt-label">${r[0]}</td><td>${r[1]}</td></tr>`).join('') +
            '</table>';

        // "获取完整摘要" 按钮（摘要缺失或较短时显示）
        if (!a.full_abstract && (!a.snippet || a.snippet.length < 100) && a.href) {
            var absRow = modalBody.querySelectorAll('.detail-table tr')[8]; // 摘要行 index=8 (标题0/翻译1/期刊2/指标3/分区4/被引5/年份6/作者7/摘要8)
            var absTd = absRow.querySelectorAll('td')[1];
            var absBtn = document.createElement('button');
            absBtn.className = 'btn-sm btn-accent fetch-abstract-btn';
            absBtn.textContent = '获取完整摘要';
            absBtn.onclick = function(e) {
                e.stopPropagation();
                absBtn.disabled = true;
                absBtn.textContent = '获取中...';
                absBtn.classList.add('btn-loading');
                fetchAbstract(a, absBtn, absTd);
            };
            absTd.appendChild(document.createTextNode(' '));
            absTd.appendChild(absBtn);
        }
    
        // 操作按钮区
        const btnDiv = document.createElement('div');
        btnDiv.style.cssText = 'display:flex;justify-content:center;gap:12px;margin-top:16px;flex-wrap:wrap;';
    
        // "下载 PDF" 按钮
        const dlStatus = a.download_status;
        if (dlStatus === 'success' || dlStatus === 'exists') {
            const dlBtn = document.createElement('button');
            dlBtn.className = 'btn btn-success';
            dlBtn.textContent = '⬇ 下载 PDF';
            dlBtn.onclick = function() { downloadPdf(a, dlBtn); };
            btnDiv.appendChild(dlBtn);
        }
    
        // "打开原文" 按钮
        if (natureUrl) {
            const openBtn = document.createElement('button');
            openBtn.className = 'btn btn-primary';
            openBtn.textContent = '↗ 打开 Nature 原文';
            openBtn.onclick = function() { window.open(natureUrl, '_blank'); };
            btnDiv.appendChild(openBtn);
        }
    
        if (btnDiv.children.length > 0) {
            modalBody.appendChild(btnDiv);
        }
        detailModal.classList.add('show');
    }
    modalClose.onclick = () => detailModal.classList.remove('show');
    detailModal.onclick = e => { if (e.target === detailModal) detailModal.classList.remove('show'); };

    /** 获取完整摘要和作者信息，更新模态框显示 */
    async function fetchAbstract(article, btn, containerTd) {
        try {
            var res = await api('/api/fetch-abstract', {
                href: article.href,
                proxy: proxyInput.value.trim(),
            });
            if (res.ok && (res.abstract || res.authors)) {
                if (res.abstract) {
                    article.full_abstract = res.abstract;
                    // 更新模态框中的摘要显示
                    containerTd.textContent = res.abstract;
                    // 更新行标签
                    var labelTd = containerTd.parentElement.querySelector('.dt-label');
                    if (labelTd) labelTd.textContent = '摘要(完整)';
                }
                // 更新作者信息
                if (res.authors && (!article.authors || article.authors.length < 20)) {
                    article.authors = res.authors;
                    // 找到作者行并更新
                    var allRows = modalBody.querySelectorAll('.detail-table tr');
                    for (var ri = 0; ri < allRows.length; ri++) {
                        var row = allRows[ri];
                        var lbl = row.querySelector('.dt-label');
                        if (lbl && lbl.textContent === '作者') {
                            row.querySelectorAll('td')[1].textContent = res.authors;
                            break;
                        }
                    }
                }
                toast('详情信息已获取', 'success');
            } else {
                btn.disabled = false;
                btn.textContent = '获取完整摘要';
                btn.classList.remove('btn-loading');
                toast('无法获取详情: ' + (res.error || '未知错误'), 'error');
            }
        } catch (e) {
            btn.disabled = false;
            btn.textContent = '获取完整摘要';
            btn.classList.remove('btn-loading');
            toast('获取失败: ' + e.message, 'error');
        }
    }

    // =================== 增量更新工具函数 ===================
    /** 检查文章是否匹配当前筛选条件 */
    function passesFilter(a) {
        const fy = filterYear.value;
        if (fy && fy !== '全部' && String(a.year) !== fy) return false;
        const fj = filterJournal.value;
        if (fj && fj !== '全部' && a.journal !== fj) return false;
        return true;
    }

    /** 增量追加单行到文章表格（使用共享构建函数，支持分页） */
    function appendArticleRow(a) {
        var oldTotalPages = Math.max(1, Math.ceil(filteredArticles.length / PAGE_SIZE));
        filteredArticles.push(a);
        var totalPages = Math.max(1, Math.ceil(filteredArticles.length / PAGE_SIZE));
        // 仅当用户正在看最后一页时，自动翻到新的最后一页
        var wasOnLastPage = (currentPage >= oldTotalPages);
        if (wasOnLastPage) {
            currentPage = totalPages;
        }
        // 判断新文章是否在当前页上
        var startIdx = (currentPage - 1) * PAGE_SIZE;
        if (filteredArticles.length - 1 >= startIdx) {
            articleBody.appendChild(buildArticleRow(a));
        }
        articleCount.textContent = '\u5171 ' + filteredArticles.length + ' / ' + articles.length + ' \u7bc7';
        renderPagination();
        updateSelCount();
    }

    /** 增量更新单行的下载状态（避免全量重绘） */
    function updateArticleRow(href, status, extras) {
        // 更新内存数据
        let updatedArticle = null;
        for (let a of articles) {
            if (a.href === href) {
                a.download_status = status;
                if (extras.file_size) a.file_size = extras.file_size;
                if (extras.fail_reason) a.fail_reason = extras.fail_reason;
                if (extras.fail_reason_detail) a.fail_reason_detail = extras.fail_reason_detail;
                if (extras.local_path) a.local_path = extras.local_path;
                // 状态变为非失败时清除旧的失败原因
                if (status !== 'failed') {
                    a.fail_reason = '';
                    a.fail_reason_detail = '';
                }
                updatedArticle = a;
                break;
            }
        }
        // 更新 DOM 行
        const row = articleBody.querySelector('tr[data-href="' + CSS.escape(href) + '"]');
        if (!row) return;
        // 设置 data-status 属性（用于 CSS 高亮失败行）
        row.dataset.status = status || '';
        const statusCell = row.querySelector('.col-status');
        if (statusCell && updatedArticle) {
            statusCell.innerHTML = renderStatusCell(updatedArticle);
        }
        updateRetryBtn();
    }

    // =================== Tab 切换 ===================
    document.querySelectorAll('.tab').forEach(tab => {
        tab.onclick = () => {
            document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
            document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
            tab.classList.add('active');
            const pane = $('tab-' + tab.dataset.tab);
            if (pane) pane.classList.add('active');
            // 切换到图表时刷新
            if (tab.dataset.tab === 'charts') refreshCharts();
            // 切换到历史时加载
            if (tab.dataset.tab === 'history') loadHistory();
        };
    });

    // =================== 日志 ===================
    function addLog(msg, level) {
        const div = document.createElement('div');
        div.className = 'log-line log-' + (level || 'info');
        const time = new Date().toLocaleTimeString();
        div.textContent = `[${time}] ${msg}`;
        logArea.appendChild(div);
        logArea.scrollTop = logArea.scrollHeight;
        // 限制行数
        while (logArea.children.length > 1000) logArea.removeChild(logArea.firstChild);
    }
    clearLogBtn.onclick = () => { logArea.innerHTML = ''; };

    // =================== 历史 ===================
    async function loadHistory() {
        const list = await api('/api/history');
        historyBody.innerHTML = '';
        (Array.isArray(list) ? list : []).reverse().forEach(h => {
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td title="${escAttr(h.title || '')}">${escHtml((h.title || '').substring(0, 60))}</td>
                <td>${escHtml(h.journal || '')}</td>
                <td>${h.year || ''}</td>
                <td>${formatSize(h.file_size)}</td>
                <td>${h.download_time || ''}</td>
                <td class="col-link"></td>
            `;
            // 下载按钮
            const linkTd = tr.querySelector('.col-link');
            const dlBtn = document.createElement('button');
            dlBtn.className = 'btn-sm btn-accent';
            dlBtn.textContent = '⬇';
            dlBtn.title = '下载 PDF 到本地';
            dlBtn.onclick = function() { downloadPdf(h, dlBtn); };
            linkTd.appendChild(dlBtn);
            historyBody.appendChild(tr);
        });
    }
    clearHistoryBtn.onclick = async () => {
        if (!(await uiConfirm('确定清空下载历史?'))) return;
        await api('/api/history/clear', {});
        historyBody.innerHTML = '';
        addLog('下载历史已清空', 'info');
    };

    // =================== 统计卡片 ===================
    function updateStatCards(s) {
        statFound.textContent = s.found || 0;
        statDownloaded.textContent = s.downloaded || 0;
        statFailed.textContent = s.failed || 0;
        statSkipped.textContent = s.skipped || 0;
    }

    // =================== 统计条形图 ===================
    function computeLocalStats() {
        const yearCounts = {};
        const journalCounts = {};
        const keywordCounts = {};
        const zoneCounts = {};
        const downloadCounts = { '待下载': 0, '已下载': 0, '下载失败': 0, '已跳过': 0 };
        const ifTopList = []; // [{label, if}]
        const journalIfMap = {}; // 去重用

        for (const a of articles) {
            const y = a.year;
            if (y) yearCounts[y] = (yearCounts[y] || 0) + 1;
            const j = (a.journal || '').trim();
            if (j) journalCounts[j] = (journalCounts[j] || 0) + 1;

            // 关键词命中统计
            const mkw = a.matched_keywords || [];
            mkw.forEach(function(kw) {
                keywordCounts[kw] = (keywordCounts[kw] || 0) + 1;
            });

            // JCR 分区统计
            if (a._journal_metrics && a._journal_metrics.jcr_zone) {
                const zone = a._journal_metrics.jcr_zone;
                zoneCounts[zone] = (zoneCounts[zone] || 0) + 1;
            } else if (a._journal_metrics && a._journal_metrics.jcr_if != null) {
                // 有IF但没有分区
                zoneCounts['未收录'] = (zoneCounts['未收录'] || 0) + 1;
            }

            // 下载状态统计
            const status = a.download_status || '';
            if (status === 'success' || status === 'exists') downloadCounts['已下载']++;
            else if (status === 'failed') downloadCounts['下载失败']++;
            else if (status === 'skipped') downloadCounts['已跳过']++;
            else downloadCounts['待下载']++;

            // IF TOP 列表（每个期刊只取一条）
            if (a._journal_metrics && a._journal_metrics.jcr_if > 0 && j && !journalIfMap[j]) {
                journalIfMap[j] = true;
                ifTopList.push({ journal: j, if_val: a._journal_metrics.jcr_if });
            }
        }

        // IF TOP10 转为 { label: count } 格式，count 即 IF 值
        ifTopList.sort(function(a, b) { return b.if_val - a.if_val; });
        const ifTopData = {};
        ifTopList.slice(0, 10).forEach(function(item) {
            ifTopData[item.journal] = item.if_val;
        });

        return { yearCounts, journalCounts, keywordCounts, zoneCounts, downloadCounts, ifTopData };
    }

    function refreshCharts() {
        if (typeof Charts === 'undefined') return;
        const stats = computeLocalStats();

        // 概览卡片
        const overviewEl = $('chartsOverview');
        if (overviewEl) {
            var totalArticles = articles.length;
            var uniqueJournals = Object.keys(stats.journalCounts).length;
            var uniqueKeywords = Object.keys(stats.keywordCounts).length;
            var q1Count = stats.zoneCounts['Q1'] || 0;
            var q1Pct = totalArticles > 0 ? ((q1Count / totalArticles) * 100).toFixed(1) : '0.0';
            var avgIF = 'N/A';
            var ifSum = 0, ifCnt = 0;
            articles.forEach(function(a) {
                if (a._journal_metrics && a._journal_metrics.jcr_if > 0) {
                    ifSum += a._journal_metrics.jcr_if;
                    ifCnt++;
                }
            });
            if (ifCnt > 0) avgIF = ifSum / ifCnt;

            Charts.renderOverview(overviewEl, [
                { label: '论文总数', value: totalArticles, color: 'var(--accent)' },
                { label: '期刊种数', value: uniqueJournals, color: '#8b5cf6' },
                { label: '关键词数', value: uniqueKeywords, color: '#ec4899' },
                { label: 'Q1 占比', value: q1Pct + '%', sub: q1Count + ' 篇', color: '#10b981' },
                { label: '平均 IF', value: typeof avgIF === 'number' ? avgIF.toFixed(1) : avgIF, color: '#f59e0b' },
                { label: '已下载', value: stats.downloadCounts['已下载'] || 0, color: 'var(--success)' },
            ]);
        }

        // 摘要文字
        const summaryEl = $('chartsSummary');
        if (summaryEl) {
            summaryEl.textContent = '共 ' + articles.length + ' 篇论文，' + Object.keys(stats.journalCounts).length + ' 种期刊';
        }

        // 期刊分布：附加 IF 和 JCR 分区信息
        const enrichedJournalCounts = {};
        for (const [journal, count] of Object.entries(stats.journalCounts)) {
            const sample = articles.find(function(a) { return a.journal === journal && a._journal_metrics; });
            let label = journal;
            if (sample && sample._journal_metrics) {
                const m = sample._journal_metrics;
                const parts = [];
                if (m.jcr_if != null && m.jcr_if > 0) parts.push('IF ' + m.jcr_if);
                if (m.jcr_zone) parts.push(m.jcr_zone);
                if (parts.length > 0) label = journal + ' [' + parts.join(' ') + ']';
            }
            enrichedJournalCounts[label] = count;
        }

        var yearEl = $('yearBars');
        var journalEl = $('journalBars');
        var kwEl = $('keywordBars');
        var zoneEl = $('zoneBars');
        var dlEl = $('downloadBars');
        var ifEl = $('ifTopBars');

        if (yearEl) Charts.renderBars(yearEl, stats.yearCounts, { sortByValue: false });
        if (journalEl) Charts.renderBars(journalEl, enrichedJournalCounts, { maxItems: 20 });
        if (kwEl) Charts.renderBars(kwEl, stats.keywordCounts, { maxItems: 15, barColor: '#ec4899' });
        if (zoneEl) {
            var zoneOrder = { 'Q1': 1, 'Q2': 2, 'Q3': 3, 'Q4': 4 };
            var sortedZone = {};
            Object.keys(stats.zoneCounts).sort(function(a, b) {
                return (zoneOrder[a] || 99) - (zoneOrder[b] || 99);
            }).forEach(function(k) { sortedZone[k] = stats.zoneCounts[k]; });
            if (Object.keys(sortedZone).length > 0) {
                Charts.renderBars(zoneEl, sortedZone, { sortByValue: false, barColor: '#10b981' });
            }
        }
        if (dlEl) {
            var dlOrder = { '已下载': 1, '下载失败': 2, '已跳过': 3, '待下载': 4 };
            var sortedDl = {};
            Object.keys(stats.downloadCounts).sort(function(a, b) {
                return (dlOrder[a] || 99) - (dlOrder[b] || 99);
            }).forEach(function(k) { sortedDl[k] = stats.downloadCounts[k]; });
            Charts.renderBars(dlEl, sortedDl, { sortByValue: false, barColor: '#6366f1' });
        }
        if (ifEl) Charts.renderBars(ifEl, stats.ifTopData, { maxItems: 10, barColor: '#f59e0b' });

        // 存储统计快照供导出使用
        window._chartStats = stats;
    }

    // =================== 图表导出 ===================
    var exportCsvBtn = $('exportCsvBtn');
    var exportPngBtn = $('exportPngBtn');

    if (exportCsvBtn) {
        exportCsvBtn.onclick = function() {
            var stats = window._chartStats || computeLocalStats();
            if (!articles.length) { toast('暂无数据可导出', 'warning'); return; }
            Charts.exportCsv([
                { title: '年份分布', data: stats.yearCounts },
                { title: '期刊分布', data: stats.journalCounts },
                { title: '关键词命中', data: stats.keywordCounts },
                { title: 'JCR分区', data: stats.zoneCounts },
                { title: '下载状态', data: stats.downloadCounts },
                { title: 'IF TOP10', data: stats.ifTopData },
            ], 'Nature论文统计_' + new Date().toISOString().slice(0, 10) + '.csv');
            toast('CSV 已导出', 'success');
        };
    }

    if (exportPngBtn) {
        exportPngBtn.onclick = function() {
            var chartsTab = $('tab-charts');
            if (!articles.length) { toast('暂无数据可导出', 'warning'); return; }
            Charts.exportPng(chartsTab, 'Nature论文统计图表_' + new Date().toISOString().slice(0, 10) + '.png');
            toast('统计图表已导出', 'success');
        };
    }

    // =================== SocketIO 事件 ===================
    Sock.on('log', d => addLog(d.msg, d.level));

    Sock.on('progress', d => {
        const pct = d.total > 0 ? Math.round((d.current / d.total) * 100) : 0;
        if (progressBarFill) {
            progressBarFill.style.width = pct + '%';
        }
        if (currentPhase === 'search') {
            progressText.textContent = '\u641c\u7d22\u7b2c ' + d.current + '/' + d.total + ' \u9875 (' + pct + '%)';
        } else {
            progressText.textContent = '\u4e0b\u8f7d: ' + d.current + '/' + d.total + ' (' + pct + '%)';
        }
    });

    Sock.on('progress_detail', d => {
        if (d.speed) speedLabel.textContent = '\u901f\u5ea6: ' + d.speed;
        if (d.downloaded || d.total_size) sizeLabel.textContent = `${formatSize(d.downloaded)} / ${formatSize(d.total_size)}`;
    });

    Sock.on('eta', d => { etaText.textContent = d.eta ? 'ETA: ' + d.eta : ''; });

    Sock.on('phase', d => {
        currentPhase = d.phase;
        const phaseName = d.phase === 'search' ? '\u641c\u7d22\u9636\u6bb5' : '\u4e0b\u8f7d\u9636\u6bb5';
        addLog('>>> \u9636\u6bb5: ' + phaseName, 'info');
        progressText.textContent = phaseName;
        progressBarFill.style.width = '0%';
        if (downloadStatsLabel) downloadStatsLabel.textContent = '';
    });

    Sock.on('current_file', d => {
        if (currentFileLabel) {
            currentFileLabel.textContent = '\u6b63\u5728\u4e0b\u8f7d (' + d.index + '/' + d.total + '): ' + (d.title || '');
        }
    });

    Sock.on('stats', d => {
        updateStatCards(d);
        // 更新进度行中的实时统计
        if (downloadStatsLabel && currentPhase === 'download') {
            var parts = [];
            if (d.downloaded > 0) parts.push('\u2705 \u5df2\u6210\u529f ' + d.downloaded);
            if (d.failed > 0) parts.push('\u274C \u5df2\u5931\u8d25 ' + d.failed);
            if (d.skipped > 0) parts.push('\u23ED \u5df2\u8df3\u8fc7 ' + d.skipped);
            downloadStatsLabel.textContent = parts.join('  |  ');
        }
    });

    Sock.on('article_found', d => {
        articles.push(d);
        updateFilterOptions();
        // 增量追加：仅在匹配当前筛选条件时添加 DOM 行
        if (passesFilter(d)) {
            appendArticleRow(d);
        } else {
            articleCount.textContent = `共 ${filteredArticles.length} / ${articles.length} 篇`;
        }
        // 节流刷新统计图表（每2秒最多一次）
        if (!chartTimer) {
            chartTimer = setTimeout(() => { refreshCharts(); chartTimer = null; }, 2000);
        }
        // 防抖触发期刊指标获取：每次新文章到达时重置1秒倒计时，
        // 等文章批量到达后再统一获取，避免频繁请求 LetPub
        if (_metricsTimer) clearTimeout(_metricsTimer);
        _metricsTimer = setTimeout(() => {
            _metricsTimer = null;
            fetchJournalMetrics();
            fetchPaperCitations();
        }, 1000);
    });

    Sock.on('download_result', d => {
        // 增量更新：仅修改对应行的状态，不重绘整个表格
        updateArticleRow(d.article.href, d.status, d.article);
    });

    Sock.on('finished', async d => {
        // 防护：如果客户端已经认为有新任务在运行，验证服务器状态
        // 避免旧任务的 finished 事件延迟到达后错误地杀死新任务的 UI
        if (isRunning) {
            try {
                var st = await api('/api/status');
                if (st.running) return;  // 服务器确认引擎仍在运行，忽略此过期事件
            } catch (e) { /* 状态检查失败则继续处理 */ }
        }
        setRunning(false);
        isPaused = false;
        // 重置所有可能残留的按钮 loading 状态
        btnLoading(searchBtn, false);
        btnLoading(downloadAllBtn, false);
        btnLoading(downloadSelBtn, false);
        if (chartTimer) { clearTimeout(chartTimer); chartTimer = null; }
        // 格式化摘要为可读文本
        let summary = '';
        if (d && typeof d === 'object' && !Array.isArray(d)) {
            const parts = [];
            if (d.found != null) parts.push(`发现 ${d.found} 篇`);
            if (d.downloaded != null) parts.push(`下载成功 ${d.downloaded} 篇`);
            if (d.failed != null) parts.push(`失败 ${d.failed} 篇`);
            if (d.skipped != null) parts.push(`跳过 ${d.skipped} 篇`);
            summary = parts.length ? parts.join('，') : JSON.stringify(d);
        } else if (typeof d === 'string') {
            summary = d;
        } else {
            summary = String(d);
        }
        addLog('任务完成: ' + summary, 'success');
        progressText.textContent = '任务完成';
        progressBarFill.style.width = '100%';
        currentPhase = '';
        if (currentFileLabel) currentFileLabel.textContent = '';
        if (downloadStatsLabel) downloadStatsLabel.textContent = '';
        speedLabel.textContent = '';
        sizeLabel.textContent = '';
        refreshCharts();
        updateRetryBtn();
        toast('任务完成！' + summary, 'success');
        notifyTaskComplete(d, summary);
        // 搜索完成后预检已存在的 PDF 文件，再获取期刊指标和论文引用
        if (articles.length > 0) {
            // 取消 articles_updated 的防抖 timer，避免重复调用 fetchJournalMetrics
            if (_metricsTimer) { clearTimeout(_metricsTimer); _metricsTimer = null; }
            await checkExistingFiles();
            fetchJournalMetrics();
            fetchPaperCitations();
            // 批量获取摘要较短的论文的完整摘要和作者信息（后台执行，不阻塞UI）
            batchFetchAbstracts();
        }
    });

    /** 调用后端预检接口，标记已存在的文章为 exists 状态 */
    async function checkExistingFiles() {
        try {
            var params = getParams();
            var res = await api('/api/check-existing', {
                articles: articles.map(function(a) {
                    return { href: a.href, title: a.title, year: a.year, journal: a.journal };
                }),
                save_dir: params.save_dir,
                start_year: params.start_year,
                end_year: params.end_year,
            });
            if (!res.ok || !res.existing) return;
            var existingSet = new Set(res.existing);
            var changed = false;
            articles.forEach(function(a) {
                if (existingSet.has(a.href) && !a.download_status) {
                    a.download_status = 'exists';
                    changed = true;
                }
            });
            if (changed) {
                renderArticles();
                addLog('预检完成: ' + existingSet.size + ' 篇论文已在本地存在', 'info');
            }
        } catch (e) {
            console.error('[checkExisting]', e);
        }
    }

    /** 获取所有唯一期刊的 JCR 影响因子和分区（LetPub），后台执行不阻塞 */
    async function fetchJournalMetrics() {
        // 防止并发调用
        if (_fetchingMetrics) return;
        _fetchingMetrics = true;
        var myGen = _bgGen;
        try {
            var journals = new Set();
            articles.forEach(function(a) {
                if (a.journal && a.journal.trim()) journals.add(a.journal.trim());
            });
            if (journals.size === 0) return;

            // 过滤掉已有缓存的期刊（_journal_metrics 非 null 即为已查询过）
            var toFetch = [];
            journals.forEach(function(j) {
                var hasMetrics = articles.some(function(a) {
                    return a.journal === j && a._journal_metrics != null;
                });
                if (!hasMetrics) toFetch.push(j);
            });
            if (toFetch.length === 0) return;

            addLog('正在获取 ' + toFetch.length + ' 个期刊的影响因子...', 'info');
            var fetched = 0;
            for (var i = 0; i < toFetch.length; i++) {
                if (_bgGen !== myGen) return;
                try {
                    var res = await api('/api/journal-metrics', { journal: toFetch[i] });
                    // 安全检查：await 期间 articles 可能被 clearArticles() 清空（如用户点了"下载全部"）
                    if (articles.length === 0) return;
                    if (res.ok && res.metrics) {
                        // 更新所有匹配该期刊的文章
                        articles.forEach(function(a) {
                            if (a.journal === toFetch[i]) {
                                a._journal_metrics = res.metrics;
                            }
                        });
                        fetched++;
                    } else if (res.error) {
                        // 查询失败时也标记为已查询（空对象），避免重复请求同一期刊
                        var failedMetrics = { name: toFetch[i], jcr_if: null, jcr_zone: null, _error: res.error };
                        articles.forEach(function(a) {
                            if (a.journal === toFetch[i] && a._journal_metrics == null) {
                                a._journal_metrics = failedMetrics;
                            }
                        });
                        console.warn('[journal-metrics] ' + toFetch[i] + ': ' + res.error);
                    }
                } catch (e) {
                    // 网络异常也标记，避免重复请求
                    var errMetrics = { name: toFetch[i], jcr_if: null, jcr_zone: null, _error: String(e) };
                    articles.forEach(function(a) {
                        if (a.journal === toFetch[i] && a._journal_metrics == null) {
                            a._journal_metrics = errMetrics;
                        }
                    });
                    console.error('[journal-metrics]', toFetch[i], e);
                }
                // 请求间隔防限流
                if (i < toFetch.length - 1) await new Promise(function(r) { setTimeout(r, 300); });
            }
            if (fetched > 0 && articles.length > 0) {
                renderArticles();
                refreshCharts();
                addLog('期刊指标获取完成: ' + fetched + ' 个期刊', 'success');
            }
        } finally {
            _fetchingMetrics = false;
        }
    }

    /** 批量获取所有论文的被引次数（OpenAlex /works API） */
    async function fetchPaperCitations() {
        // 防止并发调用
        if (_fetchingCitations) return;
        _fetchingCitations = true;
        var myGen = _bgGen;
        try {
            // 收集有 DOI 且尚未查询的文章
            var doiMap = {};  // doi -> [article indices]
            articles.forEach(function(a, idx) {
                if (a.doi && a._cited_by_count == null) {
                    if (!doiMap[a.doi]) doiMap[a.doi] = [];
                    doiMap[a.doi].push(idx);
                }
            });
            var dois = Object.keys(doiMap);
            if (dois.length === 0) return;

            addLog('正在获取 ' + dois.length + ' 篇论文的被引次数...', 'info');

            // 分批查询，每批最多 20 个 DOI
            var BATCH_SIZE = 20;
            var totalUpdated = 0;
            for (var i = 0; i < dois.length; i += BATCH_SIZE) {
                if (_bgGen !== myGen) return;
                var batch = dois.slice(i, i + BATCH_SIZE);
                try {
                    var res = await api('/api/paper-citations', { dois: batch });
                    // 安全检查：await 期间 articles 可能被 clearArticles() 清空
                    if (articles.length === 0) return;
                    if (res.ok && res.results) {
                        for (var doi in res.results) {
                            var data = res.results[doi];
                            var count = data.cited_by_count;
                            var indices = doiMap[doi] || [];
                            indices.forEach(function(idx) {
                                if (articles[idx]) articles[idx]._cited_by_count = count;
                            });
                            totalUpdated += indices.length;
                        }
                    }
                } catch (e) {
                    console.error('[paper-citations] batch error:', e);
                }
                // 批次间延迟防限流
                if (i + BATCH_SIZE < dois.length) {
                    await new Promise(function(r) { setTimeout(r, 500); });
                }
            }
            if (totalUpdated > 0 && articles.length > 0) {
                renderArticles();
                addLog('论文引用获取完成: ' + totalUpdated + ' 篇', 'success');
            }
        } finally {
            _fetchingCitations = false;
        }
    }

    /** 批量获取摘要较短的论文的完整摘要和作者信息（后台执行） */
    async function batchFetchAbstracts() {
        // 筛选出需要补充摘要的论文：snippet 为空或很短，且未获取过完整摘要
        var needFetch = articles.filter(function(a) {
            if (a.full_abstract) return false;  // 已获取过
            var snippet = a.snippet || '';
            return snippet.length < 80;  // 摘要太短
        });
        if (needFetch.length === 0) return;

        var myGen = _bgGen;  // 捕获当前代数，用于检测取消
        addLog('正在批量获取 ' + needFetch.length + ' 篇论文的完整摘要和作者信息...', 'info');
        var fetched = 0;
        for (var i = 0; i < needFetch.length; i++) {
            if (_bgGen !== myGen) { addLog('批量获取摘要已取消', 'info'); return; }
            var a = needFetch[i];
            try {
                var res = await api('/api/fetch-abstract', {
                    href: a.href,
                    proxy: proxyInput.value.trim(),
                });
                if (articles.length === 0) return;  // 被清空
                if (res.ok && res.abstract) {
                    a.full_abstract = res.abstract;
                    fetched++;
                }
                if (res.ok && res.authors && (!a.authors || a.authors.length < 20)) {
                    a.authors = res.authors;
                }
            } catch (e) {
                console.error('[batchAbstract]', a.href, e);
            }
            // 请求间隔防限流
            if (i < needFetch.length - 1) {
                await new Promise(function(r) { setTimeout(r, 500); });
            }
        }
        if (fetched > 0 && articles.length > 0) {
            addLog('批量获取完成: ' + fetched + ' 篇完整摘要', 'success');
        }
    }

    // =================== 工具函数 ===================
    function getNatureUrl(href) {
        if (!href) return '';
        // 已经是完整 URL
        if (href.startsWith('http://') || href.startsWith('https://')) return href;
        // 相对路径，拼接 nature.com
        if (href.startsWith('/')) return 'https://www.nature.com' + href;
        return 'https://www.nature.com/' + href;
    }
    function escHtml(s) { return String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }
    function escAttr(s) { return String(s || '').replace(/&/g, '&amp;').replace(/"/g, '&quot;'); }
    function truncate(s, n) { s = String(s || ''); return s.length > n ? s.substring(0, n - 3) + '...' : s; }
    function formatSize(bytes) {
        if (!bytes || bytes <= 0) return '-';
        const units = ['B', 'KB', 'MB', 'GB'];
        let i = 0;
        while (bytes >= 1024 && i < units.length - 1) { bytes /= 1024; i++; }
        return bytes.toFixed(i > 0 ? 1 : 0) + ' ' + units[i];
    }

    /**
     * 下载已保存的 PDF 文件到本地浏览器
     * @param {Object} article - 文章对象（需包含 href, 可选 title/year/journal）
     * @param {HTMLElement} btn - 触发按钮（用于加载状态）
     */
    async function downloadPdf(article, btn) {
        if (btn) btnLoading(btn, true, '查找中...');
        try {
            const res = await api('/api/download-file', {
                href: article.href,
                title: article.title,
                year: article.year,
                journal: article.journal,
            });
            if (res.ok && res.url) {
                // 从 URL 提取文件名
                const urlParts = res.url.split('/');
                const fileName = decodeURIComponent(urlParts[urlParts.length - 1]);
                // 通过隐藏的 a 标签触发浏览器下载
                const a = document.createElement('a');
                a.href = res.url;
                a.download = fileName;  // 设置正确的下载文件名
                document.body.appendChild(a);
                a.click();
                document.body.removeChild(a);
                toast('PDF 下载已开始: ' + fileName, 'success');
            } else {
                toast('文件未找到: ' + (res.error || '未知错误'), 'error');
            }
        } catch (e) {
            toast('下载失败: ' + e.message, 'error');
        } finally {
            if (btn) btnLoading(btn, false, '⬇');
        }
    }

    // =================== ZIP 打包下载 ===================
    downloadZipBtn.onclick = async function () {
        // 先检查是否有已下载的文章
        const hasDownloaded = articles.some(a => a.download_status === 'success' || a.download_status === 'exists');
        if (!hasDownloaded) {
            toast('没有已下载的文章可以打包', 'warning');
            return;
        }
        btnLoading(downloadZipBtn, true, '正在打包...');
        addLog('正在打包所有已下载的 PDF...', 'info');
        toast('正在打包 ZIP，文件较大请耐心等待...', 'info');
        try {
            // 使用 GET 请求触发浏览器下载
            window.location.href = '/api/download-zip';
            // 3秒后恢复按钮状态（打包在后台进行）
            setTimeout(() => {
                btnLoading(downloadZipBtn, false, '打包下载 ZIP');
                addLog('ZIP 打包请求已发送', 'success');
            }, 3000);
        } catch (e) {
            btnLoading(downloadZipBtn, false, '打包下载 ZIP');
            toast('打包失败: ' + e.message, 'error');
        }
    };

    // =================== 新手引导 ===================
    const guideSteps = [
        {
            icon: '&#128075;',
            heading: '欢迎使用 Nature 论文下载器',
            desc: '这是一款 <strong>Nature 系列期刊论文</strong>批量搜索与下载工具。<br>支持按关键词、年份、文章类型检索，并可通过 Sci-Hub 自动下载 PDF。<br>接下来花一分钟了解主要功能。'
        },
        {
            icon: '&#128269;',
            heading: '搜索论文',
            desc: '在左侧面板输入 <strong>关键词</strong>（如 sketch、CAD），设置年份范围和搜索页数。<br>支持 <strong>任意命中(OR)</strong> 和 <strong>全部命中(AND)</strong> 两种匹配模式。<br>还可通过"文章类型"筛选 Research、Review 等类别。<br>点击"搜索"即可查看结果，"一键搜索并下载"会自动完成全流程。'
        },
        {
            icon: '&#128229;',
            heading: '下载论文',
            desc: '搜索结果以列表展示，<strong>勾选</strong>后点击"下载选中"即可批量下载。<br>每篇论文会显示期刊、年份、影响因子和 JCR 分区。<br>已下载过的论文会标记为 <strong>"已存在"</strong>，自动跳过避免重复。<br>下载进度、速度和预计剩余时间会实时显示在顶部。'
        },
        {
            icon: '&#127760;',
            heading: '网络代理（可选）',
            desc: '如果 Sci-Hub 下载失败，可能是网络问题。<br>在左侧"网络代理"栏填入代理地址，如 <strong>http://127.0.0.1:7890</strong>，<br>下载请求会走代理通道，提高成功率。<br>如果不使用 Sci-Hub 或网络正常，留空即可。'
        },
        {
            icon: '&#128279;',
            heading: 'DOI 直接下载',
            desc: '已知论文 DOI 时，无需搜索即可直接下载。<br>在左侧"DOI 直接下载"栏输入 DOI（如 <strong>10.1038/s44172-026-00692-7</strong>），<br>点击"下载"按钮，系统会自动解析并下载该论文。<br>适合从参考文献或推荐中快速获取特定论文。'
        },
        {
            icon: '&#127881;',
            heading: '准备就绪',
            desc: '现在可以开始使用了！<br>如需重新查看本引导，点击操作栏的 <strong>"更多 ▾" → "查看使用引导"</strong>。<br>祝你检索顺利！'
        }
    ];

    var guideCurrentStep = 0;
    var guideOverlay = $('guideOverlay');
    var guideTitle = $('guideTitle');
    var guideStepIndicator = $('guideStepIndicator');
    var guideIcon = $('guideIcon');
    var guideHeading = $('guideHeading');
    var guideDesc = $('guideDesc');
    var guideDots = $('guideDots');
    var guidePrevBtn = $('guidePrevBtn');
    var guideNextBtn = $('guideNextBtn');
    var guideSkipBtn = $('guideSkipBtn');
    var showGuideBtn = $('showGuideBtn');

    function renderGuideStep(step) {
        guideCurrentStep = step;
        var s = guideSteps[step];
        guideTitle.textContent = step === 0 ? '欢迎使用' : '功能介绍';
        guideStepIndicator.textContent = (step + 1) + ' / ' + guideSteps.length;
        guideIcon.innerHTML = s.icon;
        guideHeading.textContent = s.heading;
        guideDesc.innerHTML = s.desc;
        guidePrevBtn.style.visibility = step === 0 ? 'hidden' : 'visible';
        guideNextBtn.textContent = step === guideSteps.length - 1 ? '开始使用' : '下一步';
        // 更新小圆点
        guideDots.innerHTML = '';
        for (var i = 0; i < guideSteps.length; i++) {
            var dot = document.createElement('span');
            dot.className = 'guide-dot' + (i === step ? ' active' : '');
            guideDots.appendChild(dot);
        }
    }

    function showGuide() {
        guideCurrentStep = 0;
        renderGuideStep(0);
        guideOverlay.classList.add('active');
    }

    function hideGuide() {
        guideOverlay.classList.remove('active');
        try { localStorage.setItem('nature_guide_seen', '1'); } catch (e) {}
    }

    guideNextBtn.onclick = function () {
        if (guideCurrentStep < guideSteps.length - 1) {
            renderGuideStep(guideCurrentStep + 1);
        } else {
            hideGuide();
        }
    };
    guidePrevBtn.onclick = function () {
        if (guideCurrentStep > 0) renderGuideStep(guideCurrentStep - 1);
    };
    guideSkipBtn.onclick = hideGuide;
    guideOverlay.onclick = function (e) {
        if (e.target === guideOverlay) hideGuide();
    };
    if (showGuideBtn) {
        showGuideBtn.onclick = showGuide;
    }

    // 首次访问自动弹出引导
    function checkFirstVisit() {
        try {
            if (!localStorage.getItem('nature_guide_seen')) {
                setTimeout(showGuide, 800);
            }
        } catch (e) {
            // localStorage 不可用时默认显示引导
            setTimeout(showGuide, 800);
        }
    }

    // =================== 初始化 ===================
    async function init() {
        await loadConfig();
        await loadKeywordSets();
        await loadHistory();
        await loadSearchHistory();

        // #1: 恢复上次会话的文章数据
        try {
            const artData = await api('/api/articles');
            if (artData && Array.isArray(artData.articles) && artData.articles.length > 0) {
                articles = artData.articles;
                updateFilterOptions();
                renderArticles();
                // 从本地数据计算并更新统计卡片
                const localStats = { found: articles.length, downloaded: 0, failed: 0, skipped: 0 };
                for (const a of articles) {
                    if (a.download_status === 'success') localStats.downloaded++;
                    else if (a.download_status === 'failed') localStats.failed++;
                    else if (a.download_status === 'exists' || a.download_status === 'skipped') localStats.skipped++;
                }
                updateStatCards(artData.stats || localStats);
                refreshCharts();
                addLog(`已恢复上次会话: ${articles.length} 篇文章`, 'info');
                toast(`已恢复 ${articles.length} 篇文章数据`, 'info');
                fetchJournalMetrics();  // 恢复时也获取期刊指标
                fetchPaperCitations();  // 恢复时也获取论文引用
            }
        } catch (e) {
            console.error('[Init] 恢复会话失败:', e);
        }

        addLog('系统就绪，请添加关键词并开始搜索。', 'info');

        // #2: 同步引擎运行状态和暂停状态
        try {
            const st = await api('/api/status');
            if (st.paused) {
                isPaused = true;
                pauseBtn.textContent = '恢复';
            }
            if (st.running) {
                // 引擎正在运行中，同步 UI 为运行状态
                setRunning(true);
                addLog('检测到后台任务正在运行...', 'info');
                toast('后台任务仍在运行中', 'info');
            }
            // 检测引擎是否卡死（运行中但无文章）
            if (st.running && st.article_count === 0) {
                addLog('检测到引擎可能卡死，正在重置...', 'warn');
                await api('/api/force-stop', {});
                setRunning(false);
                btnLoading(searchBtn, false);
                btnLoading(downloadAllBtn, false);
                btnLoading(downloadSelBtn, false);
                toast('已自动重置卡死的任务', 'warning');
            }
        } catch (e) {
            console.error('[Init] 状态检查失败:', e);
        }

        // #3: 首次访问弹出新手引导
        checkFirstVisit();
    }

    init();
})();
