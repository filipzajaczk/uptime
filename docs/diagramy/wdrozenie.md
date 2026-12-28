# Diagram wdrożenia

Maszyny wirtualne, kontenery i porty według inwentarza `deploy/inventory/hosts.yml` i playbooków w `deploy/playbooks/`. `site.yml` wykonuje kolejno: rola bazowa (dyski, klucze, firewall, czas), backend z bazą i panelem na VM1, symulator na VM2, worker sprawdzeń i worker zrzutów na VM3, sprawdzenia z sieci wewnętrznej i rejestracja celów demo. Szczegóły w [deploy/README.md](../../deploy/README.md). Adresy są przykładowe.

```mermaid
flowchart TB
    admin(["Administrator"])

    ansible["Maszyna sterująca<br>ansible-playbook site.yml"]

    subgraph VM1["VM1 app · 192.168.1.31"]
        frontend["uptime-frontend<br>nginx :8080, 128 MB"]
        backend["uptime-backend<br>:8000, 768 MB"]
        db[("uptime-db PostgreSQL 16<br>:5432 tylko z VM1, 512 MB<br>/srv/data/uptime/pgdata")]
        pliki[("/srv/data/uptime/screenshots")]
    end

    subgraph VM2["VM2 test · 192.168.1.32"]
        sim["uptime-simulator<br>:80 → 8000, HTTPS :443 :8444 :8445<br>256 MB, read-only"]
        ca[("/opt/simulator-ca<br>CA symulatora")]
    end

    subgraph VM3["VM3 worker · 192.168.1.33"]
        checker["uptime-checker<br>256 MB, CA symulatora z VM2"]
        screenshots["uptime-screenshots<br>Playwright, 1 GB"]
    end

    slack["Slack, Discord (webhook)"]

    admin -- "SSH, tunel :8080 :8000" --> VM1
    admin --> ansible
    ansible -- "SSH :22" --> VM1
    ansible -- "SSH :22" --> VM2
    ansible -- "SSH :22" --> VM3
    ansible -. "ca.pem przez SSH<br>(slurp z VM2)" .-> checker
    frontend -- "/api" --> backend
    backend --> db
    backend --> pliki
    sim --> ca
    checker -- "HTTP :8000" --> backend
    screenshots -- "HTTP :8000" --> backend
    checker -- "HTTP :80, HTTPS :443 :8444 :8445" --> sim
    screenshots -- "HTTP :80" --> sim
    checker -- "HTTPS" --> slack
```

- Port 5432 na VM1 przyjmuje ruch tylko z VM1 (usługa `uptime-firewall`). `site.yml` sprawdza, że VM2 i VM3 nie łączą się z bazą.
- Ten sam firewall na każdej VM przycina MSS połączeń z kontenerów, bo `eth0` może mieć MTU 1450, a sieci Dockera mają 1500.
- Po wdrożeniu playbooki usuwają obrazy bez tagu i cache budowania (sam obraz zrzutów ma 3,8 GB).
- Na koniec playbook rejestruje cele demo (`simctl.py register --demo` i `--certs`); istniejące są pomijane.
