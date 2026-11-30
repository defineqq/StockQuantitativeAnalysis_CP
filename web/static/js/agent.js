// agent.js — AI 自主研究员：任务启动、轮询、步骤与复盘渲染
// 由 app.js 拆分而来；经典脚本共享全局作用域，按 index.html 中的顺序加载。
'use strict';

// -------- AI 行动（Agent） --------
window._agentPollTimer = null;
window._agentCurrentTaskId = null;

async function refreshAgentProviderBadge() {
  const badge = document.getElementById('agent-provider-badge');
  if (!badge) return;
  try {
    const s = await API('/status');
    if (s.llm.configured) {
      badge.textContent = 'AI: ' + s.llm.provider;
      badge.className = 'ml-auto text-[11px] px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 border border-emerald-200';
    } else {
      badge.textContent = 'AI 未配置 · 走 stub 示例';
      badge.className = 'ml-auto text-[11px] px-2 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200';
    }
  } catch {}
}
refreshAgentProviderBadge();

async function autoResumeRunningAgent() {
  // 有 running 任务就自动挂上、开始轮询；即使当前不在 portfolio tab 也做
  try {
    const r = await API('/agent?limit=5');
    const running = r.tasks.find(t => t.status === 'running');
    if (running && !window._agentCurrentTaskId) {
      attachAgentTask(running.task_id);
    }
  } catch {}
}
// 页面加载时先检查一次，避免用户刷新后 running 任务被"孤儿化"
autoResumeRunningAgent();

window.startAgent = async function() {
  const goal = document.getElementById('agent-goal').value.trim();
  if (!goal) { alert('请输入你的目标'); return; }
  const maxIter = parseInt(document.getElementById('agent-max-iter').value) || 8;
  const refsRaw = (document.getElementById('agent-refs')?.value || '').trim();
  const reference_ids = refsRaw
    ? refsRaw.split(/[\s,，]+/).map(s => s.trim()).filter(Boolean)
    : [];
  const btn = document.getElementById('agent-start-btn');
  const btnText = document.getElementById('agent-start-btn-text');
  const status = document.getElementById('agent-status');
  btn.disabled = true;
  btnText.innerHTML = '<span class="spinner"></span> 启动中...';
  status.innerHTML = '';
  document.getElementById('agent-log').innerHTML = '';
  document.getElementById('agent-final').classList.add('hidden');
  try {
    const r = await API('/agent/run', {
      method: 'POST',
      body: JSON.stringify({ goal, max_iterations: maxIter, reference_ids }),
    });
    window._agentCurrentTaskId = r.task_id;
    document.getElementById('agent-task-id').textContent = r.task_id;
    document.getElementById('agent-panel').classList.remove('hidden');
    status.innerHTML = `<span class="text-emerald-600">✓ 任务已启动，AI (${r.provider}) 正在思考...</span>`;
    // 1.5 秒轮询：LLM 思考中也能看到最新占位 step
    if (window._agentPollTimer) clearInterval(window._agentPollTimer);
    window._agentPollTimer = setInterval(refreshAgent, 1500);
    refreshAgent();
  } catch (e) {
    status.innerHTML = `<span class="text-red-500">失败: ${e.message}</span>`;
  } finally {
    btn.disabled = false;
    btnText.textContent = '🚀 启动 AI 研究';
  }
};

window.refreshAgent = async function() {
  const id = window._agentCurrentTaskId;
  if (!id) return;
  try {
    const t = await API(`/agent/${id}`);
    document.getElementById('agent-step-count').textContent = `${t.steps.length}/${t.max_iterations}`;
    document.getElementById('agent-stop-btn').classList.toggle('hidden', t.status !== 'running');
    const pill = document.getElementById('agent-status-pill');
    const pillCls = {
      running: 'bg-blue-100 text-blue-700',
      done: 'bg-emerald-100 text-emerald-700',
      failed: 'bg-red-100 text-red-700',
      cancelled: 'bg-slate-100 text-slate-700',
    }[t.status] || 'bg-slate-100 text-slate-700';
    pill.className = `text-[11px] px-2 py-0.5 rounded ${pillCls}`;
    pill.textContent = t.status;
    // 显示引用了哪些历史任务
    const refsEl = document.getElementById('agent-refs-pill');
    if (refsEl) {
      if (t.reference_ids && t.reference_ids.length) {
        refsEl.classList.remove('hidden');
        refsEl.title = '本任务引用了：' + t.reference_ids.join(', ');
        refsEl.textContent = `📚 引用 ${t.reference_ids.length} 个`;
      } else {
        refsEl.classList.add('hidden');
      }
    }
    renderAgentSteps(t);
    if (t.status !== 'running') {
      if (window._agentPollTimer) clearInterval(window._agentPollTimer);
      window._agentPollTimer = null;
      renderAgentFinal(t);
      loadAgentHistory();
    }
  } catch (e) {
    console.warn('agent poll error', e);
  }
};

window.useAsReference = function(taskId) {
  const input = document.getElementById('agent-refs');
  if (!input) return;
  const cur = input.value.split(/[\s,，]+/).map(s => s.trim()).filter(Boolean);
  if (cur.includes(taskId)) {
    // 提示已经在里面了
    input.classList.add('ring-2', 'ring-purple-400');
    setTimeout(() => input.classList.remove('ring-2', 'ring-purple-400'), 800);
    return;
  }
  cur.push(taskId);
  input.value = cur.join(', ');
  // 滚动到表单顶部 + 高亮
  document.getElementById('agent-goal').scrollIntoView({ behavior: 'smooth', block: 'start' });
  input.classList.add('ring-2', 'ring-purple-400');
  setTimeout(() => input.classList.remove('ring-2', 'ring-purple-400'), 1000);
};

window.pickRefsFromHistory = async function() {
  try {
    const r = await API('/agent?limit=30');
    // 只列已完成/取消的任务作为可参考对象（running 中的没意义）
    const usable = r.tasks.filter(t => t.status !== 'running');
    if (!usable.length) { alert('还没有可参考的历史任务'); return; }
    const cur = (document.getElementById('agent-refs')?.value || '')
      .split(/[\s,，]+/).map(s => s.trim()).filter(Boolean);
    // 构建一个简易多选弹窗（用 confirm 太粗糙，改用 modal）
    const modal = document.createElement('div');
    modal.className = 'fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4';
    modal.innerHTML = `
      <div class="bg-white rounded-xl w-full max-w-2xl max-h-[80vh] flex flex-col shadow-2xl">
        <div class="px-5 py-3 border-b border-slate-200 flex items-center justify-between">
          <div class="font-semibold">📚 选择要引用的历史任务</div>
          <button id="refs-close" class="text-slate-400 hover:text-slate-700 text-xl">✕</button>
        </div>
        <div class="p-4 overflow-auto flex-1 space-y-2 text-sm">
          ${usable.map(t => `
            <label class="flex items-start gap-2 p-2 rounded border border-slate-100 hover:bg-slate-50 cursor-pointer">
              <input type="checkbox" data-tid="${t.task_id}" ${cur.includes(t.task_id)?'checked':''} class="mt-0.5">
              <div class="flex-1 min-w-0">
                <div class="flex items-center gap-2">
                  <code class="text-[11px] font-mono px-1.5 py-0.5 rounded bg-slate-100 text-slate-600">${t.task_id}</code>
                  <span class="text-[11px] text-slate-500">${t.status} · ${t.step_count} 步</span>
                </div>
                <div class="text-xs text-slate-600 mt-0.5 line-clamp-2">${t.goal || ''}</div>
              </div>
            </label>
          `).join('')}
        </div>
        <div class="px-5 py-3 border-t border-slate-200 flex justify-end gap-2">
          <button id="refs-cancel" class="btn btn-ghost">取消</button>
          <button id="refs-ok" class="btn btn-primary">确定</button>
        </div>
      </div>
    `;
    document.body.appendChild(modal);
    const cleanup = () => modal.remove();
    modal.querySelector('#refs-close').onclick = cleanup;
    modal.querySelector('#refs-cancel').onclick = cleanup;
    modal.querySelector('#refs-ok').onclick = () => {
      const picked = [...modal.querySelectorAll('input[type=checkbox]:checked')]
        .map(i => i.dataset.tid);
      document.getElementById('agent-refs').value = picked.join(', ');
      cleanup();
    };
  } catch (e) { alert('加载失败: ' + e.message); }
};

window.viewAgentMarkdown = async function() {
  const id = window._agentCurrentTaskId;
  if (!id) return;
  const modal = document.getElementById('agent-md-modal');
  const content = document.getElementById('agent-md-content');
  const dl = document.getElementById('agent-md-download');
  modal.classList.remove('hidden');
  content.innerHTML = '<div class="text-slate-400 text-center py-8"><span class="spinner"></span> 加载中...</div>';
  dl.href = `/api/agent/${id}/download`;
  try {
    const r = await API(`/agent/${id}/markdown`);
    // marked 已在 index.html 里加载
    content.innerHTML = window.marked ? window.marked.parse(r.markdown) : `<pre>${r.markdown}</pre>`;
  } catch (e) {
    content.innerHTML = `<div class="text-red-500">加载失败: ${e.message}</div>`;
  }
};

window.closeAgentMarkdown = function() {
  document.getElementById('agent-md-modal').classList.add('hidden');
};

window.stopAgent = async function() {
  const id = window._agentCurrentTaskId;
  if (!id) return;
  if (!confirm('确定停止当前 AI 任务？已跑过的步骤会保留。')) return;
  try {
    await API(`/agent/${id}/cancel`, { method: 'POST' });
    document.getElementById('agent-status').innerHTML = '<span class="text-slate-500">⏹ 已请求停止，等待下一轮退出...</span>';
    refreshAgent();
  } catch (e) {
    alert('停止失败: ' + e.message);
  }
};

async function loadAgentHistory() {
  try {
    const r = await API('/agent?limit=15');
    const el = document.getElementById('agent-history-list');
    if (!el) return;
    if (!r.tasks.length) { el.innerHTML = '<div class="text-xs text-slate-400">暂无历史任务</div>'; return; }
    el.innerHTML = r.tasks.map(t => {
      const cls = {
        running: 'bg-blue-50 text-blue-700 border-blue-200',
        done: 'bg-emerald-50 text-emerald-700 border-emerald-200',
        failed: 'bg-red-50 text-red-600 border-red-200',
        cancelled: 'bg-slate-50 text-slate-600 border-slate-200',
      }[t.status] || 'bg-slate-50 text-slate-600 border-slate-200';
      const refsPill = (t.reference_ids && t.reference_ids.length)
        ? `<span class="text-[10px] px-1.5 py-0.5 rounded bg-purple-50 text-purple-700 border border-purple-200 whitespace-nowrap" title="引用了 ${t.reference_ids.join(', ')}">📚 ${t.reference_ids.length}</span>`
        : '';
      const canRef = t.status !== 'running';
      const refBtn = canRef
        ? `<button onclick="useAsReference('${t.task_id}')" title="作为参考塞进下次任务" class="text-xs px-2 py-0.5 rounded bg-purple-100 text-purple-700 hover:bg-purple-200">📚 参考</button>`
        : '';
      return `
        <div class="border rounded p-2 flex items-center gap-2 ${cls}">
          <span class="text-[11px] px-1.5 py-0.5 rounded bg-white/60 font-mono cursor-pointer hover:bg-white"
            onclick="navigator.clipboard.writeText('${t.task_id}');this.textContent='✓ 已复制';setTimeout(()=>this.textContent='${t.task_id}',1000)"
            title="点击复制 ID">${t.task_id}</span>
          <span class="text-[11px] px-1.5 py-0.5 rounded bg-white/60">${t.status}</span>
          ${refsPill}
          <span class="text-xs flex-1 truncate">${t.goal}</span>
          <span class="text-[11px] text-slate-400 whitespace-nowrap">${t.step_count} 步 · ${(t.started_at||'').split('T')[0]}</span>
          ${refBtn}
          <button onclick="attachAgentTask('${t.task_id}')" class="text-xs px-2 py-0.5 rounded bg-white/70 hover:bg-white">查看</button>
        </div>
      `;
    }).join('');
  } catch (e) {
    console.warn('load agent history failed', e);
  }
}

window.attachAgentTask = function(taskId) {
  window._agentCurrentTaskId = taskId;
  document.getElementById('agent-task-id').textContent = taskId;
  document.getElementById('agent-panel').classList.remove('hidden');
  document.getElementById('agent-log').innerHTML = '';
  document.getElementById('agent-final').classList.add('hidden');
  document.getElementById('agent-status').innerHTML = '<span class="text-slate-500">已加载任务，正在拉取详情...</span>';
  refreshAgent();
  // 如果正在跑，自动轮询
  API(`/agent/${taskId}`).then(t => {
    if (t.status === 'running') {
      if (window._agentPollTimer) clearInterval(window._agentPollTimer);
      window._agentPollTimer = setInterval(refreshAgent, 1500);
    }
  });
};

function renderAgentSteps(t) {
  const el = document.getElementById('agent-log');
  const actionColors = {
    list_strategies: 'bg-slate-100 text-slate-700',
    backtest_score: 'bg-blue-100 text-blue-700',
    backtest_technical: 'bg-emerald-100 text-emerald-700',
    create_strategy_from_text: 'bg-purple-100 text-purple-700',
    finish: 'bg-amber-100 text-amber-800',
    thinking: 'bg-indigo-100 text-indigo-700',
    llm_error: 'bg-red-100 text-red-700',
  };
  const phaseHint = {
    thinking: '<span class="spinner"></span> <span class="text-indigo-600">正在思考 · 等待 LLM 决策</span>',
    executing: '<span class="spinner"></span> <span class="text-blue-600">决策已得出，正在执行工具</span>',
    done: '',
    failed: '',
  };
  const phaseBorder = {
    thinking: 'border-indigo-300 bg-indigo-50/30 animate-pulse',
    executing: 'border-blue-300 bg-blue-50/30',
    done: 'border-slate-200 bg-white',
    failed: 'border-red-200 bg-red-50/40',
  };
  el.innerHTML = t.steps.map(s => {
    const badge = actionColors[s.action] || 'bg-slate-100 text-slate-700';
    const phase = s.phase || 'done';
    const borderCls = phaseBorder[phase] || 'border-slate-200 bg-white';
    let body = '';
    if (phase === 'thinking') {
      body = `<div class="text-xs text-indigo-700 mt-1">${phaseHint.thinking}</div>`;
    } else if (phase === 'executing') {
      body = `<div class="text-xs text-blue-700 mt-1">${phaseHint.executing}</div>`;
    }
    if (s.error) {
      body += `<div class="text-xs text-red-600 mt-1">❌ ${s.error}</div>`;
    } else if (s.action === 'backtest_score' || s.action === 'backtest_technical') {
      const m = s.result?.metrics || {};
      const cfg = s.result?.config || {};
      if (Object.keys(m).length) {
        body += `
          <div class="text-xs text-slate-600 mt-1">
            <b>配置：</b>${JSON.stringify(cfg, null, 0)}
          </div>
          <div class="mt-1 flex flex-wrap gap-3 text-xs">
            <span>累计: <b class="${(m.cumulative_return||0)>=0?'text-red-600':'text-emerald-600'}">${((m.cumulative_return||0)*100).toFixed(1)}%</b></span>
            <span>年化: <b>${((m.annualized_return||0)*100).toFixed(1)}%</b></span>
            <span>回撤: <b class="text-emerald-600">-${((m.max_drawdown||0)*100).toFixed(1)}%</b></span>
            <span>夏普: <b>${(m.sharpe||0).toFixed(2)}</b></span>
            <span>成交: <b>${s.result?.trades_count||0}</b></span>
          </div>
        `;
      }
    } else if (s.action === 'list_strategies' && s.result) {
      const n = s.result.strategies?.length || 0;
      body += `<div class="text-xs text-slate-600 mt-1">拿到 ${n} 个策略</div>`;
    } else if (s.action === 'create_strategy_from_text' && s.result) {
      body += `<div class="text-xs text-slate-600 mt-1">✓ 新建策略 <code>${s.result.strategy_id}</code>：${s.result.notes || ''}</div>`;
    }
    return `
      <div class="border rounded p-3 transition-all ${borderCls}">
        <div class="flex items-center gap-2">
          <span class="text-xs text-slate-400 font-mono">#${s.idx}</span>
          <span class="text-xs px-2 py-0.5 rounded ${badge} font-medium">${s.action}</span>
          <span class="text-xs text-slate-400 ml-auto">${s.duration_ms||0}ms · ${(s.at||'').split('T')[1] || ''}</span>
        </div>
        ${s.reason ? `<div class="text-xs text-slate-600 mt-1">💭 ${s.reason}</div>` : ''}
        ${body}
      </div>
    `;
  }).join('') || '<div class="text-sm text-slate-400 p-4 text-center">AI 正在思考中...</div>';
  el.scrollTop = el.scrollHeight;
}

function renderAgentFinal(t) {
  const el = document.getElementById('agent-final');
  el.classList.remove('hidden');
  const status = document.getElementById('agent-status');
  if (t.status === 'done') {
    status.innerHTML = `<span class="text-emerald-600">✅ AI 研究完成</span>`;
    const best = t.final?.best;
    const alts = t.final?.alternatives || [];
    el.innerHTML = `
      <div class="text-sm font-semibold text-emerald-900 mb-2">🎯 AI 结论</div>
      <div class="text-sm text-emerald-800 leading-relaxed mb-3">${t.final?.summary || '（无总结）'}</div>
      ${best ? `
        <div class="p-3 bg-white rounded border border-emerald-200 mb-2">
          <div class="text-xs text-slate-500 mb-1">推荐配置</div>
          <pre class="text-xs overflow-auto">${JSON.stringify(best, null, 2)}</pre>
        </div>
      ` : ''}
      ${alts.length ? `
        <div class="text-xs text-slate-500 mt-2">备选方案 ${alts.length} 个：</div>
        <details class="text-xs mt-1">
          <summary class="cursor-pointer text-emerald-700">展开</summary>
          <pre class="mt-1 overflow-auto">${JSON.stringify(alts, null, 2)}</pre>
        </details>
      ` : ''}
    `;
  } else if (t.status === 'failed') {
    status.innerHTML = `<span class="text-red-500">❌ 任务失败</span>`;
    el.className = 'mt-4 p-4 bg-red-50 border border-red-200 rounded';
    el.innerHTML = `<pre class="text-xs text-red-700 whitespace-pre-wrap">${t.error || '未知错误'}</pre>`;
  } else if (t.status === 'cancelled') {
    status.innerHTML = `<span class="text-slate-500">⏹ 已取消</span>`;
    el.innerHTML = '<div class="text-sm text-slate-500">任务已被取消</div>';
  }
}

