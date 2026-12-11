# -*- coding: utf-8 -*-
"""截取 TuGraph Browser 原生界面，作为报告第 5、6 章的配图。

覆盖：图项目总览、模型定义（点类型 / 边类型）、数据导入（分隔符与 CSV 预览）、
语句查询（表格、邻域图、两跳路径图）。

用法：
    python scripts/screenshot_tugraph.py            # 全部重截
    python scripts/screenshot_tugraph.py 00f        # 只重截邻域图

前置：docker 容器 tugraph_demo 已启动，子图 ich_graph 已导入；
账号默认 admin，口令由环境变量 TuGraph_PWD 或 config/tugraph.json 提供，不写入源码。
"""
import os
import sys

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "graphrag"))
from tugraph_client import load_password  # noqa: E402

EV = os.path.join(ROOT, "evidence")
os.makedirs(EV, exist_ok=True)
BASE = "http://127.0.0.1:7070"
USER = os.environ.get("TuGraph_USER") or os.environ.get("TUGraph_USER") or "admin"
PASSWORD = load_password()
GRAPH = "ich_graph"
CSV = os.path.join(ROOT, "data", "processed", "tugraph_import", "vertex_Category.csv")

ONLY = set(sys.argv[1:])

Q_TABLE = ("MATCH (p:Project)-[:BELONGS_TO]->(c:Category) "
           "RETURN c.name AS category, count(p) AS cnt ORDER BY cnt DESC LIMIT 10")
# 取单条昆曲记录（id 13133）的一跳邻域：节点少、标签可读，正好对应报告里"五条边"的核对结论
Q_NEIGH = ("MATCH (p:Project {id:'13133'})-[r]-(n) "
           "RETURN p, r, n LIMIT 50")
# 昆曲(13133) 与 京剧(13201) 同属传统戏剧，两跳路径：项目 → 门类 ← 项目
Q_PATH = ("MATCH (a:Project {id:'13133'})-[r1:BELONGS_TO]->(c:Category)"
          "<-[r2:BELONGS_TO]-(b:Project {id:'13201'}) RETURN a, r1, c, r2, b LIMIT 1")


def want(key):
    return not ONLY or key in ONLY


def login(page):
    page.goto(BASE, wait_until="domcontentloaded", timeout=40000)
    page.wait_for_timeout(2500)
    boxes = page.locator("input")
    boxes.nth(1).fill("127.0.0.1:7687")   # 数据库地址
    boxes.nth(2).fill(USER)                # 账号
    boxes.nth(3).fill(PASSWORD)            # 密码
    page.locator("button:has-text('登')").first.click()
    page.wait_for_timeout(3500)
    for text in ("跳 过", "跳过"):          # 默认口令提示框
        try:
            page.get_by_text(text, exact=False).first.click(timeout=1200)
            page.wait_for_timeout(1200)
        except Exception:
            pass
    page.wait_for_timeout(1500)


def open_query(browser):
    page = browser.new_page(viewport={"width": 1600, "height": 900})
    page.goto(BASE + "/#/query?graphName=" + GRAPH, wait_until="domcontentloaded", timeout=40000)
    page.wait_for_timeout(3000)
    if page.locator(".monaco-editor").count() == 0:
        login(page)
        page.goto(BASE + "/#/query?graphName=" + GRAPH, wait_until="domcontentloaded")
        page.wait_for_timeout(5000)
    page.wait_for_timeout(3000)
    return page


def shot_query(browser, cypher, mode, out, wheel=0):
    """mode: table | graph；固定全屏结果区，保证图面完整。

    wheel 为负值表示放大画布，用于把节点铺开、放大标签。
    """
    page = open_query(browser)
    page.locator(".monaco-editor").first.click(timeout=8000)
    page.keyboard.press("Control+A")
    page.keyboard.press("Delete")
    page.keyboard.type(cypher, delay=3)
    page.wait_for_timeout(400)
    page.locator("button:has-text('执行')").first.click(timeout=6000)
    page.wait_for_timeout(6000)
    tab = "表格文本" if mode == "table" else "点边视图"
    page.get_by_text(tab, exact=True).first.click(timeout=6000)
    page.wait_for_timeout(4000)
    page.mouse.click(1568, 487)  # 结果区全屏
    page.wait_for_timeout(3000)
    if mode == "graph" and wheel:
        page.mouse.click(1394, 863)  # 放大一级，让标签可读
        page.wait_for_timeout(2000)
    if mode == "graph" and not wheel:
        for _ in range(2):  # 两点之间的路径默认过近，缩小两级让关系名可读
            page.mouse.click(1370, 863)
            page.wait_for_timeout(900)
    page.screenshot(path=os.path.join(EV, out))
    page.close()
    print("saved", out)


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)

    if want("00") or want("00c") or want("00d") or want("00e"):
        page = browser.new_page(viewport={"width": 1600, "height": 900})
        login(page)
        if want("00"):
            page.screenshot(path=os.path.join(EV, "00_tugraph_browser.png"))
            print("saved 00_tugraph_browser.png")

        card = page.locator(".ant-card", has_text=GRAPH).first
        card.get_by_text("图构建", exact=True).click(timeout=6000)
        page.wait_for_timeout(5000)

        if want("00c"):
            page.locator("text='Project'").first.click(timeout=4000)
            page.wait_for_timeout(2500)
            page.mouse.click(985, 863)  # 适应画布，使模型居中
            page.wait_for_timeout(1500)
            page.screenshot(path=os.path.join(EV, "00c_tugraph_model.png"))
            print("saved 00c_tugraph_model.png")

        if want("00d"):
            page.locator("text=边类型").first.click(timeout=5000)
            page.wait_for_timeout(2000)
            page.get_by_text("PROTECTED_BY", exact=True).first.click(timeout=4000)
            page.wait_for_timeout(2500)
            page.screenshot(path=os.path.join(EV, "00d_tugraph_edge.png"))
            print("saved 00d_tugraph_edge.png")

        if want("00e"):
            page.get_by_text("数据导入", exact=True).first.click(timeout=5000)
            page.wait_for_timeout(3500)
            page.locator("input[placeholder='请输入分隔符']").fill(",")
            page.locator("input[type='file']").set_input_files(CSV)
            page.wait_for_timeout(3500)
            page.screenshot(path=os.path.join(EV, "00e_tugraph_import.png"))
            print("saved 00e_tugraph_import.png")
        page.close()

    if want("00b"):
        shot_query(browser, Q_TABLE, "table", "00b_tugraph_cypher.png")
    if want("00f"):
        shot_query(browser, Q_NEIGH, "graph", "00f_tugraph_graph.png", wheel=-240)
    if want("00g"):
        shot_query(browser, Q_PATH, "graph", "00g_tugraph_path.png")

    browser.close()
print("DONE")
