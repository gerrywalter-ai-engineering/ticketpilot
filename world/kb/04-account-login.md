---
id: kb-login-01
title: Passwort vergessen oder zurücksetzen
category: login_access
updated: 2026-09-15
---
## Link anfordern
Auf der Anmeldeseite „Passwort vergessen?" wählen und die E-Mail-Adresse des Kontos eingeben. Sie erhalten einen Link zum Zurücksetzen.

## Der Link kommt nicht an
- Prüfen Sie den Spam- bzw. Junk-Ordner.
- Der Absender ist no-reply@flowboard.example. Fügen Sie ihn zu den sicheren Absendern hinzu.
- Fordern Sie den Link nach 5 Minuten erneut an. Ältere Links werden dabei ungültig.
- Prüfen Sie, ob Sie die richtige Adresse verwenden (z. B. Firmen- statt privater Adresse).

## Gültigkeit
Der Link ist 60 Minuten gültig und kann nur einmal verwendet werden.

## SSO-Workspaces
Ist für Ihren Workspace Single Sign-On aktiv, setzen Sie das Passwort bei Ihrem Identitätsanbieter (z. B. Microsoft Entra ID) zurück, nicht in Flowboard.

---
id: kb-login-02
title: E-Mail-Adresse des Kontos ändern
category: account_change
updated: 2026-05-12
---
## Ändern
Profil → Konto → E-Mail-Adresse. Bestätigen Sie die neue Adresse über den Link, der an sie gesendet wird. Bis zur Bestätigung bleibt die alte Adresse aktiv.

## Kein Zugriff mehr auf die alte Adresse
Wenden Sie sich an den Support. Aus Sicherheitsgründen benötigen wir die Bestätigung eines Workspace-Admins.

---
id: kb-login-03
title: Zwei-Faktor-Authentifizierung (2FA)
category: login_access
updated: 2026-07-07
---
## Aktivieren
Profil → Sicherheit → Zwei-Faktor-Authentifizierung. Unterstützt werden Authenticator-Apps (TOTP) und Sicherheitsschlüssel (WebAuthn).

## Wiederherstellungscodes
Bei der Einrichtung erhalten Sie 10 Wiederherstellungscodes. Bewahren Sie sie sicher auf. Jeder Code funktioniert einmal.

## Gerät verloren
Melden Sie sich mit einem Wiederherstellungscode an. Ohne Codes kann ein Workspace-Admin die 2FA für Ihr Konto zurücksetzen.

## 2FA erzwingen
Im Business-Plan können Admins 2FA für alle Mitglieder verpflichtend machen.

---
id: kb-login-04
title: Konto gesperrt nach zu vielen Anmeldeversuchen
category: login_access
updated: 2026-04-22
---
## Was passiert
Nach 10 fehlgeschlagenen Anmeldeversuchen in 15 Minuten wird das Konto für 30 Minuten gesperrt.

## Was Sie tun können
Warten Sie 30 Minuten oder setzen Sie das Passwort zurück. Das Zurücksetzen hebt die Sperre sofort auf.

---
id: kb-login-05
title: Mitglied entfernen oder Rolle ändern
category: account_change
updated: 2026-08-14
---
## Entfernen
Einstellungen → Mitglieder → „…" neben dem Mitglied → Entfernen. Aufgaben bleiben erhalten und werden als „ohne Zuständigkeit" markiert.

## Platz freigeben
Der Platz wird zum nächsten Abrechnungszeitraum frei. Für den laufenden Zeitraum gibt es keine anteilige Gutschrift.

## Rolle ändern
Im selben Menü „Rolle ändern" (Admin, Mitglied). Es muss immer mindestens ein Admin im Workspace bleiben.

---
id: kb-login-06
title: Workspace-Inhaberschaft übertragen
category: account_change
updated: 2026-06-06
---
## Übertragen
Nur der aktuelle Inhaber kann übertragen: Einstellungen → Workspace → Inhaber übertragen. Die neue Person muss Admin sein.

## Inhaber nicht erreichbar
Ist der Inhaber ausgeschieden, wenden Sie sich an den Support. Wir benötigen einen Nachweis der Firma (z. B. Schreiben auf Firmenbriefpapier) und prüfen jeden Fall manuell.

---
id: kb-login-07
title: Konto oder Workspace löschen
category: account_change
updated: 2026-09-30
---
## Workspace löschen
Einstellungen → Workspace → Workspace löschen. Nur der Inhaber kann löschen. Ein laufendes Abo muss vorher gekündigt sein.

## Fristen
Nach dem Löschen sind die Daten 30 Tage wiederherstellbar und werden danach endgültig entfernt.

## Eigenes Konto löschen
Profil → Konto → Konto löschen. Sind Sie einziger Admin eines Workspaces, müssen Sie zuerst einen weiteren Admin bestimmen.

---
id: kb-login-08
title: Anmeldung über Google oder Microsoft
category: login_access
updated: 2026-03-30
---
## Social Login
Auf der Anmeldeseite „Mit Google anmelden" oder „Mit Microsoft anmelden". Die E-Mail-Adresse muss zur Flowboard-Kontoadresse passen.

## Unterschied zu SSO
Social Login ist für alle Pläne verfügbar und betrifft nur einzelne Personen. Unternehmensweites Single Sign-On mit zentraler Verwaltung gibt es ab dem Business-Plan (siehe „Single Sign-On einrichten").
