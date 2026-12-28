# Koncepcja techniczna

Decyzje architektoniczne wraz z uzasadnieniem. Układ maszyn i portów opisuje [diagram wdrożenia](diagramy/wdrozenie.md).

## Decyzje

### Workery zapisują wyniki przez REST API

Workery na VM3 pobierają zadania i zapisują wyniki sprawdzeń przez REST API na VM1 (`http://192.168.1.31:8000`). Nie łączą się bezpośrednio z PostgreSQL.

Uzasadnienie:

- VM3 nie przechowuje hasła do bazy, więc przejęcie workera nie daje dostępu do całej bazy,
- walidacja danych i reguły zapisu są w jednym miejscu, w backendzie,
- schemat bazy może się zmieniać bez zmian w workerach,
- workery nie muszą współdzielić modeli SQLAlchemy z backendem.

Koszt: backend potrzebuje endpointów dla workerów i uwierzytelnienia tych zapytań. Przy dużej liczbie wyników zapis trzeba będzie grupować.

Skutek dla infrastruktury: firewall na VM1 przepuszcza port 5432 tylko z samej VM1. Playbook `deploy/playbooks/site.yml` sprawdza, że ani VM2, ani VM3 nie łączy się z bazą.
