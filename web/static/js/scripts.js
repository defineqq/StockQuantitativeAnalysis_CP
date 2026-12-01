// scripts.js — 脚本中心：白名单脚本运行 + 日志回显
'use strict';

let _scriptsMeta = [];
let _scriptSel = null;
let _scriptRunId = null;
let _scriptTimer = null;

async function loadScripts() {
  const listEl = document.getElementById('script-list');
  if (!listEl) return;
  try {
    const r = await API('/scripts');
    _scriptsMeta = r.scripts || [];
    listEl.innerHTML = _scriptsMeta.map(s => `
      <div class="card p-3 cursor-pointer border border-transparent hover:border-blue-300 transition"
           onclick="selectScript('${s.id}')">
        <div class="flex items-center gap-2 flex-wrap">
          <span class="font-medium text-sm">${s.name}</span>
          ${s.running ? '<span class="text-[10px] px-1.5 py-0.5 rounded bg-blue-50 text-blue-600">运行中</span>' : ''}
          ${s.long_running ? '<span class="text-[10px] px-1.5 py-0.5 rounded bg-amber-50 text-amber-600">耗时</span>' : ''}
        </div>
        <div class="text-xs text-slate-500 mt-1">${s.desc || ''}</div>
      </div>`).join('') || '<div class="text-xs text-slate-400">没有可用脚本</div>';
    renderScriptHistory(r.runs || []);
  } catch (e) {
    listEl.innerHTML = `<div class="text-red-500 text-xs">加载失败：${e.message}</div>`;
  }
}

function selectScript(id) {
  _scriptSel = _scriptsMeta.find(s => s.id === id) || null;
  const box = document.getElementById('script-form');
  if (!box) return;
  if (!_scriptSel) { box.classList.add('hidden'); return; }
  box.classList.remove('hidden');
  document.getElementById('script-form-title').textContent = _scriptSel.name;
  document.getElementById('script-form-desc').textContent = _scriptSel.desc || '';
  document.getElementById('script-form-hint').textContent = '';

  const fields = document.getElementById('script-form-fields');
  if (!_scriptSel.args.length) {
    fields.innerHTML = '<div class="text-xs text-slate-400 col-span-2">这个脚本没有参数。</div>';
    return;
  }
  fields.innerHTML = _scriptSel.args.map(a => {
    const id = `sf-${a.key}`;
    let input;
    if (a.type === 'select') {
      input = `<select id="${id}" class="field">` + a.choices.map(([v, label]) =>
        `<option value="${v}"${v === a.default ? ' selected' : ''}>${label}</option>`).join('') + '</select>';
    } else if (a.type === 'date') {
      input = `<input id="${id}" type="date" value="${a.default || ''}" class="field">`;
    } else if (a.type === 'int') {
      input = `<input id="${id}" type="number" value="${a.default}"` +
              `${a.min != null ? ` min="${a.min}"` : ''}${a.max != null ? ` max="${a.max}"` : ''} class="field">`;
    } else {
      input = `<input id="${id}" type="text" value="${a.default || ''}" class="field">`;
    }
    return `<div><div class="label">${a.label}</div>${input}` +
      (a.help ? `<div class="text-[10px] text-slate-400 mt-0.5">${a.help}</div>` : '') + '</div>';
  }).join('');
}

function closeScriptForm() {
  _scriptSel = null;
  const box = document.getElementById('script-form');
  if (box) box.classList.add('hidden');
}

async function runSelectedScript() {
  if (!_scriptSel) return;
  const args = {};
  for (const a of _scriptSel.args) {
    const el = document.getElementById(`sf-${a.key}`);
    if (el) args[a.key] = el.value;
  }
  const btn = document.getElementById('script-run-btn');
  const hint = document.getElementById('script-form-hint');
  btn.disabled = true;
  hint.textContent = '';
  try {
    const r = await API('/scripts/run', {
      method: 'POST', body: JSON.stringify({ script: _scriptSel.id, args }),
    });
    if (r.status !== 'running') hint.textContent = '这个脚本已经在跑了，显示的是当前那次。';
    watchScriptRun(r.run_id);
    loadScripts();
  } catch (e) {
    hint.textContent = '启动失败：' + e.message;
  } finally {
    setTimeout(() => { btn.disabled = false; }, 800);
  }
}

function watchScriptRun(runId) {
  _scriptRunId = runId;
  if (_scriptTimer) { clearInterval(_scriptTimer); _scriptTimer = null; }
  pollScriptRun();
  _scriptTimer = setInterval(pollScriptRun, 2000);
}

async function pollScriptRun() {
  if (!_scriptRunId) return;
  try {
    const r = await API(`/scripts/runs/${_scriptRunId}?tail=400`);
    const pre = document.getElementById('script-log');
    if (!pre) return;
    document.getElementById('script-run-title').textContent = r.name || '—';
    document.getElementById('script-run-meta').textContent = (r.cmd || []).join(' ');
    const st = document.getElementById('script-run-status');
    st.textContent = r.status;
    st.className = 'px-1.5 py-0.5 rounded font-mono ' + ({
      running: 'bg-blue-600 text-white',
      done: 'bg-emerald-600 text-white',
      failed: 'bg-red-600 text-white',
      stopped: 'bg-amber-600 text-white',
    }[r.status] || 'bg-slate-700 text-slate-200');
    document.getElementById('script-stop-btn').classList.toggle('hidden', r.status !== 'running');

    const atBottom = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 40;
    pre.textContent = (r.log || []).join('\n') || '（暂无输出）';
    if (atBottom) pre.scrollTop = pre.scrollHeight;

    if (r.status !== 'running') {
      clearInterval(_scriptTimer);
      _scriptTimer = null;
      loadScripts();
    }
  } catch (e) { /* 轮询失败忽略，下次再试 */ }
}

async function stopScriptRun() {
  if (!_scriptRunId) return;
  try {
    await API(`/scripts/runs/${_scriptRunId}/stop`, { method: 'POST' });
  } catch (e) { alert('停止失败：' + e.message); }
  pollScriptRun();
}

function clearScriptLog() {
  const pre = document.getElementById('script-log');
  if (pre) pre.textContent = '';
}

function renderScriptHistory(runs) {
  const el = document.getElementById('script-history');
  if (!el) return;
  if (!runs.length) { el.innerHTML = '<span class="text-slate-400">暂无运行记录</span>'; return; }
  const cls = {
    running: 'text-blue-600', done: 'text-emerald-600',
    failed: 'text-red-600', stopped: 'text-amber-600',
  };
  el.innerHTML = '最近运行：' + runs.map(r => `
    <a href="javascript:void(0)" onclick="watchScriptRun('${r.run_id}')"
       class="inline-flex items-center gap-1 mr-3 mb-1 hover:underline ${cls[r.status] || 'text-slate-500'}">
      <span class="font-mono text-[10px]">${r.run_id}</span>
      <span>${r.name || r.script}</span>
      <span class="text-[10px]">${r.status}</span>
    </a>`).join('');
}
