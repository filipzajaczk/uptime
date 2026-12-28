# Diagram ERD – model danych (wersja końcowa)

Model danych systemu Uptime w PostgreSQL 16 (modele w `backend/app/models/`, migracje Alembic w `backend/alembic/versions/`, najnowsza `d4e7f1a2b3c5`):

- **targets** – cele monitorowania z wagą, widełkami interwału i listą włączonych kontroli okresowych `checks` (F1),
- **check_results** – wyniki pojedynczych sprawdzeń dostępności (F2, pola zgodne z `checker.availability.CheckResult`),
- **incidents** – awarie: początek (`started_at`) i powrót (`resolved_at`) (F6),
- **snapshots** – migawki kontroli okresowych: certyfikat, nagłówki, treść, DNS, WHOIS i zrzut ekranu, z hashem, opisem zmiany i ścieżką pliku zrzutu (F3–F5),
- **check_schedules** – termin następnej kontroli okresowej dla każdej pary cel + rodzaj,
- **settings** – jeden wiersz ustawień: budżet sprawdzeń, automatyczny optymalizator, interwały kontroli, progi (F7, F8),
- **optimizer_runs** – wyniki uruchomień optymalizatora, także podglądów (F8).

Migawka nie przechowuje abonenta ani surowego rekordu WHOIS. Dane abonenta są po RODO zwykle ukryte, a surowy tekst zmienia się przy każdym zapytaniu, więc hash WHOIS liczy worker z rejestratora, dat i NS (`checker.whois_lookup.whois_hash`). Format pola `data` dla każdego rodzaju opisuje [api.md](../api.md), „Kontrole okresowe i migawki”. Usunięcie celu usuwa kaskadowo jego wyniki, awarie, migawki i terminy.

```mermaid
erDiagram
    TARGET ||--o{ CHECK_RESULT : "generuje"
    TARGET ||--o{ INCIDENT : "dotyczy"
    TARGET ||--o{ SNAPSHOT : "ma migawki"
    TARGET ||--o{ CHECK_SCHEDULE : "ma terminy kontroli"

    TARGET {
        uuid id PK
        string name "Nazwa lub alias podmiotu"
        string url "URL (http/https, schemat = protokół) albo host lub IP (tcp/icmp)"
        string protocol "http, https, tcp, icmp"
        int check_interval_seconds "Interwał sprawdzeń, min. 15 s"
        int min_interval_seconds "Dolne widełki optymalizatora, domyślnie 15 s"
        int max_interval_seconds "Górne widełki optymalizatora, domyślnie 600 s"
        int weight "Waga ważności 1-10 (optymalizator)"
        json checks "Włączone kontrole: ssl, headers, content, dns, whois, screenshot"
        timestamp next_check_at "Termin następnego sprawdzenia dostępności"
        timestamp claimed_until "Rezerwacja dla workera"
        timestamp last_checked_at "Ostatnie sprawdzenie"
        string status "unknown, up, down"
        timestamp status_changed_at "Ostatnia zmiana stanu"
        boolean is_active "Czy monitorowanie jest aktywne"
        timestamp created_at
        timestamp updated_at
    }

    CHECK_RESULT {
        uuid id PK
        uuid target_id FK
        boolean ok "Czy cel jest dostępny"
        int status_code "Kod HTTP (brak dla TCP i ping)"
        float response_time_ms "Czas odpowiedzi"
        string error_type "timeout, dns, tls, connection_refused, http_4xx, http_5xx, other"
        string error_message "Szczegóły błędu"
        timestamp checked_at
    }

    INCIDENT {
        uuid id PK
        uuid target_id FK
        string error_type "Typ błędu, który otworzył awarię"
        string cause "Opis błędu"
        timestamp started_at "Awaria (potwierdzona)"
        timestamp resolved_at "Powrót; pusty, gdy awaria trwa"
        int downtime_seconds
    }

    SNAPSHOT {
        uuid id PK
        uuid target_id FK
        string kind "ssl, headers, content, dns, whois, screenshot"
        timestamp captured_at "Chwila rozpoczęcia kontroli"
        boolean ok "Czy kontrola się udała"
        string error_type "Typ błędu, gdy ok = false"
        string hash "SHA-256 pól rodzaju (docs/api.md)"
        jsonb data "Dane rodzaju, np. rekordy DNS albo daty certyfikatu"
        boolean changed "Hash inny niż w ostatniej udanej migawce"
        jsonb changes "Opis zmiany: pole stara → nowa albo diff treści"
        text file_path "Plik zrzutu WebP na VM1 (tylko screenshot)"
        text diff_path "Obraz różnicy (tylko screenshot)"
    }

    CHECK_SCHEDULE {
        uuid target_id PK
        string kind PK "Rodzaj kontroli"
        timestamp next_at "Termin następnej kontroli"
        timestamp claimed_until "Rezerwacja dla workera"
    }

    SETTINGS {
        int id PK "Zawsze 1"
        int check_budget_per_minute "Budżet sprawdzeń dostępności na minutę"
        boolean optimizer_enabled "Automatyczny optymalizator"
        json check_intervals "Interwały kontroli okresowych w sekundach"
        float screenshot_diff_threshold "Próg zmiany zrzutu w procentach"
        int cert_warning_days "Okno alertu o kończącym się certyfikacie"
        timestamp updated_at
    }

    OPTIMIZER_RUN {
        uuid id PK
        timestamp run_at
        string method "solver, heuristic"
        boolean applied "Czy wynik zapisano w celach"
        int budget_per_minute
        float budget_used
        float objective "Suma waga × interwał"
        json assignments "Interwał przed i po dla każdego celu"
    }
```
