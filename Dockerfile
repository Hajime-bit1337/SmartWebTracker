FROM python:3.12-slim
WORKDIR /app
LABEL org.opencontainers.image.title="SmartWebTracker" org.opencontainers.image.version="1.1.0"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt \
    && groupadd -g 11001 tracker && useradd --system -u 11001 -g tracker tracker \
    && install -d -o tracker -g tracker /app/data
COPY src/smartwebtracker/ src/smartwebtracker/
USER tracker
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8765/api/state', timeout=3).close()"]
CMD ["python", "-m", "smartwebtracker", "--container"]
