# -*- coding: utf-8 -*-
"""
TuGraph REST 客户端封装（适配 4.5.x）
=====================================
- 登录取 jwt，后续请求带 Authorization: Bearer <jwt>
- /cypher 返回 {header:[{name,type}], result:[[...], ...]}
- query() 把 result 转成 [{列名: 值}, ...] 的干净结构，供 GraphRAG 直接使用
- create_graph_if_missing() 使用 dbms.graph.createGraph（4.5 版本正确过程）
"""
import json
import urllib.request
import os

def _env(name, default):
    """读取图库配置：优先 TuGraph_ 前缀，兼容早期的 TUGraph_ 写法。"""
    return os.environ.get("TuGraph_" + name) or os.environ.get("TUGraph_" + name) or default


_HOST = _env("HOST", "http://127.0.0.1:7070")
_USER = _env("USER", "admin")
GRAPH = _env("GRAPH", "ich_graph")
# 口令不写入源码与仓库：优先读环境变量 TuGraph_PWD，
# 其次读本地配置文件 config/tugraph.json（已在 .gitignore 中排除）。
_CONF = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "config", "tugraph.json")


def load_password():
    pwd = _env("PWD", "")
    if pwd:
        return pwd
    if os.path.exists(_CONF):
        try:
            with open(_CONF, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            if cfg.get("password"):
                return cfg["password"]
        except Exception:
            pass
    raise RuntimeError(
        "未配置图库口令：请设置环境变量 TuGraph_PWD，"
        "或参照 config/tugraph.example.json 创建 config/tugraph.json 后填写口令。")


class TuGraphClient:
    def __init__(self, host=None, user=None, pwd=None, graph=None):
        self.host = (host or _HOST).rstrip("/")
        self.user = user or _USER
        self.pwd = pwd or load_password()
        self.graph = graph or GRAPH
        self.token = None

    def _post(self, path, body, auth=True, timeout=60):
        url = self.host + path
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if auth and self.token:
            headers["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def login(self):
        r = self._post("/login", {"user": self.user, "password": self.pwd}, auth=False)
        self.token = r.get("jwt") or r.get("data", {}).get("jwt") or r.get("token")
        if not self.token:
            raise RuntimeError("TuGraph login failed: %s" % r)
        return self.token

    def cypher(self, script, graph=None, timeout=120):
        """执行 Cypher，返回原始响应；出错抛异常。"""
        if not self.token:
            self.login()
        r = self._post("/cypher", {"graph": graph or self.graph, "script": script}, timeout=timeout)
        if "error_message" in r or (r.get("success") not in (None, 0, True, "0") and not r.get("result")):
            raise RuntimeError("Cypher error: %s" % r.get("error_message", r))
        return r

    def query(self, script, graph=None, timeout=120):
        """执行 Cypher 并返回 [{列名: 值}, ...]。GraphRAG 友好接口。"""
        r = self.cypher(script, graph=graph, timeout=timeout)
        header = [h.get("name", "") for h in (r.get("header") or [])]
        rows = r.get("result") or []
        out = []
        for row in rows:
            if not isinstance(row, list):
                row = [row]
            item = {}
            for i, k in enumerate(header):
                item[k] = row[i] if i < len(row) else None
            if not header and row:
                item = {"value": row[0]}
            out.append(item)
        return out

    def scalar(self, script, graph=None, default=None):
        """取第一行第一列的标量值。"""
        rows = self.query(script, graph=graph)
        if not rows:
            return default
        first = next(iter(rows[0].values()), default)
        return first

    def create_graph_if_missing(self, desc="ICH Knowledge Graph", max_size=2048):
        """用 dbms.graph.createGraph 建图；已存在则忽略。"""
        if not self.token:
            self.login()
        # 尝试在该图上做计数，能查到说明已存在
        try:
            self.cypher("MATCH (n) RETURN count(n) AS c", graph=self.graph)
            return True  # 已存在
        except Exception:
            pass
        script = 'CALL dbms.graph.createGraph("%s", "%s", %d)' % (self.graph, desc, max_size)
        try:
            self.cypher(script, graph="default")
            return True
        except Exception as e:
            if "exist" in str(e).lower() or "already" in str(e).lower():
                return True
            raise

    def stats(self):
        """各 label 点数（通过逐 label 计数，兼容 4.5 未注册 db.summarize）。"""
        labels = ["Project", "Category", "Region", "ProtectionUnit", "Batch", "ProjectType"]
        counts = {}
        for lb in labels:
            try:
                counts[lb] = self.scalar("MATCH (n:%s) RETURN count(n) AS c" % lb, default=0)
            except Exception:
                counts[lb] = 0
        return counts


if __name__ == "__main__":
    c = TuGraphClient()
    print("login ok, token:", c.login()[:30], "...")
    print("stats:", c.stats())
    print("昆曲:", c.query("MATCH (p:Project) WHERE p.name='昆曲' RETURN p.name AS name, p.num AS num LIMIT 2"))
