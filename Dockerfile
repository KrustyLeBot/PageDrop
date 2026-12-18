# PageDrop: docker build -t pagedrop .
FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
ARG BUILD=dev
LABEL org.opencontainers.image.source="https://github.com/KrustyLeBot/PageDrop" \
      org.opencontainers.image.title="pagedrop" \
      org.opencontainers.image.description="Host uploaded HTML pages, public or behind a login"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MALLOC_ARENA_MAX=2 \
    PAGEDROP_DATA=/data PAGEDROP_HTPASSWD=/auth/htpasswd PAGEDROP_PORT=8080 PAGEDROP_BUILD=$BUILD \
    TMPDIR=/data/tmp
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir --no-compile -r requirements.txt
COPY pagedrop/ pagedrop/
# bytecode compiled now, so a read-only root filesystem costs nothing at run time
RUN python -m compileall -q /app /usr/local/lib/python3.12 \
 && useradd --uid 1000 --user-group --no-create-home --shell /usr/sbin/nologin pagedrop \
 && mkdir -p /data /auth && chown pagedrop:pagedrop /data
USER pagedrop
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=60s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4)"]
CMD ["python", "-m", "pagedrop"]
