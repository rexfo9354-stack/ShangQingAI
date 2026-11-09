# 竞品雷达 AI 平台 · 一体化镜像（§19.3 Docker 交付）
# 用法见 docker-compose.yml：api 服务基于本镜像，数据库为 pgvector/pgvector:pg16
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

# 启动即自动建表 + 轻量补列迁移（app.db 初始化），无需额外迁移脚本
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
