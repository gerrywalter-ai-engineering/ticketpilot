---
id: kb-sso-01
title: Single Sign-On (SSO) einrichten
category: sso_security
updated: 2026-10-12
plans: [business, enterprise]
---
Single Sign-On (SAML 2.0 und OpenID Connect) ist im **Business- und Enterprise-Plan** enthalten. Im Free- und Team-Plan ist SSO nicht verfügbar. Ein Upgrade auf Business ist jederzeit möglich (siehe „Plan wechseln“).

## Voraussetzungen
- Business- oder Enterprise-Plan
- Admin-Rechte im Workspace
- eine verifizierte Firmen-Domain (siehe „Domain verifizieren“)

## Einrichtung
Einstellungen → Sicherheit → Single Sign-On → Anbieter wählen. Tragen Sie die Metadaten-URL Ihres Identitätsanbieters ein und laden Sie das Flowboard-Zertifikat dort hoch.

## Testen
Aktivieren Sie zuerst „Testmodus“. Admins können sich dann weiterhin mit Passwort anmelden, falls die Konfiguration fehlerhaft ist.

---
id: kb-sso-02
title: SSO mit Microsoft Entra ID (Azure AD)
category: sso_security
updated: 2026-10-12
plans: [business, enterprise]
---
Voraussetzung ist der Business- oder Enterprise-Plan.

## In Entra ID
Unternehmensanwendungen → Neue Anwendung → „Flowboard“ aus der Galerie. Unter „Einmaliges Anmelden“ SAML wählen und die Antwort-URL `https://app.flowboard.example/sso/saml/acs` eintragen.

## In Flowboard
Einstellungen → Sicherheit → Single Sign-On → Microsoft Entra ID. Die Verbundmetadaten-URL aus Entra ID einfügen.

## Benutzer zuweisen
Nur in Entra ID zugewiesene Benutzer können sich anmelden.

---
id: kb-sso-03
title: SSO mit Google Workspace und Okta
category: sso_security
updated: 2026-09-02
plans: [business, enterprise]
---
Voraussetzung ist der Business- oder Enterprise-Plan.

## Google Workspace
Admin-Konsole → Apps → Web- und mobile Apps → SAML-App hinzufügen → Flowboard. Danach Metadaten in Flowboard hinterlegen.

## Okta
Flowboard ist im Okta Integration Network verfügbar. Nach dem Hinzufügen unterstützt Okta auch die automatische Benutzerverwaltung (SCIM, nur Enterprise).

---
id: kb-sso-04
title: Domain verifizieren
category: sso_security
updated: 2026-05-25
plans: [business, enterprise]
---
Die Domain-Verifizierung ist Teil der SSO-Einrichtung und im Business- und Enterprise-Plan verfügbar.

## TXT-Eintrag
Einstellungen → Sicherheit → Domains → Domain hinzufügen. Legen Sie den angezeigten TXT-Eintrag im DNS Ihrer Domain an. Die Prüfung dauert bis zu 24 Stunden.

## Wirkung
Neue Konten mit dieser Domain werden automatisch Ihrem Workspace zugeordnet.

---
id: kb-sec-01
title: Audit-Log
category: sso_security
updated: 2026-07-19
plans: [business, enterprise]
---
## Was protokolliert wird
Anmeldungen, Änderungen an Mitgliedern und Rollen, Exporte, gelöschte Projekte und Änderungen an Sicherheitseinstellungen.

## Zugriff
Einstellungen → Sicherheit → Audit-Log, nur für Admins im Business- und Enterprise-Plan. Aufbewahrung 12 Monate, Export als CSV.

---
id: kb-sec-02
title: Datenschutz und Speicherort der Daten
category: sso_security
updated: 2026-06-01
---
## Speicherort
Alle Daten werden in Rechenzentren in Frankfurt am Main gespeichert. Backups liegen verschlüsselt in einem zweiten Rechenzentrum in der EU.

## Verschlüsselung
Übertragung per TLS 1.2 oder höher, gespeicherte Daten mit AES-256.

## Auftragsverarbeitung
Ein Auftragsverarbeitungsvertrag (AVV) nach Art. 28 DSGVO steht allen zahlenden Kunden unter Einstellungen → Rechtliches zum Download bereit.

---
id: kb-sec-03
title: Verdächtige Aktivität melden
category: sso_security
updated: 2026-08-08
---
## Sofortmaßnahmen
Ändern Sie Ihr Passwort, aktivieren Sie 2FA und melden Sie unter Profil → Sicherheit → „Alle Sitzungen beenden“ alle Geräte ab.

## Melden
Schreiben Sie an security@flowboard.example. Teilen Sie niemals Passwörter oder Wiederherstellungscodes mit dem Support. Flowboard fragt nie danach.
