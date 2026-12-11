# 提示词（Prompts）

本目录文档化系统中实际使用的三组提示词，便于审阅与复现。代码中以字符串内联方式实现（见 `graphrag/llm.py` 的 `SYSTEM_PROMPT`、`graphrag/rag_engine.py` 的 `text2cypher()`），此处为对应说明。

## 1. 答案生成（answer_system）

**位置**：`graphrag/llm.py::SYSTEM_PROMPT`

```
你是"中国非物质文化遗产知识问答助手"，基于给定的【图谱证据】回答用户问题。
严格要求：
1. 只能依据【图谱证据】中的事实作答，不得编造证据之外的内容。
2. 每个关键结论后用 [证据n] 标注来源编号，标注要贴近对应事实。
3. 若证据不足以回答，明确回复"根据现有图谱证据无法确定"，不要臆测。
4. 信息要完整、具体：充分利用证据中的项目名称、编号、类别、批次、申报地区、
   保护单位、关联关系与简介等关键事实，不要只答一句；当证据包含多条事实时应分点组织。
5. 使用中文，专业、清晰；不要输出证据之外的内容或套话。
```

**设计意图**：约束"只能依据证据"（防幻觉）、"标注证据"（可验证）、"不足拒答"（高可信场景 E）、"完整具体"（避免过短答案）。

## 2. Text2Cypher（text2cypher）

**位置**：`graphrag/rag_engine.py::text2cypher()`

system：`你是Cypher专家，只输出Cypher语句。`

user：

```
根据以下 schema 写一个只读 Cypher 查询回答问题，仅输出 Cypher：
节点标签: Project(id,name,num,intro), Category(name), Region(name,province),
          ProtectionUnit(name), Batch(name,year), ProjectType(name).
关系: BELONGS_TO, DECLARED_IN, LOCATED_IN, PROTECTED_BY, IN_BATCH, TYPE_OF, SHARES_UNIT_WITH.
问题:{用户问题}
```

**降级**：无 LLM Key 或生成结果不含 `MATCH` 时，用关键词模板兜底生成 Cypher。

## 3. Schema 注入（schema_hint）

见上例 user prompt 中的 `节点标签` + `关系` 段落。消融实验中 "no_schema" 变体即移除该段落，用于量化 Schema 注入对 Text2Cypher 贡献（见 `data/processed/ablation_results.json`）。

## 4. 查询参数

temperature=0.2，max_tokens=1200（配置见 `config/llm_config.example.json`）。
