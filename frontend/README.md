# Panel Uptime (F7)

Interfejs webowy dla analityka: mapa stanu celów, historia sprawdzeń z wykresem czasu odpowiedzi, oś czasu awarii, kontrole okresowe (certyfikaty, nagłówki, treść, DNS, WHOIS, zrzuty ekranu), ustawienia z optymalizatorem i zarządzanie celami. React, TypeScript i Vite. W obrazie Dockera pliki serwuje nginx, a ruch `/api` przekazuje do backendu.

## Uruchomienie

Wymaga Node.js 24.

```bash
npm ci
npm run dev        # dane przykładowe, bez backendu
npm run dev:api    # prawdziwe API, domyślnie http://localhost:8000
```

Panel działa pod `http://localhost:5173`. Inny adres API ustawisz zmienną `VITE_API_TARGET`.

Sprawdzenie przed commitem:

```bash
npm run typecheck
npm test
npm run build
```

## Obraz

```bash
docker build -t uptime-frontend .
docker run -p 8080:80 -e BACKEND_URL=http://host.docker.internal:8000 uptime-frontend
```

`BACKEND_URL` to adres backendu widziany z kontenera, domyślnie `http://backend:8000`.

## Układ kodu

| Miejsce | Zawartość |
|---------|-----------|
| `src/api/` | typy z `docs/api.md`, klient HTTP, dane przykładowe (`mock.ts`, migawki w `mockSnapshots.ts`), hooki odświeżania |
| `src/lib/` | formatowanie po polsku, kolejność mapy, walidacja formularzy celu i ustawień, obliczenia wykresu i osi czasu (`chart.ts`), migawki i reguły kontroli (`snapshots.ts`) |
| `src/components/` | układ strony, pasek sprawdzeń, wykres, oś czasu, formularz i panel celu, kontrole okresowe, galeria zrzutów, kafelki certyfikatów i zmian |
| `src/pages/` | widoki Stan, Awarie, Cele, szczegóły celu i Ustawienia |

Wszystkie wywołania API są w `src/api/http.ts`. Gdy backend nie ma jeszcze danego endpointu (FastAPI odpowiada 404 `Not Found`), klient zwraca `null`, a panel pokazuje informację zamiast błędu. Tak działa to dla awarii i uptime oraz dla migawek, zmian, certyfikatów, ustawień i optymalizatora, więc nowy panel można wdrożyć przed backendem.

## Kontrole okresowe

Dane z `GET /targets/{id}/snapshots`, `GET /changes` i `GET /certificates` (`docs/api.md`, „Kontrole okresowe i migawki”), odświeżane co minutę.

- **Stan:** pod mapą kafelki „Najbliżej wygasające certyfikaty” (kolor według `cert_warning_days` z ustawień) i „Ostatnie zmiany” wszystkich celów. Każdy wpis prowadzi do szczegółów celu z otwartą zakładką danego rodzaju (`/cele/{id}?kontrola=dns#kontrole`).
- **Szczegóły celu:** zakładka na każdy włączony rodzaj. Na górze ostatni udany stan (certyfikat, tabela nagłówków z brakującymi na czerwono, fragment treści, rekordy DNS, dane WHOIS), niżej historia migawek z filtrem „Tylko zmiany”. Zmiana rozwija się do różnic: dla treści unified diff z backendu, dla pozostałych tabela pole, przed, po.
- **Zrzuty ekranu:** galeria miniatur, wybrany zrzut porównany z poprzednim udanym, obok siebie albo jako obraz różnicy z `diff_url`. Obrazy idą z `GET /screenshots/{id}.webp` przez proxy `/api`.
- **Formularz celu:** wybór kontroli z tymi samymi regułami co backend (SSL tylko HTTPS, nagłówki, treść i zrzuty tylko HTTP(S), DNS i WHOIS tylko dla nazwy domeny). Bez ręcznego wyboru lista idzie za domyślną dla protokołu. Przy zmianie protokołu lub adresu PATCH wysyła pełną listę `checks`, żeby backend nie odrzucił starej (422).

## Ustawienia

Widok `/ustawienia`: budżet sprawdzeń na minutę, automatyczny optymalizator, interwały kontroli okresowych (w minutach, API przyjmuje sekundy), próg zmiany zrzutu i okno ostrzeżenia o certyfikacie. `PATCH /settings` wysyła tylko zmienione pola, a błędy 422 trafiają do pól.

Optymalizator: „Policz podgląd” to `POST /optimizer/run` z `apply: false`, a „Zastosuj interwały” to `apply: true` (backend liczy jeszcze raz i zapisuje). Tabela pokazuje interwał przed i po, a 409 (za mały budżet) komunikat backendu. Bez uruchomienia widok pokazuje ostatni wynik z `GET /optimizer/last`.

## Mapa celów

Pole kafelka rośnie z wagą celu, a cele z awarią zawsze są pierwsze i mają pełny kolor. Pasek na kafelku to ostatnie sprawdzenia, od najstarszego. Wysokość słupka to czas odpowiedzi, a czerwony słupek to porażka.

## Wykres czasu odpowiedzi

W szczegółach celu, okres 24 godziny albo 7 dni, dane z `GET /targets/{id}/results` z parametrem `since`. Okres jest podzielony na przedziały (15 minut dla doby, godzina dla tygodnia). Linia to mediana czasu odpowiedzi udanych sprawdzeń w przedziale, pasmo to zakres od najkrótszego do najdłuższego, a czerwone znaczniki pod wykresem to przedziały z nieudanymi sprawdzeniami. Dokładne liczby pokazuje podpowiedź po najechaniu, a z klawiatury strzałki w lewo i w prawo.

- Oś sięga najwyżej 2,5 raza ponad najwyższą medianę, żeby pojedynczy skok nie spłaszczył linii. Gdy coś jest ucięte, opis pod wykresem podaje najdłuższy czas.
- API zwraca najwyżej 1000 wyników, więc panel pobiera kolejne strony (`skip`), do 45 stron. Tydzień celu sprawdzanego co 15 s to ok. 40 tys. wyników. Wykres doby odświeża się co minutę, tygodnia co 5 minut.
- Wykres jest rysowany w SVG bez dodatkowej biblioteki (`src/components/ResponseChart.tsx`).

## Oś czasu awarii

W widoku Awarie, dane z `GET /incidents`. Każdy cel ma własny tor, odcinek trwa od początku do końca awarii, a trwająca sięga do prawej krawędzi („teraz”) i ma jasną krawędź. Tory są ułożone od najdłuższego łącznego czasu awarii. Filtry: cel, okres (24 godziny, 7 dni, 30 dni) i „Tylko trwające”. Lista pod osią pokazuje te same awarie.

Okres wybiera panel, a nie parametr `since`: `since` pomija awarie, które zaczęły się przed okresem, a jeszcze w nim trwały. Panel pobiera do 1000 najnowszych awarii.
