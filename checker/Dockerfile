# Worker sprawdzeń: dostępność (F2) i kontrole okresowe (F3).
FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY __init__.py alerts.py availability.py snapshots.py whois_lookup.py worker.py ./checker/
COPY checks ./checker/checks/
# Pliki z playbooka mają prawa 0640, a kontener działa jako użytkownik worker.
RUN chmod -R a+rX /app

RUN useradd --system --no-create-home worker
USER worker

ENV PYTHONUNBUFFERED=1

CMD ["python", "-m", "checker.worker"]
