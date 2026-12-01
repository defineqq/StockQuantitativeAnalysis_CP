# StockQuantitativeAnalysis_CP

> **A 股 AI 量化分析与自动化交易平台**
> 用 AI + 规则打分给股票综合评分、生成每日选股报告、跑模拟盘、做历史回测，并支持可选的 QMT 实盘对接。
> **当前阶段：模拟盘为默认主线；实盘（QMT / miniQMT）为可选的进阶模式，需自行配置券商与 SDK。**

<p align="center">
  <img alt="python" src="https://img.shields.io/badge/python-3.9-blue">
  <img alt="license" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="stage" src="https://img.shields.io/badge/stage-paper%20%2B%20opt--in%20live-orange">
  <img alt="tests" src="https://img.shields.io/badge/tests-206%20passing-brightgreen">
</p>

## 界面预览

按「数据 → 策略 → 回测 → 交易」组织，策略是贯穿全流程的主体。

**🧭 决策台** —— 每日四维打分策略今天的选股结果（技术 / 基本 / 情绪 / 资金加权）

![决策台](docs/screenshots/01-dashboard.jpg)

**🎯 个股分析** —— 单只股票的完整打分过程与结论

![个股分析](docs/screenshots/02-stock-detail.jpg)

**🧩 策略库** —— 预置策略、条件构建器、Python 自定义、横截面因子模型统一管理

![策略库](docs/screenshots/03-strategy-library.jpg)

**🧪 回测 · 选择策略 + 参数**（因子选股：数据同步状态、持股数、市值方向、价格笼子、指数均线择时）

![回测设置](docs/screenshots/04-backtest-setup.jpg)

**🧪 回测结果**（净值 vs 中证500、累计/年化/回撤/夏普、成交明细、每周调仓明细）

![回测结果](docs/screenshots/05-backtest-result.jpg)

**💼 交易** —— 模拟盘 / 实盘账户、持仓、实时引擎

![交易](docs/screenshots/06-trading.jpg)

**🗄️ 数据中心** —— 全市场面板数据（日线 + 财报 + 宽表）状态与同步，内置脚本中心

![数据中心](docs/screenshots/07-data-center.jpg)

**📚 指南**

![指南](docs/screenshots/08-guide.jpg)

**⚙️ 系统设置**

![系统设置](docs/screenshots/09-settings.jpg)

---

## 项目概述

这是一个把"分析师看盘"这件事**自动化 + AI 化**的平台。每天可以：

1. **拉数据** — 行情、财报、资金流、公告、龙虎榜（AkShare 免费源，多源自动回退）
2. **打分** — 从技术面/基本面/资金面/情绪面四个维度给股票 0–100 综合评分，并展示每一项的权重、子项得分和完整计算过程
3. **AI 分析** — LLM（Claude/DeepSeek/OpenAI）读公告和新闻，输出情绪评分和利好利空要点
4. **选股** — 从沪深 300 / 中证 500 / 中证 1000 / **全 A**（可按交易所 · 股价 · 市值 · 是否 ST 过滤）挑综合评分最高的 N 只
5. **模拟交易** — 假想账户跑波段策略，含止损止盈、手续费、滑点；账户分「模拟 / 实盘」两类，共用同一套底层
6. **回测** — 历史数据验证策略，输出年化/夏普/最大回撤；任务化后台跑、可停止、有历史
7. **实时引擎** — 每个账户一条独立后台线程，交易时段内按最新快照撮合，服务重启自动恢复；**可选**走 QMT 实盘
8. **策略实验室** — 27 个技术指标条件构建器 + Python 代码编辑器 + **AI 自然语言生成策略**
9. **因子选股（全 A 横截面）** — 移植聚宽社区「小市值 AI 因子选股」：17 个因子本地实现、财报按公告日对齐、周频调仓，可回测也可接实时引擎
10. **AI 自主研究员** — 一句话交给 AI，它自己列策略/跑回测/换参数直到达成目标，全程可看 Markdown 复盘
11. **推送** — 每天把结果推到飞书/钉钉/企微/邮件
12. **浏览器面板** — FastAPI + 前端单页应用，长任务刷新页面不丢

---

## 核心功能

### 🎯 四维度评分（0–100）

对每只股票从四个独立维度打分，再按权重加权：

| 维度 | 默认权重 | 子项 |
|---|---:|---|
| 技术面 | 35% | 均线多头 · 20 日动量 · RSI 健康区 · 量能放量 · 波动率适中 |
| 基本面 | 20% | 估值 3 年分位 · ROE · 营收增长 |
| 资金面 | 25% | 北向增持 · 主力净流入天数 · 换手率 |
| 情绪面 | 20% | LLM 读公告输出评分 + 利好利空 + 风险点 |

个股分析页会把**权重来源、每项子得分、加权贡献和最终算式**逐条列出来，而不是只给一个分数。

### 📰 每日选股报告

一键生成 Markdown 格式的日报：大盘情绪（热点/承压板块）+ Top N 个股（四维明细）。

### 💼 假想账户 + 模拟撮合

- 完整账户系统：现金、持仓、成交历史、每日快照
- 覆盖 A 股真实成本：万分之三佣金、千分之一印花税、过户费、滑点
- 内置风控：止损 5% / 止盈 15% 减半 / 最长持有 10 天

### 📈 历史回测

对策略做时间跨度回测，输出：
- 累计收益、年化收益、最大回撤、夏普比率、波动率
- Markdown 报告 + CSV 数据 + PNG 净值曲线
- **涨停日不允许买入、跌停日不允许卖出**，硬约束在引擎层，避免回测出现真实市场做不到的成交

### 🧮 因子选股：小市值 AI 因子（全 A 横截面，移植自聚宽）

把聚宽社区的 [小市值 AI 因子选股](https://www.joinquant.com/post/40407) 完整移植进来，不依赖聚宽平台：

| 环节 | 实现 |
|---|---|
| 股票池 | 全 A（含已退市股，避免幸存者偏差），剔除上市不满 375 天、科创板/北交所、ST |
| 打分 | 5 组线性因子模型（原版回归系数），每组取前 10% → EPS > 0 → 按流通市值排序 |
| 过滤 | 停牌 / 开盘涨停 / 开盘跌停 / **动态价格笼子**（最小市值 500 只的价格分 10 档，取最稀疏的连续两档） |
| 调仓 | 每周第一个交易日开盘；昨日涨停的持仓不卖、涨停打开再卖；**每年 4 月空仓** |
| 成本 | 万三佣金（最低 5 元）+ 千一印花税，无滑点（与原版一致） |

**17 个聚宽因子全部本地实现**（`strategies/factors.py`）：
- 价量 7 个：`ARBR` `Price1Y` `VOL120` `DAVOL20` `TVSTD6` `sharpe_ratio_120` `price_no_fq`
- 财报 10 个：`SGAI` `net_profit_to_total_operate_revenue_ttm` `retained_profit_per_share` `total_profit_to_cost_ratio` `inventory_turnover_rate` `debt_to_assets` `operating_cost_to_operating_revenue_ratio` `sales_growth` `cashflow_per_share_ttm` `non_operating_net_profit_ttm`

**防未来函数**：财报只用 `公告日 ≤ T−1` 的那一版（等价聚宽 `avoid_future_data`）；价格用不复权价 + `close/preclose` 链式复权，不依赖未来的复权因子；选股只用 T−1 收盘前的数据，T 日开盘价成交。

**修复了原版一个 bug**：原代码里「沪深300 vs 中证2000 比强弱决定选大/小市值」写在 `return` 之后，永远不执行，实际一直选小市值。这里保留原版行为作为默认（`size_direction=small`，方便和聚宽对比），选 `auto` 即为原作者本意。

**数据**：全市场日线来自 baostock（免注册、无限流、含退市股），财报来自东方财富数据中心按报告期批量接口（一次请求拿全市场，带公告日）。首次同步约 20–30 分钟，之后每天增量 1–2 分钟：

```bash
python scripts/sync_panel_data.py --start 2023-01-01   # 或在 Web「策略回测 → 因子选股」里点「同步数据」
```

**实盘**：策略也出现在「我的账户 → 实时引擎」的策略下拉里，每周第一次 tick 用本地面板数据选股并下调仓单，14:00 后处理涨停打开卖出。依赖每天收盘后同步一次数据；数据超过 7 天未更新会自动跳过调仓。

**与聚宽结果的差异**：聚宽部分因子有未公开的口径处理，本地按聚宽因子文档定义实现；日内时点用日线近似（9:30 → 开盘价，14:00 涨停检查 → 收盘价）。所以回测曲线接近但不会和聚宽完全一致。

<!-- CS_BACKTEST_RESULT -->

### ⚡ 实时引擎（模拟 / 实盘）

- 每个账户一条独立 `LiveRunner` 线程，默认 15 秒一个 tick
- 仅在交易日 9:30–11:30 / 13:00–15:00 运行，非交易时段不发请求
- 引擎状态落盘到 `logs/live_runner/{account}.json`，**服务重启自动拉起**
- 支持热更新：不停引擎，直接切换策略 / 股票池 / tick 间隔
- **实盘模式**：账户 `kind=live` 时强制走 QMT（miniQMT），需自行安装 `xtquant` SDK 并配置券商资金账号；模拟账户永远不会误发实盘单

### 🔔 多通道通知

飞书 / 钉钉 / 企业微信 群机器人 + SMTP 邮件。未配置的渠道静默跳过，配一个就能用。

### 🌐 浏览器控制台

FastAPI + 前端单页应用（54 个 API 路由），在浏览器点几下就能：评分、跑回测、看账户、管引擎、浏览 Qbot 全部策略源码和文档。

- **数据接口情况面板**：每 60 秒自动刷新，实时看每个数据源当前用哪一路（东财/新浪/腾讯）+ 备选可用性
- **长任务全部持久化**：回测、AI 研究员的任务写到 `logs/agent_tasks/*.json`；刷新页面自动接回未完成任务；每个任务都能"停止"
- **静态资源禁缓存**：改完前端刷新即最新，无需清浏览器缓存

### 🎛️ 策略实验室

三种方式创建策略：

- **预置策略库** — 移动均线、MACD、KDJ、布林带、动量突破、双推力、海龟等 10 个内置
- **条件构建器** — **27 个技术指标**（MA/EMA/MACD/RSI/KDJ/BOLL/CCI/W%R/OBV/ADX/ATR/成交量/成交额/换手率/涨跌幅/连板/跳空/涨跌停/相对价格/均线斜率/站上均线/市值/筹码集中度…）+ 金叉/死叉/上穿/下穿/大于/小于等操作
- **Python 代码编辑器** — 直接写 pandas 代码定义策略
- 🤖 **AI 自然语言 → 策略**：一句话"5 日线金叉 20 日线且放量 2 倍就买"，AI 自动生成合法规则填到条件构建器表单

### 🤖 AI 自主研究员

在「我的账户」页给 AI 一个目标（例如"回测半年帮我找一个累计收益超 30% 的策略"），AI 会自己：

- 列策略 → 跑回测 → 看指标 → 换 preset/换股票池/换参数/新建策略 → 循环直到达成目标或用完预算
- 每一步的 💭 思考 / ⚙️ 执行 / 📊 结果 都实时显示，每 1.5 秒刷新
- **同步生成 Markdown 复盘报告**：`logs/agent_tasks/{task_id}.md`，任务运行中或结束后都可打开看
- 一键 ⏹ 停止；刷新页面自动接回正在跑的任务

---

## 快速开始

### 安装

```bash
git clone https://github.com/defineqq/StockQuantitativeAnalysis_CP.git
cd StockQuantitativeAnalysis_CP

# Python 3.9（Qbot 硬约束）
python3.9 -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate

pip install -r vendor/Qbot/requirements.txt
pip install -r requirements.txt

cp .env.example .env
# 打开 .env 填 LLM key（可选，不填自动 stub）和通知 webhook（可选）
```

**依赖装不上？** `TA-Lib`/`wxPython` 可跳过（本项目不用）；国内 PyPI 慢用清华源 `-i https://pypi.tuna.tsinghua.edu.cn/simple`。

### 用法一：Web 控制台（推荐）

```bash
python examples/run_web.py
```

打开浏览器 http://127.0.0.1:8000 — 7 个功能面板都能点开跑。API 文档：http://127.0.0.1:8000/docs

### 用法二：命令行

```bash
# 1) 最小验证：拉数据 + 跑一个 Qbot 内置策略回测
python examples/hello_qbot.py

# 2) 从沪深300 选综合分 Top N
python examples/rank_hs300.py --limit 30 --top 10

# 3) 生成今日选股 Markdown 报告
python examples/daily_report_demo.py --symbols 600519 000858 300750

# 4) 跑一次假想撮合
python examples/paper_trade_demo.py --limit 30

# 5) 跑一段历史回测
python examples/backtest_swing_v1.py --start 2024-06-01 --end 2024-12-31 --limit 30
```

### 用法三：每日一键（含通知 + 自动同步 GitHub）

```bash
./scripts/daily.sh
# 建议 crontab：每交易日 15:30 后跑一次
# 30 15 * * 1-5 cd /path/to/StockQuantitativeAnalysis_CP && ./scripts/daily.sh
```

---

## 配置

### `.env`（可选，全部字段留空也能跑）

```bash
# LLM（任填一个启用，不填自动 stub）
ANTHROPIC_API_KEY=       # 或 DEEPSEEK / OPENAI
LLM_PROVIDER=deepseek    # 手动指定优先级

# 通知（任填一个启用）
FEISHU_WEBHOOK=
DINGTALK_WEBHOOK=
WECHAT_WEBHOOK=
SMTP_HOST=               # 邮件需要 HOST+USER+PASS+TO 全填
SMTP_USER=
SMTP_PASS=
SMTP_TO=
```

### `configs/strategy.yaml`（策略参数）

```yaml
swing_v1:
  weights:
    technical: 0.35
    fundamental: 0.20
    sentiment: 0.20
    moneyflow: 0.25
  max_positions: 5
  position_size: 0.18       # 单只最大 18%
  stop_loss_pct: 0.05       # 5% 止损
  take_profit_pct: 0.15     # 15% 止盈
  max_hold_days: 10
```

### `configs/stock_pool.yaml`（股票池）

```yaml
use: index                  # index=用成分股 / custom=自定义
index: "000300"             # 沪深300 / 000905 中证500 / 000852 中证1000
```

### QMT 实盘（可选）

1. 安装券商提供的 miniQMT 客户端并登录
2. 安装 `xtquant` SDK（券商或迅投提供的 Python 包）
3. 在 Web 面板新建「实盘账户」，填入资金账号和 `userdata_mini` 路径

模拟账户不受影响；只有 `kind=live` 的账户才会走 QMT 通道。

---

## 前端结构

前端是一个**无需构建**的单页应用，全部靠原生浏览器能力加载：

```
web/static/
├── index.html           # 外壳：<head>、导航、<main>、脚本加载顺序
├── partials/            # 每个 tab 的 HTML 片段，由 server.py 按 @include 拼装
│   ├── home.html        #   智能选股
│   ├── detail.html      #   个股分析
│   ├── portfolio.html   #   我的账户（含实时引擎、AI 研究员、手动下单）
│   ├── strategies.html  #   策略实验室
│   ├── backtest.html    #   策略回测
│   ├── learn.html       #   使用指南
│   ├── settings.html    #   设置
│   └── modals.html      #   全局弹窗（权重 / 风格说明）
├── css/app.css          # 全站样式
└── js/                  # 按功能拆分的经典脚本，按 index.html 里的顺序加载
    ├── core.js          #   API 封装、Tab 切换、状态/数据源健康
    ├── home.js          #   选股与权重
    ├── detail.js        #   个股分析
    ├── portfolio.js     #   账户
    ├── agent.js         #   AI 研究员
    ├── backtest.js      #   回测任务
    ├── settings.js      #   设置
    ├── strategies.js    #   策略实验室
    ├── backtest-setup.js#   回测策略选择 + 默认日期
    └── live.js          #   实时引擎 / 实盘
```

约定：

- `index.html` 里的 `<!-- @include partials/xxx.html -->` 由 `web/server.py` 在响应时展开（零依赖，最多 5 层嵌套）
- `js/*.js` 是**经典脚本**（不是 ES module），共享全局作用域，所以 HTML 里的 `onclick="foo()"` 可以直接调用；新增文件时务必在 `index.html` 里按依赖顺序追加 `<script>`
- 静态资源响应带 `no-cache`，改完刷新即可

后续若想上组件化框架（Vue/React + Vite），这套目录可以平滑迁移：把 `partials/` 变成组件、`js/` 变成模块，后端只需继续提供 `/api`。

---

## LLM 推荐

不必用最贵的：

| 服务商 | 价格 | 效果 | 备注 |
|---|---|---|---|
| **DeepSeek** ⭐ 推荐 | 便宜（$0.14/百万 in） | 中文金融文本够用 | 个人用户首选 |
| Claude | 贵 | 效果最好 | 复杂公告分析场景 |
| OpenAI | 中等 | 稳定 | — |

无 key 时自动 stub，返回中性 50 分，其他维度正常打分。

---

## 项目进展

| # | 里程碑 | 状态 |
|---|---|:---:|
| M0 | 初始化 + Qbot 底座 | ✅ |
| M1 | 数据层（AkShare + parquet 缓存） | ✅ |
| M1.5 | 三维评分器（技术/基本/资金） | ✅ |
| M2 | LLM 情绪分析层 | ✅ |
| M3 | 本地模拟撮合 + 假想账户 | ✅ |
| M3.5 | swing_v1 波段策略 | ✅ |
| M4 | 历史回测引擎 + 报告 | ✅ |
| M5 | 通知推送 + 一键调度 | ✅ |
| M6 | Web 控制台 | ✅ |
| M6.5 | 数据接口面板 + snapshot 多源回退 + 缓存穿透 | ✅ |
| M7 | Web UI 重构 + 数据源自动回退 | ✅ |
| M7.5 | 打分机制优化 + 策略明确化 | ✅ |
| M8 | 策略系统（预置库 + 条件构建器 + Python 编辑器） | ✅ |
| M8.5 | 个股分析显示权重占比+计算过程；全 A 股筛选；指标扩充到 27 个 | ✅ |
| M8.7 | AI 版条件构建器（自然语言 → 策略 JSON） | ✅ |
| M8.9 | AI 自主研究员（agent loop + Markdown 复盘 + 可停 + 刷新恢复） | ✅ |
| M9 | 实时引擎（每账户一线程 + 重启恢复 + 热更新） | ✅ |
| M9.5 | 账户区分模拟/实盘 + QMT 券商对接（国金 / 华泰 / 东财等） | ✅ |
| M9.7 | 全 A 横截面因子选股（聚宽小市值 AI 因子移植 + 本地面板数据 + 周频回测/实盘） | ✅ |
| M10 | 日内高频（分钟级） | 🔜 |
| M11 | 多策略组合 + 强化学习 | 🔜 |

**测试**：`pytest` 覆盖 `data_layer / analysis / ai_analysis / backtest / paper_trade / strategies / execution / notify / web` 等模块，共 **21 个测试文件、206 个用例**，实测全部通过（Python 3.13 + pytest 9.2）。运行：

```bash
pytest -q
```

---

## 深入阅读

- 📐 **[README_TECH.md](./README_TECH.md)** — 技术架构、模块设计、扩展开发指南
- 📝 **[CHANGELOG.md](./CHANGELOG.md)** — 每个里程碑的关键决策和取舍
- 📜 **[NOTICE.md](./NOTICE.md)** — Qbot 源码来源与 MIT 协议说明

---

## 免责声明

- 本项目仅用于**个人学习与研究**，不构成投资建议
- 默认使用**模拟盘**；开启 QMT 实盘模式后，委托会真实发往券商，盈亏由使用者自行承担
- 股票市场有风险，任何策略回测的历史表现不代表未来收益
- 使用本项目造成的任何直接或间接损失，由使用者自行承担
- Qbot 源码副本按 MIT 协议使用（见 [NOTICE.md](./NOTICE.md)）

---

## License

MIT
