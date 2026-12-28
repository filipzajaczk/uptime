# Sekwencja pracy workera sprawdzeń

Worker z `checker/worker.py` ma dwie pętle w osobnych wątkach: dostępność i kontrole okresowe. API workera jest w `backend/app/api/v1/worker.py`, format w [api.md](../api.md). Wartości domyślne pochodzą z `checker/docker-compose.yml`: 4 równoległe sprawdzenia dostępności, 2 równoległe kontrole okresowe, odpytanie co 5 s, 3 ponowienia potwierdzające co 5 s.

## Dostępność (F2, F6)

```mermaid
sequenceDiagram
    participant W as Worker (VM3)
    participant API as Backend API (VM1)
    participant DB as PostgreSQL
    participant C as Cel
    participant K as Slack (Discord)

    loop co WORKER_POLL_SECONDS (5 s)
        W->>API: GET /worker/jobs?limit=4 (Bearer)
        API->>DB: SELECT … FOR UPDATE SKIP LOCKED
        API->>DB: claimed_until = now + 120 s
        API-->>W: lista zadań
        W->>W: checked_at = now (UTC)
        W->>C: check_http / check_tcp / check_icmp
        C-->>W: CheckResult
        alt porażka i status celu ≠ down
            loop do 3 ponowień co 5 s
                W->>C: ponowne sprawdzenie
            end
            Note over W: confirmed = true, gdy wszystkie ponowienia zawiodły
        else porażka i status celu = down
            Note over W: confirmed = true bez ponowień
        end
        W->>API: POST /worker/results (wynik, checked_at, confirmed)
        API->>DB: zapis check_results, apply_result (stan, Incident)
        API->>DB: next_check_at = checked_at + check_interval_seconds
        API-->>W: 201 { alert }
        opt alert down / up
            W->>K: webhook (do 3 prób na kanał)
        end
    end
```

## Kontrole okresowe (F3–F6)

Worker zrzutów działa tak samo, ale pyta tylko o `kind = screenshot`, porównuje obraz z poprzednim zrzutem (`GET /screenshots/{id}.webp`) i wysyła oba obrazy w `POST /worker/screenshots`.

```mermaid
sequenceDiagram
    participant W as Worker (VM3)
    participant API as Backend API (VM1)
    participant DB as PostgreSQL
    participant C as Cel / DNS / WHOIS
    participant K as Slack (Discord)

    loop co WORKER_POLL_SECONDS (5 s)
        W->>API: GET /worker/checks?kinds=ssl,headers,content,dns,whois&limit=2
        API->>DB: check_schedules z minionym terminem, rezerwacja 120 s
        API-->>W: zadania (target_id, kind, url, host)
        W->>C: kontrola rodzaju (certyfikat, nagłówki, treść, rekordy DNS, WHOIS)
        C-->>W: dane rodzaju albo błąd
        W->>W: hash pól rodzaju (checker/snapshots.py)
        W->>API: POST /worker/snapshots (kind, ok, hash, data)
        API->>DB: porównanie z ostatnią udaną migawką: changed, changes
        API->>DB: next_at = captured_at + interwał rodzaju z ustawień
        API-->>W: 201 { changed, changes, alert }
        opt alert: zmiana DNS/WHOIS albo kończący się certyfikat
            W->>K: webhook
        end
    end
```
