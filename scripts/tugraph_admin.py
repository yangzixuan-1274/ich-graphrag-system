# -*- coding: utf-8 -*-
"""TuGraph 图库运维：子图重建与入库校验（配合 lgraph_import 使用）。

用法：
    python scripts/tugraph_admin.py reset     # 删除并重建子图 ich_graph
    python scripts/tugraph_admin.py count     # 打印库内节点/关系总数
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "graphrag"))
from tugraph_client import TuGraphClient, GRAPH  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["reset", "count"])
    args = ap.parse_args()

    c = TuGraphClient()
    c.login()
    print("login ok -> %s  graph=%s" % (c.host, GRAPH))

    if args.command == "reset":
        try:
            c.cypher('CALL dbms.graph.deleteGraph("%s")' % GRAPH, graph="default")
            print("delete graph %s : ok" % GRAPH)
        except Exception as e:
            print("delete graph %s : %s" % (GRAPH, str(e)[:120]))
        c.cypher('CALL dbms.graph.createGraph("%s", "ICH KG", 2048)' % GRAPH, graph="default")
        print("create graph %s : ok" % GRAPH)
        return

    nodes = c.scalar("MATCH (n) RETURN count(n) AS c", default=0)
    edges = c.scalar("MATCH ()-[r]->() RETURN count(r) AS c", default=0)
    print("nodes: %s   edges: %s" % (nodes, edges))
    for lb, n in c.stats().items():
        print("  :%-15s %s" % (lb, n))


if __name__ == "__main__":
    main()
