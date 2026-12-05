FROM ghcr.io/astral-sh/uv:0.9.26 AS uv
FROM python:3.12-slim
COPY --from=uv /uv /uvx /bin/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_LINK_MODE=copy \
    HF_HOME=/var/cache/huggingface HF_HUB_DISABLE_TELEMETRY=1 \
    TOKENIZERS_PARALLELISM=false OMP_NUM_THREADS=2
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --extra model --no-dev --no-install-project
COPY src ./src
COPY alembic ./alembic
COPY alembic.ini ./
RUN uv sync --locked --extra model --no-dev && \
    useradd --uid 10001 --create-home gorumi && \
    mkdir -p /var/cache/huggingface && chown -R gorumi:gorumi /var/cache/huggingface
ENV PATH="/app/.venv/bin:$PATH"
USER gorumi
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn gorumi.main:create_app --factory --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips=\"${GORUMI_FORWARDED_ALLOW_IPS:-127.0.0.1}\""]
