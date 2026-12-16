# ALDI SÜD TimeControl für Home Assistant

<!-- ha-marketplace:exclude-start -->
[![Validate](https://github.com/chriszero/ha-aldi-sued-timecontrol/actions/workflows/validate.yaml/badge.svg)](https://github.com/chriszero/ha-aldi-sued-timecontrol/actions/workflows/validate.yaml)
[![hassfest](https://github.com/chriszero/ha-aldi-sued-timecontrol/actions/workflows/hassfest.yaml/badge.svg)](https://github.com/chriszero/ha-aldi-sued-timecontrol/actions/workflows/hassfest.yaml)
<!-- ha-marketplace:exclude-end -->

> Nur für Mitarbeitende von ALDI SÜD (aldiGO-App). ALDI Nord nutzt ein anderes System und wird nicht unterstützt.
>
> Inoffizielles Projekt, nicht mit ALDI SÜD verbunden oder von ALDI SÜD unterstützt.

*English: Unofficial Home Assistant integration for ALDI SÜD employees. It logs in to the aldiGO app
with your own credentials and exposes your planned shifts from TimeControl as a calendar and sensors.*

Holt die **verplanten Arbeitszeiten** („Meine Verplanungen“) aus TimeControl in aldiGO
und stellt sie als Kalender und Sensoren in Home Assistant bereit.

| Entität | Inhalt |
|---|---|
| `calendar.aldi_sud_timecontrol_dienstplan` | ein Termin je Schicht (Ort und Pause in der Beschreibung) |
| `sensor.aldi_sud_timecontrol_nachster_dienstbeginn` | Beginn der nächsten Schicht, die noch nicht begonnen hat |
| `sensor.aldi_sud_timecontrol_dienstende` | Ende der laufenden, sonst der nächsten Schicht |
| `sensor.aldi_sud_timecontrol_datenstand` | „Stand“-Zeitpunkt aus TimeControl (Diagnose) |
| `sensor.aldi_sud_timecontrol_letzter_abruf` | wann Home Assistant zuletzt erfolgreich abgerufen hat (Diagnose) |
| `button.aldi_sud_timecontrol_jetzt_aktualisieren` | sofort neu anmelden und den Plan lesen |

Die Entitäts-IDs entstehen aus dem Gerätenamen; bei Installationen vor v0.1.0 können sie noch
`…aldi_timecontrol_…` heißen.

## Kalendertitel

Unter *Konfigurieren* lässt sich der Titel der Termine mit Platzhaltern gestalten.
Standard: `{vorname} {schicht} · {ort}` → z. B. „Erika Frühschicht · Filiale 12“.

| Platzhalter | Inhalt |
|---|---|
| `{vorname}`, `{nachname}`, `{name}` | Name aus dem aldiGO-Login |
| `{schicht}` | Schichtart aus der Farbe in TimeControl (siehe unten) |
| `{ort}` | Filiale |
| `{beginn}`, `{ende}` | Uhrzeiten (HH:MM) |
| `{pause}` | Pausenlänge (H:MM) |

Die Beschreibung jedes Termins enthält „Schicht: …“, „Ort: …“ und „Pause: …“.

Farben laut TimeControl-Hilfe:

| Farbe | `{schicht}` | Bedeutung |
|---|---|---|
| Blau | Frühschicht | |
| Gelb | Mittagsschicht | |
| Grün | Spätschicht | |
| Beige | Sonderzeit | Vertretungszeit, Dienstgang, Berufsschule, innerbetrieblicher Unterricht, Abwesenheiten |
| unbekannt | Arbeit | |

Die Sensoren für den nächsten Dienst haben die Attribute `schicht` und `farbe`, z. B. für Automationen nur bei Frühschicht.

## So funktioniert es

Die Integration meldet sich mit deinen aldiGO-Zugangsdaten so an, wie es der Browser tut:
aldiGO → SAP Cloud Identity (Benutzername, dann Passwort) → SAML-Antwort zurück an aldiGO →
aldiGO-Sitzung → Time-Control-Plugin → TimeControl (`…execute-api.eu-central-1.amazonaws.com/prod/v1`).

TimeControl veröffentlicht neue Pläne etwa um 01:00, 07:00 und 18:00 (siehe Sensor „Datenstand“). Die Integration
meldet sich deshalb nur zu festen Zeiten an und liest den Plan: standardmäßig **07:15 und 18:15**
sowie beim Start von Home Assistant (einstellbar unter *Konfigurieren*). Zeigt TimeControl dann noch
den alten Datenstand oder schlägt der Abruf fehl, wird bis zu 3× im Abstand von 30 Minuten nachgefragt.
Der zuletzt gelesene Plan wird gespeichert, damit Kalender und Sensoren auch nach einem Neustart ohne
Internet weiterlaufen. Manuell aktualisieren: Button „Jetzt aktualisieren“.

- Nach einem fehlgeschlagenen Login wartet die Integration 30 Minuten, damit ein falsches Passwort das Konto nicht sperrt.
- Lehnt aldiGO das Passwort ab, erscheint unter *Einstellungen → Geräte & Dienste* „Erneut authentifizieren“.
- Passwort geändert? *Geräte & Dienste → ALDI SÜD TimeControl → ⋮ → Neu konfigurieren*.
- Fragt aldiGO irgendwann einen zweiten Faktor ab, ist automatischer Login nicht mehr möglich; das wird gemeldet.

## Icon

Das Icon (`custom_components/aldi_timecontrol/brand/`, Quelle `assets/icon.svg`) ist ein eigener Entwurf:
Kalender mit Schichtbalken in den TimeControl-Farben und Uhr. Home Assistant ab 2026.3 zeigt es ohne
Eintrag im brands-Repository an. Die Sensoren für den nächsten Dienst zeigen je nach Schichtart
Sonnenaufgang (Früh), Sonne (Mittag), Mond (Spät) oder Schule (Sonderzeit).

## Installation

<!-- ha-marketplace:exclude-start -->
### Über den Marketplace

[![Im Marketplace öffnen](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=chriszero&repository=ha-aldi-sued-timecontrol&category=integration)

1. Link oben öffnen (oder im Marketplace das Repository `chriszero/ha-aldi-sued-timecontrol` als Integration hinzufügen).
2. „ALDI SÜD TimeControl“ herunterladen und Home Assistant neu starten.

### Manuell

1. `aldi_timecontrol.zip` aus dem neuesten [Release](https://github.com/chriszero/ha-aldi-sued-timecontrol/releases)
   nach `/config/custom_components/aldi_timecontrol/` entpacken.
2. Home Assistant neu starten.
<!-- ha-marketplace:exclude-end -->

### Einrichten

[![Integration hinzufügen](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=aldi_timecontrol)

*Einstellungen → Geräte & Dienste → Integration hinzufügen → „ALDI SÜD TimeControl“*,
aldiGO-E-Mail oder Personalnummer und Passwort eingeben. Benötigt Home Assistant 2026.3 oder neuer.

Die Zugangsdaten werden wie bei jeder Integration in Home Assistant gespeichert und nur an aldiGO
bzw. den ALDI-SÜD-Login (SAP Cloud Identity) gesendet.

## Login außerhalb von Home Assistant testen

`scripts/test_login.py` macht denselben Login und zeigt die Schritte (nur Seitentitel und Feldnamen) und die Schichten:

```bash
python -m venv venv && venv/bin/pip install aiohttp && venv/bin/python scripts/test_login.py
```

## Beispiel: evcc-Abfahrtszeit aus dem Dienstplan

```yaml
alias: evcc Abfahrt aus Dienstplan
triggers:
  - trigger: state
    entity_id: sensor.aldi_sud_timecontrol_nachster_dienstbeginn
    not_to:
      - unknown
      - unavailable
actions:
  - action: evcc_intg.set_vehicle_plan
    data:
      vehicle: db:1            # Fahrzeugname/ID aus evcc
      soc: 80
      startdate: >-
        {{ (as_datetime(trigger.to_state.state) - timedelta(minutes=30)) | as_local }}
mode: restart
```

Hinweis: Die Integration liest nur die eigenen Daten, so wie es auch die aldiGO-Seite tut.
Ob automatisierter Zugriff mit den Nutzungsregeln von ALDI SÜD vereinbar ist, liegt in deiner Verantwortung.

<!-- ha-marketplace:exclude-start -->
## Entwicklung

```bash
pip install pytest && pytest -q
```

Ein Release wird über einen GitHub-Release mit Tag `vX.Y.Z` erstellt; die Version in
`manifest.json` muss dazu passen. Der Workflow hängt `aldi_timecontrol.zip` an.

## Lizenz

MIT
<!-- ha-marketplace:exclude-end -->
