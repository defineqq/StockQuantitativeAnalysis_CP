// settings.js — 设置页：读写 .env 与策略参数
// 由 app.js 拆分而来；经典脚本共享全局作用域，按 index.html 中的顺序加载。
'use strict';

// -------- 设置 --------
async function loadSettings() {
  try {
    const r = await API('/settings');
    document.querySelectorAll('[data-env]').forEach(input => {
      const key = input.dataset.env;
      const item = r.env[key];
      if (!item) return;
      if (item.masked) {
        input.placeholder = item.value ? `已配置：${item.value}` : '未配置';
        input.value = '';
      } else {
        input.value = item.value || '';
      }
    });
    const s = r.strategy?.swing_v1 || {};
    document.querySelectorAll('[data-strategy]').forEach(input => {
      const key = input.dataset.strategy;
      if (key === 'position_size_pct') {
        // position_size 应该是 0-1 的比例。如果错存成 > 1（曾经的 bug），做个夹持
        const raw = s.position_size !== undefined ? s.position_size : 0.18;
        const clamped = raw > 1 ? 0.18 : raw;  // > 1 视为脏数据，恢复默认
        input.value = (clamped * 100).toFixed(0);
      } else if (key === 'stop_loss_pct' || key === 'take_profit_pct') {
        const raw = s[key] !== undefined ? s[key] : (key === 'stop_loss_pct' ? 0.05 : 0.15);
        const clamped = raw > 1 ? raw / 100 : raw;  // 兜底：> 1 说明存的是百分比
        input.value = (clamped * 100).toFixed(1);
      } else {
        input.value = s[key] !== undefined ? s[key] : '';
      }
    });
  } catch (e) {
    document.getElementById('settings-status').innerHTML = `<span class="text-red-500">加载失败: ${e.message}</span>`;
  }
}
window.loadSettings = loadSettings;

async function saveSettings() {
  const btn = document.getElementById('save-settings-btn');
  const status = document.getElementById('settings-status');
  btn.disabled = true;
  status.textContent = '保存中...';
  try {
    const env = {};
    document.querySelectorAll('[data-env]').forEach(input => {
      env[input.dataset.env] = input.value;
    });
    const strategy = { swing_v1: {} };
    document.querySelectorAll('[data-strategy]').forEach(input => {
      const key = input.dataset.strategy;
      let v = parseFloat(input.value);
      if (isNaN(v)) return;
      if (key === 'position_size_pct') {
        strategy.swing_v1.position_size = v / 100;
      } else if (key === 'stop_loss_pct' || key === 'take_profit_pct') {
        strategy.swing_v1[key] = v / 100;
      } else {
        strategy.swing_v1[key] = v;
      }
    });
    // 保留默认 weights（不通过 UI 改）
    strategy.swing_v1.weights = { technical: 0.35, fundamental: 0.20, sentiment: 0.20, moneyflow: 0.25 };

    await API('/settings', { method: 'POST', body: JSON.stringify({ env, strategy }) });
    status.innerHTML = '<span class="text-emerald-600">✓ 保存成功</span>';
    refreshStatus();
    setTimeout(loadSettings, 500);
  } catch (e) {
    status.innerHTML = `<span class="text-red-500">失败: ${e.message}</span>`;
  } finally {
    btn.disabled = false;
  }
}
window.saveSettings = saveSettings;

async function testNotify() {
  const status = document.getElementById('settings-status');
  status.textContent = '发送中...';
  try {
    const r = await API('/notify/test', {
      method: 'POST',
      body: JSON.stringify({ title: 'StockQuantitativeAnalysis_CP 测试', text: '如收到此消息说明配置成功' })
    });
    status.innerHTML = '结果：' + r.summary;
  } catch (e) {
    status.innerHTML = `<span class="text-red-500">失败: ${e.message}</span>`;
  }
}
window.testNotify = testNotify;

