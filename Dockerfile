FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/app/data

WORKDIR /app
RUN groupadd --gid 10001 tracker \
    && useradd --uid 10001 --gid tracker --no-create-home --shell /usr/sbin/nologin tracker \
    && mkdir -p /app/data \
    && chown -R tracker:tracker /app

COPY requirements.txt ./requirements.txt
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY --chown=tracker:tracker tibot ./tibot
USER 10001:10001

HEALTHCHECK --interval=60s --timeout=5s --start-period=90s --retries=3 \
    CMD python -m tibot status || exit 1

ENTRYPOINT ["python", "-m", "tibot"]
CMD ["run"]
