# 使用轻量级的 Python 3.11 Slim 镜像
FROM python:3.11-slim

# 设置工作目录
WORKDIR /app

# 设置环境变量
# PYTHONDONTWRITEBYTECODE: 不生成 .pyc 文件
# PYTHONUNBUFFERED: 让日志实时输出
ENV PYTHONDONTWRITEBYTECODE=1 \
  PYTHONUNBUFFERED=1

# 先复制依赖文件（利用 Docker 层缓存）
COPY requirements.txt .

# 安装依赖
# --no-cache-dir 减少镜像体积
RUN pip install --no-cache-dir -r requirements.txt

# 复制项目代码和模板
COPY main.py .
COPY templates/ ./templates/
COPY static/ ./static/

# 暴露端口 (根据 main.py 中的配置)
EXPOSE 5001

# 启动命令
# 注意：由于 SQLite 数据库在容器内，建议将数据库文件路径挂载到外部卷
CMD ["python", "main.py"]
