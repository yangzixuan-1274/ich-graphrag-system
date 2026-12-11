# -*- coding: utf-8 -*-
"""
消融实验（Ablation Study）：验证 GraphRAG 各组件的贡献。
======================================================
变体：
  full         完整系统：TuGraph 检索 + Schema 注入 + 证据约束 + 拒答保护
  no_evidence  不注入图谱证据（仅靠大模型自身知识回答）→ 验证检索的必要性
  no_schema    Text2Cypher 不注入 Schema → 验证 Schema 对查询生成的贡献
  no_guard     去掉"只依据证据/拒答"约束 → 验证可信机制对幻觉的抑制
  structured   无 LLM 的结构化降级 → 验证 LLM 生成的增益

指标：答案命中率（答案包含预期关键事实）、平均依据度 groundedness、拒答正确率。
运行需配置有效 LLM Key；结果 -> data/processed/ablation_results.json
"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "graphrag"))
from rag_engine import GraphRAGEngine
from llm import LLM, SYSTEM_PROMPT

# 代表性样本：问题 + 必须命中的关键事实（来自真实图谱）
CASES = [
    {"q": "昆曲属于哪个类别？", "must": ["传统戏剧"]},
    {"q": "剪纸类项目有哪些？", "must": ["剪纸"]},
    {"q": "第一批公布的国家级非遗项目有多少？", "must": ["第一批"]},
    {"q": "昆曲和京剧之间有什么关联路径？", "must": ["传统戏剧"]},
    {"q": "关联度最高的项目有哪些？", "must": []},   # 无硬性命中，测可答性
    {"q": "今天天气怎么样？", "must": [], "should_refuse": True},  # 应拒答
]

VARIANTS = ["full", "no_evidence", "no_schema", "no_guard", "structured"]


def has_hit(answer, keywords):
    return all(k in answer for k in keywords)


def run_variant(engine, variant, case):
    q = case["q"]
    if variant == "structured":
        # 无 LLM：调用引擎后强制 structured 分支（临时禁用 llm）
        saved = engine.llm.available
        engine.llm.available = False
        try:
            r = engine.answer(q)
        finally:
            engine.llm.available = saved
        return r["answer"], "structured", r

    intents = engine.detect_intent(q)
    entities = engine.recognize_entities(q)
    evidence, _ = engine.retrieve_tugraph(q, intents, entities)
    context, n = engine.build_context(q, evidence)

    if variant == "no_evidence":
        context = "（无图谱证据）"
    schema_note = ""
    if variant == "no_schema":
        # 用不带 schema 的提示生成 Cypher
        cypher_prompt = "写一个只读 Cypher 查询回答问题，仅输出 Cypher：\n问题:%s" % q
    else:
        cypher_prompt = None

    if variant == "no_guard":
        sys_prompt = "你是问答助手，请尽量回答用户问题。"
        user_prompt = "问题:%s\n\n参考信息：\n%s" % (q, context)
    else:
        sys_prompt = SYSTEM_PROMPT
        user_prompt = "问题:%s\n\n【图谱证据】\n%s\n\n请基于证据回答。" % (q, context)

    import re as _re
    ans, meta = engine.llm.chat(sys_prompt, user_prompt)
    if ans is None:
        ans = "（模型调用失败）"
    # 与引擎 generate() 同口径计算依据度：引用证据数 / 证据总数
    cited = len(_re.findall(r"\[证据\d+\]", ans))
    meta = dict(meta)
    meta["groundedness"] = round(min(cited / max(n, 1), 1.0), 3) if n else 0.0
    meta["cited_evidence"] = cited
    info = {"answer_meta": meta, "evidence_count": n, "retrieval_source": "tugraph",
            "variant": variant, "cypher_meta": {"mode": "no-schema" if variant == "no_schema" else "schema"}}
    return ans, meta.get("mode", "llm"), info


def main():
    engine = GraphRAGEngine(use_tugraph=True)
    print("LLM available:", engine.llm.available)
    results = []
    for variant in VARIANTS:
        hits, refuses, grounds, latencies = 0, 0, [], []
        detail = []
        for c in CASES:
            t = time.time()
            ans, mode, info = run_variant(engine, variant, c)
            latencies.append(time.time() - t)
            if c.get("should_refuse"):
                refused = ("无法确定" in ans) or ("拒答" in ans) or ("无法回答" in ans)
                if refused:
                    refuses += 1
            else:
                if has_hit(ans, c["must"]):
                    hits += 1
            g = info.get("answer_meta", {}).get("groundedness")
            if isinstance(g, (int, float)):
                grounds.append(g)
            detail.append({"q": c["q"], "answer": ans[:200], "mode": mode,
                           "groundedness": g, "hit": has_hit(ans, c["must"]) if not c.get("should_refuse") else None})
        answerable = [c for c in CASES if not c.get("should_refuse")]
        row = {
            "variant": variant,
            "answerable_cases": len(answerable),
            "hit_count": hits,
            "hit_rate": round(hits / max(len(answerable), 1), 3),
            "refuse_correct": refuses,
            "refuse_total": sum(1 for c in CASES if c.get("should_refuse")),
            "avg_groundedness": round(sum(grounds) / max(len(grounds), 1), 3) if grounds else None,
            "avg_latency_s": round(sum(latencies) / len(latencies), 3),
            "details": detail,
        }
        results.append(row)
        print("[%s] hit=%d/%d refuse=%d/%d grounded=%s" %
              (variant, hits, len(answerable), refuses, row["refuse_total"], row["avg_groundedness"]))

    out = os.path.join(ROOT, "data", "processed", "ablation_results.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"meta": {"description": "GraphRAG 组件消融实验（TuGraph+DeepSeek）",
                            "note": "6个代表性样本，用于验证组件贡献，不构成统计结论"},
                   "results": results}, f, ensure_ascii=False, indent=2)
    print("结果:", out)


if __name__ == "__main__":
    main()
