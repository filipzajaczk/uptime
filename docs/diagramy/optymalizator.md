# Optymalizator interwałów

Przepływ funkcji `optimize()` z `backend/app/optimizer/solver.py`, która implementuje model z [zalozenia.md](../zalozenia.md) (sekcja „Komponent optymalizacji”). Backend (`backend/app/services/optimizer.py`) uruchamia ją na żądanie panelu (`POST /api/v1/optimizer/run`) albo sam, gdy w ustawieniach jest `optimizer_enabled`: po dodaniu i usunięciu celu, zmianie wagi, widełek albo `is_active` i po zmianie budżetu. W backendzie solver ma limit 5 s; gdy w tym czasie nie znajdzie rozwiązania, wynik daje heurystyka (`method: heuristic`). Zastosowany wynik rozkłada też terminy sprawdzeń w czasie.

```mermaid
flowchart TD
    cele[/"Cele: waga w_i (1–10)<br>zbiór interwałów J_i w widełkach<br>(dzielniki 3600 s)"/]
    budzet[/"Budżet B<br>sprawdzeń na minutę"/]
    walidacja["_validate<br>B ≥ 0, unikalne nazwy,<br>interwały dzielą 3600 s"]
    model["Model CP-SAT<br>x_ij ∈ {0, 1}<br>dokładnie jeden interwał na cel<br>Σ x_ij · 3600 / t_ij ≤ 60 · B"]
    fcelu["Funkcja celu<br>min Σ x_ij · w_i · t_ij"]
    solver["CpSolver<br>limit czasu 5 s w backendzie"]
    status{"Status"}
    wynik[/"Interwał dla każdego celu<br>wartość funkcji celu<br>zużycie budżetu na minutę"/]
    brak[/"INFEASIBLE<br>brak przypisania"/]
    heur["heuristic()<br>gdy solver nie zdąży;<br>metoda odniesienia w ewaluacji"]
    backend["Backend<br>check_interval_seconds,<br>rozłożone next_check_at"]

    cele --> walidacja
    budzet --> walidacja
    walidacja --> model
    model --> fcelu
    fcelu --> solver
    solver --> status
    status -- "OPTIMAL / FEASIBLE" --> wynik
    status -- "INFEASIBLE" --> brak
    status -- "UNKNOWN (limit czasu)" --> heur
    heur --> wynik
    wynik -- "POST /optimizer/run<br>(apply: true)" --> backend
    backend -- "automatycznie po zmianie celów<br>i budżetu (optimizer_enabled)" --> cele
```
