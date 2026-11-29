# HIF gateway image: Python 3.12 slim, non-root user, data in /data.
# Build:  docker build -t hif:0.4.0 .
# Run:    see docker-compose.yml (gateway behind Caddy for HTTPS).

FROM python:3.12-slim AS build
WORKDIR /src
COPY pyproject.toml README.md LICENSE NOTICE ./
COPY src ./src
# Add ",providers" to the extra below to bundle LiteLLM for AWS Bedrock, Vertex AI and watsonx.
ARG HIF_EXTRAS=""
RUN pip install --no-cache-dir --upgrade pip build \
 && python -m build --wheel --outdir /wheels \
 && if [ -n "$HIF_EXTRAS" ]; then pip wheel --no-cache-dir --wheel-dir /wheels "$(ls /wheels/*.whl)[$HIF_EXTRAS]"; fi

FROM python:3.12-slim
LABEL org.opencontainers.image.title="HIF gateway" \
      org.opencontainers.image.source="https://github.com/yassineelhif5-pixel/SmartAIModelsRouters" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.vendor="ZirconAI.fr"
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HIF_DATABASE_PATH=/data/hif.sqlite3 \
    HIF_GATEWAY_HOST=0.0.0.0 \
    HIF_GATEWAY_PORT=8765 \
    HIF_LOG_FORMAT=json
COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir /wheels/*.whl && rm -rf /wheels \
 && useradd --system --uid 10001 --create-home --home-dir /home/hif hif \
 && mkdir -p /data && chown hif:hif /data
USER hif
VOLUME ["/data"]
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8765/healthz', timeout=4).status == 200 else 1)"
CMD ["hif-gateway"]
