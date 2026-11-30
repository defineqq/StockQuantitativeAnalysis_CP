// live.js — 实时引擎：启动/停止/热更新、QMT 实盘、委托与持仓
// 由 app.js 拆分而来；经典脚本共享全局作用域，按 index.html 中的顺序加载。
'use strict';

// -------- 实时模拟盘（M9 live_paper） --------
let _livePollTimer = null;

async function loadLiveStrategies() {
  try {
    const r = await API('/strategies');
    const sel = document.getElementById('live-strategy');
    if (!sel) return;
    // 保留当前选中项；按 kind 分组显示，与策略实验室对齐（中文名 · 英文 id）
    const cur = sel.value;
    sel.innerHTML = '<option value="">— 只跑手动下单 —</option>';
    const kindLabel = { preset: '📦 预置策略', builder: '🎛️ 条件构建', python: '🐍 Python', cross_section: '🧮 因子选股（全 A · 周调仓）' };
    const groups = { cross_section: [], preset: [], builder: [], python: [] };
    r.strategies.forEach(s => {
      if (groups[s.kind]) groups[s.kind].push(s);
    });
    Object.entries(groups).forEach(([kind, list]) => {
      if (!list.length) return;
      const og = document.createElement('optgroup');
      og.label = kindLabel[kind] || kind;
      list.forEach(s => {
        const opt = document.createElement('option');
        opt.value = s.id;
        // 与策略实验室显示对齐：中文名 · 英文 id
        opt.textContent = `${s.name} · ${s.id}`;
        og.appendChild(opt);
      });
      sel.appendChild(og);
    });
    if (cur) sel.value = cur;
  } catch (e) { console.warn('load live strategies failed', e); }
}

async function startLive() {
  const account = document.getElementById('acct-name').value.trim();
  if (!account) { alert('请先选一个账户'); return; }
  const tick = parseInt(document.getElementById('live-tick').value) || 15;
  const strategyId = document.getElementById('live-strategy').value || null;
  const symbols = document.getElementById('live-symbols').value
    .split(/[,，\s]+/).map(s => s.trim()).filter(Boolean);
  // 从当前账户 kind 决定 broker_kind：live → qmt，paper → paper
  const acctKind = window._currentAcctKind || 'paper';
  const brokerKind = acctKind === 'live' ? 'qmt' : 'paper';

  const body = {
    account, tick_seconds: tick,
    strategy_id: strategyId,
    watch_symbols: symbols,
    broker_kind: brokerKind,
  };

  if (brokerKind === 'qmt') {
    const qa = document.getElementById('live-qmt-account').value.trim();
    const qu = document.getElementById('live-qmt-userdata').value.trim();
    if (!qa || !qu) {
      document.getElementById('live-qmt-status').innerHTML =
        '<span class="text-red-600">✗ 需要填写 QMT 资金账号和 userdata_mini 路径</span>';
      return;
    }
    if (!confirm(`确定以【实盘模式】启动引擎？\n\n所有委托将真实发往券商，账户 ${qa}。\n\n请确认你已经：\n1. 跑过券商仿真至少 1 个月\n2. miniQMT 客户端已启动并登录\n3. 明白风险，愿意承担实盘亏损`)) return;
    body.broker_config = { account_id: qa, user_data_path: qu };
  }

  try {
    const r = await API('/live/start', {
      method: 'POST', body: JSON.stringify(body),
    });
    let msg = '<span class="text-emerald-600">✓ 引擎已启动</span>';
    if (r.broker_kind === 'qmt') {
      if (r.qmt_ready) {
        msg = '<span class="text-emerald-600">✓ 实盘引擎已启动，QMT 连接正常</span>';
      } else {
        msg = `<span class="text-amber-600">⚠️ 引擎已启动，但 QMT 未就绪：${r.qmt_message}</span>`;
      }
    }
    document.getElementById('live-status-msg').innerHTML = msg;
    startLivePolling();
  } catch (e) {
    document.getElementById('live-status-msg').innerHTML =
      `<span class="text-red-500">失败: ${e.message}</span>`;
  }
}
window.startLive = startLive;

window.onBrokerKindChange = async function() {
  const kind = document.querySelector('input[name="live-broker-kind"]:checked')?.value || 'paper';
  const panel = document.getElementById('live-qmt-panel');
  if (kind === 'qmt') {
    panel.classList.remove('hidden');
    // 拉一下 SDK 状态
    try {
      const r = await API('/live/qmt/status');
      const parts = [];
      parts.push(r.sdk_installed ? '✓ xtquant SDK 已安装' : `✗ xtquant 未安装：${(r.sdk_error||'').slice(0,80)}`);
      parts.push(r.account_id_configured ? '✓ 账号已配置' : '· 账号未配置（可在此处输入）');
      parts.push(r.user_data_path_configured ? '✓ 路径已配置' : '· 路径未配置（可在此处输入）');
      document.getElementById('live-qmt-status').innerHTML = parts.join('　');
    } catch {}
  } else {
    panel.classList.add('hidden');
  }
};

async function stopLive() {
  const account = document.getElementById('acct-name').value.trim() || 'live_default';
  if (!confirm('确定停止引擎？未成交的委托保留，可稍后重新启动。')) return;
  try {
    await API(`/live/${account}/stop`, { method: 'POST' });
    document.getElementById('live-status-msg').innerHTML =
      '<span class="text-slate-500">⏹ 已停止</span>';
    if (_livePollTimer) { clearInterval(_livePollTimer); _livePollTimer = null; }
    refreshLive();
  } catch (e) {
    alert('停止失败: ' + e.message);
  }
}
window.stopLive = stopLive;

async function updateLive() {
  const account = document.getElementById('acct-name').value.trim();
  if (!account) return alert('请先选一个账户');
  const strategyId = document.getElementById('live-strategy').value || '';
  const symbols = document.getElementById('live-symbols').value
    .split(/[,，\s]+/).map(s => s.trim()).filter(Boolean);
  const tick = parseInt(document.getElementById('live-tick').value) || 15;
  try {
    await API(`/live/${account}/update`, {
      method: 'POST',
      body: JSON.stringify({
        strategy_id: strategyId,
        watch_symbols: symbols,
        tick_seconds: tick,
      }),
    });
    document.getElementById('live-status-msg').innerHTML =
      `<span class="text-emerald-600">✓ 引擎已切换到 ${strategyId || '手动模式'}</span>`;
    refreshLive();
  } catch (e) {
    alert('切换失败: ' + e.message);
  }
}
window.updateLive = updateLive;

function startLivePolling() {
  if (_livePollTimer) clearInterval(_livePollTimer);
  refreshLive();
  _livePollTimer = setInterval(refreshLive, 3000);
}

async function refreshLive() {
  const account = document.getElementById('acct-name').value.trim();
  const view = document.getElementById('live-view');
  const badge = document.getElementById('live-status-badge');
  const stopBtn = document.getElementById('live-stop-btn');
  const startBtn = document.getElementById('live-start-btn');
  if (!account) {
    view.innerHTML = '';
    badge.classList.add('hidden');
    return;
  }
  try {
    const r = await API(`/live/${account}`);
    const s = r.state;
    // 只要账户有 state 或有委托，就显示徽章
    const hasEngine = !!s || (r.orders && r.orders.length > 0);
    badge.classList.toggle('hidden', !hasEngine);
    const updateBtn = document.getElementById('live-update-btn');
    if (s && s.status === 'running') {
      // 从策略下拉里反查中文名，展示"中文名 · 英文 id"，跟策略实验室一致
      const opt = document.querySelector(`#live-strategy option[value="${s.strategy_id || ''}"]`);
      const stratLabel = s.strategy_id ? (opt ? opt.textContent : s.strategy_id) : '手动模式';
      const brokerBadge = (s.broker_kind === 'qmt') ? '💰 实盘' : '🧪 模拟';
      badge.textContent = `⚡ 引擎运行中 · ${brokerBadge} · tick=${s.tick_seconds}s · ${stratLabel}`;
      const bgCls = (s.broker_kind === 'qmt')
        ? 'bg-red-50 text-red-700 border border-red-200'
        : 'bg-emerald-50 text-emerald-700 border border-emerald-200';
      badge.className = 'ml-2 text-[11px] px-2 py-0.5 rounded ' + bgCls;
      stopBtn.classList.remove('hidden');
      updateBtn.classList.remove('hidden');
      startBtn.textContent = '重新启动';
      if (!_livePollTimer) startLivePolling();
      // 把当前引擎的策略/池子/tick 反向填回表单，方便"改完点应用"
      if (s.strategy_id != null) document.getElementById('live-strategy').value = s.strategy_id || '';
      if (s.watch_symbols) document.getElementById('live-symbols').value = s.watch_symbols.join(',');
      if (s.tick_seconds) document.getElementById('live-tick').value = s.tick_seconds;
    } else if (hasEngine) {
      badge.textContent = s ? `⏹ 引擎 ${s.status}` : '⏹ 引擎已停止';
      badge.className = 'ml-2 text-[11px] px-2 py-0.5 rounded bg-slate-100 text-slate-500 border border-slate-200';
      stopBtn.classList.add('hidden');
      updateBtn.classList.add('hidden');
      startBtn.textContent = '▶ 启动引擎';
    } else {
      stopBtn.classList.add('hidden');
      updateBtn.classList.add('hidden');
      startBtn.textContent = '▶ 启动引擎';
    }
    document.getElementById('live-tick-display').textContent = s ? s.tick_seconds : 15;

    const port = r.portfolio;
    const orders = r.orders || [];
    const active = orders.filter(o => o.status === 'pending' || o.status === 'partial');
    const finished = orders.filter(o => o.status === 'filled' || o.status === 'cancelled' || o.status === 'rejected');

    let statHtml = '';
    if (port) {
      const total = port.cash + Object.values(port.positions).reduce((a, p) => a + p.shares * (p.last_price || p.avg_cost), 0);
      const pnl = ((total - port.initial_cash) / port.initial_cash * 100);
      statHtml = `
        <div class="grid grid-cols-4 gap-3 mb-4">
          <div class="p-3 bg-slate-50 rounded"><div class="text-xs text-slate-500">现金</div><div class="text-lg font-semibold">¥${port.cash.toLocaleString(undefined,{maximumFractionDigits:0})}</div></div>
          <div class="p-3 bg-slate-50 rounded"><div class="text-xs text-slate-500">总市值</div><div class="text-lg font-semibold">¥${total.toLocaleString(undefined,{maximumFractionDigits:0})}</div></div>
          <div class="p-3 rounded ${pnl>=0?'bg-red-50':'bg-emerald-50'}"><div class="text-xs ${pnl>=0?'text-red-600':'text-emerald-600'}">累计 PnL</div><div class="text-lg font-semibold ${pnl>=0?'text-red-600':'text-emerald-600'}">${pnl>=0?'+':''}${pnl.toFixed(2)}%</div></div>
          <div class="p-3 bg-slate-50 rounded"><div class="text-xs text-slate-500">运行状态</div><div class="text-sm mt-1">ticks: ${s?s.ticks_count:0} · 成交: ${s?s.orders_filled_count:0}<br>最后 tick: <span class="text-slate-400">${s&&s.last_tick_at?s.last_tick_at.split('T')[1]:'—'}</span></div></div>
        </div>
      `;
    }

    const activeHtml = active.length ? `
      <div class="mt-3">
        <div class="text-sm font-semibold text-slate-700 mb-2">🟢 活跃委托 (${active.length})</div>
        <div class="overflow-x-auto"><table class="min-w-full text-xs">
          <thead class="bg-slate-50 text-slate-500"><tr>
            <th class="px-2 py-1 text-left">代码</th><th class="px-2 py-1 text-left">方向</th>
            <th class="px-2 py-1 text-left">股数</th><th class="px-2 py-1 text-left">限价</th>
            <th class="px-2 py-1 text-left">提交时间</th><th class="px-2 py-1 text-left">备注</th>
            <th class="px-2 py-1 text-left">操作</th>
          </tr></thead><tbody>
          ${active.map(o => `
            <tr class="border-b border-slate-100">
              <td class="px-2 py-1 font-mono">${o.symbol}</td>
              <td class="px-2 py-1 ${o.side==='buy'?'text-red-600':'text-emerald-600'}">${o.side==='buy'?'买':'卖'}</td>
              <td class="px-2 py-1">${o.shares}</td>
              <td class="px-2 py-1">¥${o.limit_price.toFixed(2)}</td>
              <td class="px-2 py-1 text-slate-400">${(o.submitted_at||'').split('T')[1] || o.submitted_at}</td>
              <td class="px-2 py-1 text-slate-500">${o.reason || ''}</td>
              <td class="px-2 py-1"><button onclick="cancelLiveOrder('${o.order_id}')" class="text-xs text-red-500 hover:underline">撤单</button></td>
            </tr>
          `).join('')}
        </tbody></table></div>
      </div>
    ` : '<div class="mt-3 text-xs text-slate-400 text-center p-3">🟡 暂无活跃委托</div>';

    const posHtml = port && Object.keys(port.positions).length ? `
      <div class="mt-3">
        <div class="text-sm font-semibold text-slate-700 mb-2">📊 当前持仓 (${Object.keys(port.positions).length})</div>
        <div class="overflow-x-auto"><table class="min-w-full text-xs">
          <thead class="bg-slate-50 text-slate-500"><tr>
            <th class="px-2 py-1 text-left">代码</th><th class="px-2 py-1 text-left">股数</th>
            <th class="px-2 py-1 text-left">成本</th><th class="px-2 py-1 text-left">现价</th>
            <th class="px-2 py-1 text-left">浮盈</th>
          </tr></thead><tbody>
          ${Object.entries(port.positions).map(([sym, p]) => {
            const pct = p.last_price ? ((p.last_price - p.avg_cost) / p.avg_cost * 100) : 0;
            return `<tr class="border-b border-slate-100">
              <td class="px-2 py-1 font-mono">${sym}</td>
              <td class="px-2 py-1">${p.shares}</td>
              <td class="px-2 py-1">¥${p.avg_cost.toFixed(2)}</td>
              <td class="px-2 py-1">¥${(p.last_price||p.avg_cost).toFixed(2)}</td>
              <td class="px-2 py-1 ${pct>=0?'text-red-600':'text-emerald-600'}">${pct>=0?'+':''}${pct.toFixed(2)}%</td>
            </tr>`;
          }).join('')}
        </tbody></table></div>
      </div>
    ` : '';

    const recent = finished.slice(0, 10);
    const recentHtml = recent.length ? `
      <details class="mt-3">
        <summary class="cursor-pointer text-sm text-slate-500">📜 最近完成的委托（${finished.length} 笔）</summary>
        <div class="overflow-x-auto mt-2"><table class="min-w-full text-xs">
          <thead class="bg-slate-50 text-slate-500"><tr>
            <th class="px-2 py-1 text-left">代码</th><th class="px-2 py-1 text-left">方向</th>
            <th class="px-2 py-1 text-left">成交</th><th class="px-2 py-1 text-left">价格</th>
            <th class="px-2 py-1 text-left">状态</th><th class="px-2 py-1 text-left">时间</th>
          </tr></thead><tbody>
          ${recent.map(o => `
            <tr class="border-b border-slate-100">
              <td class="px-2 py-1 font-mono">${o.symbol}</td>
              <td class="px-2 py-1 ${o.side==='buy'?'text-red-600':'text-emerald-600'}">${o.side==='buy'?'买':'卖'}</td>
              <td class="px-2 py-1">${o.filled_shares}/${o.shares}</td>
              <td class="px-2 py-1">${o.filled_avg_price?'¥'+o.filled_avg_price.toFixed(2):'—'}</td>
              <td class="px-2 py-1">${o.status}${o.reject_reason?' · '+o.reject_reason:''}</td>
              <td class="px-2 py-1 text-slate-400">${(o.finished_at||'').split('T')[1] || ''}</td>
            </tr>
          `).join('')}
        </tbody></table></div>
      </details>
    ` : '';

    view.innerHTML = statHtml + activeHtml + posHtml + recentHtml;
    if (s && s.error) {
      document.getElementById('live-status-msg').innerHTML =
        `<span class="text-amber-600">⚠️ ${s.error}</span>`;
    }
  } catch (e) {
    // 没有实时引擎数据不视作错误：说明这个账户只用日频/手动模式，静默不显示
    view.innerHTML = '';
    badge.classList.add('hidden');
  }
}
window.refreshLive = refreshLive;

window.cancelLiveOrder = async function(orderId) {
  const account = document.getElementById('acct-name').value.trim() || 'live_default';
  try {
    await API(`/live/order/${orderId}/cancel?account=${encodeURIComponent(account)}`, { method: 'POST' });
    refreshLive();
  } catch (e) { alert('撤单失败: ' + e.message); }
};

window.openLiveOrderModal = function() {
  document.getElementById('live-order-modal').classList.remove('hidden');
};
window.closeLiveOrderModal = function() {
  document.getElementById('live-order-modal').classList.add('hidden');
};

window.submitLiveOrder = async function() {
  const account = document.getElementById('acct-name').value.trim() || 'live_default';
  const body = {
    account,
    symbol: document.getElementById('lo-symbol').value.trim(),
    side: document.getElementById('lo-side').value,
    shares: parseInt(document.getElementById('lo-shares').value),
    limit_price: parseFloat(document.getElementById('lo-price').value),
    reason: document.getElementById('lo-reason').value || '手动下单',
  };
  if (!body.symbol || !body.shares || !body.limit_price) {
    alert('请填齐代码、股数、限价');
    return;
  }
  try {
    const r = await API('/live/order', { method: 'POST', body: JSON.stringify(body) });
    closeLiveOrderModal();
    document.getElementById('live-status-msg').innerHTML =
      `<span class="text-emerald-600">✓ 已提交委托 ${r.order_id}</span>`;
    refreshLive();
  } catch (e) { alert('下单失败: ' + e.message); }
};
