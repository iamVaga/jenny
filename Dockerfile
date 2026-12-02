FROM python:3.13-slim
WORKDIR /app
RUN mkdir /data && chown 10001 /data
COPY requirements-reports.txt ./
RUN pip install --no-cache-dir -r requirements-reports.txt
COPY app.py research.py access.py monitoring.py engine.py reconciliation.py intelligence.py evidence.py assurance.py analyst_reports.py thesis.py investigation.py ingestion.py stripe_readonly.py stripe_monitor.py stripe_fixture.py ai_adapter.py identity.py operations.py studio.py organizations.py benchmark.py index.html ui.js login.html login.js style.css demo-a.csv demo-b.csv ./
COPY fonts ./fonts
USER 10001
COPY crm_connector.py crm_checks.py crm_fixture.py crm_monitor.py JENNY-8-synthetic-companies.zip ./
ENV JENNY_DB=/data/jenny.sqlite3
CMD ["python", "app.py", "--bind", "0.0.0.0"]

