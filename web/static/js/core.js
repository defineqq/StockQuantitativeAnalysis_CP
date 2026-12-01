// core.js — API 封装、Tab 切换、系统状态、数据接口健康面板
// 由 app.js 拆分而来；经典脚本共享全局作用域，按 index.html 中的顺序加载。
'use strict';


const API = (path, opts = {}) => {
  const headers = {'Content-Type': 'application/json', ...(opts.headers || {})};
  return fetch(`/api${path}`, { ...opts, headers })
    .then(async r => {
      const text = await r.text();
      let data;
      try { data = JSON.parse(text); } catch { data = { raw: text }; }
      if (!r.ok) throw new Error(data.detail || data.raw || `HTTP ${r.status}`);
      return data;
    });
};

// -------- Tab 切换 --------
document.querySelectorAll('.tab-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.tab-btn').forEach(b => {
      b.classList.remove('active');
      b.classList.remove('text-slate-700', 'font-medium');
      b.classList.add('text-slate-500');
    });
    document.querySelectorAll('.tab-panel').forEach(p => p.classList.add('hidden'));
    btn.classList.add('active', 'text-slate-700', 'font-medium');
    btn.classList.remove('text-slate-500');
    document.getElementById(`tab-${btn.dataset.tab}`).classList.remove('hidden');
    if (btn.dataset.tab === 'settings') loadSettings();
    if (btn.dataset.tab === 'strategies') loadStrategiesLab();
    if (btn.dataset.tab === 'backtest') { loadBacktestStrategies(); loadBacktestHistory(); }
    if (btn.dataset.tab === 'data') { refreshPanelStatus(); loadScripts(); }
    if (btn.dataset.tab === 'portfolio') {
      loadAgentHistory();
      autoResumeRunningAgent();
      loadLiveStrategies();
      loadAccountList();
      if (document.getElementById('acct-name').value.trim()) refreshLive();
    }
  });
});

// -------- URL 直达页签：/#backtest 或 /#backtest/<task_id> --------
// 方便收藏、分享、以及自动截图；不带 hash 时行为完全不变。
function gotoHashTab() {
  const raw = decodeURIComponent((location.hash || '').replace(/^#/, ''));
  if (!raw) return;
  const [tabName, extra] = raw.split('/');
  const btn = document.querySelector(`.tab-btn[data-tab="${tabName}"]`);
  if (!btn) return;
  btn.click();
  if (tabName === 'backtest' && extra && window.attachBacktestTask) {
    // 等策略列表等初始化完成再挂任务
    setTimeout(() => window.attachBacktestTask(extra, ''), 600);
  }
}
window.addEventListener('hashchange', gotoHashTab);
setTimeout(gotoHashTab, 150);

// Lab sub-tabs
document.querySelectorAll('.lab-subtab').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.lab-subtab').forEach(b => {
      b.classList.remove('active', 'border-blue-500', 'text-blue-600', 'font-medium');
      b.classList.add('border-transparent', 'text-slate-500');
    });
    btn.classList.add('active', 'border-blue-500', 'text-blue-600', 'font-medium');
    btn.classList.remove('border-transparent', 'text-slate-500');
    document.querySelectorAll('.lab-panel').forEach(p => p.classList.add('hidden'));
    document.getElementById(`lab-${btn.dataset.subtab}`).classList.remove('hidden');
    if (btn.dataset.subtab === 'builder') loadIndicators();
    if (btn.dataset.subtab === 'python') loadPythonList();
  });
});

// Backtest strategy type toggle
function _applyBtType(type) {
  window.btStrategyType = type;
  for (const t of ['score', 'technical', 'cross_section']) {
    const desc = document.getElementById(`bt-desc-${t}`);
    const params = document.getElementById(`bt-params-${t}`);
    if (desc) desc.classList.toggle('hidden', type !== t);
    if (params) params.classList.toggle('hidden', type !== t);
  }
  // 综合分下限只对打分策略生效；因子选股固定全 A，不用股票池/池大小
  const wrap = document.getElementById('bt-min-score-wrap');
  if (wrap) wrap.classList.toggle('hidden', type !== 'score');
  for (const id of ['bt-pool-wrap', 'bt-limit-wrap']) {
    const el = document.getElementById(id);
    if (el) el.classList.toggle('hidden', type === 'cross_section');
  }
  if (type === 'cross_section' && window.refreshPanelStatus) window.refreshPanelStatus();
}
document.querySelectorAll('.bt-type').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.bt-type').forEach(b => {
      b.classList.remove('active', 'border-blue-500', 'bg-blue-50', 'text-blue-700');
      b.classList.add('border-slate-200', 'text-slate-700');
    });
    btn.classList.add('active', 'border-blue-500', 'bg-blue-50', 'text-blue-700');
    btn.classList.remove('border-slate-200', 'text-slate-700');
    _applyBtType(btn.dataset.type);
  });
});
window.btStrategyType = 'score';
// 初始化时同步一次可见性
setTimeout(() => _applyBtType('score'), 0);

// -------- Status --------
async function refreshStatus() {
  try {
    const s = await API('/status');
    const badge = document.getElementById('status-badge');
    const llmOk = s.llm.configured;
    if (llmOk) {
      badge.textContent = `AI: ${s.llm.provider}`;
      badge.className = 'px-2.5 py-1 rounded-full text-xs bg-emerald-50 text-emerald-700';
    } else {
      badge.textContent = 'AI 未配置';
      badge.className = 'px-2.5 py-1 rounded-full text-xs bg-amber-50 text-amber-700';
    }
  } catch (e) {
    document.getElementById('status-badge').textContent = '离线';
  }
}
refreshStatus();

// 数据接口情况（每 60s 定时刷新）
window.refreshHealth = async function refreshHealth() {
  const banner = document.getElementById('health-banner');
  const icon = document.getElementById('health-icon');
  const title = document.getElementById('health-title');
  const subtitle = document.getElementById('health-subtitle');
  const detail = document.getElementById('health-detail');
  const last = document.getElementById('health-last');
  if (!banner) return;
  banner.classList.remove('hidden');
  if (!banner.dataset.everLoaded) {
    title.textContent = '正在检查数据接口...';
    subtitle.textContent = '首次检查约 5 秒';
    icon.textContent = '⏳';
  }
  try {
    const r = await API('/status/datasources');
    banner.dataset.everLoaded = '1';
    if (r.healthy) {
      icon.textContent = '✅';
      banner.className = 'card p-4 border-l-4 border-emerald-400';
      title.textContent = `数据接口情况：全部可用 (${r.ok_count}/${r.total})`;
      subtitle.textContent = '打分和回测能得到真实数据';
    } else if (r.ok_count > 0) {
      icon.textContent = '⚠️';
      banner.className = 'card p-4 border-l-4 border-amber-400';
      title.textContent = `数据接口情况：${r.ok_count}/${r.total} 可用`;
      subtitle.textContent = '缺失的维度会用中性 50 分兜底';
    } else {
      icon.textContent = '❌';
      banner.className = 'card p-4 border-l-4 border-red-400';
      title.textContent = '数据接口情况：全部不可用';
      subtitle.textContent = '网络问题？打分会全部返回 50';
    }
    if (last) last.textContent = '刷新于 ' + new Date(r.checked_at).toLocaleTimeString();

    detail.innerHTML = r.checks.map(c => {
      const sourcesHtml = (c.sources || []).map(s => `
        <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px]
          ${s.ok ? 'bg-emerald-50 text-emerald-700' : 'bg-red-50 text-red-600'}">
          <span>${s.ok ? '●' : '○'}</span>
          <span>${s.source}</span>
          <span class="text-slate-400">${s.latency_ms}ms</span>
        </span>
      `).join('');
      return `
        <div class="border border-slate-100 rounded p-2">
          <div class="flex items-center justify-between mb-1">
            <span class="flex items-center gap-2">
              <span>${c.ok ? '✅' : '❌'}</span>
              <span class="font-medium">${c.name}</span>
              ${c.active_source && c.active_source !== '—' ? `
                <span class="ml-1 text-[11px] px-2 py-0.5 rounded bg-blue-50 text-blue-700">
                  当前使用：${c.active_source}
                </span>
              ` : ''}
            </span>
          </div>
          ${c.note ? `<div class="text-[11px] text-slate-500 mb-1.5">${c.note}</div>` : ''}
          <div class="flex flex-wrap gap-1.5">${sourcesHtml || '<span class="text-slate-400 text-[11px]">无备选源信息</span>'}</div>
        </div>
      `;
    }).join('');
  } catch (e) {
    icon.textContent = '❌';
    banner.className = 'card p-4 border-l-4 border-red-400';
    title.textContent = '数据接口情况检查失败';
    subtitle.textContent = e.message;
  }
};
refreshHealth();
// 每 60 秒自动刷新一次
if (!window._healthTimer) {
  window._healthTimer = setInterval(() => refreshHealth(), 60_000);
}

window.toggleHealthPanel = function() {
  const detail = document.getElementById('health-detail');
  const toggle = document.getElementById('health-toggle');
  detail.classList.toggle('hidden');
  toggle.textContent = detail.classList.contains('hidden') ? '▼' : '▲';
};

