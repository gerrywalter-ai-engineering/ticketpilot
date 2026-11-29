---
id: kb-trouble-01
title: Board lädt nicht oder bleibt weiß
category: troubleshooting
updated: 2026-11-03
---
## Schnelle Schritte
1. Seite neu laden (Strg+F5 bzw. Cmd+Shift+R).
2. Browser-Erweiterungen testweise deaktivieren, vor allem Werbeblocker.
3. In einem privaten Fenster öffnen.
4. Statusseite status.flowboard.example prüfen.

## Unterstützte Browser
Aktuelle Versionen von Chrome, Edge, Firefox und Safari.

## Weiterhin Probleme
Schreiben Sie dem Support: Board-Name, Browser und Version, Uhrzeit des Fehlers und wenn möglich einen Screenshot der Browser-Konsole (F12). Wir leiten das an unser Technik-Team weiter.

---
id: kb-trouble-02
title: Benachrichtigungs-E-Mails kommen nicht an
category: troubleshooting
updated: 2026-06-11
---
## Prüfen
- Spam-Ordner und Filterregeln
- Profil → Benachrichtigungen: Ist E-Mail aktiviert?
- Absender no-reply@flowboard.example auf die Liste sicherer Absender setzen

## Firmen-Mailserver
Manche Firmen-Filter blockieren automatische E-Mails. Ihre IT kann die Domain flowboard.example freigeben.

---
id: kb-trouble-03
title: Synchronisation der mobilen App hängt
category: troubleshooting
updated: 2026-04-11
---
## Lösung
App vollständig schließen und neu öffnen. Hilft das nicht: abmelden, App-Cache leeren (Android: Einstellungen → Apps → Flowboard → Speicher) und neu anmelden.

## Offline-Änderungen
Änderungen ohne Verbindung werden beim nächsten Online-Gang übertragen. Bei Konflikten gewinnt die zuletzt gespeicherte Version, die ältere bleibt im Verlauf der Karte sichtbar.

---
id: kb-trouble-04
title: Import schlägt fehl
category: troubleshooting
updated: 2026-07-22
---
## Häufige Ursachen
- Datei größer als 5.000 Aufgaben
- CSV nicht in UTF-8 gespeichert (Umlaute werden falsch dargestellt)
- Pflichtspalte „Titel“ fehlt oder ist leer

## Lösung
Datei aufteilen, als „CSV UTF-8“ speichern und erneut importieren.

---
id: kb-trouble-05
title: Langsame Ladezeiten
category: troubleshooting
updated: 2026-05-14
---
## Große Boards
Boards mit mehr als 2.000 Karten laden langsamer. Archivieren Sie erledigte Karten oder teilen Sie das Board auf.

## Netzwerk
Firmen-Proxies und VPNs können bremsen. Testen Sie testweise ohne VPN.

---
id: kb-trouble-06
title: Zeit-Timer läuft weiter oder stoppt nicht
category: troubleshooting
updated: 2026-07-01
plans: [team, business, enterprise]
---
## Timer auf anderem Gerät
Timer laufen geräteübergreifend. Stoppen Sie den Timer dort, wo er gestartet wurde, oder unter Zeit → Laufende Timer.

## Vergessener Timer
Läuft ein Timer länger als 12 Stunden, stoppt Flowboard ihn automatisch und markiert den Eintrag zur Prüfung.

---
id: kb-trouble-07
title: Fehlermeldung „Keine Berechtigung“
category: troubleshooting
updated: 2026-08-14
---
## Ursachen
- Sie sind Gast und das Projekt wurde nicht für Sie freigegeben.
- Das Projekt ist privat (Business-Plan) und Sie sind kein Projektmitglied.
- Ihre Rolle wurde geändert.

## Lösung
Wenden Sie sich an einen Admin Ihres Workspaces. Der Support kann keine Rechte in Ihrem Workspace vergeben.

---
id: kb-trouble-08
title: Anhänge lassen sich nicht hochladen
category: troubleshooting
updated: 2026-03-22
---
## Grenzen
Maximal 250 MB pro Datei. Gesamtspeicher: Free 1 GB, Team 100 GB, Business 1 TB pro Workspace.

## Blockierte Dateitypen
Ausführbare Dateien (.exe, .bat, .cmd, .msi) werden aus Sicherheitsgründen abgelehnt.
