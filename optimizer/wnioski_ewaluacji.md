# Wnioski z ewaluacji optymalizatora

Ocena wyników z [wyniki_ewaluacji.md](wyniki_ewaluacji.md) według [planu ewaluacji](plan_ewaluacji.md). Plik jest pisany ręcznie i skrypt ewaluacji go nie nadpisuje. Po zmianie planu albo kodu ewaluacji trzeba go przejrzeć.

Wszystkie wnioski dotyczą **modelu offline** (sekcja 1 planu): 100 celów, interwały z `T = {15, …, 600}` s, wagi z {1, …, 10} i przyjęte rozkłady awarii. Nie dotyczą całego systemu.

## 1. Odpowiedź na pytania badawcze

| Konfiguracja | H1: S względem H | H2: S względem R |
|---|---|---|
| A, budżet ciasny / średni / luźny | brak praktycznej przewagi | potwierdzona (31,5% / 46,2% / 9,5%) |
| B, budżet ciasny / średni / luźny | brak praktycznej przewagi | nie dotyczy |

Wszystkie 180 uruchomień solvera zakończyło się statusem `OPTIMAL` (najdłużej 4,5 s przy limicie 10 s), więc żadne powtórzenie nie zostało wyłączone z porównań.

### H ≈ S: solver nie daje praktycznej przewagi nad heurystyką

- W wartości analitycznej `D_w^an` heurystyka H jest gorsza od optimum średnio o 0–0,05%, a w najgorszym powtórzeniu o 0,21%. W 3 z 6 konfiguracji (A średni, A luźny, B średni) jest dokładnie optymalna we wszystkich 30 powtórzeniach. Łącznie trafia w optimum w 135 ze 180 powtórzeń.
- W symulacji przedziały ufności różnicy S względem H obejmują zero, np. [−0,49%; 0,40%] dla A przy ciasnym budżecie. Granice przedziałów ufności różnicy bezwzględnej mieszczą się w ±0,6 s. Leży to daleko pod progiem 5% i 1 s, więc werdykt „brak praktycznej przewagi” nie jest graniczny.
- W pojedynczych powtórzeniach symulacji S wypada gorzej od H (do −3,4%). To szum faz: inny interwał daje inną fazę `u_i · t_i`, a więc inne opóźnienia tych samych awarii. Rozrzut różnic w symulacji (odchylenie ok. 0,5–1,2%) jest o rząd wielkości większy niż rzeczywista różnica funkcji celu.

**Przyczyna.** Zadanie to wielokrotny problem plecakowy z wyborem: jeden interwał na cel, jedno ograniczenie budżetu. Przy 100 celach koszt pojedynczego celu jest mały w porównaniu z budżetem. Rozwiązanie ciągłe po zaokrągleniu i zachłannym dopełnieniu zostawia wtedy prawie nic do poprawy. Przy kilku celach albo nieregularnych zbiorach `J_i` luka może być większa. Ewaluacja tego nie sprawdza.

### Cały zysk H pochodzi z dopełnienia budżetu

Różnica między H a S jest praktycznie zerowa, więc różnica między H₀ a S to w całości efekt dopełnienia budżetu (krok 4b):

| Budżet | A: H względem H₀ | B: H względem H₀ |
|---|---|---|
| ciasny | 35,2% (55,9 s) | 21,2% (31,0 s) |
| średni | 24,9% (10,7 s) | 8,2% (5,9 s) |
| luźny | 26,9% (5,1 s) | 5,9% (3,4 s) |

Samo zaokrąglenie rozwiązania ciągłego w górę marnuje 20–40% budżetu (`U` dla H₀ wynosi 61–81%). Przy rzadkich interwałach (300 s → 600 s) zaokrąglenie podwaja czas, więc strata jest największa przy ciasnym budżecie. **Wniosek praktyczny:** sama heurystyka „z rozwiązania ciągłego” bez dopełnienia nie jest dobrą metodą odniesienia.

### Wyraźna przewaga nad równymi interwałami

W scenariuszu A solver (i równie dobrze H) skraca `D_w` względem R o 31,5% (47 s) przy ciasnym budżecie i o 46,2% (28 s) przy średnim. Bierze się to z dwóch źródeł:
- R zużywa tylko część budżetu, bo wspólny interwał jest dyskretny (`U` = 68% i 57%),
- R nie uwzględnia wag: przy ciasnym budżecie cele krytyczne mają w S średnio 60 s opóźnienia, a w R 150 s.

Przy luźnym budżecie przewaga spada do 9,5% (1,46 s). H2 jest tu potwierdzona tylko dlatego, że dolna granica przedziału ufności różnicy bezwzględnej (1,28 s) przekracza próg 1 s. To wynik bliski progu. Metryka pomocnicza (nieważona suma opóźnień) jest tu nawet lepsza dla R (12,4 h wobec 13,9 h), bo S przesuwa sprawdzenia do celów o dużej wadze.

## 2. Ocena adekwatności modelu (sekcja 10 planu)

### Zgodność symulacji z wartością analityczną

`D_w` z symulacji jest zgodne z `D_w^an = Σ w_i t_i / (2 Σ w_i)`. Największe odchylenie średniej to R w A przy luźnym budżecie: 15,20 s wobec 15,00 s, ok. 2,6 błędu standardowego. Przy 21 porównaniach (S, H i H₀ w 6 konfiguracjach, R w 3) jedno takie odchylenie jest spodziewane. Pozostałe mieszczą się w szumie. Nie widać systematycznego błędu.

Rozbieżność w pojedynczym powtórzeniu wynika z losowych faz i skończonej liczby długich awarii (ok. 730 na powtórzenie). Odchylenie standardowe `D_w` po powtórzeniach jest w symulacji ok. 2–3 razy większe niż analitycznie (dla S od 1,8 do 3,3 razy). Dla wniosków o H2 i o dopełnieniu budżetu nie ma to znaczenia, bo przewagi są wielokrotnie większe od szumu. Dla H1 szum symulacji jest większy niż sama różnica, ale wartość analityczna (bez szumu) prowadzi do tego samego wniosku.

### Niewykryte awarie

Ważony odsetek niewykrytych awarii `M_w` dla S (i praktycznie identycznie dla H):

| Budżet | A | B |
|---|---|---|
| ciasny | 14,5% | 16,8% |
| średni | 2,0% | 8,4% |
| luźny | 0,3% | 7,3% |

Dla H₀ i R przy ciasnym budżecie `M_w` sięga 23–25%. Przy przyjętym rozkładzie (mediana 300 s) 50% awarii trwa krócej niż 300 s, a 76% krócej niż 600 s.

- **Uszeregowanie metod się nie zmienia.** `D_w^kara` (niewykryta awaria liczona do jej końca) daje tę samą kolejność co `D_w`: S ≈ H, potem H₀ i R.
- **W scenariuszu B większy budżet nie pomaga.** Przy luźnym budżecie 98% niewykrytych awarii dotyczy celów „zewnętrznych” z widełkami {300, 600} s. Ok. 24% ich awarii jest niewykrywanych niezależnie od budżetu, bo administrator nie pozwala sprawdzać ich częściej. Ograniczają to widełki, nie optymalizacja.

### Czy założenie „awaria dłuższa niż interwał” jest istotnym uproszczeniem

**Tak, przy ciasnym budżecie.** Funkcja celu `Σ w_i t_i` zakłada, że każda awaria zostanie wykryta, a jedynym kosztem rzadszego sprawdzania jest opóźnienie `t_i / 2`. Gdy co siódma (ważona) awaria nie zostaje wykryta wcale, model nie widzi części kosztu rzadkich interwałów. Rzadki interwał dla celu o dużej wadze jest w rzeczywistości gorszy, niż wynika z funkcji celu.

Przy średnim i luźnym budżecie w scenariuszu A uproszczenie jest nieistotne (`M_w` ≤ 2%).

Na wnioski z tej ewaluacji uproszczenie nie wpływa, bo wszystkie metody oceniamy tymi samymi metrykami, a `D_w^kara` daje to samo uszeregowanie. Wpływa natomiast na to, czy minimalizujemy właściwą wielkość.

### Które uproszczenia mogą zmienić wnioski (sekcja 9 planu)

1. **Krótkie awarie (powyżej).** Możliwe rozszerzenie: funkcja celu z oczekiwanym kosztem `E[min(d, L)]` albo z karą za prawdopodobieństwo niewykrycia `P(L < d)`. Funkcja celu przestaje być wtedy liniowa w `t_i`, ale nadal da się ją policzyć z góry dla każdej pary (cel, interwał), więc model CP-SAT pozostaje tej samej postaci. Wymaga to przyjęcia rozkładu długości awarii, czyli danych z działającego systemu.
2. **Ta sama częstość awarii dla wszystkich celów.** Jeśli częstości się różnią, waga powinna być iloczynem ważności i częstości awarii (sekcja 2 planu). Struktura zadania się nie zmienia, więc wniosek H ≈ S prawdopodobnie się utrzyma, ale przypisania będą inne. Wymaga to historii awarii z działającego systemu.
3. **Rezerwa budżetu na sprawdzenia potwierdzające.** Model wykorzystuje budżet w 100%. Potwierdzenia po wykryciu awarii zużyją dodatkową część. Prosty sposób: optymalizować przy budżecie `B · (1 − r)` z małą rezerwą `r`. Różnica zależy od częstości awarii (przy średnio 1 awarii na cel na dobę jest pomijalna).
4. **Czas trwania sprawdzeń, timeouty, kolejki, rozkładanie sprawdzeń w czasie.** Tego nie da się ocenić offline. Ocena wymaga ewaluacji na działającym systemie. W szczególności przy luźnym budżecie różnice rzędu 1 s (H2) są porównywalne z czasem samego sprawdzenia HTTP, więc potwierdzenie H2 w tej konfiguracji może nie przetrwać pomiaru na żywym systemie.

Implementacja tych rozszerzeń nie jest częścią tej ewaluacji.

## 3. Wnioski dla projektu

1. **Optymalizacja wag ma sens, wybór algorytmu ma mniejsze znaczenie.** Przypisanie interwałów zależne od wag skraca ważony czas wykrycia o 30–46% względem równych interwałów przy ciasnym i średnim budżecie. Przy tej skali zadania solver i heurystyka H dają praktycznie ten sam wynik.
2. **Heurystyka H jest dobrą metodą zapasową.** Działa bez OR-Tools, deterministycznie i szybko (do 15 ms na 100 celów, solver w trybie deterministycznym 1–4,5 s). Może służyć jako rozwiązanie awaryjne, gdy solver przekroczy limit czasu albo zwróci `UNKNOWN`. Czy zostawić solver jako metodę główną (gwarancja optimum, łatwe dodawanie ograniczeń), czy przejść na heurystykę, to decyzja przy integracji z backendem.
3. **Dopełnienie budżetu jest obowiązkowe** w każdej metodzie przybliżonej. Bez niego traci się 6–35% `D_w`.
4. **Przy ciasnym budżecie model nie widzi kilkunastu procent niewykrytych awarii.** Rozszerzenie funkcji celu o krótkie awarie warto rozważyć po zebraniu danych o długościach awarii z działającego systemu.
5. **Wyniki dotyczą jednej skali** (100 celów, 7 interwałów). Wniosek H ≈ S nie musi przenosić się na małą liczbę celów albo nieregularne widełki.
