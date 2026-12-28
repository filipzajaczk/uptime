# Worker zrzutów ekranu (F5). Wersja obrazu musi być taka sama jak playwright w requirements.txt.
FROM mcr.microsoft.com/playwright/python:v1.64.1-noble

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --break-system-packages -r requirements.txt

COPY __init__.py capture.py compare.py worker.py ./screenshots/
# Pliki z playbooka mają prawa 0640, a kontener działa jako pwuser.
RUN chmod -R a+rX /app

# Ręczne zrzuty (python -m screenshots.capture) zapisują pliki w /data/screenshots.
# Worker wysyła zrzuty do backendu i niczego nie zapisuje na dysku VM3.
RUN mkdir -p /data/screenshots && chown pwuser:pwuser /data/screenshots
USER pwuser

ENV PYTHONUNBUFFERED=1

CMD ["python", "-m", "screenshots.worker"]
