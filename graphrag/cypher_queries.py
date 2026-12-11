# -*- coding: utf-8 -*-
"""
面向真实业务场景的 Cypher 查询集（13 种典型 + 6 种多跳）
每条查询包含：业务问题、Cypher、业务含义说明、结果证据字段。
可直接运行，输出 JSON 证据。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tugraph_client import TuGraphClient

# ============ 典型查询（单跳/聚合/过滤）============
QUERIES = [
    {
        "id": "Q01", "type": "典型", "name": "十大门类项目数量分布",
        "question": "国家级非遗十大门类各有多少个项目？",
        "cypher": "MATCH (p:Project)-[:BELONGS_TO]->(c:Category) RETURN c.name AS category, count(p) AS cnt ORDER BY cnt DESC",
        "meaning": "统计各门类项目规模，支撑文化资源结构分析。",
        "evidence": ["category", "cnt"],
    },
    {
        "id": "Q02", "type": "典型", "name": "项目名称模糊检索",
        "question": "名称中含“剪纸”的非遗项目有哪些？",
        "cypher": "MATCH (p:Project) WHERE p.name CONTAINS '剪纸' RETURN p.name AS name, p.num AS num, p.source AS source LIMIT 50",
        "meaning": "关键词检索项目，返回官方编号与来源链接以便溯源。",
        "evidence": ["name", "num", "source"],
    },
    {
        "id": "Q03", "type": "典型", "name": "按地区查项目",
        "question": "浙江省申报的国家级非遗项目有哪些？",
        "cypher": "MATCH (p:Project)-[:DECLARED_IN]->(r:Region) WHERE r.province='浙江省' RETURN r.name AS region, p.name AS project, p.num AS num LIMIT 100",
        "meaning": "按省份聚合项目，支持地域文化画像。",
        "evidence": ["region", "project", "num"],
    },
    {
        "id": "Q04", "type": "典型", "name": "按批次查项目",
        "question": "第一批公布的国家级非遗项目有多少？",
        "cypher": "MATCH (p:Project)-[:IN_BATCH]->(b:Batch) WHERE b.name='第一批' RETURN b.year AS year, count(p) AS cnt",
        "meaning": "批次统计，反映名录扩容历史。",
        "evidence": ["year", "cnt"],
    },
    {
        "id": "Q05", "type": "典型", "name": "保护单位项目数排行",
        "question": "哪些保护单位负责的项目最多？",
        "cypher": "MATCH (p:Project)-[:PROTECTED_BY]->(u:ProtectionUnit) RETURN u.name AS unit, count(p) AS cnt ORDER BY cnt DESC LIMIT 20",
        "meaning": "发现重点保护机构，辅助资源调配。",
        "evidence": ["unit", "cnt"],
    },
    {
        "id": "Q06", "type": "典型", "name": "新增与扩展项目占比",
        "question": "新增项目和扩展项目各占多少？",
        "cypher": "MATCH (p:Project)-[:TYPE_OF]->(t:ProjectType) RETURN t.name AS type, count(p) AS cnt ORDER BY cnt DESC",
        "meaning": "分析名录扩展结构。",
        "evidence": ["type", "cnt"],
    },
    {
        "id": "Q07", "type": "典型", "name": "项目详情与证据",
        "question": "某项目的完整信息与来源？",
        "cypher": "MATCH (p:Project) WHERE p.name CONTAINS '昆曲' RETURN p.name AS name, p.num AS num, p.intro AS intro, p.source AS source LIMIT 5",
        "meaning": "返回项目正文与来源链接，作为GraphRAG答案证据。",
        "evidence": ["name", "num", "intro", "source"],
    },
    {
        "id": "Q08", "type": "典型", "name": "地区覆盖度统计",
        "question": "项目覆盖了多少个申报地区？",
        "cypher": "MATCH (r:Region)<-[:DECLARED_IN]-(p:Project) RETURN count(DISTINCT r) AS regions, count(p) AS declarations",
        "meaning": "衡量名录地域覆盖广度。",
        "evidence": ["regions", "declarations"],
    },
    {
        "id": "Q09", "type": "典型", "name": "最长简介项目",
        "question": "介绍最详细的项目（正文最长）？",
        "cypher": "MATCH (p:Project) RETURN p.name AS name, p.intro_len AS len ORDER BY len DESC LIMIT 10",
        "meaning": "筛选高信息量文本用于知识抽取与问答证据。",
        "evidence": ["name", "len"],
    },
    {
        "id": "Q10", "type": "典型", "name": "同名跨地区项目",
        "question": "哪些项目由多个地区共同申报？",
        "cypher": "MATCH (p:Project)-[:DECLARED_IN]->(r:Region) WITH p.name AS name, collect(r.name) AS rs WHERE size(rs)>1 RETURN name, rs LIMIT 30",
        "meaning": "识别跨区域共享文化遗产。",
        "evidence": ["name", "rs"],
    },
    {
        "id": "Q11", "type": "典型", "name": "门类-批次交叉",
        "question": "传统戏剧门类在各批次的数量？",
        "cypher": "MATCH (p:Project)-[:BELONGS_TO]->(c:Category), (p)-[:IN_BATCH]->(b:Batch) WHERE c.name='传统戏剧' RETURN b.name AS batch, b.year AS year, count(p) AS cnt ORDER BY year",
        "meaning": "交叉分析门类随时间的演化（兼容TuGraph 4.5：多模式+WHERE）。",
        "evidence": ["batch", "year", "cnt"],
    },
    {
        "id": "Q12", "type": "典型", "name": "门类覆盖校验（质量）",
        "question": "所有项目是否都挂到了门类上（数据质量校验）？",
        "cypher": "MATCH (p:Project)-[:BELONGS_TO]->(c:Category) RETURN count(DISTINCT p) AS projects_with_category, count(c) AS belongs_edges",
        "meaning": "数据质量校验：门类关联覆盖的项目数应等于项目总数（3610），与 Q01 门类合计交叉验证，确保没有孤立项目。",
        "evidence": ["projects_with_category", "belongs_edges"],
    },
    {
        "id": "Q13", "type": "典型", "name": "共保护项目簇（派生关系）",
        "question": "哪些项目与“剪纸”类项目由同一保护单位共同保护？",
        "cypher": "MATCH (p:Project)-[r:SHARES_UNIT_WITH]->(q:Project) WHERE p.name CONTAINS '剪纸' RETURN p.name AS project, r.unit AS unit, q.name AS related LIMIT 30",
        "meaning": "使用由 PROTECTED_BY 聚合的派生关系 SHARES_UNIT_WITH，快速定位同机构统筹保护的项目簇，支撑关联分析与社区发现。",
        "evidence": ["project", "unit", "related"],
    },
    # ============ 多跳关联查询 ============
    {
        "id": "M01", "type": "多跳", "name": "项目-地区-省份两跳",
        "question": "“剪纸”类项目的申报地区及其所属省份？",
        "cypher": "MATCH (p:Project)-[:DECLARED_IN]->(r:Region)-[:LOCATED_IN]->(prov:Region) WHERE p.name CONTAINS '剪纸' RETURN DISTINCT p.name AS project, r.name AS region, prov.name AS province LIMIT 50",
        "meaning": "2跳：项目→地区→省份，定位项目地理归属。",
        "evidence": ["project", "region", "province"],
    },
    {
        "id": "M02", "type": "多跳", "name": "同类项目推荐三跳",
        "question": "与某项目同门类的其他项目（经由类别再回来）？",
        "cypher": "MATCH (p:Project{name:'昆曲'})-[:BELONGS_TO]->(c:Category)<-[:BELONGS_TO]-(other:Project) RETURN DISTINCT c.name AS category, other.name AS related LIMIT 30",
        "meaning": "3跳：项目→类别→同类项目，实现 similarity 关联推荐。",
        "evidence": ["category", "related"],
    },
    {
        "id": "M03", "type": "多跳", "name": "同保护单位关联项目",
        "question": "与某项目由同一保护单位保护的其他项目？",
        "cypher": "MATCH (p:Project)-[:PROTECTED_BY]->(u:ProtectionUnit)<-[:PROTECTED_BY]-(other:Project) WHERE p.name CONTAINS '剪纸' RETURN u.name AS unit, collect(DISTINCT other.name) AS projects LIMIT 20",
        "meaning": "3跳：通过保护单位发现关联项目簇。",
        "evidence": ["unit", "projects"],
    },
    {
        "id": "M04", "type": "多跳", "name": "省份-门类偏好两跳聚合",
        "question": "某省在各门类的项目分布？",
        "cypher": "MATCH (prov:Region{name:'贵州省'})<-[:LOCATED_IN]-(r:Region)<-[:DECLARED_IN]-(p:Project)-[:BELONGS_TO]->(c:Category) RETURN c.name AS category, count(p) AS cnt ORDER BY cnt DESC",
        "meaning": "4跳路径聚合，刻画省份文化结构偏好。",
        "evidence": ["category", "cnt"],
    },
    {
        "id": "M05", "type": "多跳", "name": "两项目最短路径",
        "question": "两个项目之间在图中的关联路径？",
        "cypher": "MATCH (a:Project{name:'昆曲'}), (b:Project{name:'京剧'}) CALL algo.shortestPath(a, b, {}) YIELD nodeCount, totalCost, path RETURN nodeCount, totalCost, path",
        "meaning": "TuGraph 内置图算法 algo.shortestPath：nodeCount=路径顶点数，totalCost=跳数，path=V/E内部ID交错序列，解释两项目的知识关联链路。",
        "evidence": ["nodeCount", "totalCost", "path"],
    },
    {
        "id": "M06", "type": "多跳", "name": "中心性-高关联项目",
        "question": "关联度最高的项目（度数中心性）？",
        "cypher": "MATCH (p:Project)-[r]-() WITH p, count(r) AS degree RETURN p.name AS project, degree ORDER BY degree DESC LIMIT 15",
        "meaning": "度数中心性：发现图谱中的枢纽项目，辅助决策（兼容TuGraph 4.5，用WITH聚合）。",
        "evidence": ["project", "degree"],
    },
]


def run_all():
    c = TuGraphClient()
    c.login()
    results = []
    for q in QUERIES:
        item = {k: q[k] for k in ("id", "type", "name", "question", "meaning", "evidence")}
        try:
            r = c.cypher(q["cypher"], timeout=120)
            item["result"] = r.get("data", {}).get("result", r)
            item["status"] = "ok"
        except Exception as e:
            item["result"] = None
            item["status"] = "error: " + str(e)[:200]
        results.append(item)
        print("[%s] %s ... %s" % (q["id"], q["name"], item["status"]))
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "data", "processed", "cypher_results.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print("结果已保存:", out)
    return results


if __name__ == "__main__":
    run_all()
