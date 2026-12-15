# 数据来源与合规说明

## 1. 领域与数据源

- **领域**：文化旅游 / 非物质文化遗产（文旅/非遗方向）。
- **主数据源**：中国非物质文化遗产网·中国非物质文化遗产数字博物馆
  - 主管：中华人民共和国文化和旅游部；主办：中国艺术研究院·中国非物质文化遗产保护中心。
  - 名录页：`https://www.ihchina.cn/project`
  - 数据接口：`GET https://www.ihchina.cn/getProject.html?category_id=16&limit=10&p=<页码>`
- **采集范围**：国家级非物质文化遗产代表性项目名录，官方接口返回 `total=3610` 条申报记录，本项目全量采集 3610 条（361 页）。

## 2. 数据字段

| 字段 | 含义 | 用途 |
|---|---|---|
| id | 官方记录唯一编号 | 项目主键、证据溯源 |
| num | 项目编号（如 Ⅳ-1） | 检索、展示 |
| auto_id | 项目序号 | 展示 |
| title | 项目名称 | 实体名称、检索 |
| type | 项目门类（十大门类） | Category 实体 |
| cate | 新增/扩展项目 | ProjectType 实体 |
| rx_time | 公布时间与批次 | Batch 实体 |
| province | 申报地区或单位 | Region 实体 |
| protect_unit | 保护单位 | ProtectionUnit 实体 |
| content | 项目简介正文 | GraphRAG 证据文本 |
| project_num | 完整项目编号 | 检索 |

## 3. 规模统计

- 原始记录：3610 条；有效项目：3610 个。
- 实体总数：8256（Project 3610、Region 1847、ProtectionUnit 2782、Category 10、Batch 5、ProjectType 2）。
- 关系总数：23493（BELONGS_TO 3610、DECLARED_IN 3610、PROTECTED_BY 3866、IN_BATCH 3610、TYPE_OF 3610、LOCATED_IN 3361、SHARES_UNIT_WITH 1826）。其中前 6 类为直接来自名录字段的事实关系（合计 21667 条），SHARES_UNIT_WITH 为由 PROTECTED_BY 聚合的派生关系（同一保护单位共同保护，每条边带 `unit` 属性可回溯），仅用于关联分析与社区发现，不计入规模论证。
- 项目简介非空率：100%。

## 4. 许可与合规

- 数据来自政府主管部门主办的公开政务名录页面，属于公开信息；用于领域知识服务原型的研究与验证。
- **未使用任何真实内部敏感数据、个人隐私或商业秘密**：源数据仅包含项目名称、类别、批次、申报地区、保护单位（机构名）与项目简介，不含传承人个人联系方式、身份证号等敏感字段。
- **脱敏策略**：本项目数据本身不含个人隐私字段；在采集与入库环节仅保留上述公开字段，未采集页面中的个人联系信息；Region/ProtectionUnit 均为机构或行政区划公开名称。
- **不使用 AI 生成数据**：所有项目、编号、地区、保护单位与简介均来自官方名录真实记录（详见 `data/raw/ihchina_projects.jsonl`，每行含官方 id，可逐条溯源至 `https://www.ihchina.cn/project_details/<id>.html`）。
- **数据集边界**：数据集范围限定为"中国国家级非遗代表性项目名录"，不含地方级名录与传承人数据，使用方扩展数据时需保持同等溯源要求。

## 5. 数据获取复现

```bash
python scripts/crawl_ihchina.py     # 全量采集 361 页 -> data/raw/ihchina_projects.jsonl
python kg/build_graph.py            # 清洗/规范化/融合/校验/评估 -> data/processed/
```

采集脚本内置限速（0.25s/页）、重试（4 次）与断点续采（按 id 去重），友好合规采集。
