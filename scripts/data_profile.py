# -*- coding: utf-8 -*-
"""语料概况：原始采集文件的规模、字段结构与待清洗问题分布。"""
import json
import os
import re
import sys

RAW = os.path.join(os.path.dirname(__file__), "..", "data", "raw", "ihchina_projects.jsonl")
ENTITY = re.compile(r"&[a-zA-Z]+;|&#\d+;")


def show_cleaned(pid="12178"):
    """打印同一项目清洗前后的简介，用于核对清洗规则效果。"""
    graph_path = os.path.join(os.path.dirname(__file__), "..", "data", "processed", "graph.json")
    g = json.load(open(graph_path, encoding="utf-8"))
    nodes = [n for items in g["nodes"].values() for n in items]
    node = next((n for n in nodes if str(n.get("id")) == str(pid)), None) or {}
    props = node
    raw = next((r for r in (json.loads(l) for l in open(RAW, encoding="utf-8"))
                if str(r.get("id")) == str(pid)), {})

    print("project   : %s   id=%s   num=%s" % (props.get("name"), props.get("id"), props.get("num")))
    print("-" * 68)
    print("raw  (前 100 字):")
    print("  " + str(raw.get("content"))[:100].replace("\n", " "))
    print("clean(前 100 字):")
    print("  " + str(props.get("intro"))[:100])
    print("-" * 68)
    print("raw length : %d" % len(str(raw.get("content"))))
    print("intro_len  : %s" % props.get("intro_len"))
    print("prefix kept: %s" % ("申报地区或单位" in str(props.get("intro"))))
    print("html  kept : %s" % bool(ENTITY.search(json.dumps(props, ensure_ascii=False))))
    print("source     : %s" % props.get("source"))


def main():
    if "--cleaned" in sys.argv:
        show_cleaned()
        return
    rows = [json.loads(line) for line in open(RAW, encoding="utf-8")]
    size = os.path.getsize(RAW) / 1024 / 1024
    fields = list(rows[0].keys())
    html = sum(1 for r in rows if ENTITY.search(json.dumps(r, ensure_ascii=False)))
    fullwidth = sum(1 for r in rows if "\u3000" in json.dumps(r, ensure_ascii=False))
    prefix = sum(1 for r in rows if "申报地区或单位" in str(r.get("content", "")))

    print("file      : data/raw/ihchina_projects.jsonl  (%.2f MB)" % size)
    print("records   : %d   fields: %d" % (len(rows), len(fields)))
    print("fields    : %s" % ", ".join(fields[:10]) + " ...")
    print("html-esc  : %d records" % html)
    print("fullwidth : %d records" % fullwidth)
    print("prefix    : %d records" % prefix)
    print("-" * 68)
    r = rows[0]
    print("sample id : %s  num: %s" % (r.get("id"), r.get("num")))
    print("title     : %s" % r.get("title"))
    print("category  : %s / %s" % (r.get("cate"), r.get("type")))
    print("province  : %s" % r.get("province"))
    print("batch     : %s" % r.get("rx_time"))
    print("unit      : %s" % r.get("protect_unit"))
    print("intro     : %s ..." % str(r.get("content"))[:60].replace("\n", " "))


if __name__ == "__main__":
    main()
