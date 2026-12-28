# Wdrożenie VM1–VM3

Playbooki Ansible przygotowują trzy maszyny (Debian 13), stawiają backend z PostgreSQL i panel na VM1, symulator awarii na VM2 oraz worker sprawdzeń i worker zrzutów na VM3. Sekretów w tym katalogu nie ma. Hasło bazy podajesz zmienną `POSTGRES_PASSWORD` w środowisku. Playbook zapisuje je w `/srv/data/uptime/.env` tylko wtedy, gdy tego pliku jeszcze nie ma. Tak samo `WORKER_TOKEN`: playbook dopisuje go do `.env`, gdy go tam nie ma.

Zacznij od inwentarza: w `inventory/hosts.yml` wpisz swoje adresy i konto SSH. Adresy `192.168.1.31`–`.33` to przykład i powtarzają się w `playbooks/site.yml`, `playbooks/worker.yml`, `roles/backend/files/docker-compose.yml`, `roles/base/files/uptime-firewall.sh`, plikach compose workerów oraz w `simulator/simctl.py` i `simulator/tls.py`, więc zmień je we wszystkich tych miejscach.

Playbooki uruchamia się z maszyny, która widzi VM po SSH, z katalogu `deploy`:

```bash
ansible-playbook playbooks/site.yml --private-key ~/.ssh/uptime_deploy
```

## Inwentarz

| Maszyna | Adres | scsi1 |
|---------|-------|-------|
| VM1, app | 192.168.1.31 | tak, 12 GB, montowanie `/srv/data` |
| VM2, test | 192.168.1.32 | brak, Docker zostaje na dysku systemowym |
| VM3, worker | 192.168.1.33 | tak, 7 GB, montowanie `/srv/data` |

## Co robi rola bazowa

Dysk danych, jeśli już jest zamontowany, zostaje. Playbook formatuje tylko pusty, niezamontowany dysk spoza systemu. Na VM1 i VM3 katalog Dockera i obrazy containerd są na `/srv/data`. Ścieżka kanoniczna zrzutów to `/srv/data/screenshots`. Link `/mnt/scsi1` wskazuje na `/srv/data`, więc `/mnt/scsi1/screenshots` jest tym samym katalogiem.

Konta z listy `admin_accounts` (`inventory/hosts.yml`) dostają klucze publiczne z `roles/base/files/keys/<konto>.pub`, a konto `ansible_user` opcjonalny klucz `deploy.pub`. Kluczy nie ma w repozytorium, dodaj własne. Hasła SSH nie są włączane.

Port 5432 na VM1 przyjmuje połączenia tylko z samej VM1 (`192.168.1.31`). Workery na VM3 używają wyłącznie API, więc nie mają dostępu do bazy, a `site.yml` sprawdza, że ani VM2, ani VM3 się z nią nie łączy. Reguła jest w łańcuchu `DOCKER-USER` (usługa `uptime-firewall`) i wraca po restarcie razem z Dockerem. Zmiana skryptu albo adresu restartuje usługę przy wdrożeniu. Ten sam skrypt na każdej VM przycina MSS połączeń z kontenerów (`TCPMSS --clamp-mss-to-pmtu` w łańcuchu `UPTIME-MSS` tabeli `mangle`): gdy `eth0` ma MTU 1450, a sieci Dockera 1500, bez tego część połączeń TLS z workera staje na uzgadnianiu. API nasłuchuje na `192.168.1.31:8000`, panel na `192.168.1.31:8080`. Symulator na VM2 zostaje na porcie 80.

## Backend na VM1

Produkcyjny plik to `roles/backend/files/docker-compose.yml`. Uvicorn startuje bez `--reload`. Limit pamięci: baza 512 MB, backend 768 MB. Dane PostgreSQL są w `/srv/data/uptime/pgdata`.

Po wdrożeniu z VM3:

```bash
curl -fsS http://192.168.1.31:8000/health
```

Odpowiedź zawiera `"status": "healthy"`.

Po każdym wdrożeniu rola usuwa obrazy bez tagu i cache budowania (`docker image prune -f`, `docker builder prune -af`), bo backend i panel budują się na VM1 od nowa. Działające kontenery i ich obrazy zostają.

## Panel na VM1

Panel (`frontend/`) działa w tym samym compose co backend, jako kontener `uptime-frontend` z limitem 128 MB. Obraz buduje się na VM1 z plików, które rola kopiuje do `/srv/data/uptime/frontend` (bez `node_modules` i `dist`). nginx serwuje pliki i przekazuje `/api` do `http://backend:8000` w sieci compose. Port `8080` słucha tylko na `192.168.1.31`, więc z zewnątrz panel otwiera się przez tunel SSH:

```bash
ssh -N <konto>@<adres VM1> -L 8080:192.168.1.31:8080
```

Potem w przeglądarce `http://localhost:8080`. Panel nie ma logowania, dlatego nie wystawiaj go poza zaufaną sieć.

`site.yml` sprawdza z VM3, że panel odpowiada i przekazuje `/api` do backendu. Potem rejestruje w backendzie cele demo z symulatora na VM2 (`simulator/simctl.py register --demo`, interwał 15 s) i trzy cele HTTPS z kontrolą certyfikatu: ważnym, wygasającym i wygasłym (`register --certs`, porty 443, 8444, 8445, interwał 60 s), więc panel od razu pokazuje dane. Istniejące cele są pomijane, a krok wyłącza `-e demo_targets=false`.

## Symulator na VM2

`playbooks/site.yml` obejmuje bazę, backend i symulator. Sam symulator można wdrożyć osobno:

```bash
ansible-playbook playbooks/simulator.yml --private-key ~/.ssh/uptime_deploy
```

VM2 ma 1 vCPU, 1 GB RAM i tylko dysk systemowy, dlatego symulator działa jako jeden kontener `uptime-simulator`:

- limity `--cpus 1 --memory 256m`,
- logi do 5 MB (`--log-opt max-size=5m --log-opt max-file=1`),
- `--read-only`, bo stan celów jest tylko w pamięci, a symulator nie trzyma historii na dysku,
- po wdrożeniu `docker image prune -f` usuwa stare obrazy bez tagu.

Kontener ma `--restart unless-stopped`, a playbook włącza `docker.service` przy starcie systemu, więc po restarcie VM2 symulator wstaje sam. Przy starcie wczytuje cele demo z `/app/targets.demo.json`. Tryby i skrypt `simctl.py` opisuje [simulator/README.md](../simulator/README.md).

Token administratora symulatora (`SIMULATOR_ADMIN_TOKEN`) jest opcjonalny. Bez niego endpointy `/admin/*` działają bez uwierzytelnienia, więc nie wystawiaj symulatora na zewnątrz. Wartość nigdy nie trafia do repozytorium:

- to zmienna środowiska: `SIMULATOR_ADMIN_TOKEN=... ansible-playbook ...`.

Token trafia do `/opt/simulator/.env` (prawa `0600`), a kontener czyta go przez `--env-file`. Dzięki temu nie pojawia się w linii poleceń ani w logu Ansible.

- **Zmienna ustawiona:** playbook zapisuje token do `.env` i nadpisuje plik, gdy wartość się różni. Kontener jest tworzony od nowa przy każdym wdrożeniu, więc nowy token działa od razu po wdrożeniu.
- **Zmienna pusta albo nieustawiona:** istniejący `.env` zostaje bez zmian, więc wcześniej ustawiony token dalej obowiązuje. Gdy pliku nie ma, powstaje pusty i symulator działa bez tokenu.

Żeby wyłączyć token, usuń `/opt/simulator/.env` na VM2 i wdróż ponownie bez zmiennej.

Sprawdzenie z VM3:

```bash
curl -fsS http://192.168.1.32/health
```

## Zrzuty na VM3

Worker zrzutów wdraża `screenshots.yml` (część `site.yml`, opis w [screenshots/README.md](../screenshots/README.md)). Jednorazowy zrzut testowy do pliku na VM3 robi osobny playbook:

```bash
ansible-playbook playbooks/worker.yml --private-key ~/.ssh/uptime_deploy
```

Worker sprawdzeń na VM3 jest częścią `site.yml`. Po starcie playbook sprawdza, czy kontener działa i się nie restartuje. Samego workera można wdrożyć osobno. `WORKER_TOKEN` musi być taki sam jak w backendzie na VM1. Playbook zapisuje go w `/srv/data/checker/.env` tylko wtedy, gdy tego pliku jeszcze nie ma.

Ping (`protocol: icmp`) worker wysyła jako zwykły użytkownik przez gniazdo ICMP typu datagram. Docker domyślnie ustawia w kontenerze `net.ipv4.ping_group_range` na `0 2147483647`, więc kontener nie potrzebuje roota ani `NET_RAW`. Sprawdzenie na VM3: `docker exec uptime-checker cat /proc/sys/net/ipv4/ping_group_range`. Ręczny test: `docker exec uptime-checker python -m checker.availability --icmp 192.168.1.32`.

```bash
WORKER_TOKEN=... ansible-playbook playbooks/checker.yml --private-key ~/.ssh/uptime_deploy
```

Alerty idą na każdy kanał z ustawionym webhookiem: Slack (`SLACK_WEBHOOK_URL`) i Discord (`DISCORD_WEBHOOK_URL`). Adres webhooka to sekret, więc podajesz go zmienną środowiskową albo dopisujesz do `/srv/data/checker/.env`. Playbook zapisuje go w tym pliku i nie pokazuje w logu. Log `started` workera ma listę aktywnych kanałów (`alert_channels`). Bez żadnego adresu worker działa, a w logu ma zdarzenie `alerts_disabled`. Błąd jednego kanału nie blokuje drugiego.

Obok sprawdzeń dostępności worker wykonuje kontrole okresowe: certyfikat, nagłówki bezpieczeństwa, treść strony, rekordy DNS i WHOIS (`docs/api.md`, „Kontrole okresowe i migawki”). Działają we własnym wątku, z liczbą równoległych kontroli z `WORKER_PERIODIC_CONCURRENCY` (domyślnie 2, `0` wyłącza). Log `started` ma pole `periodic_kinds`, a każda kontrola zdarzenie `snapshot`. Backend bez `/api/v1/worker/checks` daje w logu jeden wpis `checks_unavailable`, a worker pyta potem co minutę i dalej sprawdza dostępność. Kontrolę można też uruchomić ręcznie: `python -m checker.checks ssl https://example.com` (także `headers`, `content`, `dns` i `whois`).

Po wdrożeniu workera sprawdzeń i workera zrzutów playbooki usuwają obrazy bez tagu i cache budowania. VM3 ma na Dockera 6,8 GB, a sam obraz zrzutów zajmuje 3,8 GB, więc bez tego mały dysk zapełnia się po kilku wdrożeniach.

Cele HTTPS symulatora mają certyfikaty z jego własnego CA. Playbook czyta publiczny certyfikat CA z VM2 przez SSH (`/opt/simulator-ca/ca.pem`, bez pobierania po HTTP), zapisuje go jako `/srv/data/checker/ca/simulator-ca.pem` i dopisuje do `.env` `WORKER_CA_FILE=/app/ca/simulator-ca.pem`. Worker ufa wtedy temu CA obok zwykłych (certifi) przy sprawdzaniu dostępności HTTPS i w kontrolach certyfikatu, nagłówków i treści, a log `started` ma pole `ca_file`. Bez tego CA cele HTTPS symulatora dawałyby błąd `tls`, a ważny certyfikat `trusted: false`. Nowe CA na VM2 (np. po usunięciu wolumenu) wymaga ponownego uruchomienia playbooka, który wtedy tworzy kontener od nowa. Gdy na VM2 nie ma CA, playbook pomija ten krok i pisze o tym w logu. Ręcznie: `WORKER_CA_FILE=ca.pem python -m checker.checks ssl https://192.168.1.32:8444`.

## Adresy

API na VM1 odpowiada na `http://192.168.1.31:8000/health`, a panel na `http://192.168.1.31:8080/`. PostgreSQL słucha na `192.168.1.31:5432` i przyjmuje połączenia tylko z VM1. Symulator na VM2 działa z katalogu `/opt/simulator` i odpowiada na `http://192.168.1.32/`. Katalog zrzutów na VM3 to `/srv/data/screenshots`, a worker zrzutów (playbook `screenshots.yml`, kontener `uptime-screenshots`) działa z `/srv/data/screenshots/worker`. Backend zapisuje zrzuty przyjęte przez `POST /api/v1/worker/screenshots` na VM1 w `/srv/data/uptime/screenshots` (wolumen kontenera `uptime-backend`, przetrwa przebudowę).
