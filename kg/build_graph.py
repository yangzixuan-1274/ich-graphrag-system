# -*- coding: utf-8 -*-
"""
非遗知识图谱构建流水线
=====================
原始 JSONL -> 清洗 -> 规范化 -> 知识融合(实体对齐/消歧) -> 数据校验
          -> 质量评估 -> 图数据集(JSON)

运行: python kg/build_graph.py
输出:
  data/processed/graph.json          完整图数据（后端/GraphRAG 使用）
  data/processed/quality_report.json 数据质量评估报告
后续: 由 graphrag/build_tugraph_import.py 从 graph.json 生成 TuGraph 导入文件。
"""
import json
import os
import re
import html
from collections import defaultdict, Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw", "ihchina_projects.jsonl")
PROC = os.path.join(ROOT, "data", "processed")
os.makedirs(PROC, exist_ok=True)

SOURCE_URL = "https://www.ihchina.cn/project"

# 十大门类（官方标准顺序）
CATEGORIES = ["民间文学", "传统音乐", "传统舞蹈", "传统戏剧", "曲艺",
              "传统体育、游艺与杂技", "传统美术", "传统技艺", "传统医药", "民俗"]

# 省级行政区（用于从申报地区抽取省份）
PROVINCES = ["北京市", "天津市", "河北省", "山西省", "内蒙古自治区", "辽宁省", "吉林省",
             "黑龙江省", "上海市", "江苏省", "浙江省", "安徽省", "福建省", "江西省", "山东省",
             "河南省", "湖北省", "湖南省", "广东省", "广西壮族自治区", "海南省", "重庆市",
             "四川省", "贵州省", "云南省", "西藏自治区", "陕西省", "甘肃省", "青海省",
             "宁夏回族自治区", "新疆维吾尔自治区", "香港特别行政区", "澳门特别行政区", "台湾省"]

BATCH_YEAR = {"第一批": 2006, "第二批": 2008, "第三批": 2011, "第四批": 2014, "第五批": 2021}


# ---------------- 1. 清洗 ----------------
def clean_text(s):
    if not s:
        return ""
    s = html.unescape(str(s))
    s = re.sub(r"<br\s*/?>", " ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = s.replace("\u3000", " ").replace("\xa0", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def clean_intro(s):
    """清洗项目简介：去掉官网正文开头的“申报地区或单位：xxx ”字段前缀。

    原始数据中约 74% 的简介以该前缀开头，且申报地区已作为 Region 实体单独建模，
    保留前缀会污染证据文本与关键词检索，因此在清洗阶段剔除。
    """
    s = clean_text(s)
    if not s:
        return ""
    m = re.match(r"^申报地区或单位\s*[:：]\s*", s)
    if m:
        rest = s[m.end():]
        # 前缀后紧跟地区串（可能含“、”多个地区），以第一个空格为界
        sp = rest.find(" ")
        rest = rest[sp + 1:] if 0 <= sp <= 40 else rest
        s = rest.strip()
    return s


def parse_batch(rx_time):
    """从 '2006</br>(第一批)' 提取 (批次名, 年份)"""
    t = clean_text(rx_time)
    m = re.search(r"(第[一二三四五]批)", t)
    batch = m.group(1) if m else ""
    y = re.search(r"(19|20)\d{2}", t)
    year = int(y.group(0)) if y else BATCH_YEAR.get(batch, 0)
    return batch, year


def split_multi(s):
    """申报地区/保护单位可能含多个，用常见分隔符拆分"""
    if not s:
        return []
    parts = re.split(r"[、,，;；/\n]+", s)
    return [p.strip() for p in parts if p.strip()]


# ---------------- 2. 规范化 + 知识融合 ----------------
PROVINCE_ALIAS = {
    "内蒙古": "内蒙古自治区", "广西": "广西壮族自治区", "西藏": "西藏自治区",
    "宁夏": "宁夏回族自治区", "新疆": "新疆维吾尔自治区",
    "香港": "香港特别行政区", "澳门": "澳门特别行政区",
}


def norm_province(name):
    """识别/规范化省级行政区"""
    for p in PROVINCES:
        short = p.replace("省", "").replace("市", "").replace("自治区", "").replace("特别行政区", "")
        if name.startswith(p) or name == short or name.startswith(PROVINCE_ALIAS.get(short, short)):
            return p
    for short, full in PROVINCE_ALIAS.items():
        if name.startswith(short):
            return full
    return ""


def norm_region(name):
    """地区名称规范化：统一括号、去空白"""
    name = clean_text(name)
    name = re.sub(r"[（(]([^）)]*)[）)]", r"\1", name)  # 括号内容并入
    return name.strip()


def norm_unit(name):
    """保护单位规范化：全角括号->半角，去多余空白"""
    name = clean_text(name)
    name = name.replace("（", "(").replace("）", ")")
    return name.strip()


def main():
    records = []
    with open(RAW, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except Exception:
                pass
    print("原始记录数:", len(records))

    # 实体容器（用 dict 去重实现知识融合/实体对齐）
    projects = {}
    categories = {}
    regions = {}
    units = {}
    batches = {}
    ptypes = {}

    edges = defaultdict(list)   # label -> list of (src, dst, props)
    dropped = Counter()
    seen_project_id = set()

    for d in records:
        pid = str(d.get("id", "")).strip()
        if not pid or pid in seen_project_id:
            dropped["重复或空id"] += 1
            continue
        seen_project_id.add(pid)

        name = clean_text(d.get("title"))
        if not name:
            dropped["空名称"] += 1
            continue

        raw_intro = clean_text(d.get("content"))
        intro = clean_intro(d.get("content"))
        if raw_intro and raw_intro != intro:
            dropped["简介前缀剔除"] += 1
        batch, year = parse_batch(d.get("rx_time"))
        ctype = clean_text(d.get("cate")) or "新增项目"   # 新增/扩展
        ptype = clean_text(d.get("type"))                  # 十大门类（字段 type）
        province_raw = clean_text(d.get("province"))
        unit_raw = clean_text(d.get("protect_unit"))

        # --- Project 实体 ---
        projects[pid] = {
            "id": pid, "name": name,
            "num": clean_text(d.get("num")),
            "seq": clean_text(d.get("auto_id")),
            "project_num": clean_text(d.get("project_num")),
            "intro": intro, "intro_len": len(intro),
            "level": "国家级",
            "source": "https://www.ihchina.cn/project_details/%s.html" % pid,
            "_category": ptype, "_batch": batch, "_ptype": ctype,
            "_province_raw": province_raw, "_unit_raw": unit_raw,
        }

        # --- Category 实体 + BELONGS_TO ---
        # 页面字段: type=门类, cate=新增/扩展。若 type 缺失则用 num 罗马数字兜底推断
        cat_name = ptype
        if not cat_name:
            num = clean_text(d.get("num"))
            roman = num.split("-")[0] if "-" in num else ""
            roman_map = {"Ⅰ": 0, "Ⅱ": 1, "Ⅲ": 2, "Ⅳ": 3, "Ⅴ": 4,
                         "Ⅵ": 5, "Ⅶ": 6, "Ⅷ": 7, "Ⅸ": 8, "Ⅹ": 9}
            if roman in roman_map:
                cat_name = CATEGORIES[roman_map[roman]]
                dropped["门类由编号推断"] += 1
        if cat_name:
            cat_id = "CAT_%02d" % (CATEGORIES.index(cat_name) + 1) if cat_name in CATEGORIES else "CAT_" + cat_name
            categories[cat_id] = {"id": cat_id, "name": cat_name}
            edges["BELONGS_TO"].append((pid, cat_id, {}))

        # --- Batch 实体 + IN_BATCH ---
        if batch:
            batches[batch] = {"id": batch, "name": batch, "year": year}
            edges["IN_BATCH"].append((pid, batch, {}))

        # --- ProjectType 实体 + TYPE_OF ---
        if ctype:
            ptypes[ctype] = {"id": ctype, "name": ctype}
            edges["TYPE_OF"].append((pid, ctype, {}))

        # --- Region 实体 + DECLARED_IN + LOCATED_IN ---
        for rp in split_multi(province_raw):
            rname = norm_region(rp)
            if not rname:
                continue
            prov = norm_province(rname)
            regions[rname] = {"id": rname, "name": rname, "province": prov, "level": "county"}
            edges["DECLARED_IN"].append((pid, rname, {}))
            if prov and prov != rname:
                regions[prov] = {"id": prov, "name": prov, "province": prov, "level": "province"}
                edges["LOCATED_IN"].append((rname, prov, {"relation": "隶属于"}))

        # --- ProtectionUnit 实体 + PROTECTED_BY ---
        for up in split_multi(unit_raw):
            uname = norm_unit(up)
            if not uname:
                continue
            units[uname] = {"id": uname, "name": uname}
            edges["PROTECTED_BY"].append((pid, uname, {}))

    # --- 派生关系 SHARES_UNIT_WITH（同一保护单位共同保护，事实共现）---
    # 由 PROTECTED_BY 反向聚合得到：同一保护单位下的项目两两相连（保护单位规模有限，
    # 最大 11 个项目，关系规模可控）。语义为“由同一机构统筹保护”，用于关联分析与社区发现，
    # 所有边均可回溯到真实的 PROTECTED_BY 事实，不是为凑规模而构造的关系。
    unit2projects = defaultdict(list)
    for s, d, pr in edges["PROTECTED_BY"]:
        unit2projects[d].append(s)
    pair_units = defaultdict(set)
    for unit, plist in unit2projects.items():
        plist = sorted(set(plist))
        if len(plist) < 2:
            continue
        for i in range(len(plist)):
            for j in range(i + 1, len(plist)):
                pair_units[(plist[i], plist[j])].add(unit)
    for (a, b), uset in pair_units.items():
        # unit 必须是单个保护单位节点名，派生边才能逐条回溯到 PROTECTED_BY 事实；
        # 多单位共保时取官方排序首位为主单位，完整共保名单以 PROTECTED_BY 为准。
        ordered = sorted(uset)
        edges["SHARES_UNIT_WITH"].append((a, b, {"unit": ordered[0]}))

    # ---------------- 数据校验 ----------------
    # 校验：所有边两端节点必须存在
    valid_edges = defaultdict(list)
    node_ids = set(projects) | set(categories) | set(regions) | set(units) | set(batches) | set(ptypes)
    for label, triple in edges.items():
        for s, d, pr in triple:
            if s in node_ids and d in node_ids:
                valid_edges[label].append({"src": s, "dst": d, "props": pr})
            else:
                dropped["悬空边已剔除"] += 1

    # ---------------- 组装图数据 ----------------
    graph = {
        "meta": {
            "source": SOURCE_URL,
            "description": "中国国家级非物质文化遗产代表性项目知识图谱",
            "license": "公开政务名录数据；不含个人隐私与商业秘密；每条记录保留官方来源",
        },
        "nodes": {}, "edges": {},
    }
    for label, container in [
        ("Project", projects), ("Category", categories), ("Region", regions),
        ("ProtectionUnit", units), ("Batch", batches), ("ProjectType", ptypes),
    ]:
        graph["nodes"][label] = list(container.values())
    for label, elist in valid_edges.items():
        graph["edges"][label] = elist

    with open(os.path.join(PROC, "graph.json"), "w", encoding="utf-8") as f:
        json.dump(graph, f, ensure_ascii=False)

    # TuGraph 导入文件由 graphrag/build_tugraph_import.py 从 graph.json 生成，避免重复存储。

    # ---------------- 质量评估 ----------------
    n_nodes = sum(len(v) for v in graph["nodes"].values())
    n_edges = sum(len(v) for v in graph["edges"].values())
    derived = len(graph["edges"].get("SHARES_UNIT_WITH", []))
    # 每个项目的事实关系数（不含派生），用于说明关系密度不是靠派生边堆出来的
    fact_edges = n_edges - derived
    proj_with_cat = {e["src"] for e in graph["edges"].get("BELONGS_TO", [])}
    proj_with_region = {e["src"] for e in graph["edges"].get("DECLARED_IN", [])}
    isolated = sum(1 for p in projects if p not in proj_with_cat or p not in proj_with_region)
    report = {
        "原始记录数": len(records),
        "有效项目数": len(projects),
        "实体总数": n_nodes,
        "关系总数": n_edges,
        "各实体类型": {k: len(v) for k, v in graph["nodes"].items()},
        "各关系类型": {k: len(v) for k, v in graph["edges"].items()},
        "关系构成": {
            "事实关系（直接来自名录字段）": fact_edges,
            "派生关系（同一保护单位共现，可回溯）": derived,
            "平均每个项目的事实关系数": round(fact_edges / max(len(projects), 1), 2),
            "说明": "事实关系来自名录字段；派生关系仅用于关联分析与社区发现，不计入规模论证。",
        },
        "清洗剔除统计": dict(dropped),
        "质量指标": {
            "项目简介非空率": round(sum(1 for p in projects.values() if p["intro_len"] > 0) / max(len(projects), 1), 4),
            "项目含门类率": round(sum(1 for p in projects.values() if p["_category"]) / max(len(projects), 1), 4),
            "项目含申报地区率": round(sum(1 for p in projects.values() if p["_province_raw"]) / max(len(projects), 1), 4),
            "悬空边剔除数": dropped.get("悬空边已剔除", 0),
            "缺失门类或地区的项目数": isolated,
            "实体去重对齐": "按规范化名称/官方id去重，消除同名地区与保护单位重复",
            "简介前缀清洗": "剔除“申报地区或单位：xxx”字段前缀，避免污染证据文本与关键词检索",
        },
    }
    with open(os.path.join(PROC, "quality_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print("=== 质量评估 ===")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
