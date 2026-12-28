# Wyniki ewaluacji optymalizatora

Raport wygenerowany przez `python -m optimizer.evaluation` zgodnie z [planem ewaluacji](plan_ewaluacji.md). Wyniki dotyczą modelu offline (sekcja 1 planu), nie całego systemu.

Ocena adekwatności modelu i wnioski: [wnioski_ewaluacji.md](wnioski_ewaluacji.md) (plik pisany ręcznie, nie jest nadpisywany przez ten skrypt).

## Parametry

- Data: 2026-11-05, Python 3.14.5, ortools 9.15.6755.
- Powtórzenia: 30 na konfigurację, ziarna 1000–1029.
- Cele: n = 100, wagi jednostajnie z {1, …, 10}, krytyczne: waga > 8. Interwały `T` = {15, 20, 30, 60, 120, 300, 600} s.
- Scenariusz B: 60% celów: {15, 20, 30, 60, 120, 300, 600}; 30% celów: {300, 600}; 10% celów: {15, 20, 30, 60}.
- Awarie: działanie ~ Exp(średnia 24 h), awaria ~ LogN(mediana 300 s, σ = 1,0) obcięty do [10 s, 4 h], horyzont 30 dni. `D_w` liczone po awariach ≥ 600 s.
- Solver: `optimize(..., interleave_search=True)` (tryb deterministyczny, 8 wątków), limit czasu 10 s.
- Próg praktycznej istotności: 5% i 1 s jednocześnie (oba warunki weryfikowane na 95% przedziale ufności średniej różnicy).

Doprecyzowania planu przyjęte w implementacji:

- w scenariuszu B liczności klas są stałe (60/30/10), losowane jest przypisanie klas do celów,
- obcięcie rozkładu długości awarii przez ponowne losowanie wartości spoza przedziału,
- każdy cel zaczyna horyzont w stanie „działa”; liczą się awarie rozpoczęte przed końcem horyzontu,
- wagi i awarie zależą tylko od ziarna, więc scenariusze A i B w tym samym powtórzeniu mają te same wagi i awarie.

## Podsumowanie hipotez

Werdykt na podstawie `D_w` z symulacji, osobno dla każdej konfiguracji (sekcja 7 planu).

| Konfiguracja | H1: S względem H | H2: S względem R |
|---|---|---|
| Scenariusz A, budżet ciasny (α = 0,05, B = 29,50/min) | brak praktycznej przewagi | potwierdzona |
| Scenariusz A, budżet średni (α = 0,20, B = 88,00/min) | brak praktycznej przewagi | potwierdzona |
| Scenariusz A, budżet luźny (α = 0,50, B = 205,00/min) | brak praktycznej przewagi | potwierdzona |
| Scenariusz B, budżet ciasny (α = 0,05, B = 32,35/min) | brak praktycznej przewagi | nie dotyczy |
| Scenariusz B, budżet średni (α = 0,20, B = 72,40/min) | brak praktycznej przewagi | nie dotyczy |
| Scenariusz B, budżet luźny (α = 0,50, B = 152,50/min) | brak praktycznej przewagi | nie dotyczy |

## Scenariusz A, budżet ciasny (α = 0,05, B = 29,50/min)

Solver: OPTIMAL 30, FEASIBLE (limit czasu) 0, wyłączone z porównań 0. Czas rozwiązania: średnio 2,730 s, maks. 3,059 s.

### Metryki (średnia ± odchylenie standardowe po powtórzeniach)

| Metoda | n | `D_w` [s] | `D_w^an` [s] | `M_w` | `D_w^kara` [s] | `D_kryt` [s] | Σ opóźnień [h] | `U` |
|---|---|---|---|---|---|---|---|---|
| S (solver) | 30 | 102,80 ± 2,63 | 102,72 ± 1,49 | 14,52 ± 0,63% | 90,66 ± 1,63 | 59,91 ± 3,15 | 92,85 ± 2,66 | 100,0 ± 0,0% |
| H (heurystyka) | 30 | 102,76 ± 2,51 | 102,74 ± 1,49 | 14,47 ± 0,56% | 90,60 ± 1,68 | 59,91 ± 3,15 | 92,40 ± 2,71 | 100,0 ± 0,0% |
| H₀ (bez dopełnienia) | 30 | 158,61 ± 3,99 | 158,27 ± 2,28 | 24,96 ± 1,11% | 133,06 ± 1,81 | 150,18 ± 7,22 | 120,11 ± 3,94 | 61,0 ± 1,3% |
| R (równe) | 30 | 150,16 ± 3,08 | 150,00 ± 0,00 | 23,80 ± 0,97% | 128,53 ± 1,47 | 150,18 ± 7,22 | 106,50 ± 2,24 | 67,8 ± 0,0% |

### Różnice w parach

Różnica względna `(D_w^X − D_w^Y) / D_w^X` (poprawa Y nad X) i bezwzględna `D_w^X − D_w^Y` w sekundach. Przedziały ufności 95% dla średniej (t-Student).

| Porównanie | `D_w` | n | średnia | odch. std. | min | max | PU średniej | średnia [s] | PU średniej [s] | Werdykt |
|---|---|---|---|---|---|---|---|---|---|---|
| S względem H | symulacja | 30 | -0,04% | 1,19% | -3,36% | 2,77% | [-0,49%; 0,40%] | -0,04 | [-0,50; 0,42] | H1: brak praktycznej przewagi |
| S względem H | analityczna | 30 | 0,02% | 0,04% | 0,00% | 0,21% | [0,00%; 0,03%] | 0,02 | [0,00; 0,03] | — |
| S względem R | symulacja | 30 | 31,52% | 1,88% | 27,91% | 34,87% | [30,82%; 32,23%] | 47,36 | [46,11; 48,62] | H2: potwierdzona |
| S względem R | analityczna | 30 | 31,52% | 0,99% | 29,33% | 33,21% | [31,15%; 31,89%] | 47,28 | [46,73; 47,84] | — |
| S względem H₀ | symulacja | 30 | 35,15% | 2,14% | 30,28% | 38,09% | [34,35%; 35,95%] | 55,81 | [54,17; 57,45] | — |
| S względem H₀ | analityczna | 30 | 35,08% | 1,79% | 31,28% | 38,27% | [34,41%; 35,75%] | 55,56 | [54,21; 56,90] | — |
| H względem H₀ (dopełnienie) | symulacja | 30 | 35,18% | 2,16% | 30,06% | 38,74% | [34,37%; 35,99%] | 55,85 | [54,19; 57,51] | — |
| H względem H₀ (dopełnienie) | analityczna | 30 | 35,07% | 1,79% | 31,28% | 38,27% | [34,40%; 35,73%] | 55,54 | [54,20; 56,88] | — |

## Scenariusz A, budżet średni (α = 0,20, B = 88,00/min)

Solver: OPTIMAL 30, FEASIBLE (limit czasu) 0, wyłączone z porównań 0. Czas rozwiązania: średnio 3,552 s, maks. 4,212 s.

### Metryki (średnia ± odchylenie standardowe po powtórzeniach)

| Metoda | n | `D_w` [s] | `D_w^an` [s] | `M_w` | `D_w^kara` [s] | `D_kryt` [s] | Σ opóźnień [h] | `U` |
|---|---|---|---|---|---|---|---|---|
| S (solver) | 30 | 32,22 ± 0,82 | 32,30 ± 0,25 | 2,00 ± 0,21% | 31,94 ± 0,50 | 29,73 ± 1,12 | 30,42 ± 0,84 | 100,0 ± 0,0% |
| H (heurystyka) | 30 | 32,23 ± 0,83 | 32,30 ± 0,25 | 1,99 ± 0,21% | 31,94 ± 0,53 | 29,74 ± 1,14 | 30,40 ± 0,83 | 100,0 ± 0,0% |
| H₀ (bez dopełnienia) | 30 | 42,95 ± 1,71 | 43,41 ± 1,37 | 3,85 ± 0,42% | 41,97 ± 1,46 | 29,82 ± 1,09 | 44,81 ± 1,85 | 75,6 ± 2,0% |
| R (równe) | 30 | 59,85 ± 1,29 | 60,00 ± 0,00 | 6,60 ± 0,46% | 57,90 ± 0,56 | 59,91 ± 3,15 | 48,05 ± 1,12 | 56,8 ± 0,0% |

### Różnice w parach

Różnica względna `(D_w^X − D_w^Y) / D_w^X` (poprawa Y nad X) i bezwzględna `D_w^X − D_w^Y` w sekundach. Przedziały ufności 95% dla średniej (t-Student).

| Porównanie | `D_w` | n | średnia | odch. std. | min | max | PU średniej | średnia [s] | PU średniej [s] | Werdykt |
|---|---|---|---|---|---|---|---|---|---|---|
| S względem H | symulacja | 30 | 0,03% | 0,56% | -1,08% | 1,33% | [-0,18%; 0,23%] | 0,01 | [-0,06; 0,08] | H1: brak praktycznej przewagi |
| S względem H | analityczna | 30 | 0,00% | 0,00% | 0,00% | 0,00% | [0,00%; 0,00%] | 0,00 | [0,00; 0,00] | — |
| S względem R | symulacja | 30 | 46,15% | 1,76% | 40,95% | 49,00% | [45,49%; 46,81%] | 27,63 | [27,07; 28,19] | H2: potwierdzona |
| S względem R | analityczna | 30 | 46,17% | 0,41% | 45,23% | 47,18% | [46,01%; 46,32%] | 27,70 | [27,61; 27,79] | — |
| S względem H₀ | symulacja | 30 | 24,89% | 2,84% | 19,00% | 29,57% | [23,83%; 25,95%] | 10,73 | [10,14; 11,31] | — |
| S względem H₀ | analityczna | 30 | 25,53% | 2,31% | 19,85% | 29,92% | [24,67%; 26,39%] | 11,11 | [10,62; 11,61] | — |
| H względem H₀ (dopełnienie) | symulacja | 30 | 24,87% | 2,85% | 19,68% | 30,01% | [23,81%; 25,94%] | 10,72 | [10,13; 11,30] | — |
| H względem H₀ (dopełnienie) | analityczna | 30 | 25,53% | 2,31% | 19,85% | 29,92% | [24,67%; 26,39%] | 11,11 | [10,62; 11,61] | — |

## Scenariusz A, budżet luźny (α = 0,50, B = 205,00/min)

Solver: OPTIMAL 30, FEASIBLE (limit czasu) 0, wyłączone z porównań 0. Czas rozwiązania: średnio 1,250 s, maks. 2,316 s.

### Metryki (średnia ± odchylenie standardowe po powtórzeniach)

| Metoda | n | `D_w` [s] | `D_w^an` [s] | `M_w` | `D_w^kara` [s] | `D_kryt` [s] | Σ opóźnień [h] | `U` |
|---|---|---|---|---|---|---|---|---|
| S (solver) | 30 | 13,75 ± 0,41 | 13,72 ± 0,15 | 0,26 ± 0,09% | 13,71 ± 0,21 | 9,91 ± 0,62 | 13,88 ± 0,47 | 100,0 ± 0,0% |
| H (heurystyka) | 30 | 13,73 ± 0,41 | 13,72 ± 0,15 | 0,26 ± 0,09% | 13,71 ± 0,22 | 9,84 ± 0,50 | 13,90 ± 0,47 | 100,0 ± 0,0% |
| H₀ (bez dopełnienia) | 30 | 18,82 ± 0,76 | 18,60 ± 0,47 | 0,63 ± 0,13% | 18,58 ± 0,56 | 15,06 ± 1,23 | 20,20 ± 0,80 | 74,5 ± 1,6% |
| R (równe) | 30 | 15,20 ± 0,42 | 15,00 ± 0,00 | 0,26 ± 0,11% | 15,01 ± 0,16 | 15,42 ± 0,90 | 12,42 ± 0,28 | 97,6 ± 0,0% |

### Różnice w parach

Różnica względna `(D_w^X − D_w^Y) / D_w^X` (poprawa Y nad X) i bezwzględna `D_w^X − D_w^Y` w sekundach. Przedziały ufności 95% dla średniej (t-Student).

| Porównanie | `D_w` | n | średnia | odch. std. | min | max | PU średniej | średnia [s] | PU średniej [s] | Werdykt |
|---|---|---|---|---|---|---|---|---|---|---|
| S względem H | symulacja | 30 | -0,10% | 1,10% | -2,62% | 2,01% | [-0,51%; 0,31%] | -0,01 | [-0,07; 0,04] | H1: brak praktycznej przewagi |
| S względem H | analityczna | 30 | 0,00% | 0,00% | 0,00% | 0,00% | [0,00%; 0,00%] | 0,00 | [0,00; 0,00] | — |
| S względem R | symulacja | 30 | 9,53% | 2,90% | 4,59% | 15,63% | [8,45%; 10,62%] | 1,46 | [1,28; 1,63] | H2: potwierdzona |
| S względem R | analityczna | 30 | 8,53% | 1,01% | 6,19% | 10,87% | [8,15%; 8,91%] | 1,28 | [1,22; 1,34] | — |
| S względem H₀ | symulacja | 30 | 26,88% | 2,65% | 21,24% | 32,10% | [25,89%; 27,87%] | 5,07 | [4,83; 5,32] | — |
| S względem H₀ | analityczna | 30 | 26,21% | 1,65% | 22,78% | 30,01% | [25,59%; 26,82%] | 4,88 | [4,72; 5,04] | — |
| H względem H₀ (dopełnienie) | symulacja | 30 | 26,95% | 2,68% | 21,12% | 32,82% | [25,95%; 27,95%] | 5,09 | [4,84; 5,33] | — |
| H względem H₀ (dopełnienie) | analityczna | 30 | 26,21% | 1,65% | 22,78% | 30,01% | [25,59%; 26,82%] | 4,88 | [4,72; 5,04] | — |

## Scenariusz B, budżet ciasny (α = 0,05, B = 32,35/min)

Solver: OPTIMAL 30, FEASIBLE (limit czasu) 0, wyłączone z porównań 0. Czas rozwiązania: średnio 2,912 s, maks. 3,256 s.

### Metryki (średnia ± odchylenie standardowe po powtórzeniach)

| Metoda | n | `D_w` [s] | `D_w^an` [s] | `M_w` | `D_w^kara` [s] | `D_kryt` [s] | Σ opóźnień [h] | `U` |
|---|---|---|---|---|---|---|---|---|
| S (solver) | 30 | 114,76 ± 4,75 | 114,70 ± 1,90 | 16,77 ± 0,79% | 99,52 ± 2,42 | 82,01 ± 12,46 | 94,31 ± 2,45 | 99,8 ± 0,0% |
| H (heurystyka) | 30 | 114,87 ± 4,59 | 114,76 ± 1,89 | 16,85 ± 0,76% | 99,69 ± 2,40 | 81,98 ± 12,49 | 93,70 ± 2,43 | 99,8 ± 0,0% |
| H₀ (bez dopełnienia) | 30 | 145,85 ± 5,22 | 145,51 ± 2,82 | 22,63 ± 1,08% | 122,70 ± 2,68 | 138,71 ± 11,19 | 110,66 ± 3,51 | 80,9 ± 1,0% |
| R (równe) | 0 | nie dotyczy |  |  |  |  |  |  |

### Różnice w parach

Różnica względna `(D_w^X − D_w^Y) / D_w^X` (poprawa Y nad X) i bezwzględna `D_w^X − D_w^Y` w sekundach. Przedziały ufności 95% dla średniej (t-Student).

| Porównanie | `D_w` | n | średnia | odch. std. | min | max | PU średniej | średnia [s] | PU średniej [s] | Werdykt |
|---|---|---|---|---|---|---|---|---|---|---|
| S względem H | symulacja | 30 | 0,09% | 1,07% | -2,63% | 2,92% | [-0,31%; 0,49%] | 0,11 | [-0,35; 0,57] | H1: brak praktycznej przewagi |
| S względem H | analityczna | 30 | 0,05% | 0,08% | 0,00% | 0,20% | [0,02%; 0,08%] | 0,06 | [0,02; 0,09] | — |
| S względem R | symulacja | 0 | nie dotyczy |  |  |  |  |  |  |  |
| S względem R | analityczna | 0 | nie dotyczy |  |  |  |  |  |  |  |
| S względem H₀ | symulacja | 30 | 21,28% | 2,86% | 15,75% | 26,88% | [20,21%; 22,35%] | 31,09 | [29,35; 32,82] | — |
| S względem H₀ | analityczna | 30 | 21,16% | 1,57% | 18,15% | 24,16% | [20,57%; 21,74%] | 30,81 | [29,79; 31,83] | — |
| H względem H₀ (dopełnienie) | symulacja | 30 | 21,21% | 2,70% | 16,43% | 26,78% | [20,20%; 22,22%] | 30,98 | [29,31; 32,65] | — |
| H względem H₀ (dopełnienie) | analityczna | 30 | 21,12% | 1,56% | 18,15% | 24,01% | [20,53%; 21,70%] | 30,75 | [29,74; 31,76] | — |

## Scenariusz B, budżet średni (α = 0,20, B = 72,40/min)

Solver: OPTIMAL 30, FEASIBLE (limit czasu) 0, wyłączone z porównań 0. Czas rozwiązania: średnio 3,458 s, maks. 4,547 s.

### Metryki (średnia ± odchylenie standardowe po powtórzeniach)

| Metoda | n | `D_w` [s] | `D_w^an` [s] | `M_w` | `D_w^kara` [s] | `D_kryt` [s] | Σ opóźnień [h] | `U` |
|---|---|---|---|---|---|---|---|---|
| S (solver) | 30 | 66,80 ± 5,33 | 66,59 ± 2,80 | 8,38 ± 0,90% | 59,90 ± 3,01 | 62,02 ± 13,76 | 51,97 ± 1,45 | 99,5 ± 0,1% |
| H (heurystyka) | 30 | 66,79 ± 5,36 | 66,59 ± 2,80 | 8,36 ± 0,89% | 59,88 ± 2,99 | 62,32 ± 13,93 | 51,70 ± 1,50 | 99,4 ± 0,0% |
| H₀ (bez dopełnienia) | 30 | 72,67 ± 5,17 | 72,81 ± 2,84 | 9,37 ± 0,86% | 65,47 ± 2,95 | 63,74 ± 13,82 | 60,36 ± 2,00 | 79,9 ± 1,9% |
| R (równe) | 0 | nie dotyczy |  |  |  |  |  |  |

### Różnice w parach

Różnica względna `(D_w^X − D_w^Y) / D_w^X` (poprawa Y nad X) i bezwzględna `D_w^X − D_w^Y` w sekundach. Przedziały ufności 95% dla średniej (t-Student).

| Porównanie | `D_w` | n | średnia | odch. std. | min | max | PU średniej | średnia [s] | PU średniej [s] | Werdykt |
|---|---|---|---|---|---|---|---|---|---|---|
| S względem H | symulacja | 30 | -0,03% | 0,49% | -1,03% | 0,83% | [-0,21%; 0,16%] | -0,02 | [-0,14; 0,11] | H1: brak praktycznej przewagi |
| S względem H | analityczna | 30 | 0,00% | 0,00% | 0,00% | 0,00% | [0,00%; 0,00%] | 0,00 | [0,00; 0,00] | — |
| S względem R | symulacja | 0 | nie dotyczy |  |  |  |  |  |  |  |
| S względem R | analityczna | 0 | nie dotyczy |  |  |  |  |  |  |  |
| S względem H₀ | symulacja | 30 | 8,13% | 1,49% | 5,16% | 11,97% | [7,57%; 8,68%] | 5,87 | [5,52; 6,23] | — |
| S względem H₀ | analityczna | 30 | 8,55% | 1,01% | 6,09% | 10,69% | [8,17%; 8,92%] | 6,22 | [5,94; 6,50] | — |
| H względem H₀ (dopełnienie) | symulacja | 30 | 8,15% | 1,52% | 4,77% | 12,56% | [7,58%; 8,72%] | 5,89 | [5,52; 6,25] | — |
| H względem H₀ (dopełnienie) | analityczna | 30 | 8,55% | 1,01% | 6,09% | 10,69% | [8,17%; 8,92%] | 6,22 | [5,94; 6,50] | — |

## Scenariusz B, budżet luźny (α = 0,50, B = 152,50/min)

Solver: OPTIMAL 30, FEASIBLE (limit czasu) 0, wyłączone z porównań 0. Czas rozwiązania: średnio 1,279 s, maks. 2,397 s.

### Metryki (średnia ± odchylenie standardowe po powtórzeniach)

| Metoda | n | `D_w` [s] | `D_w^an` [s] | `M_w` | `D_w^kara` [s] | `D_kryt` [s] | Σ opóźnień [h] | `U` |
|---|---|---|---|---|---|---|---|---|
| S (solver) | 30 | 54,68 ± 5,92 | 54,59 ± 3,20 | 7,30 ± 0,94% | 48,02 ± 3,41 | 49,35 ± 16,02 | 41,58 ± 1,25 | 100,0 ± 0,1% |
| H (heurystyka) | 30 | 54,71 ± 5,94 | 54,60 ± 3,20 | 7,30 ± 0,94% | 48,02 ± 3,42 | 49,36 ± 16,01 | 41,39 ± 1,28 | 99,7 ± 0,0% |
| H₀ (bez dopełnienia) | 30 | 58,12 ± 5,93 | 57,89 ± 3,18 | 7,54 ± 0,93% | 51,34 ± 3,42 | 52,77 ± 15,59 | 45,57 ± 1,47 | 75,8 ± 2,4% |
| R (równe) | 0 | nie dotyczy |  |  |  |  |  |  |

### Różnice w parach

Różnica względna `(D_w^X − D_w^Y) / D_w^X` (poprawa Y nad X) i bezwzględna `D_w^X − D_w^Y` w sekundach. Przedziały ufności 95% dla średniej (t-Student).

| Porównanie | `D_w` | n | średnia | odch. std. | min | max | PU średniej | średnia [s] | PU średniej [s] | Werdykt |
|---|---|---|---|---|---|---|---|---|---|---|
| S względem H | symulacja | 30 | 0,04% | 0,16% | -0,16% | 0,59% | [-0,02%; 0,10%] | 0,02 | [-0,01; 0,06] | H1: brak praktycznej przewagi |
| S względem H | analityczna | 30 | 0,02% | 0,01% | 0,00% | 0,05% | [0,02%; 0,03%] | 0,01 | [0,01; 0,01] | — |
| S względem R | symulacja | 0 | nie dotyczy |  |  |  |  |  |  |  |
| S względem R | analityczna | 0 | nie dotyczy |  |  |  |  |  |  |  |
| S względem H₀ | symulacja | 30 | 5,96% | 1,16% | 3,02% | 8,47% | [5,53%; 6,40%] | 3,44 | [3,21; 3,66] | — |
| S względem H₀ | analityczna | 30 | 5,72% | 0,75% | 3,28% | 6,88% | [5,44%; 6,00%] | 3,30 | [3,15; 3,45] | — |
| H względem H₀ (dopełnienie) | symulacja | 30 | 5,93% | 1,18% | 2,86% | 8,56% | [5,48%; 6,37%] | 3,41 | [3,19; 3,63] | — |
| H względem H₀ (dopełnienie) | analityczna | 30 | 5,70% | 0,74% | 3,28% | 6,86% | [5,42%; 5,97%] | 3,29 | [3,14; 3,44] | — |

