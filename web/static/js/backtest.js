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
  if (window.btStrategyType !== 'technical') {
    body.min_score = parseFloat(document.getElementById('bt-min-score').value) || 0;
  }
  if (window.btStrategyType === 'technical') {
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
  if (r.strategy_type === 'technical') {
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
  btChart = new Chart(document.getElementById('bt-chart'), {
    type: 'line',
    data: {
      labels: r.snapshots.map(s => s.date),
      datasets: [{
        label: '净值 (¥)', data: r.snapshots.map(s => s.total),
        borderColor: '#3b82f6', backgroundColor: 'rgba(59,130,246,0.1)',
        tension: 0.1, pointRadius: 0, fill: true,
      }],
    },
    options: {
      scales: { x: { ticks: { maxTicksLimit: 12 } } },
      plugins: { legend: { display: false } },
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
}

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

