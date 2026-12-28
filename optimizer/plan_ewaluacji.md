# Plan ewaluacji optymalizatora

Dokument opisuje, jak porównujemy metody przypisywania interwałów sprawdzeń. Powstał **przed** implementacją porównania. Wyniki trafią do `optimizer/wyniki_ewaluacji.md`.

Status: **przyjęty (2026-11-05)**. Próg praktycznej istotności (sekcja 7) został przyjęty przed uruchomieniem eksperymentów. Zmiany planu po zobaczeniu wyników odnotowujemy w raporcie jako odstępstwa.

## 1. Cel i zakres

Sprawdzamy, czy i o ile solver (`backend/app/optimizer/solver.py`, CP-SAT) skraca ważony czas wykrycia awarii względem prostszych metod odniesienia przy tym samym budżecie i tych samych ograniczeniach.

Zakres obejmuje wyłącznie **ocenę modelu offline**: symulację zdarzeń bez sieci, bez kolejek, timeoutów i sprawdzeń potwierdzających. Ewaluacja na żywym środowisku (symulator i worker) jest osobnym etapem. Wnioski z tego dokumentu dotyczą modelu, nie całego systemu.

## 2. Założenia modelu offline

1. Cel `i` jest sprawdzany regularnie co `t_i` sekund. Pierwsze sprawdzenie ma fazę `φ_i = u_i · t_i`, gdzie `u_i ~ U[0, 1)`. Faza nie zmienia się w trakcie horyzontu.
2. Sprawdzenie trwa 0 s i bezbłędnie rozpoznaje stan celu (brak fałszywych alarmów, brak timeoutów).
3. Mierzymy **pierwsze wykrycie** awarii, czyli pierwsze sprawdzenie w czasie jej trwania. Alert po potwierdzeniu (dodatkowe sprawdzenia) nie jest modelowany i nie wlicza się do budżetu (zgodnie z założeniami).
4. Awarie celów są niezależne. Dla każdego celu stany „działa” i „awaria” następują naprzemiennie:
   - czas działania ma rozkład wykładniczy ze średnią 24 h (ta sama częstość awarii dla każdego celu),
   - czas awarii ma rozkład log-normalny z medianą 300 s i `σ = 1,0` (ok. 90% awarii trwa od 1 do 26 min), obcięty do przedziału [10 s, 4 h].
5. Horyzont symulacji: 30 dni, czyli średnio ok. 30 awarii na cel i ok. 3000 na powtórzenie.

**Oczekiwany czas wykrycia.** Jeśli awaria zaczyna się w losowym momencie względem sprawdzeń i trwa co najmniej `t_i`, czas do pierwszego sprawdzenia ma rozkład `U[0, t_i)`, więc jego wartość oczekiwana to `t_i / 2`. Ważona średnia po celach wynosi:

```
D_w = Σ_i w_i · t_i / (2 · Σ_i w_i)
```

Funkcja celu solvera `Σ_i w_i · t_i` różni się od `D_w` tylko stałym dodatnim czynnikiem `1 / (2 Σ_i w_i)`. Daje więc ten sam wybór interwałów, ale nie jest wartością średniego czasu wykrycia.

Awaria krótsza niż odstęp między sprawdzeniami może nie zostać wykryta. Model tego nie uwzględnia, dlatego mierzymy to osobno (sekcja 4).

**Średnia po celach a po zdarzeniach.** Funkcja celu uśrednia po celach. Ponieważ każdy cel ma tę samą częstość awarii, średnia ważona po zdarzeniach awarii estymuje tę samą wielkość. Gdyby częstości się różniły, trzeba by je uwzględnić w wagach. To jest poza zakresem tej ewaluacji (sekcja 10).

## 3. Porównywane metody

Wszystkie metody dostają ten sam zbiór celów, te same wagi, te same zbiory dopuszczalnych interwałów `J_i` i ten sam budżet `B`.

**S: solver.** `optimize()` z `backend/app/optimizer/solver.py` z `interleave_search=True` (deterministyczny tryb CP-SAT, 8 wątków), limit czasu 10 s. Domyślny tryb wielowątkowy przy remisach (kilka przypisań o tej samej funkcji celu) zwraca w kolejnych uruchomieniach różne przypisania. Funkcja celu i `D_w^an` są wtedy te same, ale `D_w` z symulacji się różni, a ziarna nie odtwarzają wyników (sekcja 6). Tryb deterministyczny jest wolniejszy (w pomiarach przed eksperymentem do ok. 4,5 s na instancję), ale mieści się w limicie. Jeśli limit zadziała (`FEASIBLE`), wynik tego powtórzenia może zależeć od szybkości maszyny. W każdym powtórzeniu zapisujemy status:
- `OPTIMAL`: wynik wchodzi do porównania,
- `FEASIBLE` (przerwany limitem czasu): wynik wchodzi do porównania i jest oznaczony w raporcie,
- `INFEASIBLE` lub `UNKNOWN`: powtórzenie jest wyłączone z porównań z S i zliczone w raporcie. `UNKNOWN` nie jest dowodem niewykonalności.

**H: heurystyka z rozwiązaniem ciągłym** (`backend/app/optimizer/heuristic.py`).
1. *Rozwiązanie ciągłe bez granic.* Minimalizujemy `Σ w_i t_i` przy `Σ 60 / t_i ≤ B` i `t_i > 0`. Z warunku Lagrange'a: `w_i − 60 λ / t_i² = 0`, stąd `t_i = √(60 λ / w_i)`, czyli `t_i ∝ 1 / √w_i`, a koszt `c_i = 60 / t_i ∝ √w_i`. Budżet jest wykorzystany w całości: `c_i = B · √w_i / Σ_j √w_j`. Ważniejszy cel jest sprawdzany częściej, ale nie proporcjonalnie do wagi.
2. *Granice.* Niech `t_min_i = min J_i` i `t_max_i = max J_i`. Liczymy `t_i(λ) = clip(√(60 λ / w_i), t_min_i, t_max_i)`. Łączny koszt `Σ 60 / t_i(λ)` jest nierosnący względem `λ`, więc `λ` wyznaczamy bisekcją tak, aby koszt był równy `B`, albo był możliwie najbliższy `B` i go nie przekraczał, gdy wszystkie cele są na dolnej granicy. Jest to ponowny rozdział budżetu: cele, które trafiły w granicę, mają stały koszt, a pozostałe dzielą resztę w proporcji `√w_i`. Samo przycięcie rozwiązania bez granic tego nie zapewnia.
3. *Niewykonalność.* Jeśli `Σ_i 60 / t_max_i > B`, żadna metoda nie dotrzyma budżetu. H zwraca wtedy `INFEASIBLE`, co jest dowodem, bo każdy interwał jest nie dłuższy niż `t_max_i`.
4. *Dyskretyzacja.*
   - (a) Dla każdego celu wybieramy najmniejszy `t ∈ J_i` taki, że `t ≥ t_i` z kroku 2. Koszt żadnego celu nie rośnie, więc budżet jest zachowany.
   - (b) Dopełnienie budżetu: dopóki istnieje cel, dla którego zamiana interwału na następny krótszy z `J_i` mieści się w budżecie, wykonujemy zamianę o największym stosunku `w_i · Δt / Δc` (spadek funkcji celu na jednostkę dodatkowego kosztu). Remisy rozstrzygamy według nazwy celu, więc wynik jest deterministyczny.
   - Budżet porównujemy w liczbach całkowitych (sprawdzenia na godzinę), tak jak solver.
5. Zaokrąglenie rozwiązania ciągłego nie gwarantuje optimum zadania dyskretnego. Przewagi solvera nie zakładamy przed porównaniem.

**H₀: heurystyka bez dopełnienia.** Kroki 1–4a jak w H, bez kroku 4b. Jest to dodatkowa metoda odniesienia: różnica między H₀ a H pokazuje, ile daje samo dopełnienie budżetu po dyskretyzacji. H₀ nie jest objęta hipotezami z sekcji 7. Raportujemy dla niej te same metryki i różnice w parach.

**R: równe interwały.** Wszystkie cele dostają ten sam interwał: najkrótszy `t ∈ ∩_i J_i`, dla którego `n · 60 / t ≤ B`. Metoda jest stosowana tylko tam, gdzie spełnia ograniczenia (wspólny interwał istnieje i mieści się w budżecie). W pozostałych konfiguracjach w raporcie wpisujemy „nie dotyczy” i nie liczymy porównania.

## 4. Metryki

Oznaczenia: `e` to zdarzenie awarii celu `i(e)`, `s_e` to początek, `L_e` to długość, a `d_e = (φ_i − s_e) mod t_i` to czas od początku awarii do najbliższego sprawdzenia. Awaria jest wykryta, gdy `d_e < L_e`.

**Metryka główna: ważony czas wykrycia `D_w`.** Średnia ważona `d_e` z wagami `w_i(e)`, liczona po zdarzeniach z `L_e ≥ 600 s`. Ten próg to najdłuższy interwał w zbiorze `T` (sekcja 5). Wszystkie takie awarie są wykrywane przez każdą metodę, więc metryka odpowiada założeniu modelu i funkcji celu.

Obok podajemy wartość analityczną `D_w^an = Σ w_i t_i / (2 Σ w_i)` jako kontrolę zgodności symulacji z modelem.

**Awarie niewykryte (raportowane zawsze).**
- `M_w`: ważony odsetek awarii niewykrytych, liczony po wszystkich zdarzeniach.
- `D_w^kara` (analiza czułości): średnia ważona `min(d_e, L_e)` po wszystkich zdarzeniach. Niewykryta awaria liczy się tak, jakby wykryto ją w chwili jej zakończenia.

Krótkich awarii nie pomijamy po cichu. Metoda z rzadszymi sprawdzeniami nie może wyglądać lepiej tylko dlatego, że część awarii „znika” ze średniej.

**Metryki pomocnicze** (z założeń projektu):
1. `D_kryt`: średni czas wykrycia dla celów z wagą > 8, na tych samych zdarzeniach co `D_w`.
2. `Σ opóźnień`: nieważona suma `min(d_e, L_e)` po wszystkich zdarzeniach.
3. `U`: wykorzystanie budżetu, `(Σ_i 60 / t_i) / B · 100%`.

Metryki pomocnicze mierzą coś innego niż ważona funkcja celu i mogą inaczej uszeregować metody. Nie rozstrzygają o hipotezach. W szczególności niewykorzystany budżet nie jest błędem metody: optimum zadania dyskretnego może nie zużyć całego `B`.

## 5. Scenariusze

Zbiór interwałów: `T = {15, 20, 30, 60, 120, 300, 600}` s. Są to dzielniki 3600 z przedziału od 15 s do 10 min podanego w kontrakcie.

Cele: `n = 100`, wagi losowane jednostajnie z {1, …, 10} (ok. 20% celów krytycznych, z wagą > 8).

| Scenariusz | Zbiory `J_i` | Metoda R |
|---|---|---|
| **A: wspólne widełki** | `J_i = T` dla wszystkich celów | stosowana |
| **B: zróżnicowane widełki** | 60% celów: `T`; 30% „zewnętrznych”: {300, 600}; 10% „wymagających częstych sprawdzeń”: {15, 20, 30, 60} | nie dotyczy (`∩ J_i` jest pusty) |

Klasy celów w scenariuszu B są losowane w każdym powtórzeniu.

Budżety wyznaczamy względem przedziału wykonalności `[B_min, B_max]`, gdzie `B_min = Σ_i 60 / t_max_i`, a `B_max = Σ_i 60 / t_min_i`:

```
B(α) = ⌊60 · (B_min + α · (B_max − B_min))⌋ / 60,   α ∈ {0,05; 0,20; 0,50}
```

Odpowiada to budżetom: ciasnemu, średniemu i luźnemu. Dla scenariusza A: `B_min = 10`, `B_max = 400`, więc `B ≈ 29,5`, `88` i `205` sprawdzeń/min.

Daje to 6 konfiguracji (2 scenariusze × 3 budżety).

## 6. Procedura

1. **Powtórzenia:** `R = 30` na konfigurację. Ziarno powtórzenia `r` to `1000 + r` dla `r = 0, …, 29`. Z niego deterministycznie wyprowadzamy osobne generatory (`random.Random` z biblioteki standardowej) dla celów, awarii i faz. Ziarna i parametry trafiają do raportu.
2. **Wspólne scenariusze:** w ramach powtórzenia wszystkie metody dostają ten sam zestaw celów, te same awarie i te same `u_i` (faza `φ_i = u_i · t_i` zależy od wybranego interwału, ale los jest wspólny).
3. Dla każdej metody: przypisanie interwałów, sprawdzenie budżetu i widełek (naruszenie przerywa eksperyment jako błąd implementacji), a następnie metryki z sekcji 4.
4. **Zmienność:** dla każdej konfiguracji i pary metod liczymy względną różnicę w parach `Δ_r = (D_w^X − D_w^S) / D_w^X`, gdzie `X ∈ {H, H₀, R}`, czyli względną poprawę S nad X. Dodatkowo liczymy `(D_w^H₀ − D_w^H) / D_w^H₀`, czyli efekt dopełnienia budżetu. Każdą różnicę liczymy osobno dla `D_w` z symulacji i dla `D_w^an`. Różnice dla `D_w^an` nie zawierają losowości awarii i faz, a jedynie zmienność zestawów celów między powtórzeniami. Porównanie obu wersji pokazuje, ile zmienności wnosi sama symulacja. Raportujemy średnią, odchylenie standardowe, min, max i 95% przedział ufności średniej (rozkład t-Studenta, 29 stopni swobody). Dla pozostałych metryk podajemy średnią i odchylenie standardowe.
5. **Odtworzenie:** `python -m optimizer.evaluation` uruchamia wszystkie konfiguracje i zapisuje `optimizer/wyniki_ewaluacji.md`.

## 7. Hipotezy, próg i weryfikacja

- **H1:** solver skraca `D_w` względem heurystyki H o co najmniej 5% i 1 s (próg łączony, niżej).
- **H2:** solver skraca `D_w` względem równych interwałów R o co najmniej 5% i 1 s (tylko scenariusz A).

**Próg praktycznej istotności: 5% i 1 s jednocześnie (wariant łączony, przyjęty przed eksperymentami).**

Uzasadnienie: mniejsza poprawa nie zmienia praktycznie czasu reakcji, a jest porównywalna z czynnikami, których model nie uwzględnia (czas samego sprawdzenia, timeouty, rozkładanie sprawdzeń w czasie). Szacunek z rozwiązania ciągłego dla scenariusza A (wagi 1–10 po równo, to nie jest wynik eksperymentu):

| Budżet | `D_w` (ciągłe) | 5% `D_w` |
|---|---|---|
| ciasny (29,5/min) | ok. 93 s | ok. 4,7 s |
| średni (88/min) | ok. 31 s | ok. 1,6 s |
| luźny (205/min) | ok. 13 s | ok. 0,7 s |

Przy luźnym budżecie 5% to mniej niż sekunda, czyli mniej niż typowy czas pojedynczego sprawdzenia HTTP.

**Decyzja.** Przyjęty został wariant „5% i 1 s jednocześnie”: poprawa jest praktycznie istotna, gdy względna różnica wynosi co najmniej 5% **i** bezwzględna różnica `D_w^X − D_w^S` wynosi co najmniej 1 s. Wtedy przy luźnym budżecie obowiązuje w praktyce próg 1 s, a przy ciasnym 5%. Odrzucona alternatywa to sam próg względny 5%. Warunek bezwzględny weryfikujemy tak samo jak względny, na 95% przedziale ufności średniej różnicy w sekundach.

**Weryfikacja:** osobno dla każdej konfiguracji, na podstawie 95% przedziałów ufności średniej różnicy względnej `Δ_r` i bezwzględnej (dla `D_w` z symulacji):
- oba przedziały w całości powyżej swoich progów (5% i 1 s): hipoteza **potwierdzona** w tej konfiguracji,
- którykolwiek przedział w całości poniżej swojego progu: **brak praktycznej przewagi** (łączny warunek nie może być spełniony),
- w pozostałych przypadkach: wynik **nierozstrzygający**.

Różnice dla `D_w^an` i dla H₀ raportujemy jako uzupełnienie, bez osobnej decyzji o hipotezach.

Nie łączymy konfiguracji w jedną ogólną decyzję. Przy 6 konfiguracjach i 2 hipotezach (9 porównań) część przedziałów może przypadkowo nie obejmować prawdziwej wartości; wnioski opisujemy z tym zastrzeżeniem.

Brak potwierdzenia przewagi solvera, także wynik nierozstrzygający, jest dopuszczalnym wynikiem i zostanie zaraportowany wprost.

Uwaga: dla wartości analitycznej `D_w^an` przy statusie `OPTIMAL` zachodzi `S ≤ H ≤ H₀` i `S ≤ R` (pierwsza nierówność z definicji optimum, druga z konstrukcji kroku 4b). Pytanie badawcze dotyczy więc **wielkości** przewagi oraz tego, czy utrzymuje się ona w symulacji z losowymi fazami i awariami różnej długości.

## 8. Testy poprawności ewaluacji

Przed eksperymentami testy w `tests/optimizer/` sprawdzają m.in.:
- H i H₀ nie przekraczają budżetu i trzymają się widełek (wiele ziaren i budżetów),
- H nigdy nie daje gorszej funkcji celu niż H₀ (dopełnienie tylko skraca interwały),
- H zwraca `INFEASIBLE` tuż poniżej progu `Σ 60 / t_max_i`,
- bez aktywnych granic rozwiązanie ciągłe spełnia `t_i · √w_i = const`,
- ponowny rozdział budżetu po trafieniu w granice,
- determinizm H,
- te same ziarna dają te same scenariusze i wyniki,
- przypadek liczony ręcznie,
- średnie `d_e` zbiega do `t / 2`,
- poprawne liczenie niewykrytych awarii,
- R zwraca „nie dotyczy”, gdy wspólny interwał nie istnieje.

## 9. Znane ograniczenia

1. **Budżet ułamkowy w solverze.** `optimize()` przelicza budżet przez `int(B · 60)`, co dla części wartości ułamkowych zaniża limit (np. `int(4,1 · 60) = 245` zamiast 246). Ta ewaluacja go nie poprawia. Obejście: wszystkie budżety w ewaluacji mają `B · 60` całkowite (wzór w sekcji 5), więc solver i heurystyka mają ten sam limit.
2. **Interwały tylko z dzielników 3600 s** (ograniczenie prototypu). Ewaluacja dotyczy zbioru `T`.
3. **Model offline:** brak kolejek, czasu trwania sprawdzeń, timeoutów, potwierdzeń, rozkładania sprawdzeń w czasie i obciążenia w krótkich oknach. Budżet `B` ogranicza średnią częstotliwość sprawdzeń, nie obciążenie chwilowe.
4. **Ta sama częstość awarii dla wszystkich celów**, niezależne awarie, przyjęte z góry rozkłady długości. Wyniki dotyczą tych rozkładów.
5. **Wagi losowane jednostajnie** z {1, …, 10}. Rzeczywisty rozkład wag zależy od administratora.

## 10. Ocena adekwatności modelu (w raporcie)

Na podstawie wyników offline raport odpowie, w dostępnym zakresie:
- jak duża jest rozbieżność między `D_w` z symulacji a `D_w^an` i skąd się bierze,
- jak często awarie są krótsze od interwału (`M_w`) i czy zmienia to uszeregowanie metod (`D_w^kara`),
- czy założenie „awaria dłuższa niż interwał” jest istotnym uproszczeniem,
- które uproszczenia z sekcji 9 mogą zmienić wnioski i czy uzasadniają rozszerzenie modelu (np. częstość awarii w wagach, rezerwa budżetu na potwierdzenia). Implementacja rozszerzeń nie jest częścią tej ewaluacji.

Uproszczeń z punktu 3 sekcji 9 nie da się ocenić offline. Ich ocena wymaga ewaluacji na działającym systemie.
