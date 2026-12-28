# Symulator awarii

Serwer testowy dla silnika sprawdzeń. Udaje wiele niezależnych celów pod adresami `/t/{id}`. Każdy cel ma własny tryb (działa, błąd 500, opóźnienie, zerwanie połączenia, naprzemienna awaria, awaria w oknie czasu), wariant treści strony i zestaw nagłówków bezpieczeństwa. Wszystko to można zmienić w trakcie działania.

Te same cele są dostępne po HTTP i po HTTPS, na trzech portach z trzema certyfikatami: ważnym, wygasającym i wygasłym (patrz [HTTPS i certyfikaty](#https-i-certyfikaty)).

Stan celów jest tylko w pamięci procesu. Symulator nie trzyma historii, a restart przywraca stan początkowy. Na dysk zapisuje tylko CA dla HTTPS.

## Bezpieczeństwo

Zgodnie z [założeniami](../docs/zalozenia.md#bezpieczeństwo-testów) ruch testowy i symulowane awarie dotyczą tylko własnych stron na VM2. Symulator działa na VM2 (`http://192.168.1.32/`). Porty 80, 443, 8444 i 8445 nie są wystawione na zewnątrz, więc `simctl.py` i `curl` uruchamia się z sieci wewnętrznej (VM1 lub VM3). `simctl.py` odmawia pracy z symulatorem pod innym adresem niż VM2, `127.0.0.1` lub `localhost`.

Endpointy `/admin/*` są domyślnie otwarte, bo sieć wewnętrzna jest zamknięta. Jeśli ustawiono `SIMULATOR_ADMIN_TOKEN`, wymagają nagłówka `X-Admin-Token`. Token trzymamy w `.env` lub w zmiennej CI, nigdy w repozytorium.

## Uruchomienie

```bash
docker build -t uptime-simulator .
docker run -p 8000:8000 -e SIMULATOR_TARGETS_FILE=/app/targets.demo.json uptime-simulator
# z HTTPS: wolumen na CA i porty 8443–8445 kontenera
docker run -p 8000:8000 -p 8443-8445:8443-8445 -v sim-ca:/ca -e SIMULATOR_CA_DIR=/ca \
  -e SIMULATOR_TARGETS_FILE=/app/targets.demo.json uptime-simulator
```

Kontener startuje przez `python -m simulator.serve`: jeden proces, jedna aplikacja, serwer HTTP na 8000 i, gdy ustawiono `SIMULATOR_CA_DIR`, trzy serwery HTTPS. Wszystkie obsługują ten sam stan celów. Bez Dockera, z katalogu głównego repozytorium:

```bash
python -m simulator.serve                                   # tylko HTTP, port 8000
SIMULATOR_CA_DIR=simulator/ca python -m simulator.serve     # HTTP i HTTPS
```

`simulator/ca/` jest w `.gitignore` i `.dockerignore`, bo leży tam klucz CA.

Sam HTTP działa też po staremu, z katalogu `simulator/`:

```bash
uvicorn main:app --port 8000 --workers 1 --no-server-header
```

Zawsze jeden proces (`--workers 1`), bo tryby celów są w pamięci procesu. `--no-server-header` wyłącza nagłówek `server: uvicorn`, który uvicorn dokłada do każdej odpowiedzi. Bez tej opcji cel z `headers: none` nadal miałby nagłówek `server`, a cel z `secure` dwa takie nagłówki. `serve.py` wyłącza go sam.

| Zmienna | Domyślnie | Znaczenie |
|---------|-----------|-----------|
| `SIMULATOR_MODE` | `200` | tryb strony głównej i celów bez ustawień: `200`, `500`, `delay`, `drop` |
| `SIMULATOR_DELAY_SECONDS` | `5` | opóźnienie trybu `delay`, gdy cel ani adres go nie podają (0–60) |
| `SIMULATOR_TARGETS_FILE` | brak | plik JSON z celami ładowany przy starcie, np. `/app/targets.demo.json` |
| `SIMULATOR_ADMIN_TOKEN` | brak | gdy ustawiony, `/admin/*` wymaga nagłówka `X-Admin-Token` |
| `SIMULATOR_CA_DIR` | brak | katalog CA, włącza HTTPS na portach 8443–8445 (tylko `serve.py`). Na VM2 `/ca` z wolumenu `/opt/simulator-ca` |
| `SIMULATOR_LOG_LEVEL` | `info` | poziom logu uvicorna w `serve.py` |

## Tryby

| Tryb | Zachowanie |
|------|------------|
| `200` | odpowiedź 200. Na `/` treść `OK`, na `/t/{id}` strona HTML w wariancie celu (patrz [Treść i nagłówki](#treść-i-nagłówki)) |
| `500` | odpowiedź 500 Internal Server Error |
| `delay` | odpowiedź 200 po `delay` sekundach. Używa `asyncio.sleep`, więc nie blokuje innych celów. |
| `drop` | serwer wysyła nagłówki i zrywa połączenie w trakcie odpowiedzi |
| `flap` | na zmianę: `period` sekund działa (200), potem `period` sekund awaria (`fail_mode`). Fazy liczą się od chwili ustawienia trybu. Domyślnie `period` = 30 s, `fail_mode` = `500`. |
| `window` | awaria (`fail_mode`) w oknie czasu, poza nim 200. Okno podaje się jako `start` i `end` (ISO 8601 ze strefą, np. `2026-11-10T10:00:00Z`) albo jako `start_in` i `duration` w sekundach od chwili ustawienia. |

`fail_mode` to `500`, `delay` albo `drop`.

Jak checker (`checker.availability.check_http`) widzi te tryby, pokazują testy integracyjne w `tests/simulator/test_check_http_integration.py`:

| Tryb | `ok` | `status_code` | `error_type` |
|------|------|---------------|--------------|
| `200` | tak | 200 | brak |
| `500` | nie | 500 | `http_5xx` |
| `delay` krótszy od limitu checkera | tak | 200 | brak |
| `delay` dłuższy od limitu checkera | nie | brak | `timeout` |
| `drop` | nie | brak | `other` |

Checker nie ma osobnego typu dla zerwanego połączenia, dlatego `drop` daje `other`. Każde żądanie w trybie `drop` zostawia w logu kontenera traceback uvicorna, więc kontener powinien mieć limit logów (`--log-opt max-size`).

## Treść i nagłówki

Dotyczy tylko celów `/t/{id}`. Strona główna `/` i `/health` odpowiadają jak dotąd (`OK`, bez nagłówków bezpieczeństwa), bo tego oczekują proste sprawdzenia przez `curl`.

`content`: wariant strony w trybie `200`.

| Wartość | Strona |
|---------|--------|
| `normal` (domyślnie) | „Serwis testowy CSIRT”: tytuł, trzy akapity, jasne tło |
| `defaced` | „HACKED BY SIMULATOR”: inny tekst, czerwony baner „STRONA PODMIENIONA”, ciemne tło |

Obie strony są stałe (bez dat i losowości), więc kontrola `content` widzi zmianę tylko przy zmianie wariantu, a zrzut przed/po pokazuje inny wygląd. Tryby `500`, `delay` i `drop` mają treść jak dotąd.

`headers`: nagłówki bezpieczeństwa z `docs/api.md`, dokładane do odpowiedzi `200`, `500` i `delay` (przy `drop` odpowiedź się urywa).

| Wartość | Nagłówki |
|---------|----------|
| `none` (domyślnie) | żaden |
| `secure` | wszystkie sześć, wartości poniżej |
| lista, np. `["x-frame-options", "server"]` | tylko wskazane, z wartościami jak w `secure` |

| Nagłówek | Wartość |
|----------|---------|
| `strict-transport-security` | `max-age=31536000` |
| `content-security-policy` | `default-src 'self'` |
| `x-frame-options` | `DENY` |
| `x-content-type-options` | `nosniff` |
| `referrer-policy` | `same-origin` |
| `server` | `uptime-simulator` |

HSTS przez HTTP przeglądarki ignorują, ale checker go odczytuje, więc do kontroli `headers` wystarcza.

`content` i `headers` działają z każdym trybem. Zmienia się je przez `PATCH /admin/targets/{id}` (albo `simctl.py content` i `headers`), który zmienia tylko podane pola: tryb celu zostaje, a fazy `flap` nie zaczynają się od nowa. `PUT` ustawia cel od nowa, więc treść i nagłówki wracają do domyślnych, jeśli ich nie podano. Przełączenie trybu z zachowaniem treści i nagłówków: `PATCH` z polem `mode`, np. `{"mode": "500"}`. Tak działa `simctl.py mode`, więc awaria celu na pokazie nie cofa podmienionej treści ani nagłówków. Nowy cel spoza `targets.demo.json` ma domyślnie treść `normal` i żadnych nagłówków bezpieczeństwa.

## HTTPS i certyfikaty

Gdy ustawiono `SIMULATOR_CA_DIR`, symulator słucha też na trzech portach HTTPS. Cele są pod adresem IP, więc bez SNI: każdy certyfikat ma własny port. Na VM2 certyfikat ważny jest na standardowym porcie 443 (playbook mapuje 443 na 8443 w kontenerze), więc jego adres nie wymaga numeru portu.

| Nazwa | Port w kontenerze | Port na VM2 | Ważność od startu | Adres na VM2 |
|-------|-------------------|-------------|-------------------|--------------|
| `valid` | 8443 | 443 | 365 dni | `https://192.168.1.32/t/<id>` |
| `expiring` | 8444 | 8444 | 7 dni, czyli mniej niż domyślne `cert_warning_days` (14) | `https://192.168.1.32:8444/t/<id>` |
| `expired` | 8445 | 8445 | wygasł dzień przed startem | `https://192.168.1.32:8445/t/<id>` |

`GET /admin/certs` i `simctl.py certs` pokazują port w kontenerze, więc dla `valid` jest to 8443, choć na VM2 łączy się z portem 443.

Po HTTPS działają te same cele `/t/<id>`, `/health` i `/admin/*` co po HTTP: to ta sama aplikacja i ten sam stan.

- **CA** (`CN=Uptime Simulator CA`) powstaje raz, przy pierwszym starcie, w `SIMULATOR_CA_DIR` (`ca.pem` i `ca.key` z prawami 0600). Na VM2 katalog to wolumen `/opt/simulator-ca`, więc restart i nowe wdrożenie nie zmieniają CA. Klucz CA nie trafia do repozytorium ani do obrazu i nie opuszcza VM2.
- **Certyfikaty serwera** powstają przy każdym starcie, więc daty liczą się od teraz. Każdy ma nowy klucz i losowy numer seryjny. SAN: `192.168.1.32`, `127.0.0.1`, `localhost`. Klucze certyfikatów serwera są tylko w pamięci.
- **`GET /ca.pem`** (bez tokenu) zwraca publiczny certyfikat CA, np. jako `cafile` dla `check_certificate`. Na VM3 kopiuje go playbook `checker.yml` z `/opt/simulator-ca/ca.pem` przez SSH, a worker dostaje go w `WORKER_CA_FILE` ([deploy/README.md](../deploy/README.md)).

Z `cafile` = CA symulatora checker widzi `valid` i `expiring` jako zaufane (`trusted: true`), a `expired` jako niezaufany (`verify_error` z „certificate has expired”). Bez `cafile` żaden nie jest zaufany, ale daty i wystawcę i tak odczyta.

Zmiana certyfikatu bez restartu, jedną komendą. Nowy certyfikat ładuje się do działającego serwera, więc nowe połączenia dostają go od razu:

```bash
python3 simulator/simctl.py certs                         # numery seryjne i daty
python3 simulator/simctl.py cert valid                    # nowy numer seryjny, ta sama ważność
python3 simulator/simctl.py cert expiring --days 3        # wygasa za 3 dni
python3 simulator/simctl.py cert valid --days -1          # port 443 na VM2 z wygasłym certyfikatem
```

`--days` to ważność w dniach od teraz, od −3650 do 3650. Wartość ≤ 0 daje certyfikat wygasły. Bez `--days` zostaje ostatnio ustawiona ważność. Restart kontenera przywraca profile z tabeli. Przez `curl`: `curl -X PUT http://192.168.1.32/admin/certs/expiring -H 'Content-Type: application/json' -d '{"days": 3}'`.

## Adresy

| Metoda i ścieżka | Znaczenie |
|------------------|-----------|
| `GET /` | strona główna w trybie `SIMULATOR_MODE`; `?mode=` i `?delay=` nadpisują go dla jednego żądania |
| `GET /t/{id}` | cel `id` (`[a-z0-9-]`, do 64 znaków). Cel bez ustawień działa w trybie domyślnym, więc np. 100 celów do ewaluacji nie wymaga konfiguracji. `?mode=` i `?delay=` działają jak na `/`. |
| `GET /health` | `{"status": "ok", "targets": N}` |
| `GET /ca.pem` | certyfikat CA symulatora (PEM), `404`, gdy HTTPS jest wyłączony |
| `GET /admin/certs` | certyfikaty HTTPS: port, ważność w dniach, numer seryjny, daty |
| `PUT /admin/certs/{name}` | nowy certyfikat `valid`, `expiring` albo `expired`, treść opcjonalna `{"days": N}` |
| `GET /admin/targets` | ustawienia wszystkich celów |
| `PUT /admin/targets/{id}` | ustaw tryb celu, treść np. `{"mode": "flap", "period": 60}` |
| `PUT /admin/targets` | ustaw wiele celów naraz: `{"id": {"mode": ...}, ...}` |
| `PATCH /admin/targets/{id}` | zmień tylko podane pola, np. `{"content": "defaced"}` albo `{"headers": "none"}` |
| `DELETE /admin/targets/{id}` | przywróć tryb domyślny celu |

W adresie (`?mode=`) można podać tylko `200`, `500`, `delay` i `drop`. Tryby `flap` i `window` mają parametry i punkt odniesienia w czasie, więc ustawia się je przez `/admin/targets`. Symulator przyjmuje najwyżej 1000 celów.

## Cele demo

`targets.demo.json` to gotowy zestaw na pokaz:

| Cel | Tryb |
|-----|------|
| `demo-ok` | `200` |
| `demo-500` | `500` |
| `demo-slow` | `delay`, 3 s |
| `demo-drop` | `drop` |
| `demo-flap` | `200`, tryb `flap` włączasz przed pokazem |
| `demo-window` | `200`, tryb `window` włączasz przed pokazem |
| `demo-tresc` | `200`, treść `normal`. Wariant `defaced` włączasz na pokazie |
| `demo-naglowki` | `200`, nagłówki `secure`. Na pokazie wyłączasz je (`none`) albo zostawiasz część |

`demo-tresc` i `demo-naglowki` nie wysyłają alertów, bo zmiany `content`, `headers` i zrzutu są tylko w panelu (`docs/api.md`).

`demo-flap` i `demo-window` startują w trybie `200`. W trybach `flap` i `window` zmieniają stan, więc po deployu wysyłałyby serię alertów na Slacka. Tryby z awarią włącza się ręcznie, patrz [Przed pokazem](#przed-pokazem). `demo-500` i `demo-drop` działają od startu, bo alert idzie tylko przy zmianie stanu, czyli raz.

## Przed pokazem

Żeby awaria dała alert, cele muszą być zarejestrowane w backendzie (`register --demo`, patrz [Skrypt `simctl.py`](#skrypt-simctlpy)).

```bash
python3 simulator/simctl.py mode demo-flap flap --period 60                         # 60 s działa, 60 s awaria, na zmianę
python3 simulator/simctl.py mode demo-flap flap --period 60 --fail-mode drop        # to samo, awaria jako zerwane połączenie
python3 simulator/simctl.py mode demo-window window --start-in 60 --duration 120    # awaria za 60 s, przez 120 s
python3 simulator/simctl.py list                                                    # sprawdzenie ustawień
```

- `--period` to długość jednej fazy w sekundach, domyślnie 30. Fazy liczą się od chwili ustawienia trybu, a pierwsza faza to działanie.
- `--fail-mode` określa awarię w `flap` i `window`: `500` (domyślnie), `delay` albo `drop`.
- `window` wymaga `--duration`. Bez `--start-in` okno zaczyna się od razu.
- `--period` i `--duration` muszą być większe od 0, a `--start-in` co najmniej 0. Wszystkie wartości są najwyżej 86400 s.
- `simctl.py` nie przyjmuje bezwzględnych `start` i `end`. Okno z datami ustawia się przez `curl` (`PUT /admin/targets/{id}`, treść np. `{"mode": "window", "start": "2026-11-10T10:00:00Z", "end": "2026-11-10T10:02:00Z"}`).

Po pokazie oba cele trzeba wyłączyć, bo inaczej alerty idą dalej:

```bash
python3 simulator/simctl.py mode demo-flap 200
python3 simulator/simctl.py mode demo-window 200
```

Zmiana treści i nagłówków (kontrole `content` i `headers` oraz zrzut widzą ją przy najbliższym sprawdzeniu, według interwałów z ustawień):

```bash
python3 simulator/simctl.py content demo-tresc defaced                               # podmieniona strona
python3 simulator/simctl.py headers demo-naglowki none                               # bez nagłówków
python3 simulator/simctl.py headers demo-naglowki x-frame-options,server             # tylko te dwa
```

Po pokazie powrót do stanu z `targets.demo.json`:

```bash
python3 simulator/simctl.py content demo-tresc normal
python3 simulator/simctl.py headers demo-naglowki secure
```

## Skrypt `simctl.py`

Używa tylko biblioteki standardowej, więc na VM1 lub VM3 wystarczy `python3`. Domyślne adresy to symulator `http://192.168.1.32` i backend `http://192.168.1.31:8000`. Zmienia się je opcjami `--sim` i `--api` (albo zmiennymi `SIMULATOR_URL` i `UPTIME_API_URL`). Token admina, jeśli jest potrzebny, skrypt czyta ze zmiennej `SIMULATOR_ADMIN_TOKEN`.

Rejestracja celów w backendzie (`POST /api/v1/targets/`). Cele, których URL już jest w backendzie, skrypt pomija, więc można go uruchamiać wielokrotnie:

```bash
python3 simulator/simctl.py register --demo --apply-modes     # cele demo i ich tryby
python3 simulator/simctl.py register --count 100 --dry-run    # podgląd: sim-001 … sim-100
python3 simulator/simctl.py register --count 100 --interval 60 --weight 5
python3 simulator/simctl.py register --certs                 # 3 cele HTTPS z kontrolą ssl
```

`--certs` dodaje cel `demo-cert` po HTTPS na porcie każdego certyfikatu (`https://192.168.1.32/t/demo-cert`, `:8444`, `:8445`) z `checks: ["ssl"]`. Treść, nagłówki i zrzuty mają swoje cele demo po HTTP. Cel ma własny identyfikator, bo stan celu jest wspólny dla HTTP i HTTPS: `mode demo-ok 500` nie psuje celów certyfikatów. Lokalnie porty to `--https-ports 8443,8444,8445`. Playbook `site.yml` uruchamia oba warianty: `--demo` i `--certs`.

Zmiana trybu na żywo, jedną komendą:

```bash
python3 simulator/simctl.py mode demo-ok 500
python3 simulator/simctl.py mode demo-ok 200
python3 simulator/simctl.py mode demo-ok delay --delay 15
python3 simulator/simctl.py mode demo-ok flap --period 30 --fail-mode drop
python3 simulator/simctl.py mode demo-ok window --start-in 60 --duration 120
python3 simulator/simctl.py content demo-ok defaced          # normal | defaced
python3 simulator/simctl.py headers demo-ok secure           # secure | none | nazwy po przecinku
python3 simulator/simctl.py reset demo-ok      # tryb domyślny
python3 simulator/simctl.py list
```

`content` i `headers` zmieniają tylko swoje pole (PATCH). `mode` ustawia cel od nowa (PUT), więc po nim treść i nagłówki są domyślne. Nazwy nagłówków skrypt sprawdza sam, zanim połączy się z symulatorem.

To samo przez `curl`:

```bash
curl -X PUT http://192.168.1.32/admin/targets/demo-ok -H 'Content-Type: application/json' -d '{"mode": "500"}'
curl -X PATCH http://192.168.1.32/admin/targets/demo-tresc -H 'Content-Type: application/json' -d '{"content": "defaced"}'
```

Z tokenem trzeba dodać `-H "X-Admin-Token: $SIMULATOR_ADMIN_TOKEN"`.

## Testy

```bash
python -m pytest tests/simulator
```

Testy uruchamiają prawdziwy serwer na `127.0.0.1` z opóźnieniami rzędu dziesiątych części sekundy, a `flap` i `window` sprawdzają na podstawionym zegarze. `test_checks_integration.py` sprawdza treść i nagłówki prawdziwymi kontrolami `check_content` i `check_headers` z checkera. `test_https.py` uruchamia HTTP i trzy porty HTTPS z CA w katalogu tymczasowym i sprawdza certyfikaty prawdziwym `check_certificate` z `cafile`. Cały zestaw trwa kilkadziesiąt sekund.

Program antywirusowy, który przechwytuje HTTPS (np. osłona WWW Avasta na Windowsie), podmienia certyfikat także na `127.0.0.1`. Wtedy testy z `check_certificate` widzą certyfikat antywirusa i nie przechodzą. Dotyczy to też testów certyfikatów w `tests/checker`. `test_certificates_verify_in_memory` robi handshake w pamięci, bez gniazd, więc działa i wtedy.
