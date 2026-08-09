# Tag verified against Docker Hub's library/python tag list on 2026-08-09.
FROM python:3.14.7-slim-trixie

# tzdata matters here: "yesterday" and "last week" are computed from the local
# date, so a container without zoneinfo would silently report the wrong days.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Tehran \
    ARVAN_REPORT_OUTDIR=/app/storage

WORKDIR /app

COPY arvan/ ./arvan/
COPY arvan_report.py arvan_buckets.py README.md ./
COPY docker/entrypoint.sh /usr/local/bin/entrypoint

# The storage dir is normally a bind mount; this is the fallback so the image
# still works standalone, and it is world-writable because compose may run the
# container as an arbitrary host UID.
RUN chmod +x /usr/local/bin/entrypoint \
    && mkdir -p /app/storage \
    && chmod 0777 /app/storage

ENTRYPOINT ["/usr/local/bin/entrypoint"]
