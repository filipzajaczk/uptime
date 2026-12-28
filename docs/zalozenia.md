# Założenia projektu

## Problem

Awarię strony lub usługi (przerwa w sieci, przeciążenie, błąd serwera, wygaśnięcie certyfikatu) administrator często zauważa dopiero po zgłoszeniu od użytkowników. Proste monitory sprawdzają wszystkie cele z tą samą częstotliwością: zbyt rzadkie sprawdzanie wydłuża czas wykrycia awarii, zbyt częste obciąża system i monitorowane cele. Alert po pierwszym nieudanym sprawdzeniu daje fałszywe alarmy, a zmiany w rejestracji domeny (WHOIS), DNS, certyfikacie czy treści strony zwykle nie są archiwizowane.

## Dla kogo

Dla analityka CSIRT, który odpowiada za grupę niezależnych podmiotów, ale nie ma dostępu do ich infrastruktury: nie zainstaluje agenta, nie ma kont ani uprawnień. System działa więc wyłącznie z zewnątrz, sprawdza to, co widać publicznie, i zbiera wyniki wielu podmiotów w jednym widoku.

Sama informacja, że strona odpowiada, nie wystarcza. Potrzebny jest kontekst: czy zmieniły się dane domeny, rekordy DNS, certyfikat lub treść, oraz dowód w postaci zrzutu ekranu z chwili zdarzenia.

| Zagrożenie | Co je pokazuje |
|---|---|
| podmiana strony (defacement), która nadal zwraca `200 OK` | porównanie treści i zrzutów „przed/po” |
| wstrzyknięty formularz lub skrypt | zmiana treści i wyglądu strony |
| przejęcie domeny lub delegacji DNS | zmiana WHOIS i rekordów `NS`, `A`, `AAAA`, `CNAME`, `MX` |
| wygasająca domena lub certyfikat | daty z WHOIS i certyfikatu, alert przed terminem |

System rejestruje fakt niedostępności i jej typ (przekroczenie czasu, błąd DNS, błąd TLS, kod 5xx, odmowa połączenia). Nie rozpoznaje przyczyny, np. ataku DDoS, bo z zewnątrz nie da się tego zweryfikować.

## Zakres

| Nr | Funkcja |
|---|---|
| F1 | zarządzanie celami (adres, protokół, interwał, waga, włączone kontrole) |
| F2 | dostępność: HTTP/HTTPS, port TCP, ping, z typem błędu i czasem odpowiedzi |
| F3 | kontrole dodatkowe: certyfikat TLS, nagłówki bezpieczeństwa, treść, rekordy DNS |
| F4 | WHOIS z historią zmian |
| F5 | zrzuty ekranu i porównanie „przed/po” |
| F6 | powiadomienia przez webhook, po potwierdzeniu awarii |
| F7 | panel webowy z dashboardem |
| F8 | optymalizacja harmonogramu sprawdzeń |

Założenia: jeden panel i jeden administrator, do ok. 100 celów naraz.

## Komponent optymalizacji

Przy ograniczonym budżecie sprawdzeń na minutę trzeba wybrać interwał dla każdego celu tak, żeby jak najszybciej wykrywać awarie tych najważniejszych.

- **Zbiory:** $I$ to cele, $J_i$ to interwały dozwolone dla celu $i$ (z widełek ustawionych przez administratora).
- **Parametry:** $w_i$ to waga celu (1–10), $t_{ij}$ to interwał w sekundach, $c_{ij} = 60 / t_{ij}$ to jego koszt w sprawdzeniach na minutę, $B$ to budżet.
- **Zmienna:** $x_{ij} \in \{0, 1\}$, równa 1, gdy cel $i$ ma interwał $j$.

$$\min \sum_{i \in I} \sum_{j \in J_i} x_{ij} w_i t_{ij}$$

przy ograniczeniach:

$$\sum_{j \in J_i} x_{ij} = 1 \quad \forall i \in I, \qquad \sum_{i \in I} \sum_{j \in J_i} x_{ij} c_{ij} \le B$$

**Przykład.** Dwa cele o wagach 5 i 1, interwały 15 s (koszt 4/min) i 60 s (koszt 1/min), budżet 5/min. Solver daje 15 s ważniejszemu celowi i 60 s drugiemu, zużywając dokładnie 4 + 1 = 5.

Do budżetu wchodzą tylko sprawdzenia okresowe; ponowienia potwierdzające awarię są zdarzeniowe. Porównanie solvera z prostszymi heurystykami: [wnioski z ewaluacji](../optimizer/wnioski_ewaluacji.md).

## Bezpieczeństwo testów

- System wysyła tylko lekkie, publicznie dostępne zapytania, podobne do zwykłej przeglądarki. Nie skanuje i nie wykonuje działań ofensywnych.
- Najkrótszy interwał to 15 s, żeby nie obciążać cudzych stron.
- Ruch testowy i symulowane awarie dotyczą wyłącznie własnego [symulatora](../simulator/README.md). Cele rzeczywiste administrator dodaje świadomie i na własną odpowiedzialność.
- Adresy webhooków, tokeny i hasła są poza repozytorium, w `.env`.

## Znane ograniczenia

- Panel i API nie mają logowania. Do czasu jego dodania nie wystawiaj ich poza zaufaną sieć.
- Optymalizator ocenialiśmy offline, na symulacji. Wnioski dotyczą modelu, a nie całego działającego systemu.
- Migawki i zrzuty nie mają retencji: zostają do usunięcia celu, a pliki zrzutów także po nim.
- Zapory, które blokują port 43, blokują też WHOIS.
