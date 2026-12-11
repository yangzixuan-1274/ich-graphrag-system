# -*- coding: utf-8 -*-
"""单问题全链路演示：问题理解 -> Text2Cypher -> 图检索 -> 证据 -> 答案。"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "graphrag"))
from graphrag.rag_engine import GraphRAGEngine  # noqa: E402


def short(text, n=150):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n] + " ..."


CASES = {
    "1": "昆曲属于哪个门类",
    "2": "剪纸类项目有哪些",
    "3": "昆曲和京剧之间有什么关联路径",
    "4": "传统戏剧门类下有哪些项目",
    "5": "今天天气怎么样",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="1", choices=sorted(CASES),
                    help="预置问题编号：1 单实体问答 / 2 门类列举 / 3 路径分析 / 4 门类检索 / 5 图谱无关问题")
    ap.add_argument("--question", default="")
    ap.add_argument("--max-evidence", type=int, default=6)
    args = ap.parse_args()
    question = args.question or CASES[args.case]

    eng = GraphRAGEngine()
    res = eng.answer(question)

    print("[1] 问题      : %s" % res["question"])
    print("[2] 意图      : %s" % ", ".join(res["intent"]))
    print("[3] 识别实体  : %s" % (", ".join(
        "%s(%s)" % (e.get("text") or e.get("name"), e.get("label", "")) for e in res["entities"]) or "无"))
    t2c = res["text2cypher"]
    print("[4] 检索方式  : %s" % res["retrieval_source"])
    print("[5] Text2Cypher:")
    for line in str(t2c.get("cypher", "")).splitlines():
        print("      " + line)
    print("      只读校验 : %s" % t2c.get("guard"))
    print("      执行结果 : %s 行%s" % (t2c.get("rows", 0),
                                   "" if t2c.get("executed") else "（未执行：%s）" % t2c.get("error", "-")))
    print("[6] 证据数量  : %d 条" % res["evidence_count"])
    rel_items = sum(len(e.get("items", [])) for e in res["evidence"] if e.get("type") == "relations")
    sub_n = sub_m = 0
    for s in res["subgraphs"]:
        for key in ("nodes", "edges", "links"):
            v = s.get(key) if isinstance(s, dict) else None
            if isinstance(v, (list, dict, tuple)):
                if key == "nodes":
                    sub_n += len(v)
                else:
                    sub_m += len(v)
    print("[7] 检索产出  : %d 条邻域关系 / %d 个子图（%d 节点 / %d 边）"
          % (rel_items, len(res["subgraphs"]), sub_n, sub_m))
    print("[8] 证据样例  :")
    for i, e in enumerate(res["evidence"][:args.max_evidence], 1):
        label = e.get("name") or e.get("text") or e.get("title") or ""
        if e.get("type") == "relations":
            label = "%d 条邻域关系（中心：%s）" % (len(e.get("items", [])), e.get("center"))
        elif e.get("type") == "project":
            # 同一项目名可能由多地分别申报，补 id 便于区分不同申报记录
            pid = str(e.get("source") or "").rstrip("/").split("/")[-1].split(".")[0]
            label = "%s %s%s" % (label, e.get("num") or "", " id=%s" % pid if pid.isdigit() else "")
        print("      [%d] %-8s %s" % (i, e.get("type"), short(label, 90)))
    print("[9] 答案摘要  : %s" % short(res["answer"], 120))
    meta = res.get("answer_meta") or {}
    print("[10] 生成信息 : mode=%s model=%s groundedness=%s cited=%s"
          % (meta.get("mode"), meta.get("model"), meta.get("groundedness"), meta.get("cited_evidence")))


if __name__ == "__main__":
    main()
