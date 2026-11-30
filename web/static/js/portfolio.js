// portfolio.js — 账户：新建/切换/删除、持仓与成交展示
// 由 app.js 拆分而来；经典脚本共享全局作用域，按 index.html 中的顺序加载。
'use strict';

// -------- 账户 --------
async function loadAccount() {
  const name = document.getElementById('acct-name').value.trim();
  if (!name) return alert('请输入账户名');
  try {
    const p = await API(`/portfolio/${name}`);
    window._currentAcctKind = p.kind || 'paper';
    updateEngineModeIndicator();
    renderAccount(p);
  } catch (e) {
    document.getElementById('acct-view').innerHTML = `<span class="text-amber-600">账户 <b>${name}</b> 未找到，可点"新建账户"</span>`;
  }
  refreshLive();
}
window.loadAccount = loadAccount;

// 根据当前账户 kind，更新引擎面板的类型提示 + QMT 面板显示
function updateEngineModeIndicator() {
  const kind = window._currentAcctKind || 'paper';
  const el = document.getElementById('live-mode-indicator');
  const qmtPanel = document.getElementById('live-qmt-panel');
  if (kind === 'live') {
    el.innerHTML = '<span class="text-red-700 font-medium">💰 实盘账户</span> · 引擎启动后所有委托将真实发往券商';
    qmtPanel.classList.remove('hidden');
    // 拉一下 QMT SDK 状态
    API('/live/qmt/status').then(r => {
      const parts = [];
      parts.push(r.sdk_installed ? '✓ xtquant SDK 已安装' : `✗ xtquant 未安装：${(r.sdk_error||'').slice(0,80)}`);
      parts.push(r.account_id_configured ? '✓ 账号已配置' : '· 账号未配置（可在此处输入）');
      parts.push(r.user_data_path_configured ? '✓ 路径已配置' : '· 路径未配置（可在此处输入）');
      document.getElementById('live-qmt-status').innerHTML = parts.join('　');
    }).catch(() => {});
  } else {
    el.innerHTML = '<span class="text-emerald-700 font-medium">🧪 模拟账户</span> · 本地撮合，无真实资金风险';
    qmtPanel.classList.add('hidden');
  }
}
window.updateEngineModeIndicator = updateEngineModeIndicator;

async function newAccount(kind) {
  kind = kind || 'paper';
  const name = document.getElementById('acct-name').value.trim();
  const cash = parseFloat(document.getElementById('acct-cash').value) || 100000;
  if (!name) return alert('请输入账户名');
  if (kind === 'live') {
    if (!confirm(`确定新建【实盘账户】${name}？\n\n实盘账户启动引擎后所有委托将真实发往券商柜台。请确保：\n· 已在券商开通量化交易权限\n· 已理解风险且愿意承担实盘亏损`)) return;
  }
  try {
    const r = await API('/portfolio/new', {
      method: 'POST',
      body: JSON.stringify({ account_id: name, initial_cash: cash, kind }),
    });
    renderAccount(r.account);
    loadAccountList();
  } catch (e) {
    alert('失败: ' + e.message);
  }
  refreshLive();
}
window.newAccount = newAccount;

async function loadAccountList() {
  const paperWrap = document.getElementById('acct-list-paper');
  const liveWrap = document.getElementById('acct-list-live');
  if (!paperWrap || !liveWrap) return;
  try {
    const r = await API('/portfolio');
    const list = r.accounts || [];
    const current = document.getElementById('acct-name').value.trim();

    const renderOne = (a) => {
      const active = a.account_id === current;
      const engineOk = a.engine.status === 'running';
      const pnlCls = a.pnl_pct >= 0 ? 'text-red-600' : 'text-emerald-600';
      return `
        <div class="border ${active ? 'border-blue-500 bg-blue-50' : 'border-slate-200 bg-white'} rounded p-2 hover:shadow transition cursor-pointer"
             onclick="switchAccount('${a.account_id}')">
          <div class="flex items-center gap-2 mb-1">
            <span class="font-semibold text-sm">${a.account_id}</span>
            ${active ? '<span class="text-[10px] px-1.5 py-0.5 rounded bg-blue-500 text-white">当前</span>' : ''}
            ${engineOk
              ? `<span class="text-[10px] px-1.5 py-0.5 rounded bg-emerald-100 text-emerald-700">⚡ ${a.engine.strategy_id||'手动'}</span>`
              : '<span class="text-[10px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-500">引擎停</span>'}
          </div>
          <div class="text-xs text-slate-500 flex justify-between">
            <span>总值 ¥${a.total_value.toLocaleString(undefined,{maximumFractionDigits:0})}</span>
            <span class="${pnlCls} font-medium">${a.pnl_pct>=0?'+':''}${a.pnl_pct.toFixed(2)}%</span>
          </div>
          <div class="text-[11px] text-slate-400 mt-0.5">
            现金 ¥${a.cash.toLocaleString(undefined,{maximumFractionDigits:0})} · 持仓 ${a.n_positions} · 成交 ${a.n_trades}
          </div>
        </div>
      `;
    };
    const empty = (label) => `<div class="text-xs text-slate-400 py-3 text-center border border-dashed rounded">${label}</div>`;
    const papers = list.filter(a => a.kind === 'paper');
    const lives  = list.filter(a => a.kind === 'live');
    paperWrap.innerHTML = papers.length ? papers.map(renderOne).join('') : empty('暂无模拟账户，点下方 🧪 新建');
    liveWrap.innerHTML  = lives.length  ? lives.map(renderOne).join('')  : empty('暂无实盘账户，点下方 💰 新建');
  } catch (e) {
    paperWrap.innerHTML = `<div class="text-xs text-red-500">加载失败: ${e.message}</div>`;
    liveWrap.innerHTML = '';
  }
}
window.loadAccountList = loadAccountList;

window.switchAccount = function(name) {
  document.getElementById('acct-name').value = name;
  loadAccount();
  loadAccountList();
};

window.deleteAccount = async function() {
  const name = document.getElementById('acct-name').value.trim();
  if (!name) { alert('请先在上方选一个账户'); return; }
  if (!confirm(`确定删除账户 ${name}？\n引擎、委托、持仓、状态全部清空，不可恢复。`)) return;
  try {
    await API(`/portfolio/${name}`, { method: 'DELETE' });
    document.getElementById('acct-name').value = '';
    document.getElementById('acct-view').innerHTML = '<span class="text-slate-500">已删除，请从上方选择或新建账户</span>';
    document.getElementById('live-view').innerHTML = '';
    document.getElementById('live-status-badge').classList.add('hidden');
    loadAccountList();
  } catch (e) { alert('删除失败: ' + e.message); }
};

async function runPaper() {
  const name = document.getElementById('acct-name').value.trim() || 'swing_v1';
  const cash = parseFloat(document.getElementById('acct-cash').value) || 100000;
  const btn = document.getElementById('paper-btn');
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span> 运行中...';
  try {
    const r = await API('/paper/run', {
      method: 'POST',
      body: JSON.stringify({ account: name, initial_cash: cash, limit: 30, use_llm: false }),
    });
    renderAccount(r.portfolio);
  } catch (e) {
    alert('失败: ' + e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = '运行今日策略';
  }
}
window.runPaper = runPaper;

function renderAccount(p) {
  const total = p.cash + Object.values(p.positions).reduce((s, x) => s + x.shares * x.last_price, 0);
  const pnl = ((total - p.initial_cash) / p.initial_cash * 100);
  const positions = Object.entries(p.positions);
  const posHtml = positions.length ? positions.map(([sym, pos]) => {
    const pnlPct = ((pos.last_price - pos.avg_cost) / pos.avg_cost * 100);
    return `<tr class="border-b border-slate-100">
      <td class="px-3 py-2 font-mono">${sym}</td>
      <td class="px-3 py-2">${pos.shares}</td>
      <td class="px-3 py-2">¥${pos.avg_cost.toFixed(2)}</td>
      <td class="px-3 py-2">¥${pos.last_price.toFixed(2)}</td>
      <td class="px-3 py-2 ${pnlPct >= 0 ? 'text-red-600' : 'text-emerald-600'}">${pnlPct >= 0 ? '+' : ''}${pnlPct.toFixed(2)}%</td>
      <td class="px-3 py-2 text-xs text-slate-400">${pos.open_date}</td>
    </tr>`;
  }).join('') : '<tr><td colspan="6" class="px-3 py-6 text-slate-400 text-center">暂无持仓</td></tr>';
  const trades = p.trades.slice(-10).reverse();
  const trHtml = trades.length ? trades.map(t => `<tr class="border-b border-slate-100">
      <td class="px-3 py-2 text-xs">${t.date}</td>
      <td class="px-3 py-2 text-xs font-semibold ${t.side === 'buy' ? 'text-red-600' : 'text-emerald-600'}">${t.side === 'buy' ? '买' : '卖'}</td>
      <td class="px-3 py-2 font-mono text-xs">${t.symbol}</td>
      <td class="px-3 py-2 text-xs">${t.shares} 股 @ ¥${t.price.toFixed(2)}</td>
      <td class="px-3 py-2 text-xs text-slate-500">${t.reason}</td>
    </tr>`).join('') : '<tr><td colspan="5" class="px-3 py-6 text-slate-400 text-center">暂无成交</td></tr>';

  document.getElementById('acct-view').innerHTML = `
    <div class="grid grid-cols-3 gap-4 mb-6">
      <div class="p-4 bg-slate-50 rounded-lg">
        <div class="text-xs text-slate-500">可用现金</div>
        <div class="text-xl font-semibold mt-1">¥${p.cash.toLocaleString(undefined,{maximumFractionDigits:0})}</div>
      </div>
      <div class="p-4 bg-slate-50 rounded-lg">
        <div class="text-xs text-slate-500">账户总值</div>
        <div class="text-xl font-semibold mt-1">¥${total.toLocaleString(undefined,{maximumFractionDigits:0})}</div>
      </div>
      <div class="p-4 rounded-lg ${pnl >= 0 ? 'bg-red-50' : 'bg-emerald-50'}">
        <div class="text-xs ${pnl >= 0 ? 'text-red-600' : 'text-emerald-600'}">累计盈亏</div>
        <div class="text-xl font-semibold mt-1 ${pnl >= 0 ? 'text-red-600' : 'text-emerald-600'}">${pnl >= 0 ? '+' : ''}${pnl.toFixed(2)}%</div>
      </div>
    </div>

    <div class="font-semibold text-sm text-slate-700 mb-2">当前持仓</div>
    <div class="overflow-x-auto mb-6"><table class="min-w-full text-sm">
      <thead class="bg-slate-50 text-xs text-slate-500"><tr>
        <th class="px-3 py-2 text-left">代码</th>
        <th class="px-3 py-2 text-left">数量</th>
        <th class="px-3 py-2 text-left">成本</th>
        <th class="px-3 py-2 text-left">现价</th>
        <th class="px-3 py-2 text-left">浮盈</th>
        <th class="px-3 py-2 text-left">建仓日</th>
      </tr></thead><tbody>${posHtml}</tbody></table></div>

    <div class="font-semibold text-sm text-slate-700 mb-2">最近成交</div>
    <div class="overflow-x-auto"><table class="min-w-full text-sm">
      <thead class="bg-slate-50 text-xs text-slate-500"><tr>
        <th class="px-3 py-2 text-left">日期</th>
        <th class="px-3 py-2 text-left">方向</th>
        <th class="px-3 py-2 text-left">代码</th>
        <th class="px-3 py-2 text-left">数量/价格</th>
        <th class="px-3 py-2 text-left">原因</th>
      </tr></thead><tbody>${trHtml}</tbody></table></div>
  `;
}

