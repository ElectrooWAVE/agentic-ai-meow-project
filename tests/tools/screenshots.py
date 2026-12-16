"""Capture screenshots of every Meow Meow ribbon page at 1366x768 and 1920x1080."""

from __future__ import annotations

import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent.parent
OUT_DIR = ROOT / "docs" / "screenshots"
PORT = 8511
BASE_URL = f"http://127.0.0.1:{PORT}"

NAV_PAGES = [
    "Projects",
    "Overview",
    "Data Ingestion",
    "Entity Resolution",
    "Graph Explorer",
    "Intelligence",
    "AI Investigator",
    "Administration",
]


def _wait_ready(timeout_s: int = 30) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            if urllib.request.urlopen(f"{BASE_URL}/_stcore/health", timeout=2).read().decode() == "ok":
                return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError(f"Streamlit server did not become ready at {BASE_URL}")


def _slug(name: str) -> str:
    return name.lower().replace(" ", "_")


def _capture_viewport(browser, width: int, height: int) -> None:
    tag = f"{width}x{height}"
    ctx = browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.goto(BASE_URL, wait_until="networkidle")
    page.wait_for_timeout(1500)

    # 1. Projects landing page
    page.screenshot(path=str(OUT_DIR / f"01_projects_{tag}.png"), full_page=True)

    # Ensure a project + investigation are open so all ribbon pages are enabled.
    open_btn = page.get_by_role("button", name="Open").first
    if open_btn.count() == 0:
        page.get_by_role("button", name="Create new project").click()
        page.wait_for_timeout(1200)
        open_btn = page.get_by_role("button", name="Open").first

    open_btn.click()
    page.wait_for_timeout(1200)

    # Ensure at least one investigation exists and is open.
    inv_open = page.get_by_role("button", name="Open").first
    if inv_open.count() == 0:
        page.get_by_role("button", name="Create new investigation").click()
        page.wait_for_timeout(1200)
        inv_open = page.get_by_role("button", name="Open").first

    # Capture Projects > Investigations detail view too
    page.screenshot(path=str(OUT_DIR / f"01b_investigations_{tag}.png"), full_page=True)

    for idx, nav in enumerate(NAV_PAGES[1:], start=2):
        btn = page.locator(".st-key-mm_ribbon").get_by_role("button", name=nav)
        btn.click()
        page.wait_for_timeout(1000)
        page.screenshot(path=str(OUT_DIR / f"{idx:02d}_{_slug(nav)}_{tag}.png"), full_page=True)

    ctx.close()


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        [
            str(ROOT / ".venv" / "Scripts" / "streamlit.exe"),
            "run",
            str(ROOT / "app.py"),
            "--server.headless",
            "true",
            "--server.port",
            str(PORT),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        _wait_ready()
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                _capture_viewport(browser, 1366, 768)
                _capture_viewport(browser, 1920, 1080)
            finally:
                browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    print(f"Saved screenshots to {OUT_DIR}")


if __name__ == "__main__":
    main()
