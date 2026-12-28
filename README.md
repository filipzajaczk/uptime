# Uptime

Monitor dostępności i zmian stron internetowych. Pilnuje wielu niezależnych stron z zewnątrz, bez agentów i bez dostępu do ich serwerów: wykrywa awarie, podmianę treści, zmiany DNS i WHOIS oraz kończące się certyfikaty, a o ważnych zdarzeniach powiadamia na Slacku lub Discordzie.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/img/panel-stan-light.png">
  <img src="docs/img/panel-stan-dark.png" alt="Widok Stan: mapa celów, na czerwono dwa cele, które nie odpowiadają">
</picture>

Wielkość kafelka zależy od wagi celu, a awarie są zawsze na początku. Dane na zrzutach są fikcyjne.

## Co potrafi

**Wykrywa podmianę strony, która nadal zwraca 200 OK.** Zwykły monitor tego nie zauważy. Tu każdy zrzut ekranu jest porównywany z poprzednim, a widoczny tekst strony ma historię zmian.

![Zrzut ekranu strony przed podmianą i po niej, z procentem różnicy](docs/img/panel-zrzuty.png)

![Różnica w treści strony: usunięty tekst na czerwono, nowy na zielono](docs/img/panel-tresc.png)

**Sprawdza dostępność i potwierdza awarię.** HTTP(S), port TCP i ping, z typem błędu i czasem odpowiedzi. Alert idzie dopiero po kilku nieudanych ponowieniach, więc chwilowe zerwanie połączenia nie budzi nikogo w nocy.

![Szczegóły celu: stan, dostępność i wykres czasu odpowiedzi](docs/img/panel-cel.png)

**Pokazuje historię awarii** na osi czasu, z początkiem, czasem trwania i przyczyną.

![Oś czasu awarii z ostatnich 7 dni](docs/img/panel-awarie.png)

**Sam dobiera częstotliwość sprawdzeń.** Podajesz budżet sprawdzeń na minutę i wagi celów, a solver (OR-Tools CP-SAT) wybiera interwały tak, żeby awarie najważniejszych celów wykrywać najszybciej.

![Optymalizator: interwały przed i po, przy budżecie 12 sprawdzeń na minutę](docs/img/panel-optymalizator.png)

Do tego:

- kontrola certyfikatu TLS, nagłówków bezpieczeństwa, rekordów DNS i WHOIS, z zapisem każdej zmiany,
- alerty o awarii, powrocie, zmianie DNS lub WHOIS i kończącym się certyfikacie,
- symulator awarii do testów i pokazów, bez ruchu na cudze strony.

## Jak to działa

```mermaid
flowchart LR
    panel["Panel<br>React, TypeScript"] --> api["Backend<br>FastAPI + optymalizator"]
    api --> db[("PostgreSQL")]
    checker["Worker sprawdzeń"] -- "zadania i wyniki" --> api
    shots["Worker zrzutów<br>Playwright"] -- "zadania i zrzuty" --> api
    checker --> cele["Monitorowane strony"]
    shots --> cele
    checker --> alerty["Slack, Discord"]
```

Workery nie mają dostępu do bazy: pobierają zadania i odsyłają wyniki przez REST API z tokenem. O stanie celu i alertach decyduje backend. Więcej: [architektura](docs/diagramy/architektura.md) i [pozostałe diagramy](docs/diagramy/README.md).

## Uruchomienie

### Sam panel, z przykładowymi danymi

Potrzebny Node.js 24. Backend nie jest potrzebny.

```bash
cd frontend
npm ci
npm run dev        # http://localhost:5173
```

### Cały system lokalnie, z symulatorem awarii

Potrzebny Python 3.12 i Node.js 24. Baza to plik SQLite, więc Docker nie jest potrzebny.

1. Zainstaluj zależności (Git Bash, Linux lub macOS):

   ```bash
   python -m venv .venv
   source .venv/Scripts/activate      # Linux i macOS: source .venv/bin/activate
   pip install -r requirements-dev.txt
   cp .env.example .env
   ```

2. W `.env` wpisz dowolny `WORKER_TOKEN` i odkomentuj `DATABASE_URL`.

3. Uruchom każdą część w osobnym terminalu, z aktywnym `.venv`:

   ```bash
   cd backend && alembic upgrade head && uvicorn app.main:app --port 8000
   ```

   ```bash
   cd simulator && SIMULATOR_TARGETS_FILE=targets.demo.json uvicorn main:app --port 8081 --no-server-header
   ```

   ```bash
   python -m checker.worker
   ```

   ```bash
   cd frontend && npm ci && npm run dev:api      # http://localhost:5173
   ```

4. Dodaj cele z symulatora i zepsuj jeden z nich:

   ```bash
   export SIMULATOR_URL=http://127.0.0.1:8081 UPTIME_API_URL=http://127.0.0.1:8000
   python simulator/simctl.py register --demo --interval 15
   python simulator/simctl.py mode demo-ok 500
   ```

   W ciągu minuty kafelek `demo-ok` robi się czerwony (sprawdzenie co 15 s i trzy ponowienia). `mode demo-ok 200` przywraca stronę, `content demo-tresc defaced` podmienia jej treść. Wszystkie tryby: [simulator/README.md](simulator/README.md).

Alerty włącza `SLACK_WEBHOOK_URL` lub `DISCORD_WEBHOOK_URL` w `.env`. Zrzuty ekranu robi osobny worker, opisany w [screenshots/README.md](screenshots/README.md).

### Backend z PostgreSQL w Dockerze

Ustaw w `.env` `POSTGRES_PASSWORD` i `WORKER_TOKEN`, potem:

```bash
docker compose up -d --build
```

API i Swagger są pod `http://localhost:8000/docs`. Wdrożenie całości na trzech maszynach opisuje [deploy/README.md](deploy/README.md).

> [!WARNING]
> Panel i API nie mają jeszcze logowania. Nie wystawiaj ich poza zaufaną sieć.

## Testy

```bash
ruff check .
pytest
cd frontend && npm test && npm run build
```

To samo uruchamia [GitHub Actions](.github/workflows/ci.yml) przy każdym pull requeście.

## Repozytorium

| Katalog | Zawartość |
|---|---|
| `backend/` | REST API, harmonogram, wykrywanie zmian, optymalizator, migracje bazy |
| `checker/` | worker sprawdzeń: dostępność, certyfikat, nagłówki, treść, DNS, WHOIS, alerty |
| `screenshots/` | worker zrzutów ekranu i porównanie obrazów |
| `frontend/` | panel webowy |
| `simulator/` | symulator awarii i skrypt `simctl.py` |
| `optimizer/` | ewaluacja optymalizatora |
| `deploy/` | wdrożenie Ansible |
| `tests/` | testy i przykłady umowy API |
| `docs/` | [założenia](docs/zalozenia.md), [REST API](docs/api.md), [decyzje techniczne](docs/koncepcja-techniczna.md), [diagramy](docs/diagramy/README.md) |

Projekt powstał jako praca zespołowa. Zasady współpracy: [CONTRIBUTING.md](CONTRIBUTING.md).
