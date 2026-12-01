// backtest.js — 回测任务：提交、进度轮询、指标/净值曲线、历史
// 由 app.js 拆分而来；经典脚本共享全局作用域，按 index.html 中的顺序加载。
'use strict';

// -------- 回测（任务化 · 后台跑 + 轮询 + 历史 + 可停） --------
let btChart = null;
window._btPollTimer = null;
window._btCurrentTaskId = null;

async function runBacktest() {
  const start = document.getElementById('bt-start').value;
  const end = document.getElementById('bt-end').value;
  const pool = document.getElementById('bt-pool').value;
  const limit = parseInt(document.getElementById('bt-limit').value) || 20;
  if (!start || !end) return alert('请选择起止日期');
  const btn = document.getElementById('bt-btn');
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span> 提交中...';

  const body = { start, end, pool, limit, initial_cash: 100000 };
  if (window.btStrategyType === 'score') {
    body.min_score = parseFloat(document.getElementById('bt-min-score').value) || 0;
  }
  if (window.btStrategyType === 'cross_section') {
    body.strategy_type = 'cross_section';
    body.strategy_id = 'small_cap_ai_factor';
    body.strategy_params = {
      max_hold: parseInt(document.getElementById('cs-max-hold').value) || 1,
      size_direction: document.getElementById('cs-size').value,
      cage_mode: document.getElementById('cs-cage').value,
      skip_april: document.getElementById('cs-april').value === 'true',
      market_timing_ma: parseInt(document.getElementById('cs-timing-ma').value) || 0,
      market_timing_index: document.getElementById('cs-timing-index').value,
      stop_loss_pct: parseFloat(document.getElementById('cs-stop-loss').value) || 0,
      style_filter: document.getElementById('cs-style-filter').value,
    };
  } else if (window.btStrategyType === 'technical') {
    const id = document.getElementById('bt-strategy-id').value;
    if (!id) { alert('请选择技术策略'); btn.disabled = false; btn.textContent = '开始回测'; return; }
    const params = {};
    document.querySelectorAll('#bt-strategy-params [data-param]').forEach(inp => {
      params[inp.dataset.param] = parseFloat(inp.value);
    });
    body.strategy_type = 'technical';
    body.strategy_id = id;
    body.strategy_params = params;
  } else {
    body.strategy_type = 'score';
    body.preset = document.getElementById('bt-preset').value;
  }

  try {
    const r = await API('/backtest/run', { method: 'POST', body: JSON.stringify(body) });
    attachBacktestTask(r.task_id, r.label);
    loadBacktestHistory();
  } catch (e) {
    document.getElementById('bt-status').innerHTML = `<span class="text-red-500">失败: ${e.message}</span>`;
    btn.disabled = false;
    btn.textContent = '开始回测';
  }
}
window.runBacktest = runBacktest;

window.attachBacktestTask = function(taskId, label) {
  window._btCurrentTaskId = taskId;
  document.getElementById('bt-status').innerHTML = `<span class="spinner"></span> 任务 <span class="font-mono text-xs">${taskId}</span> · ${label || ''}`;
  document.getElementById('bt-progress').classList.remove('hidden');
  document.getElementById('bt-stop-btn').classList.remove('hidden');
  document.getElementById('bt-btn').textContent = '开始回测';
  document.getElementById('bt-btn').disabled = false;
  document.getElementById('bt-result').classList.add('hidden');
  if (window._btPollTimer) clearInterval(window._btPollTimer);
  window._btPollTimer = setInterval(refreshBacktest, 2000);
  refreshBacktest();
};

async function refreshBacktest() {
  const id = window._btCurrentTaskId;
  if (!id) return;
  try {
    const t = await API(`/backtest/tasks/${id}`);
    const status = document.getElementById('bt-status');
    const pb = document.getElementById('bt-progress-bar');
    const pt = document.getElementById('bt-progress-text');
    const stopBtn = document.getElementById('bt-stop-btn');
    if (t.status === 'running') {
      const p = t.progress || {};
      const pct = p.total ? (p.done / p.total * 100) : 0;
      pb.style.width = pct + '%';
      pt.textContent = `${p.done || 0} / ${p.total || '?'} 交易日 · 当前 ${p.day || '—'}`;
      status.innerHTML = `<span class="spinner"></span> ${t.label} · 进行中`;
      stopBtn.classList.remove('hidden');
    } else {
      stopBtn.classList.add('hidden');
      if (window._btPollTimer) clearInterval(window._btPollTimer);
      window._btPollTimer = null;
      if (t.status === 'done' && t.result) {
        document.getElementById('bt-progress').classList.add('hidden');
        status.innerHTML = `<span class="text-emerald-600">✓ 完成</span> · 成交 ${t.result.trades_count} 笔 · <span class="text-xs text-slate-400 font-mono">${id}</span>`;
        renderBacktestResult(t.result);
      } else if (t.status === 'failed') {
        status.innerHTML = `<span class="text-red-500">失败: ${(t.error || '').split('\n')[0]}</span>`;
      } else if (t.status === 'cancelled') {
        status.innerHTML = `<span class="text-slate-500">⏹ 已取消 · <span class="font-mono text-xs">${id}</span></span>`;
      }
      loadBacktestHistory();
    }
  } catch (e) {
    console.warn('bt poll error', e);
  }
}
window.refreshBacktest = refreshBacktest;

window.stopBacktest = async function() {
  const id = window._btCurrentTaskId;
  if (!id) return;
  if (!confirm('确定停止当前回测？已计算的进度不会保留（结果 = 空）。')) return;
  try {
    await API(`/backtest/tasks/${id}/cancel`, { method: 'POST' });
    document.getElementById('bt-status').innerHTML = '<span class="text-slate-500">⏹ 已请求停止，等待引擎在下一个交易日退出...</span>';
    refreshBacktest();
  } catch (e) {
    alert('停止失败: ' + e.message);
  }
};

function renderBacktestResult(r) {
  document.getElementById('bt-result').classList.remove('hidden');
  if (r.strategy_type === 'cross_section') {
    const p = r.params || {};
    const sizeLabel = { small: '小市值', auto: '自动', large: '大市值' }[p.size_direction] || p.size_direction;
    const bench = r.metrics.benchmark_return != null
      ? ` · 基准中证500 <b>${(r.metrics.benchmark_return * 100).toFixed(2)}%</b>` : '';
    document.getElementById('bt-meta').innerHTML = `
      策略类型：<b>因子选股（全 A）</b> · 策略：<b>${r.strategy_name || r.strategy_id}</b>
      <span class="text-slate-400">持股 ${p.max_hold} · ${sizeLabel} · 笼子 ${p.cage_mode} · 4 月空仓 ${p.skip_april ? '是' : '否'}</span>${bench}
    `;
  } else if (r.strategy_type === 'technical') {
    const paramStr = Object.entries(r.params || {}).map(([k, v]) => `${k}=${v}`).join(' ');
    document.getElementById('bt-meta').innerHTML = `
      策略类型：<b>技术指标</b> · 策略：<b>${r.strategy_id}</b>
      <span class="text-slate-400">${paramStr}</span>
    `;
  } else {
    const w = r.weights || {};
    document.getElementById('bt-meta').innerHTML = `
      策略：<b>swing_v1</b> · 风格：<b>${r.preset_name}</b>
      <span class="text-slate-400">
        (技术 ${(w.technical*100).toFixed(0)}% · 基本 ${(w.fundamental*100).toFixed(0)}%
        · 情绪 ${(w.sentiment*100).toFixed(0)}% · 资金 ${(w.moneyflow*100).toFixed(0)}%)
      </span>
    `;
  }
  const m = r.metrics;
  const cards = [
    ['累计收益', (m.cumulative_return * 100).toFixed(2) + '%', m.cumulative_return >= 0],
    ['年化收益', (m.annualized_return * 100).toFixed(2) + '%', m.annualized_return >= 0],
    ['最大回撤', '-' + (m.max_drawdown * 100).toFixed(2) + '%', false],
    ['夏普比率', m.sharpe.toFixed(2), m.sharpe >= 1],
  ];
  document.getElementById('bt-metrics').innerHTML = cards.map(([k, v, good]) => `
    <div class="p-4 border border-slate-200 rounded-lg">
      <div class="text-xs text-slate-500">${k}</div>
      <div class="text-xl font-semibold mt-1 ${good ? 'text-red-600' : 'text-slate-700'}">${v}</div>
    </div>`).join('');
  if (btChart) btChart.destroy();
  const datasets = [{
    label: '策略净值 (¥)', data: r.snapshots.map(s => s.total),
    borderColor: '#3b82f6', backgroundColor: 'rgba(59,130,246,0.1)',
    tension: 0.1, pointRadius: 0, fill: true,
  }];
  if (Array.isArray(r.benchmark) && r.benchmark.length === r.snapshots.length) {
    datasets.push({
      label: '基准 中证500', data: r.benchmark,
      borderColor: '#94a3b8', borderDash: [4, 4], tension: 0.1, pointRadius: 0, fill: false,
    });
  }
  btChart = new Chart(document.getElementById('bt-chart'), {
    type: 'line',
    data: { labels: r.snapshots.map(s => s.date), datasets },
    options: {
      scales: { x: { ticks: { maxTicksLimit: 12 } } },
      plugins: { legend: { display: datasets.length > 1 } },
    },
  });
  const trades = r.trades_sample || [];
  document.getElementById('bt-trades').innerHTML = trades.length ? `
    <div class="font-semibold text-sm text-slate-700 mb-2">最后 ${trades.length} 笔成交</div>
    <div class="overflow-x-auto"><table class="min-w-full text-sm">
      <thead class="bg-slate-50 text-xs text-slate-500"><tr>
        <th class="px-3 py-2 text-left">日期</th>
        <th class="px-3 py-2 text-left">方向</th>
        <th class="px-3 py-2 text-left">代码</th>
        <th class="px-3 py-2 text-left">数量/价格</th>
        <th class="px-3 py-2 text-left">原因</th>
      </tr></thead><tbody>
        ${trades.map(t => `<tr class="border-b border-slate-100">
          <td class="px-3 py-2 text-xs">${t.date}</td>
          <td class="px-3 py-2 text-xs font-semibold ${t.side === 'buy' ? 'text-red-600' : 'text-emerald-600'}">${t.side === 'buy' ? '买' : '卖'}</td>
          <td class="px-3 py-2 font-mono text-xs">${t.symbol}</td>
          <td class="px-3 py-2 text-xs">${t.shares} 股 @ ¥${t.price.toFixed(2)}</td>
          <td class="px-3 py-2 text-xs text-slate-500">${t.reason}</td>
        </tr>`).join('')}
      </tbody></table></div>
  ` : '';
  const rbs = r.rebalances || [];
  document.getElementById('bt-rebalances').innerHTML = rbs.length ? `
    <details>
      <summary class="cursor-pointer font-semibold text-sm text-slate-700 mb-2">最近 ${rbs.length} 次调仓明细</summary>
      <div class="overflow-x-auto mt-2"><table class="min-w-full text-xs">
        <thead class="bg-slate-50 text-slate-500"><tr>
          <th class="px-3 py-2 text-left">日期</th><th class="px-3 py-2 text-left">目标持仓</th>
          <th class="px-3 py-2 text-left">买入</th><th class="px-3 py-2 text-left">卖出</th>
          <th class="px-3 py-2 text-left">价格笼子</th><th class="px-3 py-2 text-left">候选池</th>
        </tr></thead><tbody>
          ${rbs.slice().reverse().map(x => `<tr class="border-b border-slate-100">
            <td class="px-3 py-1.5">${x.date}</td>
            <td class="px-3 py-1.5 font-mono">${x.targets.join(', ') || '—'}</td>
            <td class="px-3 py-1.5 font-mono text-red-600">${x.buys.join(', ') || '—'}</td>
            <td class="px-3 py-1.5 font-mono text-emerald-600">${x.sells.join(', ') || '—'}</td>
            <td class="px-3 py-1.5">${x.cage.low.toFixed(2)} ~ ${x.cage.up.toFixed(2)}</td>
            <td class="px-3 py-1.5">${x.eligible} 只${x.prefer_large ? ' · 大市值' : ''}</td>
          </tr>`).join('')}
        </tbody></table></div>
    </details>
  ` : '';
}

// -------- 因子选股：本地面板数据状态 / 同步 --------
let _panelPollTimer = null;

window.refreshPanelStatus = async function () {
  const els = document.querySelectorAll('.data-panel-status');
  if (!els.length) return;
  try {
    const r = await API('/panel/status');
    const d = r.data, s = r.sync, b = r.build || {};
    const range = d.date_range ? `${d.date_range[0]} ~ ${d.date_range[1]}` : '无';
    let html = `
      <span>📦 本地数据：<b>${d.stocks_synced}</b> 只股票日线 · 区间 <b>${range}</b> · 财报文件 <b>${d.fundamental_files}</b> 个</span>`;
    html += d.wide_built_at
      ? `<span class="text-slate-400">宽表：${d.wide_built_at}</span>`
      : `<span class="text-amber-700">宽表未构建</span>`;
    if (s.running) {
      const pct = s.total ? Math.round(s.done / s.total * 100) : 0;
      html += `<span class="text-blue-600"><span class="spinner"></span> 同步中（${s.stage} ${s.done}/${s.total || '?'}，${pct}%）</span>`;
      html += `<button onclick="stopPanelSync()" class="ml-auto btn btn-ghost text-xs py-1">⏹ 停止同步</button>`;
      if (!_panelPollTimer) _panelPollTimer = setInterval(window.refreshPanelStatus, 3000);
    } else if (b.running) {
      html += `<span class="text-blue-600"><span class="spinner"></span> ${b.message || '重建宽表…'}</span>`;
      if (!_panelPollTimer) _panelPollTimer = setInterval(window.refreshPanelStatus, 3000);
    } else {
      if (_panelPollTimer) { clearInterval(_panelPollTimer); _panelPollTimer = null; }
      if (s.message) html += `<span class="text-slate-500">${s.message}</span>`;
      if (b.message) html += `<span class="text-slate-500">宽表：${b.message}</span>`;
      html += `<span class="ml-auto flex gap-2">
        <button onclick="startPanelSync()" class="btn btn-ghost text-xs py-1">🔄 同步/更新数据</button>
        <button onclick="buildPanelWide()" class="btn btn-ghost text-xs py-1">🧱 构建/重建宽表</button>
      </span>`;
    }
    if (!s.running && !b.running && d.stocks_synced < 3000) {
      html += `<div class="w-full text-amber-700">⚠️ 只同步了 ${d.stocks_synced} 只股票（全 A 约 4800 只），当前回测结果会有偏，建议点「同步/更新数据」补齐。</div>`;
    }
    if (!d.wide_built_at && !s.running) {
      html += `<div class="w-full text-amber-700">首次使用需要先同步全市场数据（日线 + 财报，约 20–30 分钟，之后每天增量 1–2 分钟）。</div>`;
    }
    els.forEach(node => { node.innerHTML = html; });
  } catch (e) {
    els.forEach(node => { node.innerHTML = `<span class="text-red-500">数据状态获取失败：${e.message}</span>`; });
  }
};

window.stopPanelSync = async function () {
  try {
    await API('/panel/sync/stop', { method: 'POST' });
  } catch (e) { alert('停止失败: ' + e.message); }
  window.refreshPanelStatus();
};

window.buildPanelWide = async function () {
  try {
    await API('/panel/build', { method: 'POST' });
  } catch (e) { alert('启动宽表构建失败: ' + e.message); }
  window.refreshPanelStatus();
};

window.startPanelSync = async function () {
  const start = document.getElementById('bt-start').value;
  // 长周期因子（Price1Y 等）需要回测起点前约 1 年的数据
  const d = new Date(start || Date.now());
  d.setFullYear(d.getFullYear() - 1);
  try {
    await API('/panel/sync', { method: 'POST', body: JSON.stringify({ start: d.toISOString().slice(0, 10) }) });
  } catch (e) { alert('启动同步失败: ' + e.message); }
  window.refreshPanelStatus();
};

async function loadBacktestHistory() {
  const el = document.getElementById('bt-history-list');
  if (!el) return;
  try {
    const r = await API('/backtest/tasks?limit=20');
    if (!r.tasks.length) { el.innerHTML = '<div class="text-xs text-slate-400">暂无历史任务</div>'; return; }
    el.innerHTML = r.tasks.map(t => {
      const cls = {
        running: 'bg-blue-50 text-blue-700 border-blue-200',
        done: 'bg-emerald-50 text-emerald-700 border-emerald-200',
        failed: 'bg-red-50 text-red-600 border-red-200',
        cancelled: 'bg-slate-50 text-slate-600 border-slate-200',
      }[t.status] || 'bg-slate-50 text-slate-600 border-slate-200';
      const m = t.metrics_summary || {};
      const metrics = t.status === 'done' && m.cumulative_return != null
        ? `累计 ${(m.cumulative_return*100).toFixed(1)}% · 年化 ${(m.annualized_return*100).toFixed(1)}% · 夏普 ${m.sharpe.toFixed(2)}`
        : (t.status === 'running' && t.progress?.total
            ? `进度 ${t.progress.done}/${t.progress.total}`
            : '—');
      const safeLabel = (t.label||'').replace(/'/g, '\\\'');
      return `
        <div class="border rounded p-2 flex items-center gap-2 ${cls}">
          <span class="text-[11px] px-1.5 py-0.5 rounded bg-white/60 font-mono">${t.task_id}</span>
          <span class="text-[11px] px-1.5 py-0.5 rounded bg-white/60">${t.status}</span>
          <span class="text-xs flex-1 truncate">${t.label || '—'}</span>
          <span class="text-[11px] text-slate-500 whitespace-nowrap">${metrics}</span>
          <button onclick="attachBacktestTask('${t.task_id}','${safeLabel}')"
            class="text-xs px-2 py-0.5 rounded bg-white/70 hover:bg-white">查看</button>
        </div>
      `;
    }).join('');
  } catch (e) {
    console.warn('load bt history failed', e);
  }
}

async function autoResumeRunningBacktest() {
  try {
    const r = await API('/backtest/tasks?limit=5');
    const running = r.tasks.find(t => t.status === 'running');
    if (running && !window._btCurrentTaskId) {
      attachBacktestTask(running.task_id, running.label);
    }
  } catch {}
}
autoResumeRunningBacktest();

