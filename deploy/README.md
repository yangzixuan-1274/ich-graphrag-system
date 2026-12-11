# 部署与运行说明

## 环境要求

- Windows 10/11 + Docker Desktop（需启用 WSL2 后端）或 Linux
- Python 3.10+
- 可选：阿里云百炼 / DeepSeek 等大模型 API Key（用于 LLM 真实生成）

## 一、启动 TuGraph

```bash
# 1) 拉取镜像
docker pull tugraph/tugraph-runtime-centos7:latest

# 2) 创建数据目录并启动容器（映射 HTTP 7070 / Bolt 7687 / RPC 9090）
mkdir -p tugraph_data
docker run -d --name ich_tugraph \
  -p 7070:7070 -p 7687:7687 -p 9090:9090 \
  -v "$PWD/tugraph_data:/var/lib/lgraph/data" \
  tugraph/tugraph-runtime-centos7:latest

# 3) 验证
docker ps                        # 容器状态 Up
# 浏览器打开 http://127.0.0.1:7070，账号 admin，口令为镜像初始化口令
# 首次登录后请在控制台修改口令；本项目的脚本与接口不保存口令，只从运行环境读取
```

> 若 7070 打不开，检查端口映射与容器日志 `docker logs ich_tugraph`。

**口令配置（不写入仓库）**：图库口令由运行环境提供，二选一——

```bash
export TuGraph_PWD='<你的图库口令>'        # 方式一：环境变量（Windows 用 set TuGraph_PWD=...）
cp config/tugraph.example.json config/tugraph.json   # 方式二：本地配置文件，填写 password 字段
```

`config/tugraph.json` 已在 `.gitignore` 中排除，不会进入版本库；`graphrag/tugraph_client.py` 按“环境变量 → 本地配置”顺序读取，两者都没有时直接报错并提示配置方式，不会使用任何内置默认口令。

## 二、安装 Python 依赖

```bash
pip install -r requirements.txt
```

## 三、构建图谱数据（如已随项目提供可跳过）

```bash
python scripts/crawl_ihchina.py
python kg/build_graph.py
```

## 四、导入 TuGraph（已实测通过）

采用 TuGraph 原生批量导入工具 `lgraph_import --online`，适配 TuGraph 4.5.0。

```bash
# 1) 生成 TuGraph 导入文件（CSV + import.json，含 schema/索引/约束）
python graphrag/build_tugraph_import.py

# 2) 创建子图 ich_graph（4.5 用 dbms.graph.createGraph）
TOKEN=$(curl -s -X POST http://127.0.0.1:7070/login -H 'Content-Type: application/json' \
  -d "{\"user\":\"admin\",\"password\":\"$TuGraph_PWD\"}" | python -c "import sys,json;print(json.load(sys.stdin)['jwt'])")
curl -s -X POST http://127.0.0.1:7070/cypher -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"graph":"default","script":"CALL dbms.graph.createGraph(\"ich_graph\",\"ICH KG\",2048)"}'

# 3) 拷贝导入文件到容器并在线导入（口令经环境变量传入容器，不写在命令行）
docker exec tugraph_demo mkdir -p /tmp/ich_import
docker cp data/processed/tugraph_import/. tugraph_demo:/tmp/ich_import/
docker exec -e TuGraph_PWD="$TuGraph_PWD" tugraph_demo sh -c 'cd /tmp/ich_import && \
  lgraph_import --online 1 --v3 1 -c import.json -g ich_graph -u admin -p "$TuGraph_PWD" \
  -r http://127.0.0.1:9090 --url http://127.0.0.1:7070'

# 4) 验证：应返回 3610
curl -s -X POST http://127.0.0.1:7070/cypher -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"graph":"ich_graph","script":"MATCH (p:Project) RETURN count(p) AS c"}'
```

导入结果：6 类点 label + 7 类边 label，8256 节点 / 23493 边，8.28 MB 数据约 0.5 秒完成。TuGraph Browser（7070）可见 `ich_graph` 项目统计。

> 说明：GraphRAG 引擎、后端接口默认连接 TuGraph（graph=`ich_graph`，账号 admin，口令由 `TuGraph_PWD` 或 `config/tugraph.json` 提供，可用 `TuGraph_HOST`/`TuGraph_USER` 覆盖地址与账号）；仅当 TuGraph 不可用时自动降级到本地同源图，返回结果以 `retrieval_source` 字段标识。

## 五、运行 Cypher 查询集（13 典型 + 6 多跳）

```bash
python graphrag/cypher_queries.py
# 结果 -> data/processed/cypher_results.json
```

## 六、配置大模型 Key（可选，用于 LLM 真实生成）

编辑 `config/llm_config.json`：

```json
{
  "provider": "dashscope",
  "model": "qwen-plus",
  "api_key": "sk-你的密钥",
  "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
  "temperature": 0.2,
  "max_tokens": 1200
}
```

**支持一键探测 Key 所属平台**（不写入任何文件、Key 脱敏显示）：

```bash
python graphrag/llm.py --probe <你的KEY>   # 自动遍历 6 个平台，报告哪个可用
python graphrag/llm.py --test              # 测试当前配置
```

内置 provider 预设（`provider` 字段，自动补全 model/base_url）：

| provider | 平台 | 默认模型 |
|---|---|---|
| `dashscope` | 阿里云百炼 | qwen-plus |
| `deepseek` | DeepSeek | deepseek-chat |
| `zhipu` | 智谱 GLM | glm-4-flash |
| `moonshot` | Moonshot | moonshot-v1-8k |
| `siliconflow` | 硅基流动 | Qwen2.5-7B |
| `ark` | 火山方舟（豆包） | doubao-seed-1-6-flash |
| `qianfan` | 百度千帆 | ernie-speed-128k |
| `openai` | OpenAI | gpt-4o-mini |

只需在 `config/llm_config.json` 填 `provider` + `api_key` 两项即可，其余自动补全。**Key 不要提交到 Git**（`.gitignore` 已忽略 `config/llm_config.json`）。不配置 Key 时，系统自动使用"结构化证据答案"降级模式，功能链路完整可演示。

## 七、启动前后端服务

```bash
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
# 浏览器打开 http://127.0.0.1:8000
# 同网段其他机器访问时改为 --host 0.0.0.0，用执行机内网 IP 打开
```

## 八、运行系统评测

```bash
python tests/evaluate.py
# 结果 -> data/processed/evaluation_report.json
```

## 九、运行截图

运行证据共 27 张截图与 1 段演示视频，见 `evidence/`：终端操作记录 `op_*.png`、TuGraph 原生界面 `00*.png`、应用界面 `0[1-5]_*.png`、浏览器访问实录 `08_access.png`。各图对应的操作步骤、命令与观察结果写在报告 `docs/REPORT.md` 第 4—8 章；TuGraph 界面图可执行 `python scripts/screenshot_tugraph.py` 复现（支持按图号单独重跑）。
