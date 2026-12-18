# -*- coding: utf-8 -*-
"""
非遗知识图谱智能问答与关联分析系统 - 后端 API（FastAPI）
=================================================
接口：
  GET  /api/health              健康检查
  POST /api/chat                 GraphRAG 问答（多轮会话）
  GET  /api/graph/overview       图谱统计概览
  GET  /api/graph/subgraph       子图可视化数据（中心实体邻域）
  POST /api/graph/cypher         执行 Cypher（对接 TuGraph，失败降级本地）
  GET  /api/graph/search         实体检索
  POST /api/session/clear        清空会话
启动: uvicorn backend.app:app --host 0.0.0.0 --port 8000
"""
import json
import os
import re
import sys
from collections import defaultdict

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "graphrag"))
from rag_engine import GraphRAGEngine, GraphStore, guard_readonly
from tugraph_client import TuGraphClient

app = FastAPI(title="非遗知识图谱智能问答与关联分析系统", version="1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

ENGINE = None
STORE = None
SESSIONS = defaultdict(list)


def get_engine():
    global ENGINE, STORE
    if ENGINE is None:
        ENGINE = GraphRAGEngine(use_tugraph=True)
        STORE = ENGINE.store
    return ENGINE


class ChatReq(BaseModel):
    question: str
    session_id: str = "default"


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "ICH-GraphRAG", "version": "1.0"}


@app.post("/api/chat")
def chat(req: ChatReq):
    eng = get_engine()
    history = SESSIONS[req.session_id]
    result = eng.answer(req.question, history=history)
    # 记录多轮会话（场景C）
    history.append({"user": req.question, "assistant": result["answer"]})
    if len(history) > 20:
        history[:] = history[-20:]
    return result


def _tg():
    """获取已登录的 TuGraph 客户端；不可用时返回 None。"""
    try:
        eng = get_engine()
        return eng.tg if eng.tg is not None else None
    except Exception:
        return None


@app.get("/api/graph/overview")
def overview():
    tg = _tg()
    if tg is not None:
        try:
            counts = tg.stats()
            total_edges = tg.scalar("MATCH ()-[e]->() RETURN count(e) AS c", default=0)
            return {
                "nodes": counts,
                "edges": {},
                "total_nodes": sum(counts.values()),
                "total_edges": total_edges,
                "source": "tugraph",
            }
        except Exception:
            pass
    s = STORE or GraphStore()
    return {
        "nodes": {k: len(v) for k, v in s.label_nodes.items()},
        "edges": {k: len(v) for k, v in s.edges_by_label.items()},
        "total_nodes": len(s.nodes),
        "total_edges": sum(len(v) for v in s.edges_by_label.values()),
        "source": "local-fallback",
    }


@app.get("/api/graph/stats")
def stats():
    """门类/批次分布统计：优先 TuGraph Cypher 分组聚合。"""
    tg = _tg()
    if tg is not None:
        try:
            cats = tg.query("MATCH (p:Project)-[:BELONGS_TO]->(c:Category) "
                            "RETURN c.name AS n, count(p) AS v ORDER BY v DESC")
            bchs = tg.query("MATCH (p:Project)-[:IN_BATCH]->(b:Batch) "
                            "RETURN b.name AS n, count(p) AS v ORDER BY v DESC")
            order = {"第一批": 0, "第二批": 1, "第三批": 2, "第四批": 3, "第五批": 4}
            bchs = sorted(bchs, key=lambda x: order.get(str(x.get("n", ""))[:3], 9))
            return {"categories": [{"n": r["n"], "v": r["v"]} for r in cats],
                    "batches": [{"n": r["n"], "v": r["v"]} for r in bchs], "source": "tugraph"}
        except Exception:
            pass
    s = STORE or GraphStore()
    from collections import Counter
    cat, batch = Counter(), Counter()
    for p in s.label_nodes["Project"]:
        for nb, l, pr in s.adj.get(p["id"], []):
            name = s.nodes[nb][1].get("name", "")
            if l == "BELONGS_TO":
                cat[name] += 1
            elif l == "IN_BATCH":
                batch[name] += 1
    return {
        "categories": [{"n": k, "v": v} for k, v in cat.most_common()],
        "batches": [{"n": k, "v": v} for k, v in sorted(batch.items())],
        "source": "local-fallback",
    }


@app.get("/api/graph/search")
def search(q: str, limit: int = 20):
    tg = _tg()
    safe_q = (q or "").replace("\\", "\\\\").replace("'", "\\'")
    if tg is not None and safe_q:
        try:
            rows = tg.query("MATCH (n) WHERE n.name CONTAINS '%s' "
                            "RETURN id(n) AS id, labels(n)[0] AS label, n.name AS name LIMIT %d"
                            % (safe_q, max(limit * 3, 20)))
            # 精确同名优先，并按“标签+名称”去重（同一项目多地申报会产生同名节点）
            rows.sort(key=lambda r: (0 if r.get("name") == q else 1, len(str(r.get("name")))))
            hits, seen = [], set()
            for r in rows:
                key = (r.get("label"), r.get("name"))
                if key in seen:
                    continue
                seen.add(key)
                hits.append({"id": str(r.get("id")), "label": r.get("label"), "name": r.get("name")})
                if len(hits) >= limit:
                    break
            return {"query": q, "hits": hits, "source": "tugraph"}
        except Exception:
            pass
    s = STORE or GraphStore()
    hits = []
    nid = s.lookup(q)
    if nid:
        label, props = s.nodes[nid]
        hits.append({"id": nid, "label": label, "name": props.get("name")})
    for n, idx in list(s.name_index.items())[:5000]:
        if q and q in n and len(hits) < limit:
            hits.append({"id": idx, "label": s.nodes[idx][0], "name": n})
    return {"query": q, "hits": hits[:limit], "source": "local-fallback"}


@app.get("/api/graph/subgraph")
def subgraph(node_id: str = "", name: str = "", label: str = "Project", depth: int = 1):
    """中心实体邻域子图：优先走 TuGraph 实时查询，失败时回落本地同源图。"""
    tg = _tg()
    safe_name = (name or "").replace("\\", "\\\\").replace("'", "\\'")
    safe_label = re.sub(r"[^A-Za-z]", "", label or "Project") or "Project"
    if tg is not None and safe_name:
        try:
            center = tg.query("MATCH (c:%s {name:'%s'}) RETURN id(c) AS id, c.name AS name LIMIT 1"
                              % (safe_label, safe_name))
            if center:
                cid = center[0].get("id")
                nodes = {str(cid): {"id": str(cid), "label": safe_label, "name": center[0].get("name")}}
                edges = []
                if depth <= 1:
                    rows = tg.query(
                        "MATCH (c:%s {name:'%s'})-[r]-(m) RETURN id(m) AS mid, type(r) AS rel, "
                        "labels(m)[0] AS ml, m.name AS mn LIMIT 60" % (safe_label, safe_name))
                    for r in rows:
                        mid = str(r.get("mid"))
                        nodes.setdefault(mid, {"id": mid, "label": r.get("ml"), "name": r.get("mn")})
                        edges.append({"source": str(cid), "target": mid, "relation": r.get("rel")})
                return {"center": str(cid), "nodes": list(nodes.values()), "edges": edges, "source": "tugraph"}
        except Exception:
            pass
    s = STORE or GraphStore()
    if not node_id and name:
        for n, idx in s.name_index.items():
            if n == name:
                node_id = idx
                break
    if node_id not in s.nodes:
        raise HTTPException(404, "node not found")
    nodes, edges, seen = {}, [], {node_id}
    frontier = [node_id]
    for _ in range(max(depth, 1)):
        nxt = []
        for cur in frontier:
            for nb, l, p in s.adj[cur] + s.radj[cur]:
                edges.append({"source": cur, "target": nb, "relation": l})
                if nb not in seen:
                    seen.add(nb)
                    nxt.append(nb)
        frontier = nxt
    for nid in seen:
        label, props = s.nodes[nid]
        nodes[nid] = {"id": nid, "label": label, "name": props.get("name", nid)}
    return {"center": node_id, "nodes": list(nodes.values()), "edges": edges}


@app.post("/api/graph/cypher")
def cypher(body: dict):
    script = body.get("script", "")
    if not script.strip():
        raise HTTPException(400, "empty cypher")
    # 只读校验：前端/外部调用不允许改写图谱（场景E 可信与安全约束）
    ok, reason, script = guard_readonly(script)
    if not ok:
        raise HTTPException(403, "只读接口：" + reason)
    tg = TuGraphClient()
    try:
        tg.login()
        r = tg.cypher(script, timeout=60)
        return {"source": "tugraph", "result": r.get("data", {}).get("result", r)}
    except Exception as e:
        return {"source": "tugraph-error", "error": str(e)[:300], "hint": "确认TuGraph已启动且子图ich_graph已导入"}


@app.post("/api/session/clear")
def clear_session(session_id: str = "default"):
    SESSIONS[session_id] = []
    return {"status": "cleared"}


@app.get("/api/session/{session_id}")
def get_session(session_id: str):
    """返回服务端保存的多轮会话历史（供前端刷新后恢复上下文）。"""
    hist = SESSIONS.get(session_id, [])
    return {"session_id": session_id, "turns": len(hist), "history": hist}


# 静态前端
FRONTEND = os.path.join(ROOT, "frontend")
if os.path.isdir(FRONTEND):
    app.mount("/static", StaticFiles(directory=FRONTEND), name="static")


@app.get("/")
def index():
    return FileResponse(os.path.join(FRONTEND, "index.html"))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.app:app", host="0.0.0.0", port=8000, reload=False)
