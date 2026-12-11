# -*- coding: utf-8 -*-
"""
采集中国非物质文化遗产网(ihchina.cn)国家级非物质文化遗产代表性项目名录。
数据源: https://www.ihchina.cn/project  ->  GET /getProject.html
字段: id, num, auto_id, title, type, cate, rx_time, province, protect_unit, content ...
合规说明: 数据来自文化部主管、中国艺术研究院主办的公开政务名录页面，
仅采集公开项目名称/类别/批次/申报地区/保护单位/项目简介等非个人敏感字段，
不含传承人个人联系方式等隐私信息，符合公开数据合规使用要求。
"""
import argparse
import json
import time
import urllib.request
import urllib.parse
import os
import sys

BASE = "https://www.ihchina.cn"
API = BASE + "/getProject.html"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ICH-GraphRAG-System/1.0",
    "X-Requested-With": "XMLHttpRequest",
    "Referer": BASE + "/project",
}
OUT = os.path.join(os.path.dirname(__file__), "..", "data", "raw", "ihchina_projects.jsonl")
TOTAL_PAGES = 361      # 官方接口 total=3610, limit=10 -> 361 页
LIMIT = 10
RETRY = 4


def fetch_page(p):
    params = urllib.parse.urlencode({
        "province": "", "rx_time": "", "type": "", "cate": "",
        "keywords": "", "category_id": "16", "limit": str(LIMIT), "p": str(p),
    })
    url = API + "?" + params
    last = None
    for attempt in range(RETRY):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return data
        except Exception as e:  # noqa
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError("page %s failed: %s" % (p, last))


def already_done():
    if not os.path.exists(OUT):
        return set()
    done = set()
    with open(OUT, "r", encoding="utf-8") as f:
        for line in f:
            try:
                done.add(json.loads(line).get("id"))
            except Exception:
                pass
    return done


def main():
    ap = argparse.ArgumentParser(description="采集 ihchina 国家级非遗项目名录")
    ap.add_argument("--max-pages", type=int, default=TOTAL_PAGES,
                    help="本次最多采集页数（默认 %d 页全量，可用于接口连通性试跑）" % TOTAL_PAGES)
    args = ap.parse_args()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    done = already_done()
    print("already collected unique ids:", len(done), flush=True)
    print("target pages: %d / %d" % (args.max_pages, TOTAL_PAGES), flush=True)
    fw = open(OUT, "a", encoding="utf-8")
    total_new = 0
    try:
        for p in range(1, args.max_pages + 1):
            try:
                data = fetch_page(p)
            except RuntimeError as e:
                print("WARN", e, flush=True)
                continue
            rows = data.get("list") or []
            new = 0
            for d in rows:
                if str(d.get("id")) in done:
                    continue
                fw.write(json.dumps(d, ensure_ascii=False) + "\n")
                done.add(str(d.get("id")))
                new += 1
                total_new += 1
            if new:
                fw.flush()
            if p % 20 == 0 or p == 1:
                print("page %d/%d  rows=%d  new=%d  total_new=%d" %
                      (p, TOTAL_PAGES, len(rows), new, total_new), flush=True)
            time.sleep(0.25)   # 限速，友好采集
    finally:
        fw.close()
    print("DONE total_new=%d unique=%d -> %s" % (total_new, len(done), OUT), flush=True)


if __name__ == "__main__":
    main()
