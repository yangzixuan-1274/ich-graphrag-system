# -*- coding: utf-8 -*-
"""
非遗知识图谱 Schema 设计
========================
实体类型（6 种）：
  Project       非遗代表性项目（核心实体）
  Category      项目类别（十大门类：民间文学/传统音乐/...）
  Region        申报地区（省/市/县，来自 province 字段拆分规范化）
  ProtectionUnit 保护单位
  Batch         公布批次（第一~五批，含年份）
  ProjectType   项目类型（新增项目 / 扩展项目）

关系类型（7 种）：
  (Project)-[:BELONGS_TO]->(Category)        项目属于某门类
  (Project)-[:DECLARED_IN]->(Region)         项目申报于某地区
  (Project)-[:PROTECTED_BY]->(ProtectionUnit) 项目由某单位保护
  (Project)-[:IN_BATCH]->(Batch)             项目在某批次公布
  (Project)-[:TYPE_OF]->(ProjectType)        项目为新增/扩展类型
  (Region)-[:LOCATED_IN]->(Region)           地区隶属于上级地区（行政区划树）
  (Project)-[:SHARES_UNIT_WITH]->(Project)    同一保护单位共同保护（由 PROTECTED_BY 聚合的事实派生关系，
                                             每条边可回溯到具体保护单位，用于关联分析与社区发现）
"""

# ---------------- 实体 label 及属性定义 ----------------
VERTEX_LABELS = {
    "Project": {
        "primary": "id",
        "properties": {
            "id": "string",          # 官方记录 id（唯一）
            "name": "string",        # 项目名称 title
            "num": "string",         # 项目编号 如 Ⅰ-1
            "seq": "string",         # 项目序号 auto_id
            "project_num": "string", # 完整编号 Ⅰ-001_01_522630
            "intro": "string",       # 项目简介正文（去 HTML）
            "intro_len": "int",      # 简介长度
            "level": "string",       # 项目级别（国家级）
            "source": "string",      # 数据来源URL
        },
    },
    "Category": {
        "primary": "id",
        "properties": {
            "id": "string",          # CAT_<序号>
            "name": "string",        # 民间文学/传统音乐/...
        },
    },
    "Region": {
        "primary": "id",
        "properties": {
            "id": "string",          # 规范化地区名作为 id
            "name": "string",
            "province": "string",    # 所属省级行政区
            "level": "string",       # province/city/county
        },
    },
    "ProtectionUnit": {
        "primary": "id",
        "properties": {
            "id": "string",          # 规范化单位名
            "name": "string",
        },
    },
    "Batch": {
        "primary": "id",
        "properties": {
            "id": "string",          # 第一批 ... 第五批
            "name": "string",
            "year": "int",           # 公布年份
        },
    },
    "ProjectType": {
        "primary": "id",
        "properties": {
            "id": "string",          # 新增项目 / 扩展项目
            "name": "string",
        },
    },
}

# ---------------- 关系 label 及属性定义 ----------------
EDGE_LABELS = {
    "BELONGS_TO":         {"src": "Project", "dst": "Category",        "properties": {}},
    "DECLARED_IN":        {"src": "Project", "dst": "Region",          "properties": {}},
    "PROTECTED_BY":       {"src": "Project", "dst": "ProtectionUnit",  "properties": {}},
    "IN_BATCH":           {"src": "Project", "dst": "Batch",           "properties": {}},
    "TYPE_OF":            {"src": "Project", "dst": "ProjectType",     "properties": {}},
    "LOCATED_IN":         {"src": "Region",  "dst": "Region",          "properties": {"relation": "string"}},
    "SHARES_UNIT_WITH":   {"src": "Project", "dst": "Project",       "properties": {"unit": "string"}},
}

# ---------------- TuGraph 建库 Cypher（用于 lgraph / REST）----------------
# 说明：TuGraph 使用 CALL db.createVertexLabel / db.createEdgeLabel 建 schema。
CREATE_LABEL_CYPHER = [
    "CALL db.createVertexLabel('Project','id','id','string',false,'name','string',false,'num','string',true,'seq','string',true,'project_num','string',true,'intro','string',true,'intro_len','int',true,'level','string',true,'source','string',true)",
    "CALL db.createVertexLabel('Category','id','id','string',false,'name','string',false)",
    "CALL db.createVertexLabel('Region','id','id','string',false,'name','string',false,'province','string',true,'level','string',true)",
    "CALL db.createVertexLabel('ProtectionUnit','id','id','string',false,'name','string',false)",
    "CALL db.createVertexLabel('Batch','id','id','string',false,'name','string',false,'year','int',true)",
    "CALL db.createVertexLabel('ProjectType','id','id','string',false,'name','string',false)",
    "CALL db.createEdgeLabel('BELONGS_TO','[]')",
    "CALL db.createEdgeLabel('DECLARED_IN','[]')",
    "CALL db.createEdgeLabel('PROTECTED_BY','[]')",
    "CALL db.createEdgeLabel('IN_BATCH','[]')",
    "CALL db.createEdgeLabel('TYPE_OF','[]')",
    "CALL db.createEdgeLabel('LOCATED_IN','[[\"relation\", \"string\"]]')",
    "CALL db.createEdgeLabel('SHARES_UNIT_WITH','[[\"unit\", \"string\"]]')",
]

# ---------------- 索引建议（提升检索性能）----------------
INDEX_CYPHER = [
    "CALL db.createVertexIndex('Project','name')",
    "CALL db.createVertexIndex('Project','num')",
    "CALL db.createVertexIndex('Category','name')",
    "CALL db.createVertexIndex('Region','name')",
    "CALL db.createVertexIndex('Region','province')",
    "CALL db.createVertexIndex('ProtectionUnit','name')",
    "CALL db.createVertexIndex('Batch','name')",
    "CALL db.createVertexIndex('ProjectType','name')",
]
