FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple

# Only dependencies are baked into the image. Application source is mounted
# at /app/src, so editing code does not require rebuilding the image.
COPY requirements-ci.lock pyproject.toml ./
RUN pip install --no-cache-dir -r requirements-ci.lock

EXPOSE 8000
CMD ["uvicorn", "wl814_fastapi_demo.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload", "--reload-dir", "/app/src"]
