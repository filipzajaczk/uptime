FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Kod jako pakiet simulator (python -m simulator.serve), plik celów jak dotąd w /app.
COPY main.py tls.py serve.py simulator/
COPY targets.demo.json ./
# Pliki z playbooka mają prawa 0640, a kontener działa jako nobody.
# /ca należy do nobody, więc nowy wolumen nazwany (docker run -v sim-ca:/ca) też.
RUN chmod -R a+rX /app && mkdir -m 0700 /ca && chown nobody /ca
# Kod zapisuje tylko CA w SIMULATOR_CA_DIR (wolumen), więc kontener może działać z --read-only.
USER nobody
# 8000 HTTP, 8443–8445 HTTPS (valid, expiring, expired), gdy ustawiono SIMULATOR_CA_DIR.
EXPOSE 8000 8443 8444 8445
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]
# Jeden proces: tryby celów są w pamięci, więc kilka procesów miałoby różny stan.
# serve.py wyłącza log dostępu (przy ~100 celach rósłby na dysku VM2) i nagłówek
# "server: uvicorn" (nagłówek server ustawia cel, headers).
CMD ["python", "-m", "simulator.serve"]
