---
id: kb-time-01
title: Zeiterfassung starten und stoppen
category: time_tracking
updated: 2026-07-01
plans: [team, business, enterprise]
---
## Timer
In jeder Karte „Zeit starten“. Es läuft immer nur ein Timer pro Person. Ein neuer Timer stoppt den vorherigen automatisch.

## Verfügbarkeit
Zeiterfassung ist ab dem Team-Plan enthalten. Im Free-Plan ist sie nicht verfügbar.

---
id: kb-time-02
title: Zeiten nachträglich erfassen und korrigieren
category: time_tracking
updated: 2026-07-01
plans: [team, business, enterprise]
---
## Manuell erfassen
Karte → Zeit → „+ Eintrag“ mit Datum, Dauer und Notiz.

## Korrigieren
Eigene Einträge lassen sich 30 Tage lang bearbeiten. Admins können alle Einträge jederzeit ändern.

---
id: kb-time-03
title: Zeitberichte und Export
category: time_tracking
updated: 2026-09-12
plans: [team, business, enterprise]
---
## Bericht erstellen
Berichte → Zeit. Gruppieren nach Projekt, Person oder Label, Zeitraum frei wählbar.

## Export
CSV und XLSX. Im Business-Plan zusätzlich automatischer monatlicher Versand per E-Mail.

---
id: kb-time-04
title: Fakturierbare Zeiten und Stundensätze
category: time_tracking
updated: 2026-09-12
plans: [business, enterprise]
---
## Stundensätze
Im Business-Plan können Sie pro Projekt oder Person Stundensätze hinterlegen und Einträge als fakturierbar markieren.

## Bericht
Der Zeitbericht zeigt dann Beträge je Projekt. Flowboard erstellt selbst keine Kundenrechnungen, der Export lässt sich aber in Buchhaltungssoftware übernehmen.

---
id: kb-time-05
title: Zeiterfassung im Kalender anzeigen
category: time_tracking
updated: 2026-05-05
plans: [team, business, enterprise]
---
## Kalenderansicht
Zeit → Kalender zeigt Ihre Einträge pro Woche. Einträge per Drag & Drop verschieben oder verlängern.

---
id: kb-int-01
title: Überblick über Integrationen
category: integrations
updated: 2026-08-20
plans: [team, business, enterprise]
---
Integrationen sind ab dem Team-Plan enthalten. Verfügbar sind Slack, Microsoft Teams, Google Drive, GitHub, GitLab, Google Kalender, Outlook-Kalender und Zapier.

## Einrichten
Einstellungen → Integrationen → gewünschten Dienst wählen → „Verbinden“. Nur Admins können Integrationen für den Workspace einrichten.

---
id: kb-int-02
title: Slack verbinden
category: integrations
updated: 2026-08-20
plans: [team, business, enterprise]
---
## Verbinden
Einstellungen → Integrationen → Slack → „Verbinden“ und den Zugriff in Slack bestätigen.

## Benachrichtigungen pro Projekt
Im Projekt → Einstellungen → Slack einen Kanal wählen. Neue Karten, Kommentare und erledigte Aufgaben werden dort gepostet.

## Probleme
Kommen keine Nachrichten an, die Integration trennen und neu verbinden. Prüfen Sie, ob die Flowboard-App im Kanal hinzugefügt ist (`/invite @Flowboard`).

---
id: kb-int-03
title: Microsoft Teams verbinden
category: integrations
updated: 2026-06-18
plans: [team, business, enterprise]
---
## Verbinden
Einstellungen → Integrationen → Microsoft Teams. Ein Teams-Administrator muss die Flowboard-App im Tenant freigeben.

## Funktionen
Benachrichtigungen in Kanälen und Boards als Registerkarte in Teams.

---
id: kb-int-04
title: GitHub und GitLab verknüpfen
category: integrations
updated: 2026-07-30
plans: [team, business, enterprise]
---
## Verknüpfen
Einstellungen → Integrationen → GitHub bzw. GitLab, Repositories auswählen.

## Automatik
Erwähnt ein Commit oder Pull Request die Kartennummer (z. B. `FB-123`), erscheint er in der Karte. Ein gemergter Pull Request mit „fixes FB-123“ verschiebt die Karte nach „Erledigt“.

---
id: kb-int-05
title: Kalender synchronisieren
category: integrations
updated: 2026-04-14
plans: [team, business, enterprise]
---
## Google und Outlook
Fälligkeiten erscheinen als Termine im verbundenen Kalender. Die Synchronisation läuft in eine Richtung (Flowboard → Kalender) alle 15 Minuten.

---
id: kb-int-06
title: Zapier und Webhooks
category: integrations
updated: 2026-10-01
plans: [team, business, enterprise]
---
## Zapier
Auslöser: neue Karte, Karte verschoben, Karte erledigt. Aktionen: Karte anlegen, Kommentar hinzufügen.

## Webhooks
Im Business-Plan können Admins eigene Webhooks einrichten (Einstellungen → Entwickler). Die Signatur jedes Aufrufs steht im Header `X-Flowboard-Signature`.

---
id: kb-int-07
title: REST-API und Zugriffstoken
category: integrations
updated: 2026-10-01
plans: [business, enterprise]
---
## Zugriff
Die REST-API ist ab dem Business-Plan verfügbar. Persönliche Zugriffstoken unter Profil → Entwickler.

## Limits
600 Anfragen pro Minute und Workspace. Bei Überschreitung antwortet die API mit HTTP 429.

---
id: kb-int-08
title: Google Drive Dateien anhängen
category: integrations
updated: 2026-03-09
plans: [team, business, enterprise]
---
## Anhängen
In der Karte „Anhang“ → Google Drive. Die Datei wird verlinkt, nicht kopiert. Zugriffsrechte richten sich nach Google Drive.
