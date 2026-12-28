# Optymalizator (F8)

Model optymalizacji interwałów sprawdzeń w OR-Tools (CP-SAT), zgodny z modelem z [założeń](../docs/zalozenia.md) (sekcja „Komponent optymalizacji”).

Dla każdego celu wybiera dokładnie jeden interwał z jego dopuszczalnego zbioru tak, aby zminimalizować sumę `w_i * t_ij` (ważony czas wykrycia awarii), przy łącznej liczbie sprawdzeń na minutę nieprzekraczającej budżetu `B`. Gdy budżetu nie da się dotrzymać, solver zwraca status `INFEASIBLE`.

Interwały muszą być dzielnikami 3600 s (np. 15, 20, 30, 60, 120, 300, 600), bo CP-SAT liczy na liczbach całkowitych, a koszt jest liczony w sprawdzeniach na godzinę.

## Gdzie leży kod

Solver i heurystyka są częścią backendu, bo backend uruchamia je w `POST /api/v1/optimizer/run` ([docs/api.md](../docs/api.md)):

| Plik | Zawartość |
|---|---|
| `backend/app/optimizer/solver.py` | `optimize()`: model CP-SAT, przykład z założeń (`contract_example()`) |
| `backend/app/optimizer/heuristic.py` | metody odniesienia H i H₀ |
| `backend/app/services/optimizer.py` | uruchomienie dla celów z bazy: zbiór J_i z widełek celu, budżet z ustawień, zapis wyniku, rozłożenie terminów sprawdzeń, automat przy `optimizer_enabled` |

Backend uruchamia optymalizator na żądanie (`POST /api/v1/optimizer/run`, w panelu **Ustawienia → Optymalizator**: podgląd i „Zastosuj interwały”) albo sam, gdy w ustawieniach jest `optimizer_enabled`: po dodaniu i usunięciu celu, zmianie wagi, widełek albo `is_active` i po zmianie budżetu ([docs/api.md](../docs/api.md#optymalizator)). Solver ma w backendzie limit 5 s, potem wynik daje heurystyka. Zastosowany wynik rozkłada terminy sprawdzeń w czasie.

W tym katalogu zostaje ewaluacja offline. Importuje solver i heurystykę z backendu, więc `backend/` musi być w `PYTHONPATH`. Ewaluacji na żywym systemie jeszcze nie było, więc wnioski dotyczą modelu.

## Uruchomienie

Z katalogu głównego repozytorium (PowerShell):

```powershell
pip install -r requirements-dev.txt
cd backend; python -m app.optimizer.solver; cd ..
pytest tests/optimizer
```

## Użycie w kodzie

```python
from app.optimizer.solver import Target, optimize

solution = optimize(
    [Target("Cel 1", weight=5, intervals=(15, 60)), Target("Cel 2", weight=1, intervals=(15, 60))],
    budget_per_minute=5,
)
solution.status     # "OPTIMAL"
solution.intervals  # {"Cel 1": 15, "Cel 2": 60}
```

Parametr `interleave_search=True` włącza deterministyczny tryb CP-SAT (8 wątków). Przy remisach daje zawsze to samo przypisanie, ale liczy dłużej. Domyślnie jest wyłączony.

## Heurystyka i ewaluacja

| Plik | Zawartość |
|---|---|
| `backend/app/optimizer/heuristic.py` | Metody odniesienia: `heuristic()` (H: rozwiązanie ciągłe z granicami, zaokrąglenie w górę i zachłanne dopełnienie budżetu) i `heuristic_h0()` (H₀: bez dopełnienia). Ten sam interfejs co `optimize()`, wynik ma status `FEASIBLE` albo `INFEASIBLE`. |
| `evaluation.py` | Ewaluacja offline: symulacja awarii i sprawdzeń, porównanie metod S, H, H₀ i R (równe interwały), metryki i werdykty hipotez. |
| `plan_ewaluacji.md` | Plan ewaluacji: założenia, metryki, scenariusze, hipotezy i próg istotności (przyjęty przed eksperymentami). |
| `wyniki_ewaluacji.md` | Raport generowany przez `evaluation.py` (nadpisywany przy każdym uruchomieniu). |
| `wnioski_ewaluacji.md` | Ocena adekwatności modelu i wnioski, pisane ręcznie. |

Pełna ewaluacja (6 konfiguracji po 30 powtórzeń, ok. 8 min) z katalogu głównego (PowerShell):

```powershell
$env:PYTHONPATH="backend"
python -m optimizer.evaluation 2> optimizer/ewaluacja.log
```

Szybki przebieg próbny do innego pliku: `python -m optimizer.evaluation --reps 2 --output proba.md` (też z `$env:PYTHONPATH="backend"`). Wyniki są odtwarzalne: te same ziarna dają te same liczby, różnią się tylko data i czasy solvera.

Log przebiegu (`*.log` jest w `.gitignore`) nie trafia do repozytorium.
