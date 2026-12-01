"""
脚本中心
========

把项目自带的几个脚本包成网页按钮：白名单 + 参数校验 + 后台运行 + 日志回显。

安全边界：
- 只能运行 SCRIPTS 里登记过的脚本，不接受任意命令或路径
- 参数按声明校验（日期格式、整数范围、枚举值），拼接 argv 不做 shell 解析
- 用 subprocess.Popen(..., shell=False) 直接执行当前解释器，不经过 cmd

对外接口（web/api/routes.py 里挂成 /api/scripts*）：
    list_scripts()      可用脚本 + 参数定义
    start(id, args)     启动一次运行
    get(run_id, tail)   状态 + 日志尾部
    stop(run_id)        终止
    recent_runs(limit)  运行历史
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import uuid
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = ROOT / "logs" / "script_runs"
RUNS_DIR.mkdir(parents=True, exist_ok=True)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MAX_LINES = 3000

# 白名单：id -> 元信息 + 参数声明
#   type: select / date / int / text
#   flag: 对应脚本命令行参数；None 表示枚举值本身就是一个开关（如 --fund-only）
SCRIPTS: dict[str, dict[str, Any]] = {
    "sync_panel_data": {
        "name": "同步全市场面板数据",
        "desc": "baostock 日线（含退市股）+ 东财财报。首次约 20–30 分钟，之后每天增量 1–2 分钟。"
                "结束后会自动重建宽表。",
        "path": "scripts/sync_panel_data.py",
        "long_running": True,
        "args": [
            {"key": "mode", "label": "同步内容", "type": "select", "default": "full", "flag": None,
             "choices": [["full", "全部（财报 + 日线）"], ["fund_only", "只更新财报"],
                         ["daily_only", "只更新日线"], ["build_only", "只重建宽表"]]},
            {"key": "start", "label": "日线起始日", "type": "date", "default": "2023-01-01",
             "flag": "--start",
             "help": "长周期因子（Price1Y 等）需要比回测起点早约 1 年"},
            {"key": "end", "label": "日线结束日（留空=今天）", "type": "date", "default": "",
             "flag": "--end"},
            {"key": "workers", "label": "并发进程", "type": "int", "default": 6, "min": 1, "max": 16,
             "flag": "--workers"},
            {"key": "fund_start_year", "label": "财报起始年", "type": "int", "default": 2018,
             "min": 2000, "max": 2030, "flag": "--fund-start-year"},
        ],
    },
    "rank_all_strategies": {
        "name": "批量跑策略排名",
        "desc": "把一个股票池里的所有技术策略依次回测，按收益排序，结果写到 logs/rank_all.json。",
        "path": "scripts/rank_all_strategies.py",
        "long_running": True,
        "args": [
            {"key": "pool", "label": "股票池", "type": "select", "default": "000300", "flag": "--pool",
             "choices": [["000300", "沪深300"], ["000905", "中证500"], ["000852", "中证1000"]]},
            {"key": "limit", "label": "池大小", "type": "int", "default": 30, "min": 1, "max": 300,
             "flag": "--limit"},
            {"key": "start", "label": "开始日期", "type": "date", "default": "2024-01-01",
             "flag": "--start"},
            {"key": "end", "label": "结束日期", "type": "date", "default": "2024-12-31",
             "flag": "--end"},
            {"key": "workers", "label": "并发", "type": "int", "default": 1, "min": 1, "max": 8,
             "flag": "--workers"},
        ],
    },
    "take_screenshots": {
        "name": "重新生成界面截图",
        "desc": "用本机 Edge/Chrome 打开网页并截图到 docs/screenshots/（需要 playwright）。",
        "path": "scripts/take_screenshots.py",
        "args": [],
    },
}

_LOCK = threading.Lock()
_RUNS: dict[str, dict[str, Any]] = {}


# ---------------------------------------------------------------- 参数校验

def _coerce(meta: dict, raw: dict) -> list[str]:
    """把网页表单值按声明校验后拼成 argv；非法值抛 ValueError。"""
    argv: list[str] = []
    for spec in meta["args"]:
        key, typ = spec["key"], spec["type"]
        val = raw.get(key, spec.get("default"))
        if typ == "select":
            allowed = [c[0] for c in spec["choices"]]
            if val not in allowed:
                raise ValueError(f"{spec['label']} 必须是 {allowed} 之一")
            if spec.get("flag") is None:
                if val == "fund_only":
                    argv.append("--fund-only")
                elif val == "daily_only":
                    argv.append("--daily-only")
                elif val == "build_only":
                    argv.append("--build-only")
            else:
                argv += [spec["flag"], str(val)]
        elif typ == "date":
            if val in (None, ""):
                continue
            if not _DATE_RE.match(str(val)):
                raise ValueError(f"{spec['label']} 格式应为 YYYY-MM-DD")
            argv += [spec["flag"], str(val)]
        elif typ == "int":
            try:
                iv = int(val)
            except (TypeError, ValueError):
                raise ValueError(f"{spec['label']} 必须是整数") from None
            lo, hi = spec.get("min", -10**9), spec.get("max", 10**9)
            if not lo <= iv <= hi:
                raise ValueError(f"{spec['label']} 应在 {lo}~{hi} 之间")
            argv += [spec["flag"], str(iv)]
        else:  # text
            if val in (None, ""):
                continue
            s = str(val)
            if len(s) > 200 or "\n" in s or "\r" in s:
                raise ValueError(f"{spec['label']} 过长或含换行")
            argv += [spec["flag"], s]
    return argv


# ---------------------------------------------------------------- 运行管理

def _public(rec: dict) -> dict:
    return {k: v for k, v in rec.items() if not k.startswith("_")}


def _dump(run_id: str) -> None:
    rec = _RUNS.get(run_id)
    if rec is None:
        return
    try:
        (RUNS_DIR / f"{run_id}.json").write_text(
            json.dumps(_public(rec), ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def _pump(run_id: str, proc: subprocess.Popen) -> None:
    rec = _RUNS[run_id]
    logf = Path(rec["log_file"])
    try:
        with logf.open("w", encoding="utf-8", errors="replace") as f:
            assert proc.stdout is not None
            for line in proc.stdout:
                line = line.rstrip("\r\n")
                rec["_lines"].append(line)
                f.write(line + "\n")
                f.flush()
    except OSError:
        pass
    rc = proc.wait()
    rec["returncode"] = rc
    if rc == 0:
        rec["status"] = "done"
    elif rec.get("_stopped"):
        rec["status"] = "stopped"
    else:
        rec["status"] = "failed"
    rec["finished_at"] = datetime.now().isoformat(timespec="seconds")
    _dump(run_id)


def list_scripts() -> list[dict]:
    out = []
    for sid, m in SCRIPTS.items():
        running = any(r["script"] == sid and r["status"] == "running"
                      for r in _RUNS.values())
        out.append({"id": sid, "name": m["name"], "desc": m["desc"], "args": m["args"],
                    "long_running": bool(m.get("long_running")), "running": running})
    return out


def start(script_id: str, args: dict | None = None) -> dict:
    meta = SCRIPTS.get(script_id)
    if meta is None:
        raise ValueError(f"未知脚本：{script_id}")
    argv = _coerce(meta, args or {})
    with _LOCK:
        for r in _RUNS.values():
            if r["script"] == script_id and r["status"] == "running":
                return _public(r)          # 同一脚本只允许一个在跑
        run_id = uuid.uuid4().hex[:12]
        cmd = [sys.executable, str(ROOT / meta["path"]), *argv]
        _RUNS[run_id] = {
            "run_id": run_id, "script": script_id, "name": meta["name"],
            "args": args or {}, "cmd": cmd[1:], "status": "running",
            "started_at": datetime.now().isoformat(timespec="seconds"),
            "finished_at": None, "returncode": None,
            "log_file": str(RUNS_DIR / f"{run_id}.log"),
            "_lines": deque(maxlen=_MAX_LINES), "_proc": None, "_stopped": False,
        }
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    try:
        proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                errors="replace", env=env)
    except OSError as e:
        rec = _RUNS[run_id]
        rec.update(status="failed", returncode=-1,
                   finished_at=datetime.now().isoformat(timespec="seconds"))
        rec["_lines"].append(f"启动失败：{type(e).__name__}: {e}")
        _dump(run_id)
        return _public(rec)
    _RUNS[run_id]["_proc"] = proc
    threading.Thread(target=_pump, args=(run_id, proc), daemon=True).start()
    _dump(run_id)
    return _public(_RUNS[run_id])


def get(run_id: str, tail: int = 300) -> dict | None:
    rec = _RUNS.get(run_id)
    if rec is None:
        meta_path = RUNS_DIR / f"{run_id}.json"
        if not meta_path.exists():
            return None
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        logf = Path(data.get("log_file", ""))
        lines = (logf.read_text(encoding="utf-8", errors="replace").splitlines()
                 if logf.exists() else [])
        data["log"] = lines[-tail:]
        data["log_lines"] = len(lines)
        return data
    out = _public(rec)
    out["log"] = list(rec["_lines"])[-tail:]
    out["log_lines"] = len(rec["_lines"])
    return out


def stop(run_id: str) -> dict | None:
    rec = _RUNS.get(run_id)
    if rec is None:
        return get(run_id) if (RUNS_DIR / f"{run_id}.json").exists() else None
    proc = rec.get("_proc")
    if rec["status"] == "running" and proc is not None and proc.poll() is None:
        rec["_stopped"] = True
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
    return get(run_id)


def recent_runs(limit: int = 20) -> list[dict]:
    items = [_public(r) for r in _RUNS.values()]
    items.sort(key=lambda r: r.get("started_at") or "", reverse=True)
    return items[:limit]
