# -*- coding: utf-8 -*-
"""图谱核查：以昆曲为例的抽取结果，以及八项一致性校验。"""
import argparse
import json
import os
from collections import Counter, defaultdict

ROOT = os.path.join(os.path.dirname(__file__), "..")
GRAPH = os.path.join(ROOT, "data", "processed", "graph.json")
QUALITY = os.path.join(ROOT, "data", "processed", "quality_report.json")


def load():
    g = json.load(open(GRAPH, encoding="utf-8"))
    nodes = []
    for label, items in g["nodes"].items():
        for it in items:
            nodes.append(dict(it, label=label))
    edges = []
    for label, items in g["edges"].items():
        for it in items:
            edges.append({"label": label,
                          "source": it.get("src") or it.get("source"),
                          "target": it.get("dst") or it.get("target"),
                          "props": it.get("props") or {}})
    return nodes, edges


def dump_entity(nodes, edges, name="昆曲"):
    node = next((n for n in nodes if n["label"] == "Project" and n.get("name") == name), None)
    if not node:
        print("未找到项目：%s" % name)
        return
    print("节点 Project id=%s" % node.get("id"))
    for k in ("name", "num", "intro_len", "source"):
        print("  %-10s %s" % (k, node.get(k)))
    print("  简介        %s ..." % str(node.get("intro"))[:46])
    print("-" * 68)
    print("关系边：")
    for e in edges:
        if e["source"] == node.get("id") or e["target"] == node.get("id"):
            other = e["target"] if e["source"] == node.get("id") else e["source"]
            arrow = "->" if e["source"] == node.get("id") else "<-"
            print("  %-17s %s %-8s %s" % (e["label"], arrow, other, e["props"].get("unit", "")))


def validate(nodes, edges):
    ids = {n.get("id") for n in nodes}
    labels = Counter(n["label"] for n in nodes)
    etypes = Counter(e["label"] for e in edges)
    dangling = sum(1 for e in edges if e["source"] not in ids or e["target"] not in ids)
    per_label = defaultdict(list)
    for n in nodes:
        per_label[n["label"]].append(n.get("id"))
    dup = sum(len(v) - len(set(v)) for v in per_label.values())
    connected = set()
    for e in edges:
        connected.add(e["source"])
        connected.add(e["target"])
    isolated = sum(1 for n in nodes if n.get("id") not in connected)
    proj = [n for n in nodes if n["label"] == "Project"]
    proj_ids = {n.get("id") for n in proj}
    no_intro = sum(1 for n in proj if not n.get("intro"))
    has_cat = {e["source"] for e in edges if e["label"] == "BELONGS_TO"}
    has_region = {e["source"] for e in edges if e["label"] == "DECLARED_IN"}
    no_cat = len(proj_ids - has_cat)
    no_region = len(proj_ids - has_region)

    name_of = {n.get("id"): n.get("name") for n in nodes}
    prot = defaultdict(set)
    for e in edges:
        if e["label"] == "PROTECTED_BY":
            prot[e["source"]].add(name_of.get(e["target"]))
    shares = [e for e in edges if e["label"] == "SHARES_UNIT_WITH"]
    traceable = sum(1 for e in shares
                    if e["props"].get("unit") in prot[e["source"]]
                    and e["props"].get("unit") in prot[e["target"]])

    print("规模        : %d 节点 / %d 边（事实 %d / 派生 %d）"
          % (len(nodes), len(edges), len(edges) - len(shares), len(shares)))
    print("实体类型    : %s" % dict(labels))
    print("关系类型    : %s" % dict(etypes))
    print("-" * 68)
    q = json.load(open(QUALITY, encoding="utf-8"))
    checks = [
        ("边两端存在", dangling == 0, "悬空边 %d" % dangling),
        ("主键唯一", dup == 0, "重复主键 %d" % dup),
        ("无孤立节点", isolated == 0, "孤立节点 %d" % isolated),
        ("简介非空", no_intro == 0, "空简介 %d" % no_intro),
        ("门类无缺失", no_cat == 0, "缺门类 %d" % no_cat),
        ("地区无缺失", no_region == 0, "缺地区 %d" % no_region),
        ("派生关系可回溯", traceable == len(shares), "%d/%d" % (traceable, len(shares))),
        ("与质量报告一致", q["实体总数"] == len(nodes) and q["关系总数"] == len(edges),
         "报告 %s/%s" % (q["实体总数"], q["关系总数"])),
    ]
    for name, ok, detail in checks:
        print("[%s] %-12s %s" % ("PASS" if ok else "FAIL", name, detail))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entity", default="昆曲")
    ap.add_argument("--no-entity", action="store_true")
    args = ap.parse_args()
    nodes, edges = load()
    if not args.no_entity:
        dump_entity(nodes, edges, args.entity)
    validate(nodes, edges)


if __name__ == "__main__":
    main()
