FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY rules.yaml .
COPY tools ./tools
COPY sample_logs ./sample_logs
COPY runbooks ./runbooks

RUN useradd --system --uid 1001 monitor && mkdir -p /data && chown monitor /data
USER monitor

ENV MONITOR_DATABASE_URL=sqlite:////data/monitor.db
EXPOSE 8000
CMD ["uvicorn", "app.asgi:app", "--host", "0.0.0.0", "--port", "8000"]
