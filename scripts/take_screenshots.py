"""
自动截图：启动 Web 控制台 → 用浏览器逐个页面截图 → 写到 docs/screenshots/

用法：
    python scripts/take_screenshots.py                        # 截基础页面
    python scripts/take_screenshots.py --cs-backtest 2024-01-01 2025-06-30   # 另外跑一次因子选股回测并截结果

依赖：pip install playwright（使用本机 Edge/Chrome，无需 playwright install）
"""

from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "screenshots"


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _wait_http(url: str, timeout: float = 60):
    import urllib.request
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            urllib.request.urlopen(url, timeout=2)
            return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError(f"服务没有在 {timeout}s 内启动: {url}")


def _launch(p):
    for channel in ("msedge", "chrome", None):
        try:
            return p.chromium.launch(channel=channel) if channel else p.chromium.launch()
        except Exception:
            continue
    raise RuntimeError("找不到可用的 Chromium 内核浏览器（Edge / Chrome）")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cs-backtest", nargs=2, metavar=("START", "END"))
    ap.add_argument("--port", type=int, default=0)
    args = ap.parse_args()

    from playwright.sync_api import sync_playwright

    OUT.mkdir(parents=True, exist_ok=True)
    port = args.port or _free_port()
    env = {**os.environ, "WEB_PORT": str(port), "WEB_HOST": "127.0.0.1"}
    server = subprocess.Popen([sys.executable, "-m", "web.server"], cwd=ROOT, env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        _wait_http(base + "/healthz")
        with sync_playwright() as p:
            browser = _launch(p)
            page = browser.new_page(viewport={"width": 1366, "height": 900}, device_scale_factor=1)

            def tab(name: str):
                page.click(f'[data-tab="{name}"]')
                page.wait_for_timeout(800)

            def shot(fname: str, full=True):
                page.screenshot(path=str(OUT / fname), full_page=full, type="jpeg", quality=82)
                print("saved", fname, flush=True)

            page.goto(base + "/")
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(1500)
            shot("01-screen.jpg", full=False)

            tab("strategies")
            page.wait_for_selector("#preset-strategy-list >> text=小市值 AI 因子选股", timeout=15000)
            shot("03-strategies-lab.jpg", full=False)

            tab("portfolio")
            shot("04-ai-agent.jpg", full=False)

            tab("settings")
            shot("05-settings.jpg", full=False)

            tab("backtest")
            page.click('.bt-type[data-type="cross_section"]')
            page.wait_for_timeout(1500)
            shot("06-cross-section-setup.jpg", full=False)

            if args.cs_backtest:
                start, end = args.cs_backtest
                page.fill("#bt-start", start)
                page.fill("#bt-end", end)
                page.click("#bt-btn")
                print("回测中 …", flush=True)
                page.wait_for_selector("#bt-result:not(.hidden)", timeout=30 * 60 * 1000)
                page.wait_for_timeout(1500)
                page.eval_on_selector("#bt-rebalances details", "el => el.open = true")
                page.locator("#bt-result").scroll_into_view_if_needed()
                page.wait_for_timeout(500)
                el = page.locator("#tab-backtest .card").first
                el.screenshot(path=str(OUT / "07-cross-section-result.jpg"), type="jpeg", quality=82)
                print("saved 07-cross-section-result.jpg", flush=True)
                print("METRICS", page.inner_text("#bt-meta").replace("\n", " "), "|",
                      page.inner_text("#bt-metrics").replace("\n", " "), flush=True)
            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except Exception:
            server.kill()


if __name__ == "__main__":
    main()
