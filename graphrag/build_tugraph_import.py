# -*- coding: utf-8 -*-
"""
生成 TuGraph lgraph_import（v3）所需的 CSV 文件与 import.json 配置。
把 data/processed/graph.json 转成 TuGraph 原生批量导入格式。

产物目录: data/processed/tugraph_import/
  vertex_<Label>.csv   点文件（UTF-8，无 BOM）
  edge_<Label>.csv     边文件（SRC_ID,DST_ID[,category]）
  import.json          lgraph_import 配置
运行: python graphrag/build_tugraph_import.py
"""
import json
import os
import csv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GRAPH_JSON = os.path.join(ROOT, "data", "processed", "graph.json")
OUT = os.path.join(ROOT, "data", "processed", "tugraph_import")
os.makedirs(OUT, exist_ok=True)

# 每个 label 的属性定义（顺序即 CSV 列顺序）
VERTEX_PROPS = {
    "Project": ["id", "name", "num", "seq", "project_num", "intro", "intro_len", "level", "source"],
    "Category": ["id", "name"],
    "Region": ["id", "name", "province", "level"],
    "ProtectionUnit": ["id", "name"],
    "Batch": ["id", "name", "year"],
    "ProjectType": ["id", "name"],
}
# 属性类型
INT_FIELDS = {"intro_len", "year"}
INDEX_FIELDS = {"name", "num", "province"}  # 需要建索引的字段

# 边定义：label -> (src_label, dst_label[, 额外属性列])
EDGE_DEF = {
    "BELONGS_TO":           ("Project", "Category", []),
    "DECLARED_IN":          ("Project", "Region", []),
    "PROTECTED_BY":         ("Project", "ProtectionUnit", []),
    "IN_BATCH":             ("Project", "Batch", []),
    "TYPE_OF":              ("Project", "ProjectType", []),
    "LOCATED_IN":           ("Region", "Region", ["relation"]),
    "SHARES_UNIT_WITH":     ("Project", "Project", ["unit"]),
}


def clean_cell(v):
    s = "" if v is None else str(v)
    return s.replace("\r", " ").replace("\n", " ")


def main():
    with open(GRAPH_JSON, "r", encoding="utf-8") as f:
        g = json.load(f)

    schema = []
    files = []

    # ---- 点 ----
    for label, props in VERTEX_PROPS.items():
        items = g["nodes"].get(label, [])
        fn = "vertex_%s.csv" % label
        path = os.path.join(OUT, fn)
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            # header=0 表示无表头行，只写数据（列名由 import.json 的 columns 定义）
            for it in items:
                w.writerow([clean_cell(it.get(k, "")) for k in props])
        pdef = []
        for k in props:
            d = {"name": k, "type": "INT32" if k in INT_FIELDS else "STRING"}
            if k == "id":
                d["type"] = "STRING"
            if k in INDEX_FIELDS and k != "id":
                d["index"] = True
            if k in ("intro", "source", "project_num", "seq", "level", "province"):
                d["optional"] = True
            pdef.append(d)
        schema.append({"label": label, "type": "VERTEX", "primary": "id", "properties": pdef})
        files.append({"path": fn, "format": "CSV", "label": label, "header": 0, "columns": props})
        print("点 %-16s %5d -> %s" % (label, len(items), fn))

    # ---- 边 ----
    for label, (src, dst, extra) in EDGE_DEF.items():
        elist = g["edges"].get(label, [])
        fn = "edge_%s.csv" % label
        path = os.path.join(OUT, fn)
        cols = ["SRC_ID", "DST_ID"] + extra
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            # 无表头行
            for e in elist:
                row = [clean_cell(e["src"]), clean_cell(e["dst"])]
                for k in extra:
                    row.append(clean_cell(e.get("props", {}).get(k, "")))
                w.writerow(row)
        edge_schema = {"label": label, "type": "EDGE", "constraints": [[src, dst]]}
        if extra:
            edge_schema["properties"] = [{"name": k, "type": "STRING", "optional": True} for k in extra]
        schema.append(edge_schema)
        files.append({
            "path": fn, "format": "CSV", "label": label, "header": 0,
            "SRC_ID": src, "DST_ID": dst, "columns": cols,
        })
        print("边 %-22s %5d -> %s" % (label, len(elist), fn))

    cfg = {"schema": schema, "files": files}
    cfg_path = os.path.join(OUT, "import.json")
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    print("\nimport.json 生成:", cfg_path)
    print("点 label 数:", len(VERTEX_PROPS), "边 label 数:", len(EDGE_DEF))


if __name__ == "__main__":
    main()
