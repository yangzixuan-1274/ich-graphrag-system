# -*- coding: utf-8 -*-
"""
GraphRAG 引擎
=============
流程：问题理解(实体识别/意图) -> 图谱检索(实体/关系/路径/子图/证据)
     -> Text2Cypher(可选) -> 上下文组织 -> LLM答案生成 -> 证据溯源与拒答

设计特点：
- 检索层基于本地 graph.json（与 TuGraph 同源），保证无 Key 时仍可运行；
- Text2Cypher 由 LLM 生成 Cypher 并可下发给 TuGraph 执行（真实图检索）；
- 场景C 多轮对话上下文、场景E 证据溯源/冲突提示/无依据拒答/一致性评价、
  场景F 复杂关联（多跳/最短路径/中心性/社区）。
"""
import json
import os
import re
from collections import defaultdict, deque, Counter

from llm import LLM, SYSTEM_PROMPT, load_config
from tugraph_client import TuGraphClient

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GRAPH_JSON = os.path.join(ROOT, "data", "processed", "graph.json")

# 只读校验：Text2Cypher 由大模型生成，执行前必须拦截写操作，防止图谱被改写（场景E 可信问答）
_WRITE_RE = re.compile(
    r"(?i)\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|ALTER|GRANT|REVOKE|FOREACH|"
    r"LOAD\s+CSV|USING\s+PERIODIC|CALL\s+db\.|CALL\s+dbms\.)")


def guard_readonly(cypher):
    """校验并规范化大模型生成的 Cypher：只允许只读查询，缺失 LIMIT 时补齐。

    返回 (ok, reason, normalized_cypher)。字符串字面量会先被剔除，避免误判属性值。
    """
    s = re.sub(r"```[a-zA-Z]*", "", cypher or "").replace("```", "").strip()
    if not s:
        return False, "空查询", s
    probe = re.sub(r"'[^']*'|\"[^\"]*\"", "''", s)
    if not re.match(r"(?is)^\s*(MATCH|OPTIONAL\s+MATCH|WITH)\b", probe):
        return False, "只允许以 MATCH/WITH 开头的只读查询", s
    m = _WRITE_RE.search(probe)
    if m:
        return False, "包含写操作关键字：%s" % m.group(1), s
    if not re.search(r"(?i)\blimit\b", probe):
        s = s.rstrip().rstrip(";") + " LIMIT 50"
    return True, "ok", s


class GraphStore:
    """本地图存储：由 TuGraph 同源数据构建，用于检索与图算法。"""

    def __init__(self, path=GRAPH_JSON):
        with open(path, "r", encoding="utf-8") as f:
            g = json.load(f)
        self.nodes = {}          # id -> (label, props)
        self.label_nodes = defaultdict(list)
        for label, items in g["nodes"].items():
            for it in items:
                self.nodes[it["id"]] = (label, it)
                self.label_nodes[label].append(it)
        self.adj = defaultdict(list)   # id -> [(neighbor, edge_label, props)]
        self.radj = defaultdict(list)
        self.edges_by_label = defaultdict(list)
        for label, elist in g["edges"].items():
            for e in elist:
                s, d = e["src"], e["dst"]
                if s in self.nodes and d in self.nodes:
                    self.adj[s].append((d, label, e.get("props", {})))
                    self.radj[d].append((s, label, e.get("props", {})))
                    self.edges_by_label[label].append((s, d, e.get("props", {})))
        # 检索词典：项目名、编号、类别、地区、保护单位
        self.name_index = {}
        for nid, (label, props) in self.nodes.items():
            for key in ("name", "num", "project_num"):
                v = props.get(key)
                if v:
                    self.name_index.setdefault(v, nid)
        self.project_names = [p["name"] for p in self.label_nodes["Project"]]
        self.category_names = [c["name"] for c in self.label_nodes["Category"]]
        self.region_names = [r["name"] for r in self.label_nodes["Region"]]
        # 项目名主干（去掉“（xxx）”限定），用于问句关键词抽取，如“剪纸（蔚县剪纸）”→“剪纸”
        terms = set()
        for p in self.label_nodes["Project"]:
            base = re.sub(r"[（(].*?[)）]", "", p.get("name") or "").strip()
            if len(base) >= 2:
                terms.add(base)
        self.name_terms = sorted(terms, key=len, reverse=True)

    def lookup(self, name):
        if name in self.name_index:
            return self.name_index[name]
        # 精确包含匹配（优先短词，降低歧义）
        cands = [n for n in self.name_index if name and name in n]
        if cands:
            return self.name_index[min(cands, key=len)]
        return None

    # ---- 图算法 ----
    def neighbors(self, nid, edge_label=None, direction="out"):
        arr = self.adj[nid] if direction == "out" else self.radj[nid]
        return [(nb, l, p) for nb, l, p in arr if edge_label is None or l == edge_label]

    def shortest_path(self, src, dst, max_hops=6, undirected=True):
        """最短路径；默认无向遍历（关联分析语义：关系不分方向）。"""
        q = deque([[src]])
        seen = {src}
        while q:
            path = q.popleft()
            cur = path[-1]
            if cur == dst:
                return path
            if len(path) - 1 >= max_hops:
                continue
            nbs = list(self.adj[cur]) + (list(self.radj[cur]) if undirected else [])
            for nb, l, p in nbs:
                if nb not in seen:
                    seen.add(nb)
                    q.append(path + [nb])
        return None

    def pagerank(self, top=10, iterations=20, damp=0.85):
        ids = list(self.nodes)
        n = len(ids)
        idx = {x: i for i, x in enumerate(ids)}
        rank = {x: 1.0 / n for x in ids}
        outdeg = {}
        for s in ids:
            nbs = [nb for nb, l, p in self.adj[s]]
            outdeg[s] = nbs
        for _ in range(iterations):
            new = {x: (1 - damp) / n for x in ids}
            for s in ids:
                nbs = outdeg.get(s, [])
                if not nbs:
                    for x in ids:
                        new[x] += damp * rank[s] / n
                else:
                    for nb in nbs:
                        new[nb] += damp * rank[s] / len(nbs)
            rank = new
        return sorted(rank.items(), key=lambda kv: kv[1], reverse=True)[:top]

    def degree_centrality(self, top=10, label="Project"):
        """度数中心性：默认仅统计指定标签（Project）节点，避免枢纽类别/批次干扰。"""
        deg = []
        for item in self.label_nodes.get(label, []):
            nid = item["id"]
            deg.append((nid, len(self.adj[nid]) + len(self.radj[nid])))
        return sorted(deg, key=lambda kv: kv[1], reverse=True)[:top]

    def communities(self, max_components=8):
        """基于 SHARES_UNIT_WITH 共保护关系的社区发现（同一机构统筹保护的项目簇）。

        该关系由 PROTECTED_BY 事实聚合而来，社区即“同一保护单位下的项目群体”，
        对非遗保护实践有直接业务含义（可据此梳理机构保护谱系）。
        """
        proj_graph = defaultdict(set)
        for s, d, p in self.edges_by_label.get("SHARES_UNIT_WITH", []):
            proj_graph[s].add(d)
            proj_graph[d].add(s)
        seen = set()
        comps = []
        for item in self.label_nodes["Project"]:
            pid = item["id"]
            if pid in seen:
                continue
            comp, q = [], deque([pid])
            seen.add(pid)
            while q:
                cur = q.popleft()
                comp.append(cur)
                for nb in proj_graph.get(cur, ()):
                    if nb not in seen:
                        seen.add(nb)
                        q.append(nb)
            if len(comp) > 1:
                comps.append(comp)
        comps.sort(key=len, reverse=True)
        return comps[:max_components]


class GraphRAGEngine:
    def __init__(self, use_tugraph=True):
        self.store = GraphStore()
        self.llm = LLM()
        self.use_tugraph = use_tugraph
        self.tg = None
        if use_tugraph:
            try:
                self.tg = TuGraphClient()
                self.tg.login()
            except Exception:
                self.tg = None   # TuGraph 未启动时降级到本地同源图

    def ensure_tugraph(self):
        """启动顺序不确定时（如 docker compose 先行启动应用）允许按请求重连。"""
        if self.tg is not None or not self.use_tugraph:
            return
        try:
            client = TuGraphClient()
            client.login()
            self.tg = client
        except Exception:
            self.tg = None

    def _needs_context(self, question):
        """判断问句是否依赖上一轮实体（指代/省略），避免新话题被历史实体劫持。"""
        return bool(re.search(r"(它|它们|这个项目|该项目|这些项目|上述|刚才|前面|该批|其申报)", question))

    # -------- 1. 问题理解 --------
    STOPWORDS = {"哪些", "什么", "怎么", "多少", "是否", "项目", "非遗", "遗产", "国家", "级",
                 "介绍", "相关", "信息", "情况", "属于", "类别", "地区", "单位", "保护", "有哪些",
                 "分别", "列表", "查询", "请问", "一下", "关于", "的", "吗", "呢", "？", "?", "和", "与",
                 "类", "代表性", "名录"}

    def extract_keyword(self, question):
        """从问句中提取核心检索词：优先命中项目名词典主干，其次去停用词取最长片段。"""
        for term in self.store.name_terms:
            if term in question and term not in self.STOPWORDS:
                return term
        s = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]+", " ", question)
        for w in sorted(self.STOPWORDS, key=len, reverse=True):
            s = s.replace(w, " ")
        parts = [p for p in s.split() if len(p) >= 2 and p not in self.STOPWORDS]
        return max(parts, key=len) if parts else ""

    def recognize_entities(self, question):
        found = []
        # 收集多个项目实体（最长优先）+ 嵌套去重，支持两项目路径分析
        matched_projects = []
        covered = set()
        for name in sorted(self.store.name_index.keys(), key=len, reverse=True):
            if len(name) >= 2 and name in question:
                # 若该名称已被更长名称覆盖则跳过
                if any(name != longer and name in longer for longer in covered):
                    continue
                covered.add(name)
                nid = self.store.name_index[name]
                label, props = self.store.nodes[nid]
                if label == "Project":
                    matched_projects.append({"text": name, "id": nid, "label": label})
                if len(matched_projects) >= 4:
                    break
        found.extend(matched_projects[:1])  # 主实体仅取一个，避免抢占单实体问答
        if any(k in question for k in ("路径", "关联", "怎么联系", "几跳", "连通")):
            found.extend(matched_projects[1:])  # 路径意图时补充第二实体
        for c in self.store.category_names:
            if c in question:
                found.append({"text": c, "id": c, "label": "Category"})
        for r in self.store.region_names:
            if len(r) >= 2 and r in question:
                found.append({"text": r, "id": r, "label": "Region"})
                break
        # 批次实体
        for b in self.store.label_nodes["Batch"]:
            if b["name"] in question:
                found.append({"text": b["name"], "id": b["id"], "label": "Batch"})
        # 保护单位实体（较长者优先，限制数量）
        unit_hits = 0
        for u in self.store.label_nodes["ProtectionUnit"]:
            un = u["name"]
            if len(un) >= 4 and un in question:
                found.append({"text": un, "id": u["id"], "label": "ProtectionUnit"})
                unit_hits += 1
                if unit_hits >= 3:
                    break
        return found[:10]

    def detect_intent(self, question):
        intents = []
        if any(k in question for k in ("最短路径", "关联路径", "怎么联系", "几跳", "连通路径")):
            intents.append("path")
        if any(k in question for k in ("中心", "最重要", "核心", "排行", "最多", "排名",
                                       "关联度最高", "最关联", "枢纽", "度数")):
            intents.append("centrality")
        if any(k in question for k in ("社区", "聚类", "分类簇", "群体", "簇")):
            intents.append("community")
        if any(k in question for k in ("多个地区", "多地", "跨地区", "联合申报")):
            intents.append("multi_region")
        if any(k in question for k in ("多少个申报地区", "覆盖多少", "地区数量", "多少个地区", "几个申报地区")):
            intents.append("region_stat")
        if any(k in question for k in ("哪些", "有哪些", "多少", "分别", "列出", "介绍", "是什么", "哪个")):
            intents.append("qa")
        return intents or ["qa"]

    def text2cypher(self, question):
        """LLM 生成 Cypher；无 Key 时用模板兜底。"""
        schema_hint = ("节点标签: Project(id,name,num,intro,source), Category(name), Region(name,province), "
                       "ProtectionUnit(name), Batch(name,year), ProjectType(name). "
                       "关系: BELONGS_TO(Project->Category), DECLARED_IN(Project->Region), "
                       "PROTECTED_BY(Project->ProtectionUnit), IN_BATCH(Project->Batch), "
                       "TYPE_OF(Project->ProjectType), LOCATED_IN(Region->Region), "
                       "SHARES_UNIT_WITH(Project->Project, 属性 unit 为共同保护单位). "
                       "只写只读查询，必须包含 LIMIT。")
        prompt = ("根据下面的 TuGraph 4.5 schema 写一个只读 Cypher 查询回答问题，只输出 Cypher 语句本身。\n"
                  "硬性约束：① 只允许 MATCH / WHERE / RETURN / WITH / ORDER BY / LIMIT；"
                  "② 禁止 OPTIONAL MATCH、CALL、UNION、子查询与任何写操作；③ 字符串用单引号；"
                  "④ 必须带 LIMIT（≤50）；⑤ 只查询属性，不要使用 substring 等函数；"
                  "⑥ 只使用一条 MATCH，多处模式用逗号并列，过滤条件统一放在 MATCH 之后的 WHERE。\n"
                  "示例：MATCH (p:Project)-[:BELONGS_TO]->(c:Category), (p)-[:IN_BATCH]->(b:Batch) "
                  "WHERE c.name='传统戏剧' RETURN b.name AS batch, count(p) AS num LIMIT 50\n"
                  "schema: %s\n问题:%s" % (schema_hint, question))
        ans, meta = self.llm.chat("你是Cypher专家，只输出Cypher语句。", prompt)
        if ans and "MATCH" in ans.upper():
            cy = re.sub(r"```cypher|```", "", ans, flags=re.I).strip()
            return cy, meta
        # 规则兜底：名称检索
        m = re.search(r"含[“\"]?(.+?)[”\"]?的?项目|关于(.+?)(的)?项目", question)
        kw = None
        for c in self.store.category_names + self.store.region_names:
            if c in question:
                kw = c
                break
        if kw:
            return ("MATCH (p:Project)-[:BELONGS_TO]->(c:Category) WHERE c.name='%s' "
                    "RETURN p.name AS name,p.num AS num,p.source AS source LIMIT 20" % kw,
                    {"mode": "template"})
        return "MATCH (p:Project) RETURN p.name AS name LIMIT 10", {"mode": "template"}

    # -------- 2. 图谱检索 --------
    def retrieve(self, question, intents, entities, history=None):
        evidence = []
        subgraphs = []
        main_id = None
        for ent in entities:
            if ent["label"] == "Project":
                main_id = ent["id"]
                break
        # 若多轮上下文中提到了项目，尝试延续（仅在问句含指代、无新实体时）
        if not main_id and history and self._needs_context(question):
            for h in reversed(history[-3:]):
                for ent in self.recognize_entities(h.get("user", "")):
                    if ent["label"] == "Project":
                        main_id = ent["id"]
                        break
                if main_id:
                    break

        # 路径分析
        if "path" in intents and len(entities) >= 2:
            projs = [e["id"] for e in entities if e["label"] == "Project"]
            if len(projs) >= 2:
                path = self.store.shortest_path(projs[0], projs[1])
                if path:
                    names = [self.store.nodes[n][1].get("name", n) for n in path]
                    evidence.append({"type": "path", "hops": len(path) - 1, "chain": names})
                    subgraphs.append(path)

        # 中心性/社区
        if "centrality" in intents:
            top = self.store.degree_centrality(8)
            rows = [{"project": self.store.nodes[n][1].get("name", n), "degree": d} for n, d in top]
            evidence.append({"type": "centrality", "rows": rows})
        if "community" in intents:
            comps = self.store.communities(5)
            evidence.append({"type": "community",
                             "sizes": [len(c) for c in comps],
                             "samples": [[self.store.nodes[n][1].get("name", n) for n in c[:6]] for c in comps]})
        if "multi_region" in intents:
            cnt = {}
            for s, d, p in self.store.edges_by_label.get("DECLARED_IN", []):
                cnt[s] = cnt.get(s, 0) + 1
            top = sorted(cnt.items(), key=lambda kv: kv[1], reverse=True)[:10]
            evidence.append({"type": "multi_region",
                             "items": [{"name": self.store.nodes[pid][1].get("name", pid), "regions": c}
                                       for pid, c in top]})
        if "region_stat" in intents:
            evidence.append({"type": "stat", "label": "Region",
                             "count": len(self.store.label_nodes["Region"]), "desc": "申报地区总数"})

        # 实体邻域子图 + 证据
        if main_id:
            label, props = self.store.nodes[main_id]
            evidence.append({"type": "entity", "id": main_id, "label": label,
                             "name": props.get("name"), "attrs": props})
            rels = []
            for nb, l, p in self.store.neighbors(main_id):
                nlabel, nprops = self.store.nodes[nb]
                rels.append({"edge": l, "target": nprops.get("name", nb), "target_label": nlabel})
            for nb, l, p in self.store.radj[main_id]:
                nlabel, nprops = self.store.nodes[nb]
                rels.append({"edge": l, "source": nprops.get("name", nb), "source_label": nlabel})
            evidence.append({"type": "relations", "center": props.get("name"), "items": rels[:40]})
            subgraphs.append([main_id] + [nb for nb, l, p in self.store.neighbors(main_id)][:30])
            # 多跳：与中心项目由同一保护单位保护的其它项目
            if any(k in question for k in ("同一保护单位", "共同保护", "同一个单位", "同保护单位")):
                units = [nb for nb, l, p in self.store.neighbors(main_id) if l == "PROTECTED_BY"]
                co = []
                for u in units:
                    for pid, l2, p2 in self.store.radj.get(u, []):
                        if l2 == "PROTECTED_BY" and pid != main_id:
                            co.append(self.store.nodes[pid][1].get("name"))
                evidence.append({"type": "unit_list", "unit": self.store.nodes[units[0]][1].get("name") if units else "",
                                 "projects": list(dict.fromkeys(co))[:60], "count": len(set(co))})
        else:
            # 检索优先级：批次实体 > 保护单位实体 > 地区实体 > 类别实体 > 关键词子串匹配
            matched = []
            batch_ents = [e for e in entities if e["label"] == "Batch"]
            unit_ents = [e for e in entities if e["label"] == "ProtectionUnit"]
            region_ents = [e for e in entities if e["label"] == "Region"]
            cat_ents = [e for e in entities if e["label"] == "Category"]

            # 批次：统计/列出该批次项目
            if batch_ents:
                bnames = [e["text"] for e in batch_ents]
                bp = [p for p in self.store.label_nodes["Project"]
                      if any(l == "IN_BATCH" and self.store.nodes[nb][1].get("name") in bnames
                             for nb, l, p2 in self.store.adj.get(p["id"], []))]
                evidence.append({"type": "batch_list", "batches": bnames,
                                 "projects": [x.get("name") for x in bp[:60]], "count": len(bp)})
                matched = bp

            # 保护单位：列出其保护的项目
            if not matched and unit_ents:
                uname = unit_ents[0]["text"]
                up = [p for p in self.store.label_nodes["Project"]
                      if any(l == "PROTECTED_BY" and self.store.nodes[nb][1].get("name") == uname
                             for nb, l, p2 in self.store.adj.get(p["id"], []))]
                evidence.append({"type": "unit_list", "unit": uname,
                                 "projects": [x.get("name") for x in up[:60]], "count": len(up)})
                matched = up
            if region_ents:
                rname = region_ents[0]["text"]
                # 直接申报该地区 或 隶属于该省的下级地区
                target_regions = {rname}
                for nb, l, p in self.store.adj.get(rname, []):
                    if l == "LOCATED_IN":
                        pass
                for src, l, p in self.store.radj.get(rname, []):
                    if l == "LOCATED_IN":
                        target_regions.add(src)
                for pid in list(self.store.adj):
                    for nb, l, p in self.store.adj.get(pid, []):
                        if l == "DECLARED_IN" and nb in target_regions:
                            matched.append(self.store.nodes[pid][1])
                            break
            if not matched and cat_ents:
                cname = cat_ents[0]["text"]
                matched = [p for p in self.store.label_nodes["Project"]
                           if any(l == "BELONGS_TO" and self.store.nodes[nb][1].get("name") == cname
                                  for nb, l, p2 in self.store.adj.get(p["id"], []))]
            if not matched:
                kw = self.extract_keyword(question)
                if kw and len(kw) >= 2:
                    # 项目名匹配优先；无名称命中时才回退到简介全文匹配
                    matched = [p for p in self.store.label_nodes["Project"]
                               if kw in (p.get("name") or "")]
                    if not matched:
                        matched = [p for p in self.store.label_nodes["Project"]
                                   if kw in (p.get("intro") or "")][:40]
            seen_names = set()
            for p in matched:
                key = (p.get("name"), p.get("num"))
                if key in seen_names:
                    continue
                seen_names.add(key)
                evidence.append({"type": "project", "name": p.get("name"), "num": p.get("num"),
                                 "intro": (p.get("intro") or "")[:300], "source": p.get("source")})
                if len(evidence) >= 20:
                    break
        return evidence, subgraphs

    # -------- 2b. 基于 TuGraph 的真实检索（核心路径）--------
    def _cy(self, script):
        """执行 Cypher，返回字典行；失败返回空列表（不外抛，保证服务可用）。"""
        try:
            return self.tg.query(script)
        except Exception as e:
            self.last_cypher_error = str(e)[:200]
            return []

    def retrieve_tugraph(self, question, intents, entities, history=None):
        """全部检索经 TuGraph Cypher 完成，证据来自真实图数据库。"""
        evidence = []
        subgraphs = []
        self.last_cypher_used = []
        executed = self.last_cypher_used

        def run(script, tag):
            self.last_cypher_used.append({"purpose": tag, "cypher": script})
            return self._cy(script)

        projs = [e for e in entities if e["label"] == "Project"]
        main = projs[0] if projs else None
        # 多轮上下文延续（仅指代型追问）
        if not main and history and self._needs_context(question):
            for h in reversed(history[-3:]):
                pe = [e for e in self.recognize_entities(h.get("user", "")) if e["label"] == "Project"]
                if pe:
                    main = pe[0]
                    break
        main_name = main["text"] if main else None

        # ---- 指代型追问：把上一轮的项目集合作为本轮检索约束 ----
        cat_done = False
        is_cat_q = any(k in question for k in ("门类", "类别", "属于哪", "哪一类", "什么类"))
        if not main_name and is_cat_q and history:
            prev_kw = ""
            for h in reversed(history[-3:]):
                k = self.extract_keyword(h.get("user", ""))
                if k:
                    prev_kw = k
                    break
            if prev_kw:
                cy = ("MATCH (p:Project)-[:BELONGS_TO]->(c:Category) WHERE p.name CONTAINS '%s' "
                      "RETURN c.name AS category, count(p) AS cnt LIMIT 10" % prev_kw)
                rows = run(cy, "上下文项目门类分布")
                if rows:
                    evidence.append({"type": "category_dist", "keyword": prev_kw,
                                     "items": [{"category": r.get("category"), "count": r.get("cnt")}
                                               for r in rows]})
                    cat_done = True
                cy2 = ("MATCH (p:Project)-[:BELONGS_TO]->(c:Category) WHERE p.name CONTAINS '%s' "
                       "RETURN p.name AS name, c.name AS category LIMIT 20" % prev_kw)
                rows2 = run(cy2, "上下文项目—门类对应")
                if rows2:
                    evidence.append({"type": "category_pairs", "keyword": prev_kw,
                                     "items": [{"name": x.get("name"), "category": x.get("category")}
                                               for x in rows2]})

        # ---- 图算法：中心性（度数，仅 Project）----
        if "centrality" in intents:
            cy = ("MATCH (p:Project)-[r]-() WITH p, count(r) AS deg "
                  "RETURN p.name AS project, deg ORDER BY deg DESC LIMIT 8")
            rows = run(cy, "度数中心性")
            if rows:
                evidence.append({"type": "centrality",
                                 "rows": [{"project": r.get("project"), "degree": r.get("deg", 0)} for r in rows]})

        if "region_stat" in intents:
            rows = run("MATCH (r:Region) RETURN count(r) AS regions", "申报地区总数")
            if rows:
                evidence.append({"type": "stat", "label": "Region",
                                 "count": rows[0].get("regions"), "desc": "申报地区总数"})
        # ---- 跨地区联合申报项目（多地共同申报）----
        if "multi_region" in intents:
            cy = ("MATCH (p:Project)-[:DECLARED_IN]->(r:Region) WITH p.name AS name, count(r) AS regions "
                  "WHERE regions > 1 RETURN name, regions ORDER BY regions DESC LIMIT 10")
            rows = run(cy, "跨地区联合申报项目")
            if rows:
                evidence.append({"type": "multi_region",
                                 "items": [{"name": r.get("name"), "regions": r.get("regions")} for r in rows]})
        if "community" in intents:
            cy = ("MATCH (a:Project)-[r:SHARES_UNIT_WITH]->(b:Project) "
                  "RETURN a.name AS a, b.name AS b, r.unit AS unit LIMIT 5000")
            rows = run(cy, "共保护关系边")
            if rows:
                parent = {}

                def find(x):
                    parent.setdefault(x, x)
                    while parent[x] != x:
                        parent[x] = parent[parent[x]]
                        x = parent[x]
                    return x

                def union(x, y):
                    rx, ry = find(x), find(y)
                    if rx != ry:
                        parent[ry] = rx

                units_of = defaultdict(Counter)
                for r in rows:
                    a, b = r.get("a"), r.get("b")
                    if not a or not b:
                        continue
                    union(a, b)
                    units_of[find(a)][r.get("unit") or ""] += 1
                comps = defaultdict(list)
                for name in list(parent):
                    comps[find(name)].append(name)
                ordered = sorted(comps.items(), key=lambda kv: len(kv[1]), reverse=True)[:5]
                evidence.append({
                    "type": "community",
                    "method": "同一保护单位共现关系（SHARES_UNIT_WITH）连通分量",
                    "sizes": [len(v) for _, v in ordered],
                    "samples": [v[:6] for _, v in ordered],
                    "units": [units_of[k].most_common(1)[0][0] if units_of[k] else "" for k, _ in ordered],
                })

        # ---- 两项目最短路径（TuGraph shortestPath）----
        if "path" in intents and len(projs) >= 2:
            a, b = projs[0]["text"], projs[1]["text"]
            cy = ("MATCH (a:Project{name:'%s'}), (b:Project{name:'%s'}) "
                  "CALL algo.shortestPath(a, b, {}) "
                  "YIELD nodeCount, totalCost, path RETURN nodeCount, totalCost, path LIMIT 1" % (a, b))
            rows = run(cy, "TuGraph最短路径算法")
            if rows:
                hops = rows[0].get("totalCost", 0)
                # path 为 V[id]/E[..] 交错串，解析顶点内部 id
                path_str = rows[0].get("path") or ""
                vids = re.findall(r"V\[(\d+)\]", path_str)
                chain = []
                for vid in vids[:12]:
                    nm = self._cy("MATCH (n) WHERE id(n)=%s RETURN n.name AS name LIMIT 1" % vid)
                    chain.append(nm[0].get("name") if nm else ("节点%s" % vid))
                if not chain:
                    chain = [a, b]
                evidence.append({"type": "path", "hops": hops, "chain": chain,
                                 "nodeCount": rows[0].get("nodeCount")})
                subgraphs.append(chain)

        # ---- 主项目实体 + 关系（TuGraph 查询）----
        if main_name:
            cy = ("MATCH (p:Project{name:'%s'}) RETURN p.id AS id, p.name AS name, p.num AS num, "
                  "p.intro AS intro, p.source AS source LIMIT 1" % main_name)
            rows = run(cy, "实体属性")
            if rows:
                r = rows[0]
                attrs = dict(r)
                evidence.append({"type": "entity", "id": r.get("id"), "label": "Project",
                                 "name": r.get("name"),
                                 "attrs": {"num": r.get("num"), "intro": r.get("intro"),
                                           "source": r.get("source")}})
            cy2 = ("MATCH (p:Project{name:'%s'})-[r]-(n) "
                   "RETURN type(r) AS edge, labels(n)[0] AS nlabel, n.name AS target LIMIT 40" % main_name)
            rel_rows = run(cy2, "实体一跳关系")
            rels = [{"edge": x.get("edge"), "target": x.get("target"), "target_label": x.get("nlabel")}
                    for x in rel_rows]
            if rels:
                evidence.append({"type": "relations", "center": main_name, "items": rels})
            # 同一保护单位多跳
            if any(k in question for k in ("同一保护单位", "共同保护", "同一个单位", "同保护单位")):
                cy3 = ("MATCH (p:Project{name:'%s'})-[:PROTECTED_BY]->(u:ProtectionUnit)"
                       "<-[:PROTECTED_BY]-(other:Project) "
                       "RETURN u.name AS unit, collect(DISTINCT other.name) AS projects LIMIT 1" % main_name)
                ur = run(cy3, "同保护单位多跳")
                if ur:
                    evidence.append({"type": "unit_list", "unit": ur[0].get("unit"),
                                     "projects": ur[0].get("projects") or [],
                                     "count": len(ur[0].get("projects") or [])})
        else:
            # ---- 无主实体：按批次/单位/地区/类别/关键词检索，均走 Cypher ----
            if cat_done:
                return evidence, subgraphs
            batch_ents = [e for e in entities if e["label"] == "Batch"]
            unit_ents = [e for e in entities if e["label"] == "ProtectionUnit"]
            region_ents = [e for e in entities if e["label"] == "Region"]
            cat_ents = [e for e in entities if e["label"] == "Category"]
            got = False
            if batch_ents:
                b = batch_ents[0]["text"]
                cy = ("MATCH (p:Project)-[:IN_BATCH]->(b:Batch{name:'%s'}) "
                      "RETURN p.name AS name LIMIT 60" % b)
                rows = run(cy, "按批次检索")
                names = [r.get("name") for r in rows]
                evidence.append({"type": "batch_list", "batches": [b], "projects": names, "count": len(names)})
                got = bool(rows)
            if not got and unit_ents:
                u = unit_ents[0]["text"]
                cy = ("MATCH (p:Project)-[:PROTECTED_BY]->(u:ProtectionUnit{name:'%s'}) "
                      "RETURN p.name AS name LIMIT 60" % u)
                rows = run(cy, "按保护单位检索")
                names = [r.get("name") for r in rows]
                evidence.append({"type": "unit_list", "unit": u, "projects": names, "count": len(names)})
                got = bool(rows)
            if not got and region_ents:
                rg = region_ents[0]["text"]
                cy = ("MATCH (p:Project)-[:DECLARED_IN]->(r:Region) "
                      "WHERE r.name='%s' OR r.province='%s' "
                      "RETURN DISTINCT p.name AS name, p.num AS num LIMIT 30" % (rg, rg))
                rows = run(cy, "按地区检索")
                for r in rows[:20]:
                    evidence.append({"type": "project", "name": r.get("name"), "num": r.get("num"),
                                     "intro": "", "source": ""})
                got = bool(rows)
            if not got and cat_ents:
                cn = cat_ents[0]["text"]
                cy = ("MATCH (p:Project)-[:BELONGS_TO]->(c:Category{name:'%s'}) "
                      "RETURN p.name AS name, p.num AS num, p.source AS source LIMIT 20" % cn)
                rows = run(cy, "按类别检索")
                for r in rows:
                    evidence.append({"type": "project", "name": r.get("name"), "num": r.get("num"),
                                     "intro": "", "source": r.get("source")})
                got = bool(rows)
            if not got and "region_stat" not in intents:
                kw = self.extract_keyword(question)
                if kw and len(kw) >= 2:
                    cy = ("MATCH (p:Project) WHERE p.name CONTAINS '%s' "
                          "RETURN p.name AS name, p.num AS num, p.intro AS intro, p.source AS source LIMIT 20" % kw)
                    rows = run(cy, "关键词名称检索")
                    if not rows:
                        cy2 = ("MATCH (p:Project) WHERE p.intro CONTAINS '%s' "
                               "RETURN p.name AS name, p.num AS num, p.intro AS intro, p.source AS source LIMIT 20" % kw)
                        rows = run(cy2, "关键词简介检索")
                    for r in rows:
                        evidence.append({"type": "project", "name": r.get("name"), "num": r.get("num"),
                                         "intro": (r.get("intro") or "")[:300], "source": r.get("source")})
                    # 追问保护单位：补充“项目—保护单位”对应关系，避免只能回答项目清单
                    if rows and any(k in question for k in ("保护单位", "共同保护", "同一个单位", "同保护单位")):
                        cy3 = ("MATCH (p:Project)-[:PROTECTED_BY]->(u:ProtectionUnit) "
                               "WHERE p.name CONTAINS '%s' RETURN p.name AS project, u.name AS unit LIMIT 30" % kw)
                        pr = run(cy3, "项目—保护单位对应")
                        if pr:
                            evidence.append({"type": "unit_pairs",
                                             "items": [{"project": x.get("project"), "unit": x.get("unit")} for x in pr]})
        return evidence, subgraphs

    # -------- 3. 上下文组织 --------
    def build_context(self, question, evidence):
        lines = []
        n = 0
        for ev in evidence:
            n += 1
            tag = "[证据%d]" % n
            if ev["type"] == "entity":
                attrs = ev["attrs"]
                lines.append("%s 实体:%s(%s) 编号:%s 简介:%s" %
                             (tag, ev["name"], ev["label"], attrs.get("num", ""),
                              (attrs.get("intro") or "")[:400]))
            elif ev["type"] == "relations":
                rows = ev["items"][:15]
                lines.append("%s %s 的关联关系: %s" %
                             (tag, ev["center"], "；".join(
                                 (r.get("edge", "") + "→" + str(r.get("target", r.get("source", "")))) for r in rows)))
            elif ev["type"] == "path":
                lines.append("%s 最短路径(%d跳): %s" % (tag, ev["hops"], " → ".join(ev["chain"])))
            elif ev["type"] == "centrality":
                lines.append("%s 中心性Top: %s" % (tag, ", ".join(
                    "%s(%d)" % (r["project"], r["degree"]) for r in ev["rows"][:10])))
            elif ev["type"] == "stat":
                lines.append("%s %s：%s" % (tag, ev.get("desc", "统计"), ev.get("count")))
            elif ev["type"] == "unit_pairs":
                lines.append("%s 项目—保护单位对应：%s" % (
                    tag, "；".join("%s→%s" % (i["project"], i["unit"]) for i in ev["items"][:15])))
            elif ev["type"] == "category_dist":
                lines.append("%s 与“%s”相关项目的门类分布:%s" % (
                    tag, ev.get("keyword"), "、".join("%s(%d个)" % (i["category"], i["count"])
                                                      for i in ev["items"])))
            elif ev["type"] == "category_pairs":
                lines.append("%s 项目—门类对应:%s" % (
                    tag, "；".join("%s→%s" % (i["name"], i["category"]) for i in ev["items"][:12])))
            elif ev["type"] == "multi_region":
                lines.append("%s 跨地区联合申报项目（按申报地区数降序）:%s" % (
                    tag, "、".join("%s(%d地)" % (i["name"], i["regions"]) for i in ev["items"])))
            elif ev["type"] == "community":
                lines.append("%s 社区(%s): 规模%s；样例:%s" %
                             (tag, ev.get("method", "社区"), ev["sizes"], ev["samples"][:2]))
            elif ev["type"] == "text2cypher":
                rows = ev["rows"]
                preview = "；".join("，".join("%s=%s" % (k, v) for k, v in list(r.items())[:3]) for r in rows[:5])
                lines.append("%s Text2Cypher 查询返回 %d 行，示例:%s" % (tag, ev["count"], preview))
            elif ev["type"] == "project":
                lines.append("%s 项目:%s 编号:%s 简介:%s 来源:%s" %
                             (tag, ev["name"], ev["num"], ev["intro"][:220], ev["source"]))
            elif ev["type"] == "batch_list":
                lines.append("%s 批次%s共 %d 个项目，例如:%s" %
                             (tag, "/".join(ev["batches"]), ev["count"], "、".join(ev["projects"][:15])))
            elif ev["type"] == "unit_list":
                lines.append("%s 保护单位“%s”关联 %d 个项目:%s" %
                             (tag, ev["unit"], ev["count"], "、".join(ev["projects"][:15])))
            t2c = ev.get("text2cypher")
            if t2c:
                preview = "；".join("，".join("%s=%s" % (k, v) for k, v in list(r.items())[:3])
                                   for r in t2c["rows"][:5])
                lines.append("%s 补充：该问题由大模型生成的 Cypher 查询返回 %d 行，示例:%s" %
                             (tag, t2c["count"], preview))
        return "\n".join(lines), n

    # -------- 4. 答案生成（含拒答与一致性评价）--------
    def generate(self, question, evidence, context, n_evidence, history=None):
        # 无依据拒答：证据为空或仅为兜底空结果
        if not evidence:
            return ("根据现有图谱证据无法确定该问题的答案。", {
                "mode": "refuse", "reason": "无相关证据", "groundedness": 0.0})
        user = "问题:%s\n\n【图谱证据】\n%s\n\n请基于证据回答。" % (question, context)
        ans, meta = self.llm.chat(SYSTEM_PROMPT, user)
        if ans:
            cited = len(re.findall(r"\[证据\d+\]", ans))
            grounded = round(min(cited / max(n_evidence, 1), 1.0), 3)
            meta["groundedness"] = grounded
            meta["cited_evidence"] = cited
            return ans, meta
        # 降级：结构化答案（基于证据，不编造）
        parts = []
        if any(e["type"] == "centrality" for e in evidence):
            ev = [e for e in evidence if e["type"] == "centrality"][0]
            parts.append("图谱中关联度最高的项目为：" + "、".join(
                "%s(度%d)" % (r["project"], r["degree"]) for r in ev["rows"][:8]) + "。[证据1]")
        if any(e["type"] == "path" for e in evidence):
            ev = [e for e in evidence if e["type"] == "path"][0]
            parts.append("两者在图上的关联路径（%d跳）为：%s。[证据2]" %
                         (ev["hops"], " → ".join(ev["chain"])))
        if any(e["type"] == "stat" for e in evidence):
            ev = [e for e in evidence if e["type"] == "stat"][0]
            parts.append("图谱共覆盖 %s 个%s。[证据1]" % (ev["count"], ev.get("desc", "实体")))
        if any(e["type"] == "unit_pairs" for e in evidence):
            ev = [e for e in evidence if e["type"] == "unit_pairs"][0]
            parts.append("相关项目及其保护单位：" + "；".join(
                "%s→%s" % (i["project"], i["unit"]) for i in ev["items"][:10]) + "。[证据1]")
        if any(e["type"] == "category_dist" for e in evidence):
            ev = [e for e in evidence if e["type"] == "category_dist"][0]
            parts.append("与“%s”相关的项目分布在以下门类：%s。[证据1]" % (
                ev.get("keyword"), "、".join("%s（%d 个）" % (i["category"], i["count"])
                                            for i in ev["items"])))
            pairs = [e for e in evidence if e["type"] == "category_pairs"]
            if pairs:
                parts.append("逐项对应关系：" + "；".join(
                    "%s→%s" % (i["name"], i["category"]) for i in pairs[0]["items"][:10]) + "。[证据2]")
        if any(e["type"] == "multi_region" for e in evidence):
            ev = [e for e in evidence if e["type"] == "multi_region"][0]
            parts.append("存在多个地区联合申报的项目，申报地区数最多的是：%s。[证据1]" %
                         "、".join("%s（%d 个地区）" % (i["name"], i["regions"]) for i in ev["items"][:10]))
        if any(e["type"] == "community" for e in evidence):
            ev = [e for e in evidence if e["type"] == "community"][0]
            sizes = ev.get("sizes", [])
            parts.append("基于同一保护单位共现关系（SHARES_UNIT_WITH）识别出 %d 个项目簇，规模分别为：%s。[证据1]" %
                         (len(sizes), "、".join(str(s) for s in sizes)))
            samples = ev.get("samples", [])
            if samples:
                parts.append("最大项目簇代表项目：" + "、".join(samples[0][:8]) + "。[证据2]")
        ent = [e for e in evidence if e["type"] == "entity"]
        if ent:
            e = ent[0]
            parts.append("“%s”（编号%s）属于国家级非遗项目，其简介为：%s。[证据1]" %
                         (e["name"], e["attrs"].get("num", ""), (e["attrs"].get("intro") or "")[:200]))
        rel = [e for e in evidence if e["type"] == "relations"]
        if rel:
            rows = rel[0]["items"][:8]
            parts.append("主要关联：" + "；".join(
                r.get("edge", "") + " " + str(r.get("target", r.get("source", ""))) for r in rows) + "。[证据2]")
        projs = [e for e in evidence if e["type"] == "project"]
        if projs:
            parts.append("检索到相关项目：" + "、".join(p["name"] for p in projs[:8]) + "。[证据1]")
            parts.append("代表项目简介：" + (projs[0]["intro"] or "")[:180] + "（来源：%s）[证据1]" % projs[0]["source"])
        for bl in [e for e in evidence if e["type"] == "batch_list"]:
            parts.append("批次%s共有 %d 个国家级非遗项目，包括：%s。[证据1]" %
                         ("、".join(bl["batches"]), bl["count"], "、".join(bl["projects"][:10])))
        for ul in [e for e in evidence if e["type"] == "unit_list"]:
            if ul["count"]:
                parts.append("保护单位“%s”关联 %d 个项目，包括：%s。[证据1]" %
                             (ul["unit"], ul["count"], "、".join(ul["projects"][:10])))
        if not parts:
            parts.append("根据现有图谱证据，未能找到充分依据回答该问题。")
        return "\n".join(parts), {"mode": "structured", "groundedness": 1.0, "cited_evidence": len(parts)}

    # -------- 主流程 --------
    def answer(self, question, history=None):
        self.ensure_tugraph()
        intents = self.detect_intent(question)
        entities = self.recognize_entities(question)
        cypher, t2c_meta = self.text2cypher(question)
        # 真实基于 TuGraph 检索；仅在 TuGraph 不可用时使用本地同源图降级
        if self.tg is not None:
            evidence, subgraphs = self.retrieve_tugraph(question, intents, entities, history)
            retrieval_source = "tugraph"
            executed = getattr(self, "last_cypher_used", [])
        else:
            evidence, subgraphs = self.retrieve(question, intents, entities, history)
            retrieval_source = "local-fallback"
            executed = []
        # ---- Text2Cypher：大模型生成查询 → 只读校验 → 真实执行 → 结果作为补充证据 ----
        t2c_info = {"cypher": cypher, "executed": False, "rows": 0, "rows_preview": []}
        ok, reason, cy_norm = guard_readonly(cypher)
        t2c_info["guard"] = reason
        t2c_info["cypher"] = cy_norm
        if ok and self.tg is not None:
            try:
                rows = self.tg.query(cy_norm)[:20]
                t2c_info["executed"] = True
                t2c_info["rows"] = len(rows)
                t2c_info["rows_preview"] = rows[:5]
                if rows:
                    # 只有问句识别到图谱实体时才把生成查询结果并入证据，
                    # 避免“今天天气怎么样”这类图谱无关问题因 T2C 返回全局统计而被误判为有据可答。
                    # 结果挂在已有证据项下（不新增证据编号），保证 [证据n] 与答案引用一一对应。
                    if entities and evidence:
                        host = next((e for e in evidence if e["type"] in ("entity", "relations", "project")), evidence[0])
                        host["text2cypher"] = {"cypher": cy_norm, "rows": rows[:8], "count": len(rows)}
                        executed.append({"purpose": "Text2Cypher（大模型生成查询，只读校验通过）", "cypher": cy_norm})
            except Exception as e:
                t2c_info["error"] = str(e)[:200]
        context, n = self.build_context(question, evidence)
        ans, gen_meta = self.generate(question, evidence, context, n, history)
        # 冲突提示（同名项目多来源）
        conflicts = []
        names = [e.get("name") for e in evidence if e.get("type") in ("project", "entity") and e.get("name")]
        dup = [k for k, v in Counter(names).items() if v > 1]
        if dup:
            conflicts = dup
        return {
            "question": question,
            "answer": ans,
            "intent": intents,
            "entities": entities,
            "cypher": cypher,
            "text2cypher_meta": t2c_meta,
            "retrieval_source": retrieval_source,
            "executed_cypher": executed,
            "evidence": evidence,
            "evidence_count": n,
            "subgraphs": subgraphs,
            "answer_meta": gen_meta,
            "text2cypher": t2c_info,
            "conflicts": conflicts,
            "has_basis": len(evidence) > 0,
        }


if __name__ == "__main__":
    eng = GraphRAGEngine(use_tugraph=False)
    r = eng.answer("昆曲属于哪个类别？有哪些相关信息？")
    print(json.dumps(r, ensure_ascii=False, indent=2)[:3000])
