/**
 * socket.js - SocketIO 客户端封装
 * 先通过 HTTP 获取 user_id，再作为 query param 连接 SocketIO
 * 自动重连 + 事件分发 + 连接状态指示
 */
(function () {
    'use strict';

    // --- 连接状态指示器 ---
    const dot = document.querySelector('#connStatus .dot');
    const text = document.querySelector('#connStatus .conn-text');

    function setStatus(connected) {
        if (connected) {
            dot && dot.classList.add('online');
            dot && dot.classList.remove('offline');
            text && (text.textContent = '已连接');
        } else {
            dot && dot.classList.remove('online');
            dot && dot.classList.add('offline');
            text && (text.textContent = '已断开');
        }
    }

    // --- 延迟连接：先获取 user_id，再建立 SocketIO ---
    var socket = null;
    var _userId = null;

    /** 获取 user_id 并建立 SocketIO 连接 */
    async function initSocket() {
        try {
            // 通过 HTTP 请求触发 before_request，获取 user_id
            var res = await fetch('/api/session-id');
            var data = await res.json();
            _userId = data.user_id || '';
        } catch (e) {
            console.warn('[Sock] 获取 user_id 失败，使用空值连接', e);
            _userId = '';
        }

        socket = io({
            query: { user_id: _userId },
            reconnection: true,
            reconnectionAttempts: Infinity,
            reconnectionDelay: 1000,
            reconnectionDelayMax: 5000,
        });

        socket.on('connect', () => {
            setStatus(true);
            _bindHandlers();  // 每次连接（含重连）都重新绑定事件
        });
        socket.on('disconnect', () => setStatus(false));
        socket.on('connect_error', () => setStatus(false));
    }

    // --- 事件回调注册表 ---
    const handlers = {};
    var _boundEvents = {};  // 记录已绑定的事件（避免重复绑定）

    /** 将已注册的 handlers 绑定到 socket 实例 */
    function _bindHandlers() {
        if (!socket) return;
        Object.keys(handlers).forEach(function (event) {
            socket.off(event);  // 移除旧监听器，防止重连后重复触发
            socket.on(event, function (data) {
                handlers[event].forEach(function (cb) {
                    try { cb(data); } catch (e) { console.error('[Sock] ' + event + ' handler error:', e); }
                });
            });
        });
    }

    window.Sock = {
        on(event, fn) {
            if (!handlers[event]) handlers[event] = [];
            handlers[event].push(fn);
            // 绑定统一由 _bindHandlers() 在 connect 事件中处理
        },

        /** 移除某个事件的所有处理器 */
        off(event) {
            handlers[event] = [];
        },

        /** 获取 socket 实例 */
        get socket() { return socket; },

        /** 是否已连接 */
        get connected() { return socket ? socket.connected : false; },

        /** 获取当前用户 ID */
        get userId() { return _userId; },
    };

    // 启动连接
    initSocket();
})();
