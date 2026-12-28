# REST API

Umowa między backendem (VM1), workerami (VM3) i interfejsem webowym (`frontend/`). Tutaj ustalamy format, zanim powstanie kod, żeby moduły mogły powstawać równolegle. Gotowe endpointy opisuje też Swagger: `http://localhost:8000/docs`.

Status endpointu: ✅ działa. Wszystkie endpointy z tego dokumentu działają.

## Zasady wspólne

- Adres bazowy: `/api/v1`.
- Treść żądań i odpowiedzi: JSON.
- Identyfikatory: UUID.
- Czas: ISO 8601 ze strefą. Odpowiedzi API są zawsze w UTC, zapisane jako `2026-11-05T12:00:00Z`.
- Listy to zwykłe tablice JSON, od razu w odpowiedzi. Stronicowanie: `skip` (od 0) i `limit` (1–1000, domyślnie 100).
- Pole bez wartości ma `null`, nie jest pomijane.

### Błędy

Każdy błąd ma pole `detail`. Dla kodów 401 i 404 to tekst:

```json
{ "detail": "Cel nie istnieje" }
```

Dla kodu 422 to format FastAPI, czyli lista błędnych pól:

```json
{
  "detail": [
    {
      "type": "timezone_aware",
      "loc": ["body", "checked_at"],
      "msg": "Input should have timezone info",
      "input": "2026-11-05T12:00:03"
    }
  ]
}
```

| Endpoint | Kod | Kiedy |
|----------|-----|-------|
| `POST /targets/` | 422 | błędne dane celu |
| `GET /targets/` | 422 | `skip` lub `limit` poza zakresem |
| `GET /targets/{id}`, `DELETE /targets/{id}` | 404 | cel nie istnieje |
| `PATCH /targets/{id}` | 404 | cel nie istnieje |
| `PATCH /targets/{id}` | 422 | cel po zmianie jest niepoprawny |
| `GET /worker/jobs` | 401 | brak nagłówka `Authorization` lub zły token |
| `GET /worker/jobs` | 422 | `limit` poza zakresem 1–100 |
| `POST /worker/results` | 401 | brak nagłówka `Authorization` lub zły token |
| `POST /worker/results` | 404 | `target_id` nie istnieje |
| `POST /worker/results` | 422 | brak pola, zły typ, nieznany `error_type`, `checked_at` bez strefy lub ponad 60 s w przyszłości |
| `GET /targets/{id}/results` | 404 | cel nie istnieje |
| `GET /targets/{id}/results` | 422 | `id` to nie UUID, `skip`, `limit` lub `since` niepoprawne |
| `POST /targets/`, `PATCH /targets/{id}` | 422 | nieznany rodzaj w `checks` albo rodzaj niepasujący do protokołu lub adresu |
| `POST /targets/`, `PATCH /targets/{id}` | 422 | dla `icmp` adres ze schematem, ścieżką albo portem |
| `POST /targets/`, `PATCH /targets/{id}` | 422 | dla `http`/`https` schemat adresu inny niż protokół (np. `https` z adresem `http://`) |
| `GET /worker/checks` | 401 | brak nagłówka `Authorization` lub zły token |
| `GET /worker/checks` | 422 | brak `kinds`, nieznany rodzaj, `limit` poza zakresem 1–100 |
| `POST /worker/snapshots`, `POST /worker/screenshots` | 401 | brak nagłówka `Authorization` lub zły token |
| `POST /worker/snapshots`, `POST /worker/screenshots` | 404 | `target_id` nie istnieje |
| `POST /worker/snapshots`, `POST /worker/screenshots` | 422 | brak pola, zły typ, nieznany `kind` lub `error_type`, `captured_at` bez strefy lub ponad 60 s w przyszłości, `hash` pusty przy `ok: true`, obraz nie WebP lub większy niż 5 MB |
| `GET /targets/{id}/snapshots` | 404 | cel nie istnieje |
| `GET /targets/{id}/snapshots`, `GET /changes` | 422 | nieznany `kind`, `since` bez strefy, `skip` lub `limit` poza zakresem |
| `GET /screenshots/{id}.webp`, `GET /screenshots/{id}/diff.webp` | 404 | zrzut lub obraz różnicy nie istnieje |
| `PATCH /settings` | 422 | wartość poza zakresem, nieznany rodzaj w `check_intervals` |
| `POST /optimizer/run` | 409 | brak rozwiązania dopuszczalnego przy obecnym budżecie i widełkach |
| `GET /optimizer/last` | 404 | optymalizator jeszcze nie był uruchomiony |

### Uwierzytelnianie

- **Worker:** nagłówek `Authorization: Bearer <WORKER_TOKEN>`. Token leży w `.env` na VM1 i VM3, nigdy w repozytorium.
- **Worker zrzutów:** ten sam nagłówek i ten sam token co worker sprawdzeń.
- **Administrator (panel):** bez logowania. Endpointy panelu (`/targets`, `/incidents`, `/changes`, `/certificates`, `/screenshots`, `/settings`, `/optimizer`) działają bez tokenu i nie powinny być wystawione poza zaufaną sieć.

## Przegląd endpointów

| Metoda i ścieżka | Kto używa | Status |
|------------------|-----------|--------|
| `GET /health` (bez `/api/v1`) | wszyscy | ✅ |
| `POST /targets/` | panel | ✅ |
| `GET /targets/` | panel | ✅ |
| `GET /targets/{id}` | panel | ✅ |
| `PATCH /targets/{id}` | panel | ✅ |
| `DELETE /targets/{id}` | panel | ✅ |
| `GET /worker/jobs` | worker | ✅ |
| `POST /worker/results` | worker | ✅ |
| `GET /targets/{id}/results` | panel | ✅ |
| `GET /incidents` | panel | ✅ |
| `GET /targets/{id}/uptime` | panel | ✅ |
| pole `checks` w `/targets` | panel | ✅ |
| `GET /worker/checks` | worker | ✅ |
| `POST /worker/snapshots` | worker | ✅ |
| `POST /worker/screenshots` | worker zrzutów | ✅ |
| `GET /targets/{id}/snapshots` | panel | ✅ |
| `GET /changes` | panel | ✅ |
| `GET /certificates` | panel | ✅ |
| `GET /screenshots/{id}.webp`, `GET /screenshots/{id}/diff.webp` | panel, worker zrzutów | ✅ |
| `GET /settings`, `PATCH /settings` | panel | ✅ |
| `POST /optimizer/run`, `GET /optimizer/last` | panel | ✅ |

Planowane wcześniej `GET /targets/{id}/whois`, `POST /worker/whois` i `GET /targets/{id}/screenshots` zastępują wspólne migawki, patrz [Kontrole okresowe i migawki](#kontrole-okresowe-i-migawki).

## Cele

Pola celu:

```json
{
  "id": "6efadee8-800f-416f-baa8-f39f63c527e9",
  "name": "Example",
  "url": "https://example.com",
  "protocol": "https",
  "check_interval_seconds": 60,
  "min_interval_seconds": 15,
  "max_interval_seconds": 600,
  "weight": 5,
  "is_active": true,
  "checks": ["ssl", "headers", "content", "dns", "whois", "screenshot"],
  "next_check_at": "2026-11-05T12:00:00+00:00",
  "last_checked_at": null,
  "status": "unknown",
  "status_changed_at": null,
  "created_at": "2026-11-05T12:00:00+00:00",
  "updated_at": "2026-11-05T12:00:00+00:00"
}
```

- `protocol`: `http`, `https`, `tcp` albo `icmp`.
- `url`: pełny adres dla `http` i `https`, `host:port` dla `tcp`, sam host lub IP dla `icmp` (bez schematu, ścieżki i portu).
- `check_interval_seconds`: od 15 do 86400. `weight`: od 1 do 10.
- `min_interval_seconds`, `max_interval_seconds`: widełki dla optymalizatora, od 15 do 86400. Muszą obejmować `check_interval_seconds`. Pominięte przyjmują 15 i 600, a gdy interwał wypada poza nie, wartość interwału.
- `checks`: włączone kontrole okresowe, podzbiór `ssl`, `headers`, `content`, `dns`, `whois`, `screenshot` (opis w [Kontrole okresowe i migawki](#kontrole-okresowe-i-migawki)). Pominięte albo `null` przy `POST` przyjmuje wartość domyślną dla protokołu: `https` wszystkie, `http` wszystkie bez `ssl`, `tcp` i `icmp` pusta lista. `ssl` tylko dla `https`. `headers`, `content` i `screenshot` tylko dla `http` i `https`. `dns` i `whois` tylko gdy host jest nazwą domeny, a nie adresem IP. Zmiana `protocol` w `PATCH` bez podania `checks` nie zmienia listy, a niepasująca lista daje `422`.
- `status`: tylko do odczytu, `unknown` (jeszcze bez wyniku), `up` albo `down`. `status_changed_at`: chwila ostatniej zmiany.
- `next_check_at`, `last_checked_at`: tylko do odczytu. Nowy cel ma `next_check_at` równe `created_at`, więc jest sprawdzany od razu, a `last_checked_at` puste.

`POST /targets/` przyjmuje te pola bez `id`, `status`, `status_changed_at`, `next_check_at`, `last_checked_at`, `created_at` i `updated_at`. Odpowiedź: `201` z całym celem.

`GET /targets/{id}` zwraca cel: `200`. `PATCH /targets/{id}` przyjmuje dowolny podzbiór pól z `POST` i zwraca cały cel: `200`. Pola sprawdzamy na całym celu po zmianie, a błędna zmiana nie zapisuje niczego. `DELETE /targets/{id}` usuwa cel razem z historią wyników i awarii: `204` bez treści.

## API workera

Pętla workera:

1. `GET /worker/jobs` co 5 s.
2. Dla każdego zadania worker zapisuje `checked_at`, a potem wywołuje `check_http(url)` dla `http`/`https`, `check_tcp(host, port)` dla `tcp` albo `check_icmp(host)` dla `icmp`.
3. Po porażce worker potwierdza awarię, patrz [Potwierdzanie awarii](#potwierdzanie-awarii).
4. `POST /worker/results` z wynikiem, `target_id`, `checked_at` i `confirmed`.
5. Jeśli odpowiedź ma pole `alert`, worker wysyła wiadomość na każdy kanał z ustawionym webhookiem (Slack, Discord).

### `GET /api/v1/worker/jobs?limit=N`

Zwraca aktywne cele z minionym terminem sprawdzenia, najstarszy termin pierwszy, i rezerwuje je dla tego workera. Wszystkie protokoły, także `icmp`. `limit`: 1–100, domyślnie 10.

Odpowiedź `200`, a gdy nie ma zadań, pusta tablica `[]`:

```json
[
  {
    "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
    "url": "https://example.com",
    "protocol": "https",
    "status": "up",
    "claimed_until": "2026-11-05T12:02:00+00:00"
  }
]
```

Rezerwacja trwa 120 s (`claimed_until`). Cel z ważną rezerwacją nie trafi do innego workera. Jeśli worker padnie i nie odeśle wyniku, po tym czasie cel wraca do kolejki.

Rezerwacja musi być atomowa. W PostgreSQL: `SELECT ... FOR UPDATE SKIP LOCKED`.

Ten `GET` celowo zmienia stan. Klient nie może go ponawiać automatycznie: zarezerwowałby kolejne cele, a poprzednie wróciłyby do kolejki po 120 s.

### `POST /api/v1/worker/results`

Treść to `CheckResult.to_dict()` z `checker/availability.py` oraz `target_id`, `checked_at` i `confirmed`. Samo `CheckResult` tych pól nie ma, dokleja je worker:

```json
{
  "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
  "checked_at": "2026-11-05T12:00:03+00:00",
  "target": "https://example.com",
  "ok": false,
  "status_code": 503,
  "response_time_ms": 412.7,
  "error_type": "http_5xx",
  "error_message": "Service Unavailable",
  "confirmed": true
}
```

- `target_id`: **jedyny identyfikator celu**. Worker bierze go bez zmian z `GET /worker/jobs`.
- `target`: adres, który worker faktycznie sprawdził. Pole jest informacyjne: backend nie szuka po nim celu, nie porównuje go z bazą i nie zapisuje. Jeśli administrator zmieni adres w trakcie sprawdzenia, wynik i tak należy do `target_id`.
- `checked_at`: chwila **rozpoczęcia** sprawdzenia, ustawiana przez workera tuż przed `check_http` lub `check_tcp`, czyli `datetime.now(UTC).isoformat()`. Początek, a nie koniec, żeby długi timeout nie przesuwał kolejnych terminów. Strefa jest obowiązkowa. Backend przyjmuje dowolne przesunięcie i zamienia je na UTC. Data bez strefy albo ponad 60 s w przyszłości daje `422`.
- `status_code`: `null` dla TCP i gdy nie było odpowiedzi HTTP.
- `error_type`: `null` albo `timeout`, `dns`, `tls`, `connection_refused`, `http_4xx`, `http_5xx`, `other`.
- `confirmed`: `true`, gdy ponowienia też się nie udały. Domyślnie `false`, a porażka bez potwierdzenia trafia tylko do historii.

Odpowiedź `201`:

```json
{
  "id": "b3a1c2d4-1111-4222-8333-444455556666",
  "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
  "next_check_at": "2026-11-05T12:01:03+00:00",
  "alert": { "type": "down", "downtime_seconds": null }
}
```

- `alert`: `null` albo alert do wysłania, `type` to `down` lub `up`. `downtime_seconds` jest podane przy `up`.

Backend zapisuje wynik, zdejmuje rezerwację i ustawia `next_check_at = checked_at + check_interval_seconds`. Wynik spóźniony, po wygaśnięciu rezerwacji, też jest zapisywany, ale nie cofa `next_check_at` ani `last_checked_at` i nie zdejmuje rezerwacji założonej po rozpoczęciu tego sprawdzenia, czyli należącej do innego workera. Zegary VM1 i VM3 mogą różnić się do 30 s.

Worker może bezpiecznie ponowić wysyłkę, np. po timeoucie. Para `target_id` + `checked_at` jest unikalna, więc drugi taki sam wynik nie tworzy duplikatu i dostaje `200` z tą samą treścią, także z tym samym `alert`. Worker, który nie dostał pierwszej odpowiedzi, wyśle więc alert po ponowieniu.

### Potwierdzanie awarii

Ponowienia wykonuje worker, a stan celu i `Incident` prowadzi backend.

1. Po nieudanym sprawdzeniu worker wykonuje `WORKER_CONFIRM_RETRIES` ponowień co `WORKER_CONFIRM_DELAY_SECONDS` sekund (domyślnie 3 i 5 s). Ponowienia nie liczą się do budżetu i nie trafiają do historii jako osobne wyniki.
2. Jeśli któreś ponowienie się uda, worker odsyła porażkę z `confirmed: false`. Wynik trafia do historii, stan celu zostaje.
3. Jeśli wszystkie się nie udadzą, worker odsyła `confirmed: true`.
4. Gdy cel ma już `status: down`, worker nie ponawia sprawdzeń, tylko od razu odsyła `confirmed: true`.

Czas wszystkich ponowień musi zmieścić się w 120 s rezerwacji. Inaczej worker nie wystartuje.

| Stan przed | Wynik | Stan po | Skutek |
|------------|-------|---------|--------|
| `unknown`, `up` | sukces | `up` | brak alertu |
| `down` | sukces | `up` | alert `up`, zamknięcie `Incident` |
| `unknown`, `up` | porażka potwierdzona | `down` | alert `down`, otwarcie `Incident` |
| `down` | porażka potwierdzona | `down` | brak alertu |
| dowolny | porażka niepotwierdzona | bez zmian | brak alertu |

Stan zmienia tylko najnowszy wynik celu. Wynik spóźniony trafia do historii i nie wysyła alertu. `started_at` i `resolved_at` incydentu to `checked_at` wyników, które zmieniły stan. Cel ma najwyżej jeden otwarty `Incident`, co pilnuje też indeks w bazie.

### `GET /api/v1/targets/{id}/results`

Historia wyników celu, najnowsze pierwsze. Parametry: `skip`, `limit`, opcjonalnie `since` (czas, wyniki od tej chwili włącznie). Z tego endpointu korzysta dashboard.

```json
[
  {
    "id": "b3a1c2d4-1111-4222-8333-444455556666",
    "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
    "checked_at": "2026-11-05T12:00:03+00:00",
    "ok": false,
    "status_code": 503,
    "response_time_ms": 412.7,
    "error_type": "http_5xx",
    "error_message": "Service Unavailable"
  }
]
```

## Panel: awarie i uptime

Format dla zadania „API dla interfejsu”. Dane o awariach zapisuje już backend, brakuje tylko odczytu.

### `GET /api/v1/incidents`

Awarie wszystkich celów, najnowsze pierwsze. Parametry: `skip`, `limit`, opcjonalnie `target_id`, `open` (`true` zwraca tylko trwające) i `since` (awarie rozpoczęte od tej chwili włącznie).

```json
[
  {
    "id": "c4a1c2d4-1111-4222-8333-444455556666",
    "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
    "target_name": "Example",
    "error_type": "http_5xx",
    "cause": "Service Unavailable",
    "started_at": "2026-11-05T12:00:03Z",
    "resolved_at": "2026-11-05T12:03:08Z",
    "downtime_seconds": 185
  }
]
```

Dla trwającej awarii `resolved_at` i `downtime_seconds` mają `null`.

### `GET /api/v1/targets/{id}/uptime`

Odsetek udanych sprawdzeń w ostatnich 24 h, 7 i 30 dniach. Pole bez wyników w danym okresie ma `null`.

```json
{
  "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
  "uptime_24h": 99.31,
  "uptime_7d": 99.87,
  "uptime_30d": null
}
```

## Kontrole okresowe i migawki

Format dla wersji końcowej (F3–F6). Wszystkie kontrole oprócz dostępności działają jednym mechanizmem:

1. Worker pobiera zadania z `GET /worker/checks`.
2. Wykonuje kontrolę i odsyła **migawkę** (stan celu w danej chwili) do `POST /worker/snapshots`, a zrzut ekranu do `POST /worker/screenshots`.
3. Backend porównuje migawkę z poprzednią i ustala, czy coś się zmieniło. Gdy trzeba, zwraca w odpowiedzi `alert`, który wysyła worker.

Kontrole okresowe mają własne interwały z [ustawień](#ustawienia) i własne terminy dla każdej pary cel + rodzaj. Nie liczą się do budżetu optymalizatora i nie zmieniają stanu celu (`status` prowadzi tylko dostępność).

### Rodzaje kontroli

| `kind` | Co sprawdza | Kto | Domyślny interwał |
|--------|-------------|-----|-------------------|
| `ssl` | certyfikat TLS: wystawca, daty, nazwy | worker sprawdzeń | 6 h |
| `headers` | nagłówki bezpieczeństwa HTTP | worker sprawdzeń | 1 h |
| `content` | treść strony (hash i różnice) | worker sprawdzeń | 30 min |
| `dns` | rekordy A, AAAA, CNAME, MX, NS, TXT | worker sprawdzeń | 1 h |
| `whois` | rejestrator, daty, serwery NS | worker sprawdzeń | 12 h |
| `screenshot` | zrzut ekranu i różnica z poprzednim | worker zrzutów | 1 h |

### Format `data` dla rodzajów

Pole `data` migawki ma osobny format dla każdego rodzaju. Gdy kontrola się nie udała (`ok: false`), `data` jest `null`.

`ssl`. Worker czyta certyfikat **bez weryfikacji**, żeby poznać daty także certyfikatu wygasłego lub niezaufanego. Wynik weryfikacji jest w `trusted` i `verify_error`. `ok: false` tylko wtedy, gdy nie udało się pobrać żadnego certyfikatu.

```json
{
  "issuer": "CN=R11, O=Let's Encrypt, C=US",
  "subject": "CN=example.com",
  "serial": "04a1b2c3d4e5f60718293a4b5c6d7e8f",
  "not_before": "2026-09-01T00:00:00Z",
  "not_after": "2026-11-30T23:59:59Z",
  "san": ["example.com", "www.example.com"],
  "trusted": true,
  "verify_error": null
}
```

`headers`. Tylko nagłówki z listy poniżej. Nazwy małymi literami, brakujący nagłówek ma `null` i trafia do `missing`.

```json
{
  "status_code": 200,
  "headers": {
    "strict-transport-security": "max-age=31536000",
    "content-security-policy": null,
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "same-origin",
    "server": "nginx"
  },
  "missing": ["content-security-policy"]
}
```

`content`. `text` to widoczny tekst strony: bez `<script>` i `<style>`, ciągi białych znaków zamienione na jedną spację, najwyżej 100 000 znaków (`truncated: true`, gdy ucięty).

```json
{
  "status_code": 200,
  "length": 1256,
  "text": "Urząd demo Strona testowa projektu Uptime ...",
  "truncated": false
}
```

`dns`. Rekordy posortowane, bez kropki na końcu nazw, MX jako `"priorytet nazwa"`. Brak rekordów danego typu to pusta lista. Nazwy małymi literami, długi TXT sklejony z kawałków. Błędy (`ok: false`): NXDOMAIN to `not_found`, brak odpowiedzi w limicie czasu to `timeout`, błąd wszystkich serwerów (np. SERVFAIL) to `dns`.

```json
{
  "domain": "example.com",
  "records": {
    "A": ["93.184.215.14"],
    "AAAA": [],
    "CNAME": [],
    "MX": ["10 mail.example.com"],
    "NS": ["a.iana-servers.net", "c.iana-servers.net"],
    "TXT": ["v=spf1 -all"]
  }
}
```

`whois`. Pola `WhoisData` z `checker/whois_lookup.py` (bez `ok`, `fetched_at` i pól błędu, które są w samej migawce). `domain` to domena zarejestrowana, np. `example.edu.pl` dla hosta `poczta.example.edu.pl`. Błędy: `not_found`, `rate_limited`, `timeout`, `dns`, `connection_refused`, `other`.

```json
{
  "domain": "example.com",
  "registrar": "RESERVED-Internet Assigned Numbers Authority",
  "creation_date": "1995-08-14T04:00:00Z",
  "expiration_date": "2027-08-13T04:00:00Z",
  "name_servers": ["a.iana-servers.net", "b.iana-servers.net"]
}
```

`screenshot`. Ustawia backend przy zapisie zrzutu. `diff_percent` i `diff_url` są `null` dla pierwszego zrzutu celu.

```json
{
  "width": 1280,
  "height": 800,
  "diff_percent": 12.4,
  "image_url": "/api/v1/screenshots/d7a1c2d4-1111-4222-8333-444455556666.webp",
  "diff_url": "/api/v1/screenshots/d7a1c2d4-1111-4222-8333-444455556666/diff.webp"
}
```

### Hash i wykrywanie zmian

- `hash`: SHA-256 (64 znaki hex) z obiektu JSON zawierającego tylko pola rodzaju z listy niżej, zapisanego z `sort_keys=True`, `separators=(",", ":")` i `ensure_ascii=False` (UTF-8). Dla `dns` z przykładu to `sha256('{"records":{...}}')`. Liczy go worker jedną wspólną funkcją z `checker/`, żeby wszyscy liczyli tak samo.
- Pola w hashu: `ssl` – `issuer`, `subject`, `serial`, `not_after`, `san`; `headers` – `headers`; `content` – `text`; `dns` – `records`; `whois` – jak dziś `whois_hash` w `checker/whois_lookup.py`; `screenshot` – bajty obrazu WebP (nie JSON).
- `changed: true`, gdy hash różni się od ostatniej **udanej** migawki tego rodzaju dla celu. Pierwsza migawka rodzaju nigdy nie jest zmianą. Nieudana migawka nie jest zmianą i nie przerywa porównania (następna udana porównuje się z ostatnią udaną).
- Zrzut: `changed: true`, gdy `diff_percent` ≥ `screenshot_diff_threshold` z ustawień (sam hash obrazu zmienia się prawie zawsze).
- `changes`: opis zmiany dla człowieka, najwyżej 200 linii, liczy backend. `ssl`, `headers`, `dns`, `whois`: jedna linia na zmienione pole, `"pole: stara → nowa"`. `content`: różnice tekstu w formacie unified diff (`difflib`). `screenshot`: `"różnica obrazu: 12,4 %"`. Gdy `changed: false`, pusta lista.

### Alerty z kontroli okresowych

Zgodnie z założeniami (F6) alert idzie tylko dla:

| Rodzaj | Kiedy | `alert` |
|--------|-------|---------|
| `whois`, `dns` | `changed: true` | `{"type": "change", "kind": "dns", "changes": [...]}` |
| `ssl` | `not_after` pierwszy raz w oknie `cert_warning_days` (także już wygasły) | `{"type": "cert_expiring", "not_after": "...", "days_left": 9}` |

- Alert `cert_expiring` przychodzi raz na certyfikat (para `serial` + `not_after`). Nowy certyfikat w oknie daje nowy alert.
- Zmiany `ssl`, `headers`, `content` i `screenshot` są tylko w panelu, bez alertu.
- `days_left`: pełne dni do `not_after` liczone przez backend (zaokrąglone w dół), ujemne dla wygasłego: −1 to wygaśnięcie w ciągu ostatniej doby, −2 dobę temu. Tak samo w `GET /certificates`.

### `GET /api/v1/worker/checks?kinds=...&limit=N`

Zwraca kontrole okresowe z minionym terminem, tylko aktywnych celów i tylko rodzajów włączonych w `checks` celu. Najstarszy termin pierwszy. `kinds` jest obowiązkowe, po przecinku (worker sprawdzeń prosi o `ssl,headers,content,dns,whois`, worker zrzutów o `screenshot`). `limit`: 1–100, domyślnie 10.

Odpowiedź `200`, a gdy nie ma zadań, `[]`:

```json
[
  {
    "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
    "kind": "dns",
    "url": "https://example.com",
    "host": "example.com",
    "claimed_until": "2026-11-05T12:02:00Z",
    "previous_screenshot_id": null
  }
]
```

- `host`: nazwa hosta z `url` (dla `tcp` część przed `:port`). Z niego korzystają `ssl` (port 443 albo port z adresu), `dns` i `whois`.
- `previous_screenshot_id`: tylko dla `screenshot`, ostatni udany zrzut celu albo `null`. Worker zrzutów pobiera go z `GET /screenshots/{id}.webp` i liczy `diff_percent`.
- Rezerwacja jak w `GET /worker/jobs`: atomowa (`FOR UPDATE SKIP LOCKED`), 120 s, dla `screenshot` 300 s. Ten `GET` zmienia stan i klient nie może go ponawiać automatycznie.

### `POST /api/v1/worker/snapshots`

Wynik kontroli okresowej (wszystkie rodzaje oprócz `screenshot`):

```json
{
  "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
  "kind": "dns",
  "captured_at": "2026-11-05T12:00:03+00:00",
  "ok": true,
  "error_type": null,
  "error_message": null,
  "hash": "f0170eebbec8314b46d0a80eff7de5c3189c5eb296d494462c88e4fd2f59e31f",
  "data": {
    "domain": "example.com",
    "records": {
      "A": ["93.184.215.14"],
      "AAAA": [],
      "CNAME": [],
      "MX": ["10 mail.example.com"],
      "NS": ["a.iana-servers.net", "c.iana-servers.net"],
      "TXT": ["v=spf1 -all"]
    }
  }
}
```

- `captured_at`: chwila rozpoczęcia kontroli, zasady jak `checked_at` w `/worker/results` (strefa obowiązkowa, zamiana na UTC, najwyżej 60 s w przyszłości).
- `ok: false`: `hash` i `data` są `null`, a `error_type` to `timeout`, `dns`, `tls`, `connection_refused`, `http_4xx`, `http_5xx`, `not_found`, `rate_limited`, `not_applicable` albo `other`. `not_applicable` oznacza, że rodzaj nie pasuje do celu (np. `whois` dla adresu IP).
- Para `target_id` + `kind` + `captured_at` jest unikalna. Ponowienie daje `200` z tą samą treścią, także z tym samym `alert`.
- Backend zdejmuje rezerwację i ustawia następny termin: `captured_at` + interwał rodzaju z ustawień. Wynik spóźniony zapisuje, ale nie cofa terminu i nie zdejmuje cudzej rezerwacji, tak jak w `/worker/results`.

Odpowiedź `201`:

```json
{
  "id": "e5a1c2d4-1111-4222-8333-444455556666",
  "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
  "kind": "dns",
  "changed": true,
  "changes": ["NS: a.iana-servers.net, b.iana-servers.net → a.iana-servers.net, c.iana-servers.net"],
  "next_at": "2026-11-05T13:00:03Z",
  "alert": {
    "type": "change",
    "kind": "dns",
    "changes": ["NS: a.iana-servers.net, b.iana-servers.net → a.iana-servers.net, c.iana-servers.net"]
  }
}
```

### `POST /api/v1/worker/screenshots`

Zrzut ekranu od workera zrzutów. Treść `multipart/form-data`:

| Część | Typ | Opis |
|-------|-----|------|
| `meta` | `application/json` | pola poniżej |
| `image` | `image/webp` | zrzut, najwyżej 5 MB; brak przy `ok: false` |
| `diff` | `image/webp` | obraz różnicy z poprzednim zrzutem, najwyżej 5 MB; tylko gdy był poprzedni |

```json
{
  "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
  "captured_at": "2026-11-05T12:00:03+00:00",
  "ok": true,
  "error_type": null,
  "error_message": null,
  "hash": "1b4f0e9851971998e732078544c96b36c3d01cedf7caa332359d6f1d83567014",
  "width": 1280,
  "height": 800,
  "previous_screenshot_id": "c9a1c2d4-1111-4222-8333-444455556666",
  "diff_percent": 12.4
}
```

- `diff_percent`: odsetek zmienionych pikseli względem `previous_screenshot_id`, 0–100, `null` dla pierwszego zrzutu.
- Zasady unikalności, rezerwacji i terminu jak w `/worker/snapshots` (`kind` = `screenshot`).
- Odpowiedź `201` jak w `/worker/snapshots`, `alert` zawsze `null`.

### `GET /api/v1/targets/{id}/snapshots`

Migawki celu, najnowsze pierwsze. Parametry: `skip`, `limit`, opcjonalnie `kind`, `changed` (`true` – tylko zmiany), `since` (czas ze strefą, włącznie).

```json
[
  {
    "id": "e5a1c2d4-1111-4222-8333-444455556666",
    "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
    "kind": "dns",
    "captured_at": "2026-11-05T12:00:03Z",
    "ok": true,
    "error_type": null,
    "error_message": null,
    "hash": "f0170eebbec8314b46d0a80eff7de5c3189c5eb296d494462c88e4fd2f59e31f",
    "data": { "domain": "example.com", "records": { "A": ["93.184.215.14"], "AAAA": [], "CNAME": [], "MX": ["10 mail.example.com"], "NS": ["a.iana-servers.net", "c.iana-servers.net"], "TXT": ["v=spf1 -all"] } },
    "changed": true,
    "changes": ["NS: a.iana-servers.net, b.iana-servers.net → a.iana-servers.net, c.iana-servers.net"]
  }
]
```

### `GET /api/v1/changes`

Ostatnie zmiany wszystkich celów do dashboardu („ostatnie zmiany WHOIS/DNS”), najnowsze pierwsze. Tylko migawki z `changed: true`. Parametry: `skip`, `limit`, opcjonalnie `kind`, `target_id`, `since`. Każdy element to migawka jak wyżej z dodatkowym polem `target_name`.

### `GET /api/v1/certificates`

Najnowszy udany certyfikat (`ssl`) każdego aktywnego celu, najbliżej wygasające pierwsze. Parametr `limit` (domyślnie 100).

```json
[
  {
    "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
    "target_name": "Example",
    "snapshot_id": "f1a1c2d4-1111-4222-8333-444455556666",
    "captured_at": "2026-11-05T06:00:03Z",
    "issuer": "CN=R11, O=Let's Encrypt, C=US",
    "subject": "CN=example.com",
    "not_after": "2026-11-30T23:59:59Z",
    "days_left": 25,
    "trusted": true
  }
]
```

### `GET /api/v1/screenshots/{id}.webp`, `GET /api/v1/screenshots/{id}/diff.webp`

Plik zrzutu i obraz różnicy, `200` z `Content-Type: image/webp`, `404`, gdy brak. Bez tokenu, jak reszta endpointów panelu. Pliki leżą na VM1 w katalogu zrzutów (`/srv/data/uptime/screenshots`).

## Ustawienia

### `GET /api/v1/settings`, `PATCH /api/v1/settings`

Jeden zestaw ustawień systemu. `PATCH` przyjmuje dowolny podzbiór pól, a `check_intervals` scala z obecnymi (można podać jeden rodzaj). Odpowiedź obu: `200` z całością.

```json
{
  "check_budget_per_minute": 60,
  "optimizer_enabled": false,
  "check_intervals": {
    "ssl": 21600,
    "headers": 3600,
    "content": 1800,
    "dns": 3600,
    "whois": 43200,
    "screenshot": 3600
  },
  "screenshot_diff_threshold": 5.0,
  "cert_warning_days": 14,
  "updated_at": "2026-11-05T12:00:00Z"
}
```

- `check_budget_per_minute`: 1–10 000, budżet sprawdzeń dostępności na minutę dla optymalizatora (parametr administratora).
- `optimizer_enabled`: `true` – backend sam uruchamia optymalizator (jak `POST /optimizer/run` z `apply: true`) po dodaniu i usunięciu celu, po zmianie jego wagi, widełek albo `is_active`, po zmianie budżetu i przy włączeniu tej opcji. Ręcznie ustawiony `check_interval_seconds` zostanie wtedy nadpisany przy najbliższym uruchomieniu. Brak rozwiązania nie blokuje zapisu celu ani ustawień: interwały zostają bez zmian, a powód jest w logu backendu (`uptime.optimizer`). `false` – interwały zmienia tylko administrator albo `POST /optimizer/run`.
- `check_intervals`: interwały kontroli okresowych w sekundach, 300–604 800 (od 5 min do 7 dni).
- `screenshot_diff_threshold`: 0–100, próg `diff_percent` dla zmiany zrzutu.
- `cert_warning_days`: 1–90, okno alertu o kończącym się certyfikacie.

## Optymalizator

### `POST /api/v1/optimizer/run`

Dobiera interwał sprawdzeń dostępności każdego aktywnego celu (solver z `backend/app/optimizer/`, model z [założeń](zalozenia.md#komponent-optymalizacji)) w widełkach `min_interval_seconds`–`max_interval_seconds` i przy budżecie `check_budget_per_minute`. Treść żądania:

```json
{ "apply": true }
```

`apply: false` liczy i zwraca wynik bez zmiany celów (podgląd w panelu). `apply: true` zapisuje `check_interval_seconds` i rozkłada `next_check_at` w czasie, żeby sprawdzenia nie startowały jednocześnie: i-ty z n aktywnych celów dostaje termin teraz + interwał · i/n. Termin nigdy nie przesuwa się na później, więc cel czekający na sprawdzenie (np. nowy) jest sprawdzany od razu.

Odpowiedź `200`:

```json
{
  "run_at": "2026-11-05T12:00:00Z",
  "method": "solver",
  "applied": true,
  "budget_per_minute": 5,
  "budget_used": 5.0,
  "objective": 135.0,
  "assignments": [
    {
      "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
      "target_name": "Example",
      "weight": 5,
      "interval_seconds": 15,
      "previous_interval_seconds": 60
    },
    {
      "target_id": "7a1b2c3d-4e5f-4061-8728-394a5b6c7d8e",
      "target_name": "Strona drugorzędna",
      "weight": 1,
      "interval_seconds": 60,
      "previous_interval_seconds": 60
    }
  ]
}
```

Przykład to przykład liczbowy z założeń: dwa cele o wagach 5 i 1, budżet 5 sprawdzeń na minutę.

- `objective`: wartość funkcji celu, suma `waga × interwał` (s).
- `budget_used`: suma `60 / interwał` po celach, nie przekracza budżetu.
- `method`: `solver` albo `heuristic` (gdy solver nie skończył w limicie czasu).
- `409`, gdy rozwiązania nie ma (np. nawet najdłuższe interwały przekraczają budżet). `detail` podaje minimalny potrzebny budżet. Interwały zostają bez zmian.

### `GET /api/v1/optimizer/last`

Ostatni wynik `POST /optimizer/run` albo automatycznego uruchomienia, w tym samym formacie. `404`, gdy optymalizator jeszcze nie działał.

## Przykłady umowy

Przykłady z tego dokumentu leżą w `tests/contract/` jako pliki JSON, po jednym na żądanie i odpowiedź:

- backend podaje je w OpenAPI (`examples` w schematach Pydantic), więc Swagger pokazuje te same dane,
- testy backendu wysyłają te żądania i porównują odpowiedzi,
- testy workera sprawdzają, że `CheckResult.to_dict()` z `target_id` i `checked_at` daje taki sam zestaw pól jak przykład żądania, a odpowiedzi czytają z tych samych plików.

Testy uruchamia job `test` w CI. Zmiana formatu wymaga więc zmiany pliku przykładu i przechodzi przez obie strony.

Przykłady (kontrole okresowe, migawki, ustawienia, optymalizator) dodatkowo sprawdza `tests/contract/test_examples.py`: zestaw pól, regułę `hash`, czasy w UTC i spójność wyniku optymalizatora. Typy dla panelu są w `frontend/src/api/types.ts`.

## Otwarte sprawy

Znane ograniczenia, które mogą zmienić API w kolejnej wersji:

- **WHOIS w zamkniętych sieciach.** Część zapór odrzuca protokół WHOIS (port 43), wtedy migawki `whois` kończą się `timeout`. RDAP (WHOIS po HTTPS) przechodzi zwykle bez problemu; przejście na RDAP zmieniłoby tylko worker, format `data` może zostać.
- **Wykres czasu odpowiedzi.** Panel pobiera surowe wyniki z `GET /targets/{id}/results` stronami po 1000 (tydzień celu co 15 s to ok. 40 tys. wyników). Endpoint z gotowymi przedziałami (mediana, minimum, maksimum, porażki) odciążyłby panel.
- **Optymalizator.** Podgląd (`apply: false`) i zastosowanie (`apply: true`) liczą wynik osobno, więc przy limicie czasu solvera mogą się różnić. Cel z widełkami, w których nie ma żadnego interwału z dozwolonego zbioru (15–600 s, dzielniki 3600), daje `409` dla całego uruchomienia.
