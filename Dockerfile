FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    curl \
    tesseract-ocr \
    tesseract-ocr-eng \
    tesseract-ocr-hin \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt /tmp/requirements.txt
# Pre-install lightweight CPU-only PyTorch wheel.
# Prevents downloading 2.8GB+ of unused CUDA/Triton/Nvidia GPU binaries on servers,
# cutting container build time from 12+ minutes down to ~30 seconds.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -r /tmp/requirements.txt

# Install Playwright Chromium browser & OS dependencies for PDF export & JS crawling
# PLAYWRIGHT_SKIP_FFMPEG_INSTALL=1 prevents downloading unused FFmpeg (which frequently times out on Microsoft CDN)
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PLAYWRIGHT_SKIP_FFMPEG_INSTALL=1
RUN playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

COPY backend /app

ENV PYTHONUNBUFFERED=1 \
    ENVIRONMENT=production \
    DEBUG=false \
    PRODUCTION_DATA_INTEGRITY_MODE=true

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
