// home.js — 首页：选股风格/自定义权重、条件筛选、结果渲染
// 由 app.js 拆分而来；经典脚本共享全局作用域，按 index.html 中的顺序加载。
'use strict';

// -------- 预设 + 自定义权重 --------
let presets = [];
let selectedPreset = 'balanced';
let customWeights = null;  // {technical, fundamental, sentiment, moneyflow}

async function loadPresets() {
  try {
    const r = await API('/screen/presets');
    presets = r.presets;
    renderPresetCards();
  } catch (e) {
    document.getElementById('preset-cards').innerHTML =
      '<div class="col-span-full text-sm text-red-500">加载预设失败: ' + e.message + '</div>';
  }
}

function renderPresetCards() {
  const emojiMap = { balanced: '⚖️', momentum: '🚀', value: '💎', growth: '🌱', dividend: '💰' };
  const cardHtml = presets.map(p => {
    const active = p.key === selectedPreset && selectedPreset !== 'custom';
    return `
      <button
        onclick="selectPreset('${p.key}')"
        class="p-4 rounded-lg border-2 transition-all text-left ${active ? 'border-blue-500 bg-blue-50' : 'border-slate-200 bg-white hover:border-slate-300'}"
      >
        <div class="text-2xl mb-1">${emojiMap[p.key] || '📊'}</div>
        <div class="font-semibold text-sm">${p.name}</div>
        <div class="text-xs text-slate-500 mt-1 leading-relaxed">${p.desc}</div>
      </button>
    `;
  }).join('') + `
    <button
      onclick="openCustomWeight()"
      class="p-4 rounded-lg border-2 transition-all text-left ${selectedPreset === 'custom' ? 'border-blue-500 bg-blue-50' : 'border-dashed border-slate-300 hover:border-blue-400 bg-slate-50'}"
    >
      <div class="text-2xl mb-1">🎛️</div>
      <div class="font-semibold text-sm">自定义</div>
      <div class="text-xs text-slate-500 mt-1 leading-relaxed">自己拉滑块设权重</div>
    </button>
  `;
  document.getElementById('preset-cards').innerHTML = cardHtml;

  // 显示当前使用的权重
  const currentEl = document.getElementById('preset-current');
  if (currentEl) {
    let w;
    if (selectedPreset === 'custom' && customWeights) {
      w = customWeights;
      currentEl.innerHTML = `当前权重（自定义）: 技术 <b>${(w.technical*100).toFixed(0)}%</b> · 基本 <b>${(w.fundamental*100).toFixed(0)}%</b> · 情绪 <b>${(w.sentiment*100).toFixed(0)}%</b> · 资金 <b>${(w.moneyflow*100).toFixed(0)}%</b>`;
    } else {
      const p = presets.find(x => x.key === selectedPreset);
      if (p) {
        w = p.weights;
        currentEl.innerHTML = `当前权重: 技术 <b>${(w.technical*100).toFixed(0)}%</b> · 基本 <b>${(w.fundamental*100).toFixed(0)}%</b> · 情绪 <b>${(w.sentiment*100).toFixed(0)}%</b> · 资金 <b>${(w.moneyflow*100).toFixed(0)}%</b>`;
      }
    }
  }
}

window.selectPreset = function(key) {
  selectedPreset = key;
  renderPresetCards();
};

// 自定义权重弹窗
window.openCustomWeight = function() {
  document.getElementById('custom-weight-modal').classList.remove('hidden');
  // 初始化滑块（若已有自定义值则用之）
  const w = customWeights || { technical: 0.35, fundamental: 0.20, sentiment: 0.20, moneyflow: 0.25 };
  const map = { tech: 'technical', fund: 'fundamental', sent: 'sentiment', money: 'moneyflow' };
  Object.entries(map).forEach(([k, v]) => {
    const raw = Math.round((w[v] || 0) * 100);
    document.getElementById(`cw-${k}`).value = raw;
    document.getElementById(`cw-${k}-val`).textContent = raw;
  });
  updateCwTotal();
};

window.closeCustomWeight = function() {
  document.getElementById('custom-weight-modal').classList.add('hidden');
};

['tech','fund','sent','money'].forEach(k => {
  document.getElementById(`cw-${k}`).addEventListener('input', (e) => {
    document.getElementById(`cw-${k}-val`).textContent = e.target.value;
    updateCwTotal();
  });
});

function updateCwTotal() {
  const t = parseFloat(document.getElementById('cw-tech').value) || 0;
  const f = parseFloat(document.getElementById('cw-fund').value) || 0;
  const s = parseFloat(document.getElementById('cw-sent').value) || 0;
  const m = parseFloat(document.getElementById('cw-money').value) || 0;
  const sum = t + f + s + m;
  const totalEl = document.getElementById('cw-total');
  if (sum === 0) {
    totalEl.textContent = '0%（无效）';
    totalEl.className = 'font-semibold text-red-500';
  } else {
    totalEl.textContent = `${(t/sum*100).toFixed(0)}% + ${(f/sum*100).toFixed(0)}% + ${(s/sum*100).toFixed(0)}% + ${(m/sum*100).toFixed(0)}% = 100%`;
    totalEl.className = 'font-semibold text-emerald-600';
  }
}

window.applyCustomWeight = function() {
  const t = parseFloat(document.getElementById('cw-tech').value) || 0;
  const f = parseFloat(document.getElementById('cw-fund').value) || 0;
  const s = parseFloat(document.getElementById('cw-sent').value) || 0;
  const m = parseFloat(document.getElementById('cw-money').value) || 0;
  const sum = t + f + s + m;
  if (sum === 0) { alert('至少一个维度权重要大于 0'); return; }
  customWeights = {
    technical: t / sum,
    fundamental: f / sum,
    sentiment: s / sum,
    moneyflow: m / sum,
  };
  selectedPreset = 'custom';
  closeCustomWeight();
  renderPresetCards();
};

// 预设说明弹窗
window.showPresetHelp = function(e) {
  if (e) e.preventDefault();
  document.getElementById('preset-help-modal').classList.remove('hidden');
};
window.closePresetHelp = function() {
  document.getElementById('preset-help-modal').classList.add('hidden');
};

loadPresets();

// 页面加载时：恢复上一次的筛选结果（如果 24 小时内的）
(function restoreLastScreen() {
  try {
    const raw = localStorage.getItem('screen_last_result');
    if (!raw) return;
    const saved = JSON.parse(raw);
    if (!saved.at || !saved.resultHtml) return;
    const ageHr = (Date.now() - new Date(saved.at).getTime()) / 3_600_000;
    if (ageHr > 24) { localStorage.removeItem('screen_last_result'); return; }
    // 回填 UI，加提示
    document.getElementById('screen-status').innerHTML =
      `<span class="text-slate-500">上次筛选结果（${new Date(saved.at).toLocaleString()}） · </span>` + saved.statusText +
      ` <button onclick="clearLastScreen()" class="ml-2 text-xs text-slate-400 hover:text-red-500 underline">清除</button>`;
    document.getElementById('screen-result').innerHTML = saved.resultHtml;
    window.lastScreenContext = saved.context;
  } catch {}
})();

window.clearLastScreen = function() {
  localStorage.removeItem('screen_last_result');
  document.getElementById('screen-status').innerHTML = '';
  document.getElementById('screen-result').innerHTML = '';
  window.lastScreenContext = null;
};

// -------- 选股 --------
// 记住上一次筛选用的权重信息，供个股分析跳转时复用
window.lastScreenContext = null;

window.onScreenPoolChange = function() {
  const sel = document.getElementById('screen-pool');
  const panel = document.getElementById('all-a-filters');
  if (!sel || !panel) return;
  panel.classList.toggle('hidden', sel.value !== 'all');
};

// 双保险：直接注册 change 监听，避免 inline onchange 被 CSP 拦或被覆盖
document.addEventListener('DOMContentLoaded', () => {
  const sel = document.getElementById('screen-pool');
  if (sel) {
    sel.addEventListener('change', window.onScreenPoolChange);
    window.onScreenPoolChange();  // 页面初始时也同步一次
  }
});
// DOMContentLoaded 可能已经触发（脚本在底部），再兜底一次
setTimeout(() => window.onScreenPoolChange && window.onScreenPoolChange(), 0);

async function runScreen() {
  const btn = document.getElementById('screen-btn');
  const status = document.getElementById('screen-status');
  const resultEl = document.getElementById('screen-result');
  btn.disabled = true;
  document.getElementById('screen-btn-text').innerHTML = '<span class="spinner"></span> 筛选中...';
  status.innerHTML = `<div class="flex items-center gap-2"><span class="spinner"></span> 首次运行会拉数据，请耐心等待…（首次成分股+行情缓存后，后续会快很多）</div>`;
  resultEl.innerHTML = '';

  try {
    const pool = document.getElementById('screen-pool').value;
    const body = {
      pool,
      pool_limit: parseInt(document.getElementById('screen-pool-limit').value),
      preset: selectedPreset === 'custom' ? 'balanced' : selectedPreset,
      min_score: parseFloat(document.getElementById('screen-min-score').value) || 0,
      top_n: parseInt(document.getElementById('screen-top-n').value) || 10,
      use_llm: document.getElementById('screen-llm').checked,
    };
    if (selectedPreset === 'custom' && customWeights) {
      body.custom_weights = customWeights;
    }
    // 全 A 池附加过滤
    if (pool === 'all') {
      body.exchange = document.getElementById('all-a-exchange').value || 'all';
      const mp = parseFloat(document.getElementById('all-a-min-price').value);
      const xp = parseFloat(document.getElementById('all-a-max-price').value);
      const mm = parseFloat(document.getElementById('all-a-min-mcap').value);
      const xm = parseFloat(document.getElementById('all-a-max-mcap').value);
      if (!isNaN(mp)) body.min_price = mp;
      if (!isNaN(xp)) body.max_price = xp;
      if (!isNaN(mm)) body.min_market_cap = mm;
      if (!isNaN(xm)) body.max_market_cap = xm;
      body.exclude_st = document.getElementById('all-a-exclude-st').checked;
    }

    const r = await API('/screen', { method: 'POST', body: JSON.stringify(body) });
    window.lastScreenContext = {
      preset: r.preset,
      preset_name: r.preset_name,
      weights: r.weights,
      custom_weights: body.custom_weights || null,
    };
    const statusText = `已从 <b>${r.pool_size}</b> 只中筛选出综合分 ≥ ${body.min_score} 的 <b>${r.matched}</b> 只，展示前 <b>${r.results.length}</b> 只 · 风格 <b>${r.preset_name}</b>`;
    status.innerHTML = statusText;

    let resultHtml;
    if (r.results.length === 0) {
      resultHtml = '<div class="p-8 text-center text-slate-500">没有股票达到筛选条件，试试降低"综合分下限"或放宽过滤？</div>';
    } else {
      resultHtml = renderScreenResults(r.results, r.weights);
    }
    resultEl.innerHTML = resultHtml;

    // 缓存到 localStorage：刷新后自动回填
    try {
      localStorage.setItem('screen_last_result', JSON.stringify({
        at: new Date().toISOString(),
        body, statusText, resultHtml,
        context: window.lastScreenContext,
      }));
    } catch {}
  } catch (e) {
    status.innerHTML = `<span class="text-red-500">失败: ${e.message}</span>`;
  } finally {
    btn.disabled = false;
    document.getElementById('screen-btn-text').textContent = '开始筛选';
  }
}
window.runScreen = runScreen;

function scoreColor(v) {
  if (v >= 80) return 'text-red-600';
  if (v >= 65) return 'text-orange-500';
  if (v >= 50) return 'text-slate-600';
  return 'text-emerald-600';
}
function scoreBarColor(v) {
  if (v >= 80) return '#dc2626';
  if (v >= 65) return '#f97316';
  if (v >= 50) return '#64748b';
  return '#10b981';
}

function renderScreenResults(results, weights) {
  return `
    <div class="text-xs text-slate-400 mb-3">
      当前权重：技术 ${(weights.technical*100).toFixed(0)}% · 基本 ${(weights.fundamental*100).toFixed(0)}% · 情绪 ${(weights.sentiment*100).toFixed(0)}% · 资金 ${(weights.moneyflow*100).toFixed(0)}%
    </div>
    <div class="space-y-3">
      ${results.map((r, i) => `
        <div class="border border-slate-200 rounded-lg p-4 bg-white hover:shadow-md transition-shadow cursor-pointer" onclick="viewDetailFrom('${r.symbol}', '${r.name}')">
          <div class="flex items-center gap-4">
            <div class="w-8 text-xl font-bold text-slate-400">${i + 1}</div>
            <div class="flex-1 min-w-0">
              <div class="flex items-center gap-2">
                <span class="font-semibold">${r.name || r.symbol}</span>
                <span class="text-xs text-slate-400 font-mono">${r.symbol}</span>
              </div>
              <div class="mt-2 grid grid-cols-4 gap-3">
                ${['technical','fundamental','sentiment','moneyflow'].map(k => {
                  const label = {technical:'技术',fundamental:'基本',sentiment:'情绪',moneyflow:'资金'}[k];
                  const v = r[k];
                  return `
                    <div class="text-xs">
                      <div class="flex justify-between text-slate-500 mb-0.5">
                        <span>${label}</span><span class="${scoreColor(v)}">${v.toFixed(0)}</span>
                      </div>
                      <div class="score-bar"><div style="width:${v}%; background:${scoreBarColor(v)}"></div></div>
                    </div>
                  `;
                }).join('')}
              </div>
            </div>
            <div class="text-right">
              <div class="text-3xl font-bold ${scoreColor(r.total)}">${r.total.toFixed(1)}</div>
              <div class="text-xs text-slate-400">综合分</div>
            </div>
          </div>
        </div>
      `).join('')}
    </div>
  `;
}

window.viewDetailFrom = function(symbol, name) {
  document.querySelector('[data-tab="detail"]').click();
  document.getElementById('detail-search').value = name || symbol;
  document.getElementById('detail-search').dataset.code = symbol;
  // 跳转来源：继承选股页的权重上下文
  window.detailWeightsFromScreen = window.lastScreenContext || null;
  runDetail();
};

