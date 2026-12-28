# Stan celu i alerty

Alert wskazuje backend, a worker wysyła go na każdy kanał z ustawionym webhookiem: Slack (`SLACK_WEBHOOK_URL`) i Discord (`DISCORD_WEBHOOK_URL`), zgodnie z `checker/alerts.py`. Błąd jednego kanału nie blokuje drugiego.

## Awaria i powrót (F2, F6)

Przejścia stanu celu po wyniku sprawdzenia według `next_state` i `apply_result` w `backend/app/services/target_state.py` (tabela „Potwierdzanie awarii” w [api.md](../api.md)).

```mermaid
stateDiagram-v2
    [*] --> unknown
    unknown --> up : sukces, brak alertu
    unknown --> down : porażka potwierdzona, alert down, otwarcie Incident
    up --> up : sukces, brak alertu
    up --> down : porażka potwierdzona, alert down, otwarcie Incident
    down --> up : sukces, alert up z downtime_seconds, zamknięcie Incident
    down --> down : porażka potwierdzona, brak alertu

    note right of down
        Porażka niepotwierdzona (confirmed = false)
        trafia tylko do historii i nie zmienia stanu.
        Stan zmienia tylko najnowszy wynik celu.
    end note
```

## Alerty z kontroli okresowych (F3–F6)

Według `build_snapshot_alert` w `backend/app/services/snapshots.py` ([api.md](../api.md), „Alerty z kontroli okresowych”). Zmiany certyfikatu, nagłówków, treści i zrzutu są tylko w panelu, bez alertu.

```mermaid
flowchart TD
    migawka["Nowa migawka<br>POST /worker/snapshots"]
    ok{"ok?"}
    rodzaj{"Rodzaj"}
    zmiana{"changed?<br>(hash ≠ ostatnia udana)"}
    okno{"not_after w oknie<br>cert_warning_days?"}
    pierwszy{"Pierwszy raz dla tej pary<br>serial + not_after?"}
    alertZmiana["alert change<br>🟠 Zmiana DNS / WHOIS"]
    alertCert["alert cert_expiring<br>⚠️ wygasa / ⛔ wygasł"]
    panel["Bez alertu<br>zmiana widoczna w panelu"]
    brak["Bez alertu"]

    migawka --> ok
    ok -- "nie" --> brak
    ok -- "tak" --> rodzaj
    rodzaj -- "dns, whois" --> zmiana
    zmiana -- "tak" --> alertZmiana
    zmiana -- "nie" --> brak
    rodzaj -- "ssl" --> okno
    okno -- "tak" --> pierwszy
    okno -- "nie" --> panel
    pierwszy -- "tak" --> alertCert
    pierwszy -- "nie" --> panel
    rodzaj -- "headers, content,<br>screenshot" --> panel
```
