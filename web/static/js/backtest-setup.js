// backtest-setup.js — 回测策略选择器 + 页面初始化（默认日期）
// 由 app.js 拆分而来；经典脚本共享全局作用域，按 index.html 中的顺序加载。
'use strict';

// -------- 回测：策略选择 --------
async function loadBacktestStrategies() {
  if (allStrategies.length === 0) {
    try {
      const r = await API('/strategies');
      allStrategies = r.strategies;
    } catch (e) { return; }
  }
  const sel = document.getElementById('bt-strategy-id');
  const optgroups = {};
  allStrategies.forEach(s => {
    if (s.kind === 'cross_section') return;  // 因子选股走单独的回测类型
    if (!optgroups[s.kind]) optgroups[s.kind] = [];
    optgroups[s.kind].push(s);
  });
  const kindLabel = { preset: '📦 预置策略', builder: '🎛️ 条件构建', python: '🐍 Python' };
  sel.innerHTML = Object.entries(optgroups).map(([kind, list]) => `
    <optgroup label="${kindLabel[kind] || kind}">
      ${list.map(s => `<option value="${s.id}">${s.name} (${s.category})</option>`).join('')}
    </optgroup>
  `).join('');
  onBacktestStrategyChange();
}

window.onBacktestStrategyChange = function() {
  const id = document.getElementById('bt-strategy-id').value;
  const s = allStrategies.find(x => x.id === id);
  if (!s) return;
  document.getElementById('bt-strategy-desc').innerHTML = s.description;
  const paramsEl = document.getElementById('bt-strategy-params');
  paramsEl.innerHTML = s.params.map(p => `
    <div>
      <div class="label text-xs">${p.label} ${p.help ? `<span title="${p.help}" class="text-slate-400">ⓘ</span>` : ''}</div>
      <input data-param="${p.name}" type="number" value="${p.default}" step="${p.step || 1}"
        ${p.min !== null ? `min="${p.min}"` : ''} ${p.max !== null ? `max="${p.max}"` : ''}
        class="field text-sm">
    </div>
  `).join('');
};

// -------- 初始化 --------
// 默认日期填过去半年
(function initDates() {
  const end = new Date();
  const start = new Date();
  start.setMonth(start.getMonth() - 6);
  document.getElementById('bt-start').value = start.toISOString().slice(0, 10);
  document.getElementById('bt-end').value = end.toISOString().slice(0, 10);
})();


