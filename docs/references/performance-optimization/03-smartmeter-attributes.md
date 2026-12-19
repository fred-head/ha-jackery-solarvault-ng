# Phase 3 – Smartmeter-Attribute

## Ausgangspunkt und Umfang

Die Baseline ist der beim Start vorgefundene HEAD von
`feature/performance-optimization`, `4efd292d731dd5d432ee380cf7d7ecc4d65da57d`.
Der Worktree war sauber. Der Stand enthält die abgeschlossenen Phasen 1 und 2.
Vor der Änderung erzeugte ein isolierter Type-102-Wechsel von `aPhasePw`
nach dem Aufwärmen 19 `state_changed`-Ereignisse an den echten MQTT-Smartmeter-Sensoren.
18 davon änderten ausschließlich `import_l1_w`.

Die neue Option **MQTT-SmartMeter-Attribute reduzieren**
(`reduce_smartmeter_attributes`) gilt pro SolarVault-Config-Entry und ist
standardmäßig aus. Fehlt der Schlüssel oder ist er `false`, enthalten alle
19 Sensoren weiterhin die zehn bisherigen Meterattribute. Die Reduktion
greift im bestehenden MQTT-Dreiphasenpfad `cts` mit `devType=3`, einschließlich
Shelly Pro 3EM (Subtyp 2) und HTO907A (Subtyp 5). Die 19 Entity-Definitionen
umfassen acht Leistungs- und acht Energiesensoren, Kommunikationsmodus,
Kommunikationsstatus und IP-Adresse.

Die Einstellung wird unter **Einstellungen → Geräte & Dienste → Jackery →
Konfigurieren** gespeichert. HA lädt den Eintrag neu. Die alten State-Attribute
verschwinden beim Entladen der Plattform. Sobald der Meter wieder Daten liefert,
gilt der gewählte Umfang. Ausschalten und Speichern stellt nach dem Reload
und neuen Meterberichten den bisherigen Attributumfang wieder her. Der
HA-Registry-Test prüft beide Richtungen und einen zweiten aktiven
Config Entry mit eigener Einstellung.

Die Änderung betrifft den vorhandenen Attributpfad. IDs, Device-Zuordnung,
Identitäts- und Metadatenattribute (einschließlich `comm_state`), Sensorwerte,
Einheiten, State Classes, Verfügbarkeit, Quellenpriorität und Energiefluss
behalten ihr Verhalten. HTTP-Entities, einfache CTs, Collectors, Plugs und
Akkus behalten ihre eigenen Attributpfade. Die Zahl und Reihenfolge der
Entity-Callbacks und der HA-State-Writes bleiben erhalten.

## Attributzuordnung und Templates

In Tests kommen die Protokollfelder als Payloads oder Observer-Eingaben vor.
Die Suche nach den veröffentlichten Attributnamen in Tests, Handbüchern
und YAML-Beispielen der Baseline ergab keine Template-Abhängigkeit.
Nutzereigene Templates und Automatisierungen können sich darauf stützen.

Im bisherigen Modus funktioniert die Beispielspalte mit jedem der 19
vorhandenen MQTT-Sensoren des Zählers. Hier steht `ip` für dessen tatsächliche
IP-Sensor-Entity-ID. Die beispielhaften Entity-IDs in der letzten Spalte sind
durch die eigenen HA-IDs zu ersetzen.

| Attribut | MQTT-Rohfeld | Bisheriges Beispiel | Entity und Beispiel im reduzierten Modus |
| --- | --- | --- | --- |
| `import_l1_w` | `aPhasePw` | `state_attr(ip, 'import_l1_w')` | L1-Bezugsleistung · `state_attr('sensor.meter_l1_import_power', 'import_l1_w')` |
| `import_l2_w` | `bPhasePw` | `state_attr(ip, 'import_l2_w')` | L2-Bezugsleistung · `state_attr('sensor.meter_l2_import_power', 'import_l2_w')` |
| `import_l3_w` | `cPhasePw` | `state_attr(ip, 'import_l3_w')` | L3-Bezugsleistung · `state_attr('sensor.meter_l3_import_power', 'import_l3_w')` |
| `import_total_w` | `tPhasePw` | `state_attr(ip, 'import_total_w')` | Gesamtbezugsleistung · `state_attr('sensor.meter_total_grid_import_power', 'import_total_w')` |
| `export_l1_w` | `anPhasePw` | `state_attr(ip, 'export_l1_w')` | L1-Einspeiseleistung · `state_attr('sensor.meter_l1_export_power', 'export_l1_w')` |
| `export_l2_w` | `bnPhasePw` | `state_attr(ip, 'export_l2_w')` | L2-Einspeiseleistung · `state_attr('sensor.meter_l2_export_power', 'export_l2_w')` |
| `export_l3_w` | `cnPhasePw` | `state_attr(ip, 'export_l3_w')` | L3-Einspeiseleistung · `state_attr('sensor.meter_l3_export_power', 'export_l3_w')` |
| `export_total_w` | `tnPhasePw` | `state_attr(ip, 'export_total_w')` | Gesamteinspeiseleistung · `state_attr('sensor.meter_total_grid_export_power', 'export_total_w')` |
| `sche_phase` | `schePhase` | `state_attr(ip, 'sche_phase')` | SmartMeter-Kommunikationsmodus · `state_attr('sensor.meter_communication_mode', 'sche_phase')` |
| `fun_form` | `funForm` | `state_attr(ip, 'fun_form')` | SmartMeter-Kommunikationsmodus · `state_attr('sensor.meter_communication_mode', 'fun_form')` |

Die Werte bleiben im Coordinator-Cache. Jedes veröffentlichte Leistungsattribut
liest weiterhin das gleich geschriebene Rohfeld aus dem Cache. Die sechs
Phasensensoren und die beiden Gesamtsensoren greifen jeweils direkt auf
dasselbe Feld zu und wandeln numerische Eingaben intern in `float` (Watt)
um. HA liefert den State als String und kann ihn für die Anzeige formatieren.
Beispielsweise bleibt das Rohattribut bei MQTT `"25"` ein String und bei
`25` eine Ganzzahl. Für eine Berechnung mit dem HA-Messwert eignet sich
`states('sensor.meter_l1_import_power') | float(none)`. Ein Template, das
den Protokollwert oder seinen Typ braucht, verwendet die entsprechende
`state_attr`-Abfrage aus der Tabelle.

Keiner dieser acht Sensoren verwendet einen Alias oder einen rechnerischen
Fallback für sein natives Feld. Der separate Energiefluss kann für
`tPhasePw` und `tnPhasePw` die anders geschriebenen Gesamtfelder vorziehen
oder die jeweils verfügbaren Phasenwerte aufsummieren. Auch beim Summieren
kann er anders geschriebene Phasenfelder heranziehen. Die Gesamtleistung
eines MQTT-Sensors kann damit vom berechneten Grid-Wert abweichen. Für
HTO907A sind die Totalfelder als Richtungen des saldierten Netzbezugs
dokumentiert. Gegenläufige Phasen können daher bei einer Summe je Richtung
und bei der gemeldeten Gesamtleistung verschiedene Werte ergeben.
[Protokollreferenz, §7.6.7.2](https://github.com/fred-head/solarvault-re-ng/blob/b52a367056cf615a82a555be95f2de80c20244e6/docs/SolarVault%20Reverse%20Engineering.md)

`schePhase` beschreibt laut Protokollreferenz das Phasenschema
(`4` ist für Dual-Circuit dokumentiert). Für `funForm` sind das
Konfigurationsfeld und beobachtete Integer-Werte belegt. Die Wertetabelle
ist offen. Beide Rohcodes liegen deshalb am bestehenden Diagnosesensor
für den Kommunikationsmodus. Dessen State bedeutet weiterhin LAN oder
Cloud. Die Codes liefern Meter-Metadaten zusätzlich zum Kommunikationsmodus.
[Protokollreferenz, §§7.6.7.2 und 21.15.5](https://github.com/fred-head/solarvault-re-ng/blob/b52a367056cf615a82a555be95f2de80c20244e6/docs/SolarVault%20Reverse%20Engineering.md),
[Discovery-Evidenz](../protocol-discovery.md)

Ausgelassene Felder bleiben beim Mergen im Cache. Ein JSON-`null` in einem
bekannten Type-102-Punktupdate überschreibt den letzten Wert nicht. Ein
explizites `null` im Type-101-Array kann im Cache ankommen. Der betroffene
Leistungssensor schreibt dann wie bisher keinen neuen Messzustand. Seine
HA-State-Ansicht kann bis zum nächsten Write den zuletzt veröffentlichten
Wert enthalten. Bei einer fehlenden Messung kann der veröffentlichte
Wert somit vom aktuellen Cache abweichen. `0` bleibt ein gültiger Messwert.

Ein deaktivierter Zielsensor veröffentlicht das Attribut nicht. Bei einer
fehlenden Messung kann der Leistungssensor trotz eines berechneten
Grid-Werts `unknown` sein. Der Kommunikationsmodus braucht für reguläre
Updates ein `commMode`-Feld. HA kann bei nicht verfügbaren Entities
Attribute mit dem letzten Stand anzeigen oder temporär einen
Registry-Platzhalter liefern. Für eine Abfrage, die nur bei nutzbarem
State gelten soll, eignet sich
`state_attr('sensor.meter_l1_import_power', 'import_l1_w') if has_value('sensor.meter_l1_import_power') else none`.
Dasselbe Muster gilt für die Moduscodes. Wenn ein Template bewusst vom
Attribut eines anderen Sensors abhängt, bleibt der bisherige Modus die
kompatible Wahl. Attributbasierte Trigger müssen beim Wechsel auf die
jeweils zugeordnete Entity verweisen.

## Ereignisstrom und Benchmark

Der Replay nutzt die synthetischen Nachrichten und echten Jackery-Entities
aus Phase 2, eine HA-State-Machine und Listener für `state_changed` sowie
`state_reported`. Alle drei Stände verwenden dieselbe Uhr ab Unix-Zeit
1800000000 und einen Zeitschritt von einer Sekunde pro Nachricht. Der
isolierte Replay sendet nach der Initialisierung einen Type-102-Punktupdate.
Der gemischte Replay verwendet Szenario E aus Phase 2 mit 80 Nachrichten
für Host, Smartmeter, CTs, Collector, Plugs und Akkus. Observer und
Recorder sind aus. Der Replay verwendet direkte synchrone Registrierung.
Der Integrationstest verwendet zusätzlich die tatsächliche HA-Plattform,
Registry, Optionsflow und Entry-Reloads.

Der Vergleich erfasst vor und nach jedem Update Cache, Entity-Werte und
State-Snapshots und vergleicht die Reihenfolge der Callbacks, Writes und
Ereignisse. Standardmodus und Baseline waren in allen 81 Schritten
identisch. Im reduzierten Modus bleiben die Reihenfolge aller Callbacks
und Writes sowie die nativen Zustandswechsel identisch. Bei reinen
Änderungen an wegfallenden Attributen sendet HA `state_reported`.
`last_reported` wird weiter aktualisiert. Ein solcher Write aktualisiert
`last_updated` im reduzierten Modus nicht mehr. Die verbleibenden acht
reinen Attributwechsel im gemischten Replay betreffen andere Entities.

| Replay und Sicht | Modus | Callbacks | Writes | State geändert | Nur Attribute | `state_changed` gesamt | `state_reported` |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| L1 · Smartmeter | Baseline / Standard | 19 | 19 | 1 | 18 | 19 | 0 |
| L1 · Smartmeter | Reduziert | 19 | 19 | 1 | 0 | 1 | 18 |
| L1 · alle Entities | Baseline / Standard | 108 | 103 | 1 | 18 | 19 | 84 |
| L1 · alle Entities | Reduziert | 108 | 103 | 1 | 0 | 1 | 102 |
| Mix · Smartmeter | Baseline / Standard | 1.520 | 1.520 | 30 | 263 | 293 | 1.227 |
| Mix · Smartmeter | Reduziert | 1.520 | 1.520 | 30 | 0 | 30 | 1.490 |
| Mix · alle Entities | Baseline / Standard | 10.800 | 9.440 | 194 | 271 | 465 | 8.975 |
| Mix · alle Entities | Reduziert | 10.800 | 9.440 | 194 | 8 | 202 | 9.238 |

Gemessen am 19.12.2026 unter Linux x86_64 auf einem Intel Core i3-9100T
mit Prozessbindung an CPU 2 und `PYTHONHASHSEED=0`. Die Ereigniszahlen
stimmen unter Python 3.13.5 mit HA 2026.2.3 und unter Python 3.14.10
mit HA 2026.12.1 überein. Für die Laufzeiten läuft der Replay separat
ohne Profiler oder zusätzliche Event-Listener. Gemessen wird die
synchrone Verarbeitung vom MQTT-Handler bis zum HA-State-Write mit
`perf_counter_ns`. Ein Durchgang enthält 80 Nachrichten, beim L1-Test
abwechselnd `aPhasePw=777` und `aPhasePw=10`, beim Mix den vollständigen
Replay. Nach einem Aufwärmdurchgang folgen neun Messdurchgänge
(720 Nachrichten je Interpreter, Szenario und Modus).

| Python / HA | Replay | Baseline | Standard in Phase 3 | Reduziert |
| --- | --- | ---: | ---: | ---: |
| 3.13.5 / 2026.2.3 | L1 | 89,521 ms | 92,475 ms | 86,359 ms |
| 3.13.5 / 2026.2.3 | Mix | 110,957 ms | 114,322 ms | 112,729 ms |
| 3.14.10 / 2026.12.1 | L1 | 138,578 ms | 140,494 ms | 132,083 ms |
| 3.14.10 / 2026.12.1 | Mix | 168,350 ms | 169,862 ms | 165,114 ms |

Die Tabelle zeigt den Median je 80 Nachrichten. Der Standardmodus lag
in diesem Lauf leicht über der Baseline. Im reduzierten Modus verkürzte
sich der L1-Durchgang auf beiden Ständen. Beim Mix lag die Laufzeit je
nach Umgebung etwas über oder unter der Baseline. Die Ereigniszahlen
liefern die deterministischen Vergleichskriterien. Die Laufzeitdaten
beschreiben diese Offline-Stichprobe auf x86 ohne Broker, reale Geräte,
Produktionsautomatisierungen oder Recorder.

## Prüfungen

| Prüfung | Baseline | Phase 3 |
| --- | --- | --- |
| pytest vollständig mit Coverage | 1.883 bestanden, 1 Skip, 92,35 % | 1.890 bestanden, 1 Skip, 92,36 % |
| Gezielte Tests | Teil der Suite | 147 bestanden ohne Coverage |
| Ruff, mypy (43 Module), Übersetzungen de/en/fr, Release-Vertrag, `git diff --check` | bestanden | bestanden |
| Hassfest (lokaler HA Core 2026.10.4) | 1 Integration, 0 ungültig | 1 Integration, 0 ungültig |
| HACS | lokaler Docker-Socket verweigert Zugriff | ebenso. HACS-Action im CI konfiguriert |

Der vorhandene Skip betrifft die erst in neuerem HA verfügbare
`ChildDeviceEntry`-API. Der Phase-1-Observer-Vergleich (917 Schritte) und
der Phase-2-Device-Vergleich (263 Schritte) stimmen unter beiden
Python-/HA-Versionen mit ihren jeweiligen Verträgen überein. Beide
alten Benchmarks wurden in der Projektumgebung zusätzlich kurz
ausgeführt. HA-Fixtures und Hassfest benötigten lokale Socket-Rechte.

## Reproduktion

Vom Phase-3-Worktree mit vorhandener Projekt-`.venv` ausführen. Für die
Laufzeitmessung einen freien CPU-Kern auswählen.

```bash
set -eu
export TMPDIR=/home/fredmin/.cache/tmp
export TEMP="$TMPDIR" TMP="$TMPDIR" PYTHONHASHSEED=0
test -w "$TMPDIR"
findmnt -T "$TMPDIR"
.venv/bin/python -c 'import tempfile, os; assert tempfile.gettempdir() == os.environ["TMPDIR"]'
phase3_baseline=$(mktemp -d "$TMPDIR/phase3-baseline.XXXXXXXX")
git archive 4efd292d731dd5d432ee380cf7d7ecc4d65da57d | tar -x -C "$phase3_baseline"
taskset -c 2 .venv/bin/python tools/compare_smartmeter_attributes.py "$phase3_baseline"
.venv/bin/python -m pytest -q --no-cov tests/test_smartmeter_attributes.py
```

Optional denselben Replay mit einer Python-3.14-Umgebung mit HA 2026.12.1
starten. Die JSON-Ausgabe enthält die Einzelzeiten aller Durchgänge und
die absoluten Zähler je Modus.

## Einordnung für Issue #76

Weniger `state_changed`-Ereignisse verringern die Arbeit an diesem Eventtyp
und seinen Abonnenten. Die Messung enthält weder Recorder noch eine
Datenbank und liefert keine Aussage zu Recorder-Zeilen oder Datenbanklast.
Die Warnungen aus #76 betreffen das synchrone HA-Berechnungsfenster für
State und Attribute. Der Replay misst den gesamten synchronen Pfad
inklusive Verarbeitung vor und nach diesem Fenster. Ein Zusammenhang mit
den sporadischen Warnungen erfordert eine Messung des betroffenen
HA-Berechnungsfensters auf der betroffenen Installation. Identische Writes
und Dispatch-Änderungen bleiben Gegenstand von Phase 4.
[Issue #76](https://github.com/fred-head/ha-jackery-solarvault-ng/issues/76),
[Dezember-Audit](../performance-audit-2026-12-08/report.md)
