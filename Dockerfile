# 非遗 GraphRAG 系统运行镜像（仅应用层，图数据库由 TuGraph 容器提供）
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TUGraph_HOST=http://tugraph:7070 \
    TUGraph_GRAPH=ich_graph

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
COPY graphrag ./graphrag
COPY kg ./kg
COPY frontend ./frontend
COPY config ./config
COPY data/processed/graph.json ./data/processed/graph.json

EXPOSE 8000
CMD ["python", "-m", "uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000"]