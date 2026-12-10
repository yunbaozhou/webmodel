FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    WM_DATA=/data WM_HOST=0.0.0.0 WM_PORT=8800 WM_USE_BUNDLED=1

WORKDIR /app
COPY requirements.txt pyproject.toml README.md ./
COPY webmodel ./webmodel
RUN pip install --no-cache-dir -r requirements.txt \
 && pip install --no-cache-dir . \
 && playwright install --with-deps chromium \
 && useradd -m -u 10001 wm && mkdir -p /data && chown -R wm /data /ms-playwright

USER wm
VOLUME ["/data"]
EXPOSE 8800
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8800/health').status==200 else 1)"
CMD ["webmodel", "serve", "--host", "0.0.0.0", "--port", "8800"]
