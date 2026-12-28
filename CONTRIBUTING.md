# Zasady pracy w repozytorium

## Gałęzie i pull requesty

- Na `main` zmiany trafiają przez pull request (PR) z gałęzi utworzonej z aktualnego `main`: `feature/<opis>`, `fix/<opis>` albo `docs/<opis>`.
- Jeden PR to jedno zadanie. W opisie: co się zmienia, po co i jak zostało sprawdzone.
- Przed scaleniem CI musi być zielone, a zmianę powinna przejrzeć druga osoba.

## Commity

- Krótko, po polsku, w trybie rozkazującym: `Dodaj sprawdzanie certyfikatu SSL`.
- Jeden commit to jedna logiczna zmiana.

## Przed wysłaniem

```bash
ruff check .
pytest
cd frontend && npm run typecheck && npm test
```

Zmiana formatu API wymaga zmiany [docs/api.md](docs/api.md), przykładów w `tests/contract/` i typów w `frontend/src/api/types.ts`.

## Sekrety

Hasła, tokeny i adresy webhooków trzymamy w `.env` (ignorowanym przez Git) albo w sekretach GitHub Actions. W repozytorium jest tylko `.env.example` bez prawdziwych wartości. Jeśli sekret trafił do commita, trzeba go unieważnić; samo usunięcie commita nie wystarcza.

## Zapożyczony kod

Kod spoza projektu oznaczamy komentarzem ze źródłem i licencją.
