# -*- coding: utf-8 -*-
"""录制系统演示视频（Playwright 录制 → webm，再由 ffmpeg 转 mp4）。

用法：python scripts/record_demo.py
产物：evidence/raw/*.webm，随后由 scripts/record_demo.ps1 调用 ffmpeg 转码为 evidence/demo.mp4
"""
import os
import shutil
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EV = os.path.join(ROOT, "evidence")
RAW = os.path.join(EV, "raw")
shutil.rmtree(RAW, ignore_errors=True)
os.makedirs(RAW, exist_ok=True)
BASE = "http://127.0.0.1:8000"

CAPTION_JS = """(text) => {
  let box = document.getElementById('__demo_caption');
  if (!box) {
    box = document.createElement('div');
    box.id = '__demo_caption';
    box.style.cssText = 'position:fixed;left:24px;bottom:24px;z-index:99999;' +
      'background:rgba(139,30,45,.92);color:#fff;padding:10px 18px;border-radius:8px;' +
      'font-size:18px;letter-spacing:.5px;box-shadow:0 6px 18px rgba(0,0,0,.25);' +
      'font-family:"Microsoft YaHei",sans-serif;max-width:70vw;line-height:1.5';
    document.body.appendChild(box);
  }
  box.textContent = text;
}"""


def cap(page, text):
    page.evaluate(CAPTION_JS, text)


def ask(page, q, wait=2000):
    page.fill("#q", q)
    page.click("button.btn")
    page.wait_for_timeout(wait)
    # 等回答生成完毕（loading 消失），避免视频停在“正在检索”状态
    page.wait_for_function(
        "() => document.querySelectorAll('#chatLog .loading').length === 0", timeout=60000)
    page.wait_for_timeout(2500)


def scroll_answer_top(page):
    page.evaluate("""() => {
      const log = document.getElementById('chatLog');
      const last = document.querySelector('#chatLog .msg.ai:last-child');
      if (last) log.scrollTop = Math.max(last.offsetTop - log.offsetTop - 8, 0);
    }""")


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context(viewport={"width": 1440, "height": 810},
                              record_video_dir=RAW,
                              record_video_size={"width": 1440, "height": 810})
    page = ctx.new_page()
    page.goto(BASE, wait_until="networkidle", timeout=40000)
    page.wait_for_timeout(6000)
    cap(page, "① 系统首页：左侧对话工作台与会话侧栏，中部图谱可视化，右侧图谱 KPI")
    page.wait_for_timeout(5000)

    cap(page, "② 提问“昆曲属于哪个类别？”——实体识别 + TuGraph 检索 + 大模型生成")
    ask(page, "昆曲属于哪个类别？")
    scroll_answer_top(page)
    page.wait_for_timeout(4000)

    cap(page, "③ 证据链路：可查看本次实际执行的 Cypher 与逐条官方来源")
    page.click('.tab[data-t="evidence"]')
    page.wait_for_timeout(6000)

    page.click('.tab[data-t="graph"]')
    page.wait_for_timeout(1500)
    cap(page, "④ 多轮追问“它由哪个单位保护？”——沿用上一轮实体，不重复提问对象")
    ask(page, "它由哪个单位保护？")
    scroll_answer_top(page)
    page.wait_for_timeout(4000)

    cap(page, "⑤ 新建会话提问“剪纸类项目有哪些？”——换话题不被历史实体干扰")
    page.click("text=+ 新会话")
    page.wait_for_timeout(800)
    ask(page, "剪纸类项目有哪些？")
    page.wait_for_timeout(3000)

    cap(page, "⑥ 追问“这些项目分别属于哪个门类？”——上下文约束生效，逐项给出归属")
    ask(page, "这些项目分别属于哪个门类？")
    page.wait_for_timeout(5000)

    cap(page, "⑦ Schema 本体：6 类实体、7 类关系与 GraphRAG 处理链路")
    page.click('.tab[data-t="schema"]')
    page.wait_for_timeout(6000)

    cap(page, "⑧ 复杂关联：“昆曲和京剧之间有什么关联路径？”输出 2 跳最短路径")
    page.click('.tab[data-t="graph"]')
    page.wait_for_timeout(800)
    ask(page, "昆曲和京剧之间有什么关联路径？")
    page.wait_for_timeout(6000)

    cap(page, "演示结束：国家级非遗 GraphRAG 智能问答系统（8256 节点 / 23493 关系）")
    page.wait_for_timeout(3000)

    video_path = page.video.path()
    ctx.close()
    browser.close()

print("RAW_VIDEO:", video_path)