# -*- coding: utf-8 -*-
"""接口连通性自检：健康检查、图统计、检索、子图、问答。"""
import json
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:8000"


def get(path, **params):
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    with urllib.request.urlopen(url, timeout=180) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def post(path, body):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def main():
    s, d = get("/api/health")
    print("GET  /api/health                    %s  service=%s version=%s" % (s, d.get("service"), d.get("version")))

    s, d = get("/api/graph/stats")
    cats = d.get("categories") or []
    print("GET  /api/graph/stats               %s  门类=%d 首位=%s(%s) source=%s"
          % (s, len(cats), (cats[0] or {}).get("n"), (cats[0] or {}).get("v"), d.get("source")))

    s, d = get("/api/graph/search", q="剪纸", limit=5)
    hits = d.get("hits") or []
    print("GET  /api/graph/search?q=剪纸        %s  hits=%d  首条=%s"
          % (s, len(hits), (hits[0] if hits else {}).get("name")))

    s, d = get("/api/graph/subgraph", name="昆曲", depth=1)
    print("GET  /api/graph/subgraph?name=昆曲   %s  nodes=%d edges=%d source=%s"
          % (s, len(d.get("nodes") or []), len(d.get("edges") or []), d.get("source")))

    s, d = post("/api/chat", {"question": "昆曲属于哪个门类", "session_id": "api-check"})
    print("POST /api/chat                      %s  intent=%s evidence=%s groundedness=%s"
          % (s, ",".join(d.get("intent") or []), d.get("evidence_count"),
             (d.get("answer_meta") or {}).get("groundedness")))
    print("      answer: %s" % " ".join(str(d.get("answer"))[:70].split()))


if __name__ == "__main__":
    main()
