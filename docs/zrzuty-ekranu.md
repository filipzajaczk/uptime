# Zrzuty ekranu (F5): wyniki prototypu i decyzje projektowe

## Prototyp: porównanie formatów

Prototyp uruchomił Playwright (Chromium) w kontenerze Docker
i zrobił zrzut okna 1280×720 pięciu stron w trzech formatach. PNG i JPEG (jakość 80)
zapisywał Playwright, WebP (stratny, jakość 80) powstawał z PNG przez Pillow.

| Strona | PNG | JPEG q80 | WebP q80: konwersja | WebP q80: PNG + konwersja |
|--------|----:|---------:|--------------------:|--------------------------:|
| onet.pl | 373,26 KB / 0,282 s | 192,67 KB / 0,248 s | 135,56 KB / 0,293 s | 135,56 KB / **0,575 s** |
| strona z tabelą (plan zajęć) | 113,21 KB / 0,201 s | 105,48 KB / 0,132 s | 32,52 KB / 0,114 s | 32,52 KB / **0,315 s** |
| wikipedia.org | 113,63 KB / 0,144 s | 57,38 KB / 0,099 s | 32,19 KB / 0,094 s | 32,19 KB / **0,238 s** |
| transfermarkt.pl | 38,32 KB / 0,097 s | 51,14 KB / 0,048 s | 26,63 KB / 0,087 s | 26,63 KB / **0,184 s** |
| python.org | 120,06 KB / 0,151 s | 83,83 KB / 0,068 s | 45,21 KB / 0,105 s | 45,21 KB / **0,256 s** |

Czas obejmuje zapis obrazu, bez ładowania strony. Playwright nie zapisuje WebP,
więc WebP powstaje zawsze ze źródłowego PNG. Rzeczywisty koszt WebP to suma
czasu zrzutu PNG i konwersji (ostatnia kolumna). W prototypie mierzono tylko konwersję.

**Wnioski z prototypu:**

- Stratny WebP daje najmniejsze pliki: 1,4–3,5 razy mniejsze od PNG
  i 1,4–3,2 razy mniejsze od JPEG.
- Jest za to najwolniejszy, 1,6–2,0 razy wolniejszy od samego PNG, bo wymaga zrzutu PNG
  i konwersji. Mimo to łączny czas mieści się w 0,6 s, czyli mało przy interwałach
  liczonych w minutach. Dominuje ładowanie strony.
- JPEG bywa większy od PNG na prostych stronach (transfermarkt.pl).
- Playwright w oficjalnym obrazie Docker działa bez dodatkowej konfiguracji.
- Prototyp porównywał tylko rozmiar i czas, a nie wpływ kompresji stratnej na treść zrzutu.
  Ten wpływ mierzy następna sekcja.

## Wybór formatu: czytelność drobnego tekstu i porównanie „przed/po”

Zrzut ma być materiałem dowodowym i podstawą porównania „przed/po” (F5). Format trzeba
więc ocenić także pod kątem tego, czy zachowuje drobny tekst (numery rachunków, adresy,
daty w stopce) i czy nie dodaje różnic, których na stronie nie ma.

**Pomiar.** Dwie własne strony testowe na lokalnym serwerze (bez ruchu na zewnątrz),
okno 1280×720, Chromium z Playwright 1.64.1, Pillow 12.3.0, mediana z 5 pomiarów:

- *tekst*: nagłówek, akapity 16, 13, 11, 10, 9 i 8 px, szary tekst 10 px, tabela 11 px
  (typowa strona BIP),
- *grafika*: duży obraz o charakterze zdjęcia (gradient z szumem) i tekst 10 px.

Każda strona ma wersję „przed” i „po”, które różnią się **jedną cyfrą** w numerze
rachunku pisanym tekstem 10 px. W PNG ta zmiana to dokładnie 35 pikseli. Diff to
liczba pikseli różniących się między „przed” i „po” po zapisie w danym formacie.

Strona *tekst*:

| Format | Rozmiar | Czas: zrzut + konwersja | PSNR wobec PNG | Piksele widocznie zmienione¹ | Diff „przed/po”, próg 0 | Fałszywe zmiany, próg 16¹ |
|--------|--------:|------------------------:|---------------:|-----------------------------:|------------------------:|--------------------------:|
| PNG | 53,7 KB | 0,052 s | (odniesienie) | 0 % | 35 px | 0 px |
| **WebP bezstratny** | **23,1 KB** | 0,136 s (0,052 + 0,084) | identyczny | 0 % | **35 px** | **0 px** |
| WebP q90 | 86,4 KB | 0,178 s (0,052 + 0,127) | 29,0 dB | 5,1 % | 51 826 px | 4 px |
| WebP q80 | 65,4 KB | 0,177 s (0,052 + 0,125) | 28,8 dB | 5,1 % | 111 594 px | 78 px |
| JPEG q80 | 97,0 KB | 0,037 s | 28,3 dB | 5,8 % | 340 px | 17 px |

Strona *grafika*:

| Format | Rozmiar | Czas: zrzut + konwersja | PSNR wobec PNG | Piksele widocznie zmienione¹ | Diff „przed/po”, próg 0 | Fałszywe zmiany, próg 16¹ |
|--------|--------:|------------------------:|---------------:|-----------------------------:|------------------------:|--------------------------:|
| PNG | 1120,4 KB | 0,175 s | (odniesienie) | 0 % | 35 px | 0 px |
| **WebP bezstratny** | **726,2 KB** | 0,540 s (0,175 + 0,365) | identyczny | 0 % | **35 px** | **0 px** |
| WebP q90 | 249,2 KB | 0,384 s (0,175 + 0,209) | 36,1 dB | 0,5 % | 17 958 px | 3 px |
| WebP q80 | 177,0 KB | 0,381 s (0,175 + 0,206) | 34,0 dB | 0,7 % | 907 px | 4 px |
| JPEG q80 | 197,1 KB | 0,029 s | 31,2 dB | 3,9 % | 350 px | 21 px |

¹ Piksel jest „widocznie zmieniony”, gdy któraś składowa RGB różni się o więcej niż 16 (z 255).

**Czytelność drobnego tekstu.** Formaty stratne zmieniają około 5% pikseli strony tekstowej
o więcej niż 16 poziomów. Zmiany skupiają się na krawędziach liter: tekst 8 px
jest rozmyty, jaśniejszy i traci kolorowe wygładzanie krawędzi. Cyfry w numerze rachunku
nadal da się odczytać, ale gorzej niż w PNG, a przy jeszcze mniejszym albo szarym
tekście łatwiej o pomyłkę (np. 3/8, 1/7). WebP bezstratny jest identyczny z PNG
co do piksela.

![Tekst 8 px w powiększeniu 6x: PNG, WebP bezstratny, WebP q80, JPEG q80](img/zrzuty-tekst-8px.png)

**Wpływ na porównanie „przed/po”.** Kompresja stratna koduje obraz blokami i rozdziela
dostępne bity na cały obraz, więc zmiana jednej cyfry zmienia wynik kompresji także
w odległych miejscach. Dla strony tekstowej w WebP q80 diff obejmuje 111 594 pikseli
zamiast 35. Nawet z progiem 16 zostaje 78 fałszywych pikseli, czyli więcej niż prawdziwej
zmiany, a 2 piksele prawdziwej zmiany giną. Porównanie zrzutów stratnych wymagałoby więc
progów dobieranych pod każdą stronę i nadal mogłoby zgłaszać zmiany, których nie ma, albo
przeoczyć zmianę jednej cyfry. Taka zmiana to właśnie przypadek, który F5 ma wykrywać
(podmiana numeru rachunku). Zrzut bezstratny pokazuje dokładnie 35 zmienionych pikseli,
bez progu.

![Piksele uznane za zmienione przy zmianie jednej cyfry: WebP bezstratny, WebP q80, JPEG q80](img/zrzuty-diff-przed-po.png)

Dodatkowo dwa zrzuty tej samej, niezmienionej strony były identyczne bajt w bajt
(stały viewport, wyłączone animacje). Przy zapisie bezstratnym brak zmian na stronie
oznacza więc brak różnic w zrzucie.

**Decyzja: WebP bezstratny.**

- Zachowuje drobny tekst i daje dokładne porównanie „przed/po” (0 fałszywych zmian),
  tak jak PNG.
- Jest mniejszy od PNG: 43% rozmiaru PNG dla strony tekstowej i 65% dla strony z grafiką.
- Koszt: dłuższy czas (0,14–0,54 s na zrzut łącznie z PNG, przy interwale co najmniej 60 s)
  i większe pliki niż WebP stratny na stronach z dużymi zdjęciami (726 KB zamiast 177 KB).
  Na stronach tekstowych, typowych dla podmiotów publicznych, stratny WebP jest
  wręcz większy od bezstratnego (65,4 KB wobec 23,1 KB).
- Stratny WebP albo JPEG mógłby służyć najwyżej do miniatur w dashboardzie, nigdy
  jako zrzut dowodowy ani podstawa porównania.

## Decyzje w module `screenshots/`

| Decyzja | Uzasadnienie |
|---------|--------------|
| Zapis w WebP bezstratnym | piksele identyczne z PNG: czytelny drobny tekst i porównanie „przed/po” bez fałszywych zmian, przy plikach mniejszych od PNG (sekcja „Wybór formatu”) |
| Stały viewport 1280×720, opcjonalnie `full_page` | porównanie „przed/po” wymaga zrzutów tego samego rozmiaru; cała strona bywa bardzo długa, więc jest opcją |
| Czekanie na zdarzenie `load` + 0,5 s zamiast `networkidle` | strony z ciągłym ruchem (reklamy, analityka) nigdy nie osiągają `networkidle`, a prototyp mógł się na nich zawiesić |
| Wyłączone animacje (`reduced_motion`, `animations="disabled"`) | mniej różnic między kolejnymi zrzutami tej samej strony, które nie są zmianą treści |
| Limit czasu ładowania (domyślnie 30 s) | jedna wolna strona nie blokuje kolejki |
| Każdy błąd zamieniany na wynik z typem błędu | błąd jednego celu nie przerywa zrzutów pozostałych; typy błędów mają te same nazwy co w `checker.availability` |
| Zrzut strony z kodem 5xx też jest zapisywany | strona błędu jest materiałem dowodowym z chwili awarii |
| Jedna przeglądarka, świeży kontekst na każdy zrzut, zrzuty po kolei | VM3 ma 2 GB RAM współdzielone z workerem sprawdzeń; świeży kontekst nie przenosi ciasteczek między celami |
| Ponowne uruchomienie przeglądarki, gdy padnie | worker działa bez nadzoru i nie może się zatrzymać przez jeden błąd Chromium |
| Limit pamięci kontenera 1 GB, `--disable-dev-shm-usage` | domyślne 64 MB `/dev/shm` w Dockerze to za mało dla Chromium |
| Odstęp między przebiegami co najmniej 60 s | dolna granica częstotliwości z założeń: zrzut to pełne załadowanie strony |

## Co dalej

- Pobieranie celów z API backendu zamiast z `SCREENSHOT_TARGETS` (po API dla workerów).
- Zapis metadanych zrzutu w tabeli `screenshots` (do uzgodnienia z backendem).
- Porównanie „przed/po”: różnica pikseli między kolejnymi zrzutami (przy zapisie
  bezstratnym bez progu) i obraz różnic.
- Zapisywanie zrzutu tylko wtedy, gdy różni się od poprzedniego (np. hash pikseli).
  Zrzuty niezmienionej strony są identyczne, a bez tego 100 celów co 5 minut to
  28 800 plików na dobę, czyli przy około 100 KB na plik około 2,8 GB na dobę,
  więcej niż mieści dysk VM3.
- Usuwanie starych zrzutów, gdy na dysku zabraknie miejsca.
