# -*- coding: utf-8 -*-
"""用 Playwright 截取系统界面截图，作为报告配图（evidence/）。"""
import os
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EV = os.path.join(ROOT, "evidence")
os.makedirs(EV, exist_ok=True)
BASE = "http://127.0.0.1:8000"


def ask(page, q, wait=7000):
    page.fill("#q", q)
    page.click("button.btn")
    page.wait_for_timeout(wait)


def scroll_to_last_question(page):
    """把会话滚动到最后一轮提问处，使“提问+回答”同屏，便于说明多轮上下文。"""
    page.evaluate("""() => {
      const log = document.getElementById('chatLog');
      const msgs = [...log.querySelectorAll('.msg')];
      let last = null;
      for (const m of msgs) { if (!m.classList.contains('ai')) last = m; }
      if (last) log.scrollTop = Math.max(last.offsetTop - log.offsetTop - 8, 0);
    }""")
    page.wait_for_timeout(300)


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1600, "height": 900}, device_scale_factor=1)
    page.goto(BASE, wait_until="networkidle", timeout=40000)
    page.wait_for_timeout(5000)
    page.screenshot(path=os.path.join(EV, "01_home.png"))
    print("saved 01_home.png")

    # 第一轮：剪纸
    ask(page, "剪纸类项目有哪些？", 9000)
    page.wait_for_timeout(1500)
    page.screenshot(path=os.path.join(EV, "02_qa_answer.png"))
    print("saved 02_qa_answer.png")

    # 证据链路 tab
    page.click('.tab[data-t="evidence"]')
    page.wait_for_timeout(800)
    page.screenshot(path=os.path.join(EV, "03_evidence.png"))
    print("saved 03_evidence.png")

    # 第二轮：多轮追问（展示会话内上下文 + 历史会话侧栏）
    page.click('.tab[data-t="graph"]')
    page.wait_for_timeout(400)
    ask(page, "这些项目分别属于哪个门类？", 9000)
    page.wait_for_timeout(1500)
    scroll_to_last_question(page)
    page.screenshot(path=os.path.join(EV, "04_multiturn.png"))
    print("saved 04_multiturn.png")

    # 路径分析（新会话）
    page.click("text=+ 新会话")
    page.wait_for_timeout(600)
    ask(page, "昆曲和京剧之间有什么关联路径？", 9000)
    page.wait_for_timeout(2000)
    page.screenshot(path=os.path.join(EV, "05_path_analysis.png"))
    print("saved 05_path_analysis.png")

    browser.close()
print("DONE")