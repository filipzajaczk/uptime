# Architektura systemu

Komponenty systemu Uptime i przepływy między nimi. Workery na VM3 pobierają zadania i zapisują wyniki wyłącznie przez REST API backendu, bez dostępu do bazy ([koncepcja-techniczna.md](../koncepcja-techniczna.md)); port 5432 przyjmuje ruch tylko z samej VM1. Format wszystkich wywołań opisuje [api.md](../api.md). Alerty idą na każdy kanał, który ma ustawiony webhook.

```mermaid
flowchart LR
    analityk(["Analityk CSIRT"])

    subgraph VM1["VM1"]
        frontend["Panel webowy<br>frontend/ (React, nginx) :8080"]
        backend["Backend REST API<br>FastAPI :8000<br>harmonogram, wykrywanie zmian,<br>decyzja o alertach"]
        opt["Optymalizator<br>backend/app/optimizer (CP-SAT)"]
        db[("PostgreSQL 16")]
        pliki[("Zrzuty WebP<br>/srv/data/uptime/screenshots")]
    end

    subgraph VM3["VM3"]
        checker["Worker sprawdzeń<br>checker/"]
        screenshots["Worker zrzutów<br>screenshots/ (Playwright)"]
    end

    subgraph VM2["VM2"]
        sim["Symulator awarii<br>simulator/ :80, HTTPS :443 :8444 :8445"]
    end

    cele["Cele monitorowane<br>(HTTP/HTTPS, TCP, ping)"]
    rejestry["Serwery DNS i WHOIS"]
    slack["Slack<br>(webhook)"]
    discord["Discord<br>(webhook)"]
    simctl["simctl.py"]

    analityk -- "tunel SSH" --> frontend
    frontend -- "/api" --> backend
    backend --> db
    backend --> pliki
    backend -- "POST /optimizer/run,<br>automat przy optimizer_enabled" --> opt
    checker -- "GET /worker/jobs, POST /worker/results<br>GET /worker/checks, POST /worker/snapshots<br>Bearer WORKER_TOKEN" --> backend
    screenshots -- "GET /worker/checks?kinds=screenshot<br>POST /worker/screenshots" --> backend
    checker -- "dostępność, certyfikat,<br>nagłówki, treść" --> cele
    checker -- "dostępność i kontrole<br>(CA symulatora)" --> sim
    checker -- "rekordy DNS, WHOIS" --> rejestry
    screenshots -- "zrzut strony" --> cele
    screenshots -- "zrzut strony" --> sim
    checker -- "alerty: awaria, powrót,<br>zmiana DNS/WHOIS, certyfikat" --> slack
    checker -- "te same alerty" --> discord
    simctl -- "/admin/*" --> sim
    simctl -- "POST /targets/" --> backend
```

- **Backend** decyduje o stanie celu i o alertach: porównuje migawkę z ostatnią udaną (hash), zapisuje opis zmiany i w odpowiedzi do workera zwraca `alert`. Worker tylko go wysyła.
- **Worker sprawdzeń** ma dwie pętle w osobnych wątkach: dostępność (z potwierdzaniem awarii) i kontrole okresowe (certyfikat, nagłówki, treść, DNS, WHOIS). Ufa też CA symulatora (`WORKER_CA_FILE`).
- **Worker zrzutów** porównuje nowy zrzut z poprzednim (piksele, `diff_percent`) i wysyła oba obrazy do backendu, który zapisuje je na dysku VM1.
- **Optymalizator** jest częścią backendu. Uruchamia go panel (`POST /optimizer/run`) albo sam backend po zmianie celów i budżetu, gdy włączono `optimizer_enabled`.
