# -*- coding: utf-8 -*-
"""图谱质量与检索安全性的离线测试（无需 TuGraph / LLM）。

运行: pytest -q tests/test_graph_quality.py
"""
import json
import os
import sys
from collections import defaultdict

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "graphrag"))

GRAPH = os.path.join(ROOT, "data", "processed", "graph.json")
QUALITY = os.path.join(ROOT, "data", "processed", "quality_report.json")

with open(GRAPH, "r", encoding="utf-8") as f:
    G = json.load(f)

NODES = {label: items for label, items in G["nodes"].items()}
EDGES = {label: items for label, items in G["edges"].items()}
IDS = {label: {n["id"] for n in items} for label, items in NODES.items()}
ALL_IDS = set().union(*IDS.values())


def test_entity_and_relation_types():
    assert len(NODES) >= 5, "实体类型应不少于 5 种（交付目标值）"
    assert len(EDGES) >= 5, "关系类型应不少于 5 种（交付目标值）"


def test_node_ids_unique():
    for label, items in NODES.items():
        assert len(items) == len(IDS[label]), "%s 存在重复主键" % label


def test_edges_reference_existing_nodes():
    dangling = [(label, e) for label, elist in EDGES.items() for e in elist
                if e["src"] not in ALL_IDS or e["dst"] not in ALL_IDS]
    assert not dangling, "存在悬空边：%s" % dangling[:3]


def test_derived_edges_are_traceable():
    """派生关系 SHARES_UNIT_WITH 必须能回溯到真实的 PROTECTED_BY 事实。"""
    protected = defaultdict(set)   # project -> set(unit)
    for e in EDGES["PROTECTED_BY"]:
        protected[e["src"]].add(e["dst"])
    for e in EDGES["SHARES_UNIT_WITH"]:
        unit = e["props"].get("unit", "")
        assert unit, "派生边缺少共同保护单位属性"
        for pid in (e["src"], e["dst"]):
            assert unit.split("、")[0] in protected.get(pid, set()), \
                "派生边无法回溯：%s 并未由 %s 保护" % (pid, unit)


def test_scale_thresholds():
    n_nodes = sum(len(v) for v in NODES.values())
    n_edges = sum(len(v) for v in EDGES.values())
    assert len(NODES["Project"]) >= 2000      # 交付目标：原始记录 ≥2000
    assert n_nodes >= 1000                    # 交付目标：有效节点 ≥1000
    assert n_edges >= 2000                    # 交付目标：有效关系 ≥2000


def test_intro_prefix_cleaned():
    dirty = [p["id"] for p in NODES["Project"] if p["intro"].startswith("申报地区或单位")]
    assert not dirty, "简介仍含字段前缀：%s" % dirty[:5]


def test_quality_report_matches_graph():
    with open(QUALITY, "r", encoding="utf-8") as f:
        q = json.load(f)
    assert q["实体总数"] == sum(len(v) for v in NODES.values())
    assert q["关系总数"] == sum(len(v) for v in EDGES.values())
    assert q["质量指标"]["悬空边剔除数"] == 0


def test_query_set_scale():
    sys.path.insert(0, os.path.join(ROOT, "graphrag"))
    from cypher_queries import QUERIES
    typical = [q for q in QUERIES if q["type"] == "典型"]
    multi = [q for q in QUERIES if q["type"] == "多跳"]
    assert len(typical) >= 10
    assert len(multi) >= 5


def test_question_set_scale():
    with open(os.path.join(ROOT, "tests", "test_questions.json"), "r", encoding="utf-8") as f:
        qs = json.load(f)["questions"]
    assert len(qs) >= 50


@pytest.mark.parametrize("bad", [
    "CREATE (n:Project{name:'x'})",
    "MATCH (n) DETACH DELETE n",
    "MATCH (n) SET n.name='x' RETURN n",
    "CALL dbms.graph.deleteGraph('ich_graph')",
])
def test_guard_rejects_write_operations(bad):
    from rag_engine import guard_readonly
    ok, reason, _ = guard_readonly(bad)
    assert not ok, "写操作未被拦截：%s" % bad
    assert reason


def test_guard_allows_read_and_appends_limit():
    from rag_engine import guard_readonly
    ok, _, cy = guard_readonly("MATCH (p:Project) RETURN p.name AS name")
    assert ok and cy.upper().endswith("LIMIT 50")
    ok2, _, cy2 = guard_readonly(
        "MATCH (p:Project) WHERE p.name CONTAINS '删除' RETURN p.name AS name LIMIT 5")
    assert ok2 and "LIMIT 5" in cy2


def test_graph_store_lookup():
    from rag_engine import GraphStore
    s = GraphStore()
    assert s.lookup("昆曲")
    assert len(s.label_nodes["Project"]) == len(NODES["Project"])