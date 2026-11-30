# Fröling Connect – Home Assistant Integration

Liest **alle** Werte deiner Fröling-Heizungsanlage über den (inoffiziellen)
Fröling-Connect-Cloud-Dienst aus und legt sie als Sensoren in Home Assistant an.

## Warum eine neue Integration?

Es gibt bereits [Layf21/hass-froeling-connect](https://github.com/Layf21/hass-froeling-connect).
Sie funktioniert gut für ältere Kessel (Generation `GEN_3200`), liefert aber
**keine Daten** für Anlagen der neuen Steuerungsgeneration `GEN_NXG`
(z. B. S5, S5 Dual, P5, S4 Turbo neuerer Bauart) – die zugrunde liegende API
ist für diese Generation komplett anders aufgebaut und wurde bisher nirgends
dokumentiert.

Diese Integration wurde gegen ein echtes S5-Dual-Konto reverse-engineered und
unterstützt **beide Generationen**:

- `GEN_3200` (ältere Lambdatronic/Touchtronic-Steuerungen)
- `GEN_NXG` (aktuelle Steuerungsgeneration, u. a. S5 Dual)

Statt einzelne Sensoren fest zu verdrahten, läuft ein generischer,
rekursiver Parser über die komplette API-Antwort jeder Komponente und
erkennt jeden Wert, egal wie tief verschachtelt. Dadurch werden wirklich
**alle** Werte gefunden – auch neue, die Fröling künftig per Firmware-Update
hinzufügt.

## Funktionsumfang

- Automatische Erkennung aller Anlagen (Facilities) im Konto
- Automatische Erkennung aller Komponenten je Anlage (Kessel, Heizkreise,
  Boiler/Brauchwasser, Pufferspeicher, Materiallager, Förderung, ...) als
  eigene Home-Assistant-Geräte
- Für jede Komponente werden alle gefundenen Werte als `sensor` (Zahl, Text,
  Auswahlliste/Enum) oder `binary_sensor` (Ja/Nein-Werte) angelegt
- Automatische Zuordnung von Gerätklasse/Einheit bei bekannten Einheiten
  (°C, %, h, t, kg)
- Re-Login bei abgelaufenem Token, HA-Reauth-Flow bei Passwortänderung

**Schreiben (nur `GEN_3200`).** Numerische Werte, die die API als editierbar
markiert (z. B. die Heizkurve eines Heizkreises), gibt es zusätzlich als
`number`-Entity; der Sensor bleibt bestehen. Grenzen kommen aus `minVal`/`maxVal`
der API. Aktiv sind anfangs nur die beiden Heizkurven-Punkte (Vorlauf bei
-10 °C / +10 °C Außentemperatur), alle anderen Regler sind deaktiviert und
können in HA einzeln aktiviert werden. Die API bestätigt nur, dass die Änderung
gesendet wurde; der nächste Abruf zeigt, was die Steuerung übernommen hat.
Achtung: Die API-Grenzen sind weit (Heizkurve bis 110 °C) – für eine
Fußbodenheizung selbst engere Grenzen einhalten.

Für `GEN_NXG` ist der Schreib-Endpoint (noch) nicht verifiziert; dort bleibt
alles nur lesend. Betriebsart (`select`) wird noch nicht geschrieben.

## Installation

### Über HACS (empfohlen)

1. HACS → drei Punkte oben rechts → *Benutzerdefinierte Repositories*
2. Dieses Repository als Typ *Integration* hinzufügen
3. "Fröling Connect" installieren, Home Assistant neu starten
4. Einstellungen → Geräte & Dienste → Integration hinzufügen → "Fröling Connect"
5. E-Mail und Passwort deines Fröling-Connect-Kontos eingeben (dieselben
   Zugangsdaten wie auf connect-web.froeling.com)

### Manuell

Den Ordner `custom_components/froeling_connect` in das
`custom_components`-Verzeichnis deiner Home-Assistant-Installation kopieren
und Home Assistant neu starten.

## Wie es funktioniert (technischer Hintergrund)

Fröling Connect hat keine offizielle/öffentliche API. Alle Endpunkte wurden
per Netzwerk-Mitschnitt aus `connect-web.froeling.com` ermittelt:

| Zweck | Endpoint |
|---|---|
| Login | `POST /connect/v1.0/resources/login` |
| Anlagenliste (beide Generationen) | `GET /connect/v1.0/resources/service/user/{userId}/facility` |
| Komponentenliste (GEN_3200) | `GET /fcs/v1.0/resources/user/{userId}/facility/{facilityId}/componentList` |
| Parameter setzen (GEN_3200) | `PUT /fcs/v1.0/resources/user/{userId}/facility/{facilityId}/parameter/{parameterId}` mit `{"value": 42}` |
| Komponente (GEN_3200) | `GET /fcs/v1.0/resources/user/{userId}/facility/{facilityId}/component/{componentId}` |
| Komponentenliste (GEN_NXG) | `GET /fcs/v1.0/resources/user/{userId}/nxg/facility/{facilityId}/web/overview` |
| Komponente (GEN_NXG) | `GET /fcs/v1.0/resources/user/{userId}/nxg/facility/{facilityId}/web/component/{componentId}` |
| Anlageninfo inkl. Software-Version (GEN_NXG) | `GET /fcs/v1.0/resources/user/{userId}/nxg/facility/{facilityId}/info` |

### Software-Version der Steuerung (GEN_NXG)

Welche Werte-Typen die API liefert, hängt von der Software-Version der
Kesselsteuerung ab. Die Integration fragt die Version bei jedem Update über
den Info-Endpoint ab (`softwareVersion`, z. B. `v1.2.1`; Fallback:
`version=` im `svgUrl` bzw. `usedTemplateVersion` der Komponenten) und liest
dann die für diese Version bekannten Typen (`NXG_VERSION_PROFILES` in
`const.py`). Die Version erscheint als Firmware-Version an den Geräten und
als Sensor „Software Version" in der Anlageninfo.

| Version | Werte-Typen |
|---|---|
| v1.1.x | `NumberValue`, `IntValue`, `BooleanValue`, `TextValue`, `StringListValue`, `StringValue`, `PointOfTimeValue` |
| v1.2.x | zusätzlich `TimestampValue` (z. B. Startzeitpunkt Zünden), `TimeScheduleValue` (Zeitfenster) |

Unbekannte, neuere Versionen werden wie die neueste bekannte gelesen (mit
Warnung im Log).

Entities werden über den Parameter-`name` identifiziert, nicht mehr über die
UUID der API: Beim Update v1.1.1 → v1.2.1 haben sich viele UUIDs geändert,
was doppelte Entities (`…_2`) erzeugt hat. Beim Start werden bestehende
Entities automatisch auf die neuen IDs migriert und solche Duplikate entfernt
(die ältere Entity mit Verlauf bleibt erhalten).

Es gibt **keine** externe PyPI-Abhängigkeit – die Integration nutzt nur
`aiohttp`, das ohnehin Teil von Home Assistant ist. (Der PyPI-Paketname
`froeling-connect`, den die oben genannte Alternative referenziert, gehört
zu einem unabhängigen, zurückgezogenen Paket und funktioniert nicht als
Abhängigkeit.)

## Diagnose-Tool

`tools/diagnose_froeling.py` ist ein eigenständiges Skript (keine Home-Assistant-
Abhängigkeit), das sich bei Fröling Connect anmeldet und die Rohdaten aller
Anlagen/Komponenten in `diagnostics/` (lokal, per `.gitignore` ausgeschlossen)
speichert. Nützlich, um die Struktur für eine neue/unbekannte Anlagengeneration
zu untersuchen. Passwort wird interaktiv per `getpass` abgefragt, nirgends
gespeichert oder übertragen.

```
python3 tools/diagnose_froeling.py
```
