// strategies.js — 策略实验室：预置库、条件构建器、AI 生成、Python 编辑器
// 由 app.js 拆分而来；经典脚本共享全局作用域，按 index.html 中的顺序加载。
'use strict';

// -------- 策略实验室 --------
let allStrategies = [];
let indicators = [];
let builderBuyRules = [];
let builderSellRules = [];

async function loadStrategiesLab() {
  await loadPresetStrategies();
}

function _idBadge(id) {
  // 英文 id 徽章，等宽字体，一眼看出
  return `<code class="text-[11px] font-mono px-1.5 py-0.5 rounded bg-slate-100 text-slate-500 border border-slate-200">${id}</code>`;
}

window.gotoCrossSectionBacktest = function () {
  document.querySelector('[data-tab="backtest"]').click();
  const btn = document.querySelector('.bt-type[data-type="cross_section"]');
  if (btn) btn.click();
};

async function loadPresetStrategies() {
  try {
    const r = await API('/strategies');
    allStrategies = r.strategies;
    const preset = r.strategies.filter(s => s.kind === 'preset');
    const builder = r.strategies.filter(s => s.kind === 'builder');
    const python = r.strategies.filter(s => s.kind === 'python');
    const crossSection = r.strategies.filter(s => s.kind === 'cross_section');
    const list = document.getElementById('preset-strategy-list');

    const csHtml = crossSection.map(s => `
      <div class="border border-violet-200 bg-violet-50 rounded-lg p-4 hover:shadow-md transition-shadow">
        <div class="flex items-start justify-between mb-2 gap-2">
          <div class="min-w-0 flex-1">
            <div class="flex items-center gap-2 flex-wrap">
              <span class="font-semibold">🧮 ${s.name}</span>
              ${_idBadge(s.id)}
            </div>
            <div class="text-xs text-slate-400 mt-0.5">${s.category} · ${s.tags.join(' · ')}</div>
          </div>
          <button onclick="gotoCrossSectionBacktest()"
            class="text-xs px-2 py-1 rounded bg-violet-600 text-white hover:bg-violet-700 whitespace-nowrap">
            📊 去回测
          </button>
        </div>
        <div class="text-sm text-slate-600 leading-relaxed">${s.description}</div>
      </div>
    `).join('');

    list.innerHTML = csHtml + preset.map(s => `
      <div class="border border-slate-200 rounded-lg p-4 hover:shadow-md transition-shadow">
        <div class="flex items-start justify-between mb-2 gap-2">
          <div class="min-w-0 flex-1">
            <div class="flex items-center gap-2 flex-wrap">
              <span class="font-semibold">${s.name}</span>
              ${_idBadge(s.id)}
            </div>
            <div class="text-xs text-slate-400 mt-0.5">${s.category} · ${s.tags.join(' · ')}</div>
          </div>
          <button onclick="cloneStrategyToBuilder('${s.id}')"
            title="预置策略不能直接改，但可以复制一份为自定义策略后修改"
            class="text-xs px-2 py-1 rounded bg-slate-100 text-slate-600 hover:bg-slate-200 whitespace-nowrap">
            📋 复制为自定义
          </button>
        </div>
        <div class="text-sm text-slate-600 leading-relaxed">${s.description}</div>
        <details class="mt-2 text-xs">
          <summary class="cursor-pointer text-blue-500">参数</summary>
          <div class="mt-2 space-y-1">
            ${s.params.map(p => `<div class="flex justify-between"><span>${p.label} <code class="text-[10px] text-slate-400">${p.name}</code></span><span class="text-slate-400">默认 ${p.default}</span></div>`).join('')}
          </div>
        </details>
      </div>
    `).join('');

    if (builder.length || python.length) {
      list.innerHTML += `<div class="col-span-full mt-4 text-sm font-semibold text-slate-700">你创建的策略（可以编辑 / 删除）</div>`
        + [...builder, ...python].map(s => {
          const isBuilder = s.kind === 'builder';
          const editBtn = isBuilder
            ? `<button onclick="editBuilderStrategy('${s.id}')" class="text-xs px-2 py-1 rounded bg-blue-100 text-blue-700 hover:bg-blue-200">✏️ 编辑</button>`
            : `<button onclick="editPythonStrategy('${s.id}')" class="text-xs px-2 py-1 rounded bg-blue-100 text-blue-700 hover:bg-blue-200">✏️ 编辑</button>`;
          const delBtn = `<button onclick="deleteStrategy('${s.id}','${s.kind}')" class="text-xs px-2 py-1 rounded bg-red-100 text-red-700 hover:bg-red-200">🗑 删除</button>`;
          return `
            <div class="border border-blue-200 bg-blue-50 rounded-lg p-4">
              <div class="flex items-start justify-between mb-2 gap-2">
                <div class="min-w-0 flex-1">
                  <div class="flex items-center gap-2 flex-wrap">
                    <span class="font-semibold">${s.name}</span>
                    ${_idBadge(s.id)}
                  </div>
                  <div class="text-xs text-slate-400 mt-0.5">${isBuilder ? '🎛️ 条件构建' : '🐍 Python'} · ${s.tags.join(' · ')}</div>
                </div>
                <div class="flex gap-1 whitespace-nowrap">${editBtn}${delBtn}</div>
              </div>
              <div class="text-sm text-slate-600">${s.description}</div>
            </div>
          `;
        }).join('');
    }
  } catch (e) {
    document.getElementById('preset-strategy-list').innerHTML = `<div class="text-red-500">加载失败: ${e.message}</div>`;
  }
}

// ---- 编辑 / 删除 / 复制 ----

async function _switchLabTab(name) {
  document.querySelectorAll('.lab-subtab').forEach(b => {
    const active = b.dataset.subtab === name;
    b.classList.toggle('active', active);
    b.classList.toggle('border-blue-500', active);
    b.classList.toggle('text-blue-600', active);
    b.classList.toggle('font-medium', active);
    b.classList.toggle('border-transparent', !active);
    b.classList.toggle('text-slate-500', !active);
  });
  document.querySelectorAll('.lab-panel').forEach(p => p.classList.add('hidden'));
  document.getElementById(`lab-${name}`).classList.remove('hidden');
  if (name === 'builder') await loadIndicators();
  if (name === 'python') await loadPythonList();
}

async function _loadBuilderSpecIntoForm(spec) {
  await loadIndicators();  // 保证 indicators 数组已加载
  document.getElementById('builder-id').value = spec.id || '';
  document.getElementById('builder-name').value = spec.name || '';
  builderBuyRules = (spec.buy?.rules || []).map(r => ({
    indicator: r.indicator, op: r.op,
    params: r.params || {}, value: r.value ?? null,
  }));
  builderSellRules = (spec.sell?.rules || []).map(r => ({
    indicator: r.indicator, op: r.op,
    params: r.params || {}, value: r.value ?? null,
  }));
  const buyLogic = (spec.buy?.logic || 'AND').toUpperCase();
  const sellLogic = (spec.sell?.logic || 'OR').toUpperCase();
  document.querySelectorAll('input[name="buy-logic"]').forEach(el => el.checked = el.value === buyLogic);
  document.querySelectorAll('input[name="sell-logic"]').forEach(el => el.checked = el.value === sellLogic);
  renderRules('buy');
  renderRules('sell');
}

window.editBuilderStrategy = async function(id) {
  try {
    const spec = await API(`/strategies/builder/${encodeURIComponent(id)}/spec`);
    await _switchLabTab('builder');
    await _loadBuilderSpecIntoForm(spec);
    document.getElementById('builder-status').innerHTML =
      `<span class="text-blue-600">已加载 <code>${id}</code>，修改后点「保存策略」会覆盖旧版本。</span>`;
    document.getElementById('lab-builder').scrollIntoView({ behavior: 'smooth', block: 'start' });
  } catch (e) {
    alert('加载失败: ' + e.message);
  }
};

window.cloneStrategyToBuilder = async function(presetId) {
  const meta = allStrategies.find(x => x.id === presetId);
  if (!meta) return;
  const suggestedId = `my_${presetId}_${Date.now().toString(36).slice(-4)}`;
  const suggestedName = `我的 ${meta.name}`;
  if (!confirm(
    `预置策略「${meta.name}」是内置的、不能直接改。\n` +
    `将创建一个空白的自定义策略「${suggestedName}」（id: ${suggestedId}），你可以在条件构建器里从零编辑。\n` +
    `继续？`
  )) return;
  await _switchLabTab('builder');
  await loadIndicators();
  document.getElementById('builder-id').value = suggestedId;
  document.getElementById('builder-name').value = suggestedName;
  // 清空规则从头开始（预置策略的规则是硬编码的 Python 代码，没法直接转成 builder spec）
  builderBuyRules = [];
  builderSellRules = [];
  addRule('buy'); addRule('sell');
  document.getElementById('builder-status').innerHTML =
    `<span class="text-slate-500">已准备一个空白副本。参考「${meta.name}」的逻辑手工配置规则即可。原策略描述：${meta.description}</span>`;
  document.getElementById('lab-builder').scrollIntoView({ behavior: 'smooth', block: 'start' });
};

window.editPythonStrategy = async function(id) {
  // Python 策略的 id 来自文件名（去 .py + 前缀 user_python_）；
  // 直接以 id 尝试匹配 .py 文件
  await _switchLabTab('python');
  try {
    const list = await API('/strategies/python/list');
    // id 可能是 "user_python_xxx" 或 "xxx"；文件名是 xxx.py
    const guess = id.replace(/^user_python_/, '') + '.py';
    const match = list.files.find(f => f.filename === guess) || list.files.find(f => f.filename.startsWith(id));
    const filename = match ? match.filename : guess;
    const r = await API(`/strategies/python/${encodeURIComponent(filename)}`);
    document.getElementById('py-filename').value = filename;
    document.getElementById('py-source').value = r.source;
    document.getElementById('py-status').innerHTML =
      `<span class="text-blue-600">已加载 <code>${filename}</code>，保存会覆盖并重新注册。</span>`;
    document.getElementById('lab-python').scrollIntoView({ behavior: 'smooth', block: 'start' });
  } catch (e) {
    alert('加载失败: ' + e.message);
  }
};

window.deleteStrategy = async function(id, kind) {
  if (!confirm(`确定删除策略 "${id}"？此操作会同时删除磁盘上的文件，不可恢复。`)) return;
  try {
    if (kind === 'builder') {
      await API(`/strategies/builder/${encodeURIComponent(id)}`, { method: 'DELETE' });
    } else if (kind === 'python') {
      const list = await API('/strategies/python/list');
      const guess = id.replace(/^user_python_/, '') + '.py';
      const match = list.files.find(f => f.filename === guess) || list.files.find(f => f.filename.startsWith(id));
      const filename = match ? match.filename : guess;
      await API(`/strategies/python/${encodeURIComponent(filename)}`, { method: 'DELETE' });
    } else {
      alert('预置策略不能删除，可以点「复制为自定义」再删除副本');
      return;
    }
    await loadPresetStrategies();
  } catch (e) {
    alert('删除失败: ' + e.message);
  }
};

async function loadIndicators() {
  if (indicators.length) return;
  try {
    const r = await API('/strategies/builder/indicators');
    indicators = r.indicators;
    if (builderBuyRules.length === 0) addRule('buy');
    if (builderSellRules.length === 0) addRule('sell');
  } catch (e) {
    document.getElementById('buy-rules').innerHTML = `<div class="text-red-500 text-xs">加载指标失败: ${e.message}</div>`;
  }
  // 同步更新 AI 徽章
  refreshAiProviderBadge();
}

async function refreshAiProviderBadge() {
  const badge = document.getElementById('ai-provider-badge');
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

// AI 生成策略 —— 把结果 spec 填到 builder 表单里
window.runAiGenerate = async function(save) {
  const prompt = document.getElementById('ai-prompt').value.trim();
  if (!prompt) { alert('请先输入策略描述'); return; }
  const suggestedId = document.getElementById('builder-id').value.trim();
  const suggestedName = document.getElementById('builder-name').value.trim();
  const status = document.getElementById('ai-gen-status');
  const btn = document.getElementById('ai-gen-btn');
  const btnText = document.getElementById('ai-gen-btn-text');
  const saveBtn = document.getElementById('ai-save-btn');
  btn.disabled = true; saveBtn.disabled = true;
  btnText.innerHTML = '<span class="spinner"></span> AI 分析中...';
  status.textContent = '';
  document.getElementById('ai-notes').classList.add('hidden');
  try {
    const r = await API('/strategies/builder/from_ai', {
      method: 'POST',
      body: JSON.stringify({
        prompt,
        suggested_id: suggestedId || undefined,
        suggested_name: suggestedName || undefined,
        save,
      }),
    });
    const spec = r.spec;
    // 1) 填 id / name
    document.getElementById('builder-id').value = spec.id || '';
    document.getElementById('builder-name').value = spec.name || '';
    // 2) 填买/卖规则
    builderBuyRules = (spec.buy?.rules || []).map(r => ({
      indicator: r.indicator, op: r.op,
      params: r.params || {}, value: r.value ?? null,
    }));
    builderSellRules = (spec.sell?.rules || []).map(r => ({
      indicator: r.indicator, op: r.op,
      params: r.params || {}, value: r.value ?? null,
    }));
    // 3) 设置 logic
    const buyLogic = (spec.buy?.logic || 'AND').toUpperCase();
    const sellLogic = (spec.sell?.logic || 'OR').toUpperCase();
    document.querySelectorAll('input[name="buy-logic"]').forEach(el => el.checked = el.value === buyLogic);
    document.querySelectorAll('input[name="sell-logic"]').forEach(el => el.checked = el.value === sellLogic);
    renderRules('buy');
    renderRules('sell');
    // 4) 展示 AI 说明
    const notes = document.getElementById('ai-notes');
    notes.classList.remove('hidden');
    notes.innerHTML = `
      <div><b>AI 说明</b>（provider: ${r.provider}）</div>
      <div class="mt-1">${r.notes || '（无）'}</div>
      ${r.saved_to ? `<div class="mt-2 text-emerald-600">✓ 已保存到 ${r.saved_to}，可直接在回测里选择</div>` : ''}
    `;
    status.innerHTML = save
      ? '<span class="text-emerald-600">✓ AI 已生成并保存</span>'
      : '<span class="text-emerald-600">✓ AI 已把规则填到下方，检查后点「保存策略」</span>';
    if (save) loadPresetStrategies();
  } catch (e) {
    status.innerHTML = `<span class="text-red-500">失败: ${e.message}</span>`;
  } finally {
    btn.disabled = false; saveBtn.disabled = false;
    btnText.textContent = '✨ 生成到下面表单';
  }
};

window.addRule = function(side) {
  const rules = side === 'buy' ? builderBuyRules : builderSellRules;
  rules.push({ indicator: 'MA', op: 'cross_up', params: {}, value: null });
  renderRules(side);
};

window.removeRule = function(side, idx) {
  const rules = side === 'buy' ? builderBuyRules : builderSellRules;
  rules.splice(idx, 1);
  renderRules(side);
};

window.changeRuleIndicator = function(side, idx, ind) {
  const rules = side === 'buy' ? builderBuyRules : builderSellRules;
  rules[idx].indicator = ind;
  const indDef = indicators.find(i => i.key === ind);
  if (indDef) {
    rules[idx].op = indDef.ops[0].name;
    rules[idx].params = {};
    indDef.params.forEach(p => { rules[idx].params[p.name] = p.default; });
    const opDef = indDef.ops[0];
    if (opDef.value_type === 'number') rules[idx].value = opDef.value_default;
    else rules[idx].value = null;
  }
  renderRules(side);
};

window.changeRuleOp = function(side, idx, op) {
  const rules = side === 'buy' ? builderBuyRules : builderSellRules;
  rules[idx].op = op;
  const indDef = indicators.find(i => i.key === rules[idx].indicator);
  const opDef = indDef?.ops.find(o => o.name === op);
  if (opDef && opDef.value_type === 'number') {
    rules[idx].value = opDef.value_default;
  } else {
    rules[idx].value = null;
  }
  renderRules(side);
};

window.changeRuleValue = function(side, idx, value) {
  const rules = side === 'buy' ? builderBuyRules : builderSellRules;
  rules[idx].value = parseFloat(value);
};

window.changeRuleParam = function(side, idx, paramName, value) {
  const rules = side === 'buy' ? builderBuyRules : builderSellRules;
  rules[idx].params[paramName] = parseFloat(value);
};

function renderRules(side) {
  const rules = side === 'buy' ? builderBuyRules : builderSellRules;
  const container = document.getElementById(`${side}-rules`);
  container.innerHTML = rules.map((r, idx) => {
    const indDef = indicators.find(i => i.key === r.indicator);
    const opDef = indDef?.ops.find(o => o.name === r.op);
    const paramInputs = (indDef?.params || []).map(p => `
      <input type="number" class="field text-xs w-16 py-1" value="${r.params[p.name] ?? p.default}"
        onchange="changeRuleParam('${side}',${idx},'${p.name}',this.value)"
        title="${p.label}">
    `).join('');
    const valueInput = opDef?.value_type === 'number' ? `
      <input type="number" class="field text-xs w-16 py-1" value="${r.value ?? opDef.value_default}"
        step="0.1" onchange="changeRuleValue('${side}',${idx},this.value)">
    ` : '';
    return `
      <div class="flex items-center gap-2 p-2 bg-slate-50 rounded">
        <select class="field text-xs py-1 w-32" onchange="changeRuleIndicator('${side}',${idx},this.value)">
          ${indicators.map(i => `<option value="${i.key}" ${i.key === r.indicator ? 'selected' : ''}>${i.label}</option>`).join('')}
        </select>
        ${paramInputs}
        <select class="field text-xs py-1 flex-1" onchange="changeRuleOp('${side}',${idx},this.value)">
          ${(indDef?.ops || []).map(o => `<option value="${o.name}" ${o.name === r.op ? 'selected' : ''}>${o.label}</option>`).join('')}
        </select>
        ${valueInput}
        <button onclick="removeRule('${side}',${idx})" class="text-red-500 text-xs">✕</button>
      </div>
    `;
  }).join('') || '<div class="text-xs text-slate-400">还没有规则，点下面的按钮添加</div>';
}

window.saveBuilder = async function() {
  const id = document.getElementById('builder-id').value.trim();
  const name = document.getElementById('builder-name').value.trim();
  if (!id || !name) return alert('请填写策略 ID 和名称');
  if (!/^[a-zA-Z0-9_]+$/.test(id)) return alert('策略 ID 只能包含字母、数字、下划线');
  const buyLogic = document.querySelector('input[name="buy-logic"]:checked').value;
  const sellLogic = document.querySelector('input[name="sell-logic"]:checked').value;
  const btn = document.getElementById('save-builder-btn');
  const status = document.getElementById('builder-status');
  btn.disabled = true; status.textContent = '保存中...';
  try {
    const r = await API('/strategies/builder', {
      method: 'POST', body: JSON.stringify({
        id, name, description: `买入: ${buyLogic} of ${builderBuyRules.length} 规则`,
        buy: { logic: buyLogic, rules: builderBuyRules },
        sell: { logic: sellLogic, rules: builderSellRules },
      }),
    });
    status.innerHTML = `<span class="text-emerald-600">✓ 已保存为 ${r.id}，可以在回测中选择</span>`;
    loadPresetStrategies();
  } catch (e) {
    status.innerHTML = `<span class="text-red-500">失败: ${e.message}</span>`;
  } finally { btn.disabled = false; }
};

// Python 编辑器
async function loadPythonList() {
  try {
    const r = await API('/strategies/python/list');
    const list = document.getElementById('py-list');
    list.innerHTML = r.files.length ? r.files.map(f => `
      <li><a href="#" onclick="loadPythonFile('${f.filename}');return false" class="text-blue-500 hover:underline">${f.filename}</a></li>
    `).join('') : '<li class="text-slate-400 text-xs">暂无</li>';
  } catch (e) {}
}

window.loadPythonFile = async function(filename) {
  try {
    const r = await API(`/strategies/python/${filename}`);
    document.getElementById('py-filename').value = filename;
    document.getElementById('py-source').value = r.source;
  } catch (e) { alert('加载失败: ' + e.message); }
};

window.newPythonFile = async function() {
  try {
    const r = await API('/strategies/python/template');
    document.getElementById('py-filename').value = 'my_strategy.py';
    document.getElementById('py-source').value = r.template;
    document.getElementById('py-status').textContent = '';
  } catch (e) { alert('加载模板失败: ' + e.message); }
};

window.savePython = async function() {
  const filename = document.getElementById('py-filename').value.trim();
  const source = document.getElementById('py-source').value;
  if (!filename) return alert('请填文件名');
  const status = document.getElementById('py-status');
  status.textContent = '保存中...';
  try {
    const r = await API('/strategies/python', { method: 'POST', body: JSON.stringify({ filename, source }) });
    status.innerHTML = `<span class="text-emerald-600">✓ 已保存${r.strategy_id ? '并注册为 ' + r.strategy_id : ''}</span>`;
    loadPythonList();
    loadPresetStrategies();
  } catch (e) {
    status.innerHTML = `<span class="text-red-500">失败: ${e.message}</span>`;
  }
};

window.deletePython = async function() {
  const filename = document.getElementById('py-filename').value.trim();
  if (!filename) return;
  if (!confirm('确定删除 ' + filename + ' ？')) return;
  try {
    await API(`/strategies/python/${filename}`, { method: 'DELETE' });
    document.getElementById('py-filename').value = '';
    document.getElementById('py-source').value = '';
    loadPythonList();
    loadPresetStrategies();
  } catch (e) { alert('失败: ' + e.message); }
};

