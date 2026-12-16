# 非遗 GraphRAG 智能问答系统

将中国国家级非物质文化遗产代表性项目名录构建为知识图谱，在 TuGraph 上提供自然语言问答、证据溯源与关联分析。

版本 v1.1（2026-12-15）　工程设计报告：[`docs/REPORT.md`](docs/REPORT.md)　部署说明：[`deploy/README.md`](deploy/README.md)

## 目录

- [系统概览](#系统概览)
- [核心指标](#核心指标)
- [系统架构](#系统架构)
- [关键设计](#关键设计)
- [功能与界面](#功能与界面)
- [快速开始](#快速开始)
- [接口清单](#接口清单)
- [验证与复现](#验证与复现)
- [目录结构](#目录结构)
- [数据与合规](#数据与合规)
- [工程构成与运行记录](#工程构成与运行记录)
- [使用声明](#使用声明)

## 系统概览

| 项目 | 内容 |
|---|---|
| 业务对象 | 国家级非遗代表性项目名录（10 个门类、5 个批次、31 个省级行政区） |
| 数据来源 | 中国非物质文化遗产网公开名录，3610 条记录、34 个字段，逐条可按官方 id 溯源 |
| 图数据库 | TuGraph 4.5，子图 `ich_graph`，8256 节点 / 23493 关系 |
| 问答模型 | DeepSeek-chat（OpenAI 兼容协议），可切换百炼 Qwen 等；未配置时降级为结构化证据作答 |
| 应用形态 | FastAPI 服务 + 单页前端（问答工作台、力导向图谱、证据链路、业务面板） |
| 运行方式 | Docker Compose 一键起服，或本机 TuGraph 容器 + uvicorn |

## 核心指标

| 维度 | 结果 |
|---|---|
| 图谱规模 | 8256 节点、23493 关系（事实关系 21667 + 派生关系 1826），6 类实体 / 7 类关系，简介完整率 100% |
| 图库检索 | 13 条典型 + 6 条多跳 Cypher 在 TuGraph 4.5 全部执行通过，含 `algo.shortestPath` 图算法 |
| 系统评测 | 55 题，可用性 100%，鲁棒性正确拒答 9/9，非拒答有效作答 45/46 = 97.83% |
| 答案质量 | 真实模型生成模式平均引用证据 7.95 条、平均依据度 0.671、平均响应 3.47 s |
| 消融对照 | 移除图谱证据命中率 5/5→2/5；移除证据约束依据度 0.833→0 且不再拒答；结构化降级 0.833 |
| 工程质量 | 15 项图谱质量回归、Docker 一键部署、19 条 Cypher 与 55 题评测可复现 |

各项实测值见报告 5.5 节图谱评估与 10.2 节评测结果。

## 系统架构

```mermaid
flowchart LR
    A[公开名录语料<br/>3610 条] --> B[清洗与规范化<br/>去 HTML / 全角空格 / 简介前缀]
    B --> C[Schema 设计<br/>6 类点 7 类边]
    C --> D[实体与关系抽取<br/>事实关系 + 派生关系]
    D --> E[(TuGraph<br/>ich_graph)]
    Q[用户提问] --> F[问题理解<br/>实体识别 / 意图判定]
    F --> G[Text2Cypher<br/>只读校验 + 自动 LIMIT]
    G --> E
    E --> H[图谱检索<br/>实体 / 关系 / 路径 / 子图 / 证据]
    H --> I[上下文组织与答案生成]
    I --> J[答案 + 证据编号 + 官方来源]
    H --> K[图谱可视化与关联分析]
```

五层职责：数据层采集与清洗公开政务名录；知识层完成 Schema 设计、抽取、规范化、融合与校验；存储层以 TuGraph 承载真实图存储与 Cypher 检索；服务层承担问题理解、图谱检索与 GraphRAG 生成；交互层以单页应用呈现问答、图谱、证据链路与业务面板。

## 关键设计

- **证据驱动**：每条结论携带 `[证据n]` 标注，证据取自 TuGraph 实时查询结果并附官方来源，答案可回放到具体语句与数据行。
- **只读检索**：模型生成的 Cypher 先经白名单校验，拒绝 `CREATE / MERGE / DELETE / SET / DROP` 等写操作，缺省 `LIMIT` 自动补齐后再执行。
- **无据拒答**：检索为空或与问题无关时直接拒答，不生成推测性内容；拒答判定在评测中单独计分。
- **可降级运行**：模型不可用时以结构化证据作答；TuGraph 不可用时回落本地同源图，结果以 `retrieval_source` 字段标识，链路不断。
- **凭据不外泄**：图库口令与模型密钥只从环境变量或本地配置读取，配置文件由 `.gitignore` 排除，源码与文档不含明文。

## 功能与界面

**问答工作台**：左侧会话与历史，中部力导向图谱，右侧图谱 KPI 与门类、批次分布。

![系统首页](evidence/01_home.png)

**证据溯源**：答案逐条标注证据编号，可切换到证据链路查看实际执行的 Cypher、命中行与官方来源。

![问答结果](evidence/02_qa_answer.png)
![证据链路](evidence/03_evidence.png)

**图谱建模与入库**：模型定义页给出六类点与七类边的属性结构，导入页按标签映射 CSV，Browser 中 `ich_graph` 显示 6 类点 / 8256 节点 / 7 类边 / 23493 条边。

![TuGraph 模型定义](evidence/00c_tugraph_model.png)
![TuGraph 数据导入](evidence/00e_tugraph_import.png)
![TuGraph 图项目总览](evidence/00_tugraph_browser.png)

**库内查询与多跳检索**：门类分布查询与系统面板逐项一致；昆曲一跳邻域、昆曲与京剧两跳路径可直接在图库内取回。

![TuGraph 语句查询](evidence/00b_tugraph_cypher.png)
![TuGraph 一跳邻域](evidence/00f_tugraph_graph.png)
![TuGraph 两跳路径](evidence/00g_tugraph_path.png)

**多轮追问与关联分析**：同一会话承接上一轮项目集合，也可计算两项目间最短路径并高亮展示。

![多轮追问](evidence/04_multiturn.png)
![路径分析](evidence/05_path_analysis.png)

完整演示见 [`evidence/demo.mp4`](evidence/demo.mp4)（约 1 分 20 秒）。

## 快速开始

前置条件：Docker、Python 3.10+。图库与应用均可容器化启动。

```bash
# 方式一：Compose 一键启动图库与应用
docker compose up -d
# 浏览器打开 http://127.0.0.1:8000

# 方式二：本机运行（图库用容器，应用用 venv）
docker start tugraph_demo                 # TuGraph 4.5，7070/7687/9090
python -m venv .venv && .venv\Scripts\activate      # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python kg/build_graph.py                  # 构建图数据与质量报告
python graphrag/build_tugraph_import.py   # 生成 13 个 CSV 与 import.json
# 按 deploy/README.md 用 lgraph_import --online 导入子图 ich_graph
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

服务启动后访问 `http://127.0.0.1:8000` 即为完整系统（前端由服务在 `/` 直接返回，无需单独构建）。同网段其他机器访问时把启动参数改为 `--host 0.0.0.0`，并用执行机内网 IP 打开，同时将 `TuGraph_HOST` 指向图库所在主机。系统为本地部署，不提供公网地址。

数据随仓库提供，可跳过采集；如需重采执行 `python scripts/crawl_ihchina.py`（内置限速与断点续采）。

**凭据配置**

- 图库口令：设置环境变量 `TuGraph_PWD`，或复制 `config/tugraph.example.json` 为 `config/tugraph.json` 后填写。两者都缺失时服务直接提示配置方式，不使用任何内置默认口令。
- 模型 Key（可选）：复制 `config/llm_config.example.json` 为 `config/llm_config.json` 并填写 `provider` 与 `api_key`。未配置时自动降级为结构化证据答案，链路完整可演示。
- 两个本地配置文件均已由 `.gitignore` 排除，不会进入版本库。

## 接口清单

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 服务健康检查 |
| POST | `/api/chat` | GraphRAG 问答，支持多轮会话 |
| GET | `/api/graph/overview` | 图谱总览（点边类型与计数） |
| GET | `/api/graph/stats` | 门类、批次、地区分布统计 |
| GET | `/api/graph/search` | 实体检索 |
| GET | `/api/graph/subgraph` | 指定实体的邻域子图 |
| POST | `/api/graph/cypher` | 执行只读 Cypher，附写操作拦截 |
| GET | `/api/session/{session_id}` | 读取会话历史 |
| POST | `/api/session/clear` | 清空会话 |

## 验证与复现

```bash
pip install -r requirements-dev.txt
pytest -q                                  # 15 项图谱质量与查询安全回归
python graphrag/cypher_queries.py          # 19 条 Cypher 全量执行
python tests/evaluate.py                   # 55 题评测
python tests/ablation.py                   # 5 组消融对照
python scripts/kg_check.py                 # 图谱数据校验
python scripts/api_check.py                # 接口自检
```

产物分别落盘至 `data/processed/`：查询结果、评测报告、消融结果与质量报告，可与报告第 10 章逐项对照。

## 目录结构

```
backend/     FastAPI 服务与静态页面入口（问答 / 图谱 / 证据链路 / 业务面板 / 会话）
config/      配置模板（图库连接、模型凭据），真实配置不入库
data/        raw 原始语料；processed 清洗语料、图数据、导入文件、评测与消融结果
deploy/      TuGraph 部署、导入与运行维护说明
docs/        工程设计报告、数据来源与合规说明
evidence/    26 张实机截图与系统演示录像
frontend/    单页前端（会话侧栏 + ECharts 图谱 + 证据卡片）
graphrag/    TuGraph 客户端、导入生成、Cypher 查询集、GraphRAG 引擎、模型接口
kg/          本体定义与图谱构建流水线
prompts/     三组提示词说明（答案生成 / Text2Cypher / Schema 注入）
scripts/     采集、语料画像、图谱校验、接口自检、建库运维、链路演示、界面留证
tests/       55 题测试集、自动评测、消融分析、图谱质量回归
```

## 数据与合规

原始数据为官方公开政务名录，含项目名称、编号、门类、批次、申报地区、保护单位与简介；不含传承人联系方式等个人信息，不涉及商业秘密，非 AI 生成数据。每条记录可按官方 id 溯源到对应详情页。

原始语料 9.9 MB、处理后数据与 TuGraph 导入文件合计 18.6 MB，均随仓库提供以便直接复现。数据来源、清洗规则与合规说明见 [`docs/DATA_SOURCE.md`](docs/DATA_SOURCE.md)。

## 工程构成与运行记录

| 类别 | 位置 | 说明 |
|---|---|---|
| 工程设计报告 | `docs/REPORT.md` | 数据资源、图谱构建、图库检索、检索增强生成、应用系统、测试评价、运行维护与工程构成，正文内嵌 26 张实机截图 |
| 数据与图谱产物 | `data/` | 原始语料、清洗语料、图数据、13 个导入 CSV 与 `import.json` |
| 系统源码 | `backend/`、`frontend/`、`graphrag/`、`kg/` | 服务、界面、检索与构建流水线 |
| 部署说明 | `deploy/README.md` | 容器化部署、在线导入、凭据配置与运维命令 |
| 运行记录 | `evidence/` | 13 张操作记录、7 张 TuGraph 原生界面、6 张应用界面、1 段演示录像 |

截图均取自真实操作窗口，覆盖采集试跑、语料核查、清洗对照、图谱构建、建库导入、图谱校验、查询集执行、问答链路、拒答、接口自检与质量回归各环节。

## 使用声明

系统输出为公开名录数据的检索与呈现，不构成权威认定或商业建议。数据版权归原发布机构，引用请注明来源。
