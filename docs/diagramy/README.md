# Diagramy projektu

Diagramy są zapisane w Mermaid w plikach `.md`, więc GitHub wyświetla je od razu w podglądzie pliku. Każdy plik ma krótki opis i jeden diagram.

| Plik | Co pokazuje | Źródła |
|------|-------------|--------|
| [architektura.md](architektura.md) | komponenty systemu i przepływy między nimi | `docs/koncepcja-techniczna.md`, `docs/api.md`, `checker/`, `frontend/README.md`, `screenshots/`, `simulator/` |
| [wdrozenie.md](wdrozenie.md) | maszyny VM1–VM4, kontenery, porty i wdrażanie Ansible | `deploy/` |
| [sekwencja-workera.md](sekwencja-workera.md) | cykle workera: dostępność z potwierdzaniem awarii oraz kontrole okresowe z migawkami | `checker/worker.py`, `backend/app/api/v1/worker.py`, `docs/api.md` |
| [alerty.md](alerty.md) | stany celu (`unknown`, `up`, `down`) i kiedy powstaje alert, także z kontroli okresowych | `backend/app/services/target_state.py`, `checker/alerts.py`, `docs/api.md` |
| [ci-cd.md](ci-cd.md) | pipeline GitHub Actions: lint, testy, panel, obrazy | `.github/workflows/ci.yml` |
| [optymalizator.md](optymalizator.md) | model CP-SAT doboru interwałów przy budżecie B | `backend/app/optimizer/solver.py`, `docs/zalozenia.md` |
| [erd.md](erd.md) | model danych wersji końcowej (7 tabel w PostgreSQL) | `backend/app/models/`, `backend/alembic/` |
