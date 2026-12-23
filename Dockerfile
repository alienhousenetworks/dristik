FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    curl \
    tesseract-ocr \
    tesseract-ocr-eng \
    tesseract-ocr-hin \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt backend/constraints.txt /tmp/
# CPU-only PyTorch wheel: "2.x+cpu" on the extra index sorts above the plain PyPI build of the same version.
# Prevents downloading 2.8GB+ of unused CUDA/Triton/Nvidia GPU binaries on servers,
# cutting container build time from 12+ minutes down to ~30 seconds.
RUN pip install --no-cache-dir -c /tmp/constraints.txt -r /tmp/requirements.txt \
    --extra-index-url https://download.pytorch.org/whl/cpu

# Install Playwright Chromium browser & OS dependencies for PDF export & JS crawling
# PLAYWRIGHT_SKIP_FFMPEG_INSTALL=1 prevents downloading unused FFmpeg (which frequently times out on Microsoft CDN)
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PLAYWRIGHT_SKIP_FFMPEG_INSTALL=1
RUN playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

COPY backend /app

# Unprivileged runtime user. The entrypoint fixes ownership of old root-owned volumes, then drops root.
RUN groupadd --system app && useradd --system --gid app --create-home --home-dir /home/app app \
    && mkdir -p /app/data /home/app/.cache/huggingface \
    && chown -R app:app /app/data /home/app \
    && chmod -R a+rX /ms-playwright
COPY deployment/docker/api-entrypoint.sh /usr/local/bin/api-entrypoint.sh

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HF_HOME=/home/app/.cache/huggingface \
    ENVIRONMENT=production \
    DEBUG=false \
    PRODUCTION_DATA_INTEGRITY_MODE=true

EXPOSE 8000

# Readiness, not just liveness: /health/ready checks the database and the worker queue.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health/ready || exit 1

ENTRYPOINT ["/usr/local/bin/api-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
