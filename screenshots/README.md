# Zrzuty ekranu (F5)

Moduł robi zrzuty ekranu celów przeglądarką Chromium (Playwright) i zapisuje je jako bezstratny WebP (piksele identyczne z PNG, mniejsze pliki).
Porównanie formatów i uzasadnienie decyzji: [docs/zrzuty-ekranu.md](../docs/zrzuty-ekranu.md).

| Plik | Zawartość |
|------|-----------|
| `capture.py` | `take_screenshot(url) -> ScreenshotResult` oraz `ScreenshotTaker` (jedna przeglądarka na wiele zrzutów) |
| `worker.py` | pętla workera: zadania z API, zrzut, porównanie z poprzednim i wysyłka do backendu |
| `compare.py` | procent zmienionych pikseli i obraz różnicy (Pillow) |
| `Dockerfile` | obraz workera (oficjalny obraz Playwright) |
| `docker-compose.yml` | uruchomienie na VM3 z limitem pamięci |

## Użycie w kodzie

```python
from screenshots.capture import take_screenshot

result = take_screenshot("http://192.168.1.32/", target_id="symulator", output_dir="zrzuty")
result.ok          # True
result.path        # "zrzuty/symulator_20261104T120000123456Z.webp"
result.status_code # 200
```

Przy błędzie `ok` jest `False`, a `error_type` przyjmuje jedną z wartości
`timeout`, `dns`, `tls`, `connection_refused`, `other`. Wyjątek nie jest rzucany.

## Uruchomienie lokalne

Z katalogu głównego repozytorium:

```bash
pip install -r requirements-dev.txt
python -m playwright install chromium
python -m screenshots.capture http://localhost:8000/ --output-dir screenshots_output
pytest tests/screenshots
```

Testy z prawdziwą przeglądarką (`tests/screenshots/test_capture_browser.py`) korzystają
z lokalnego serwera HTTP i są pomijane, gdy Chromium nie jest zainstalowany.

## Worker na VM3

Worker bierze zadania z backendu (`GET /api/v1/worker/checks?kinds=screenshot`), po jednym
naraz i jedną przeglądarką, żeby zmieścić się w 2 GB RAM na VM3. Dla każdego zadania:

1. robi zrzut celu (`ScreenshotTaker.grab`, bez zapisu na dysku VM3),
2. gdy zadanie ma `previous_screenshot_id`, pobiera poprzedni zrzut z `GET /api/v1/screenshots/{id}.webp`
   i liczy procent zmienionych pikseli oraz obraz różnicy (`compare.py`, zmiany na czerwono),
3. wysyła zrzut i obraz różnicy do `POST /api/v1/worker/screenshots`.

Backend zapisuje pliki na VM1 i ustala `changed` (próg `screenshot_diff_threshold` z ustawień).
Brak lub uszkodzenie poprzedniego zrzutu nie blokuje wysyłki (zrzut idzie jak pierwszy),
a nieudany zrzut idzie z `ok: false` i typem błędu.

Konfiguracja przez zmienne środowiskowe:

| Zmienna | Domyślnie | Opis |
|---------|-----------|------|
| `WORKER_API_URL` | (wymagana; w compose `http://192.168.1.31:8000`) | adres backendu |
| `WORKER_TOKEN` | (wymagana) | token workera, ten sam co w `.env` backendu i workera sprawdzeń |
| `SCREENSHOT_POLL_SECONDS` | `30` | odstęp między pytaniami o zadania, gdy kolejka jest pusta |
| `SCREENSHOT_FULL_PAGE` | `0` | `1` = zrzut całej strony zamiast okna 1280×720 |
| `SCREENSHOT_TIMEOUT_SECONDS` | `30` | limit czasu ładowania strony |

Wdrożenie robi playbook `deploy/playbooks/screenshots.yml` (część `site.yml`):
kopiuje moduł do `/srv/data/screenshots/worker`, zapisuje `.env` z tokenem (ze zmiennej `WORKER_TOKEN`
albo z `.env` workera sprawdzeń) i uruchamia `docker compose up -d --build`.

Podgląd na VM3:

```bash
docker logs --since 10m uptime-screenshots
docker stats --no-stream uptime-screenshots
```

Każdy zrzut to jedna linia JSON w logu (`"event": "screenshot"`: cel, rozmiar, czas, kod HTTP,
`diff_percent`, `changed` albo typ błędu). Limit pamięci kontenera to 1 GB (`docker-compose.yml`).

Jednorazowy zrzut strony testowej z VM3 do pliku robi playbook `deploy/playbooks/worker.yml`
(`python -m screenshots.capture`). Testy prowadzimy tylko na własnych stronach (VM2),
nie na zewnętrznych serwisach.
