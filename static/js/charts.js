/**
 * charts.js - 统计图表 + 导出
 * 年份分布、期刊分布、关键词命中、JCR分区、下载状态、IF TOP10
 */
(function () {
    'use strict';

    const PALETTE = [
        '#6366f1', '#8b5cf6', '#ec4899', '#10b981', '#f59e0b',
        '#06b6d4', '#ef4444', '#14b8a6', '#f97316', '#84cc16',
        '#a855f7', '#3b82f6', '#e879f9', '#22d3ee', '#fbbf24',
    ];

    function escHtml(s) {
        return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    /**
     * 渲染水平条形图
     * @param {HTMLElement} container
     * @param {Object} data - { label: count, ... }
     * @param {Object} opts - { sortByValue, maxItems, barColor, compactLabel }
     */
    function renderBars(container, data, opts) {
        opts = opts || {};
        var entries = Object.entries(data);
        if (!entries.length) {
            container.innerHTML = '<div class="stats-empty">暂无数据</div>';
            return;
        }

        if (opts.sortByValue !== false) {
            entries.sort(function(a, b) { return b[1] - a[1]; });
        } else {
            entries.sort(function(a, b) { return String(a[0]).localeCompare(String(b[0])); });
        }

        var maxItems = opts.maxItems || 30;
        var display = entries.slice(0, maxItems);
        var maxVal = Math.max.apply(null, display.map(function(e) { return e[1]; }).concat([1]));
        var total = entries.reduce(function(s, e) { return s + e[1]; }, 0);

        var html = '';
        display.forEach(function(entry, i) {
            var label = entry[0], count = entry[1];
            var pct = total > 0 ? ((count / total) * 100).toFixed(1) : '0.0';
            var barWidth = Math.max(2, (count / maxVal) * 100);
            var color = opts.barColor || PALETTE[i % PALETTE.length];
            var labelClass = opts.compactLabel ? 'bar-label bar-label-compact' : 'bar-label';
            html += '<div class="bar-row">' +
                '<span class="' + labelClass + '" title="' + escHtml(String(label)) + '">' + escHtml(String(label)) + '</span>' +
                '<div class="bar-track"><div class="bar-fill" style="width:' + barWidth + '%; background:' + color + ';"></div></div>' +
                '<span class="bar-count">' + count + '</span>' +
                '<span class="bar-pct">' + pct + '%</span>' +
                '</div>';
        });

        if (entries.length > maxItems) {
            html += '<div class="stats-more">... 还有 ' + (entries.length - maxItems) + ' 项未显示</div>';
        }

        container.innerHTML = html;
    }

    /**
     * 渲染概览卡片
     */
    function renderOverview(container, items) {
        var html = '';
        items.forEach(function(item) {
            html += '<div class="charts-overview-item">' +
                '<div class="ov-label">' + escHtml(item.label) + '</div>' +
                '<div class="ov-value" style="color:' + (item.color || 'var(--text-primary)') + ';">' + escHtml(String(item.value)) + '</div>' +
                (item.sub ? '<div class="ov-sub">' + escHtml(item.sub) + '</div>' : '') +
                '</div>';
        });
        container.innerHTML = html;
    }

    /**
     * 导出 CSV
     * @param {Array<Object>} sections - [{ title, data: {label: count} }]
     * @param {string} filename
     */
    function exportCsv(sections, filename) {
        var lines = [];
        sections.forEach(function(sec) {
            lines.push(sec.title);
            lines.push('名称,数量');
            Object.entries(sec.data).forEach(function(entry) {
                lines.push('"' + entry[0] + '",' + entry[1]);
            });
            lines.push('');
        });
        var bom = '\uFEFF';
        var blob = new Blob([bom + lines.join('\n')], { type: 'text/csv;charset=utf-8;' });
        var url = URL.createObjectURL(blob);
        var a = document.createElement('a');
        a.href = url;
        a.download = filename || 'statistics.csv';
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
    }

    /**
     * 导出统计图表为 PNG（使用 Canvas）
     */
    function exportPng(targetEl, filename) {
        // 克隆目标元素用于截图
        var clone = targetEl.cloneNode(true);
        clone.style.position = 'fixed';
        clone.style.top = '0';
        clone.style.left = '-9999px';
        clone.style.width = targetEl.offsetWidth + 'px';
        clone.style.background = '#ffffff';
        clone.style.padding = '24px';
        clone.style.zIndex = '-1';
        document.body.appendChild(clone);

        // 使用 html2canvas 或回退到手动构建
        if (typeof html2canvas !== 'undefined') {
            html2canvas(clone, { backgroundColor: '#ffffff', scale: 2 }).then(function(canvas) {
                var link = document.createElement('a');
                link.download = filename || 'charts.png';
                link.href = canvas.toDataURL('image/png');
                link.click();
                document.body.removeChild(clone);
            }).catch(function() {
                document.body.removeChild(clone);
                exportAsTextFallback(targetEl, filename);
            });
        } else {
            // 回退：构建一个纯文本版本的统计摘要
            document.body.removeChild(clone);
            exportAsTextFallback(targetEl, filename);
        }
    }

    function exportAsTextFallback(targetEl, filename) {
        var text = [];
        var panels = targetEl.querySelectorAll('.stats-panel');
        panels.forEach(function(panel) {
            var title = panel.querySelector('.stats-title');
            if (title) text.push('=== ' + title.textContent + ' ===');
            var rows = panel.querySelectorAll('.bar-row');
            rows.forEach(function(row) {
                var label = row.querySelector('.bar-label');
                var count = row.querySelector('.bar-count');
                var pct = row.querySelector('.bar-pct');
                if (label && count) {
                    text.push(label.textContent.trim() + '\t' + count.textContent.trim() + '\t' + (pct ? pct.textContent.trim() : ''));
                }
            });
            text.push('');
        });
        var bom = '\uFEFF';
        var blob = new Blob([bom + text.join('\n')], { type: 'text/plain;charset=utf-8;' });
        var url = URL.createObjectURL(blob);
        var a = document.createElement('a');
        a.href = url;
        a.download = (filename || 'charts').replace('.png', '.txt');
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
    }

    // 导出
    window.Charts = {
        renderBars: renderBars,
        renderOverview: renderOverview,
        exportCsv: exportCsv,
        exportPng: exportPng
    };
})();
