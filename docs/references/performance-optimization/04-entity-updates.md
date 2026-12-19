# Phase 4 – MQTT-Entity-Updates

## Baseline und Veröffentlichungsvertrag

Der Worktree `/home/fredmin/.cache/tmp/ha-jackery-performance-optimization`
war sauber. Der vorgefundene HEAD auf `feature/performance-optimization` war
`a70cd2580fd3b404c1cdd4b36fa1ccb7cd49b86b`, der dokumentierte Abschluss
von Phase 3. Der private Diagnose-Build liegt im ursprünglichen Worktree.

**Wiederholte MQTT-Zustandsmeldungen reduzieren**
(`reduce_mqtt_state_writes`) wirkt pro Config Entry und ist standardmäßig
deaktiviert. Sie kann unabhängig von `reduce_smartmeter_attributes`
unter **Einstellungen → Geräte & Dienste → Jackery → Konfigurieren**
aktiviert werden. Speichern lädt den Eintrag neu. Ausschalten und Speichern
stellt den bisherigen Berichtstakt wieder her.

Der bisherige Modus meldet auch unveränderte Cache-Werte, wenn der
bestehende Entity-Callback einen Write auslöst. Im optionalen Modus
können lesende SolarVault- und Work-Mode-Sensoren sowie MQTT-SmartMeter,
CTs, Collectors, Plugs und Erweiterungsakkus diesen Write bei einer
fachlich fremden Nachricht überspringen. Wiederholungen eines eindeutig
meldenden Geräts werden weiterhin gemeldet. Die Zuordnung gilt auf
Geräteebene und umfasst auch dessen Teilberichte. Unklare Absender,
fehlender Publikationsnachweis oder unsicher vergleichbare Eingaben
führen zum normalen Write.

HA 2026.2.3 und 2026.12.1 machen bei identischem State und identischen
Attributen einen `state_reported`-Event und aktualisieren `last_reported`
am vorhandenen State-Objekt. `last_updated` und `last_changed` bleiben
dabei auf ihren bisherigen Zeitpunkten. Ein reiner Attributwechsel
aktualisiert `last_updated` und `last_reported` und erzeugt
`state_changed`. Ein neuer State-Wert aktualisiert alle drei Zeitstempel.
`force_update` erzwingt den HA-Änderungspfad auch bei identischem Wert.
Ein übersprungener Write aktualisiert keinen Zeitstempel und erzeugt
kein Ereignis. Ein auf `last_reported` gestütztes Template oder eine
Automation kann dadurch später eine neue Meldung sehen. Der Zeitstempel
beschreibt die HA-Veröffentlichung und kann auch im optionalen Modus bei
einem passenden Teilbericht einen Cache-Wert begleiten.
[HA 2026.2.3](https://github.com/home-assistant/core/blob/2026.2.3/homeassistant/core.py), [HA 2026.12.1](https://github.com/home-assistant/core/blob/2026.12.1/homeassistant/core.py)

## Routing, Gleichheit und Freshness

Der MQTT-Handler prüft Topic und Envelope, erfasst Header- und
Child-Aktivität über die bisherigen Routingpfade, mergt den Cache und
berechnet die Energieflüsse vor `_distribute_data()`. Die Absenderzuordnung
verwendet die bereinigten Arrays in 101/102, den identifizierten
102-Punktbericht, eindeutige Type-23-Statistik und bekannte Host-Statuspfade
2/25/106/107. Eine Nachricht mit Host- und Child-Daten außerhalb der
eindeutigen Array-Routen sowie unbekannte oder mehrdeutige Zuordnungen
verwenden den allgemeinen Updatepfad. Die Zuordnung ändert weder
Cache-Merge noch Aktivitätszeitpunkte.

Der Filter sitzt beim Write der drei lesenden MQTT-Sensorklassen nach
deren bisheriger Auswertung. Damit fließen normalisierte Aliase, Null-
und Missing-Field-Semantik, CT-Phasen-Fallbacks, abgeleitete Netz- und
Hausleistung und dynamische Quellenwahl in die ausgewerteten Werte ein.
Ein Kind kann einen Host-Wert oder dessen Verfügbarkeit ändern. Für das
Überspringen braucht der Sensor einen gültigen Publikationsnachweis für
denselben HA-State und dessen Meldestand. Er vergleicht den typisierten
nativen Wert samt Vorzeichen bei Null, die tatsächlichen Entity-Attribute
inklusive der rohen Enum-Codes und die HA-Metadaten. Dazu zählen Registry-
Einträge, Name, Icon, native und wirksame Einheit, Device Class,
State Class, Enum-Optionen und Precision. Für nicht verfügbare Sensoren,
`force_update`, HA-Customizations sowie nicht skalar vergleichbare
Werte oder Attribute gilt der bisherige Pfad. Beispiele sind die
verschachtelten Funktionsflag-Attribute und missgebildete MQTT-Container.
Die HA-State-Berechnung und Veröffentlichung erfolgen über
`async_write_ha_state()`. Bei einer passenden Wiederholung, die dasselbe
State-Objekt belässt, kann der Filter für die nächste fremde Meldung
die nachgewiesenen Eingaben wiederverwenden.

Direkte Offline-Writes und der periodische Refresh für Netz- und
Hausleistung laufen über den bestehenden Pfad. Die Erholung mit gleichem
Messwert schreibt wieder, weil sich der HA-State von `unavailable` zu
einem Wert ändert. HTTP-Polling und HTTP-Freshness haben eigene
Callbacks und Writes. Die MQTT-Timeouts, Battery-Retention und
Energiequellenprioritäten werden weiterhin vor dem Filter ausgewertet.
Switches, Selects und Numbers behalten die bestehende Auswertung
optimistischer Serviceaufrufe und passender oder abweichender
Geräterückmeldungen. Ein Publish zählt weiterhin als Sendevorgang.
Die Bestätigung ergibt sich aus der Geräteantwort.

Phase 2 verwendet weiterhin die Listener-Liste in Registrierungsreihenfolge
und begrenzte Lookup-Snapshots für aufeinanderfolgende Child-Sensoren.
Reentranter Dispatch invalidiert das Lookup. Für den Rest des äußeren
Dispatches entfällt dann auch die Absenderzuordnung. Entity-Identitäten,
Subscriptions und Pollintervalle folgen dem bestehenden Vertrag.

## Ereignisse und Herkunft der Wiederholungen

Der Replay baut auf `compare_smartmeter_attributes.py` und dem
Device-Replay auf. Er verbindet echte Jackery-Entities mit HA-State-Machine
und Event-Bus. Host-Wiederholungen und isolierte Type-102-L1-Updates
umfassen je 80 Nachrichten im Abstand von 125 ms auf der Replay-Uhr.
So bleiben alle initialisierten Geräte im Messfenster frisch. Der Mix
hat wie in Phase 3 80 Nachrichten im Abstand von einer Sekunde.
Der zusätzliche Randfall-Replay prüft unter anderem Flat Payloads,
Teilupdates, Aliasfelder, Nullwerte und Verfügbarkeitswechsel.

Die Zähler stimmen unter HA 2026.2.3 und 2026.12.1 überein. Für je
252 Replay-Schritte pro Attributmodus vergleicht der Standardmodus
Cache, Entity-Werte, Writes, Ereignisse und alle drei Zeitstempel exakt
mit der Baseline. Der optionale Modus vergleicht dieselben Werte pro
Schritt und prüft zusätzlich, dass nur fremde `state_reported`-Ereignisse
fehlen und jeder `last_reported`-Zeitpunkt auf die letzte verbliebene
Publikation verweist. Wert-, Attribut- und Verfügbarkeitswechsel kommen
in derselben Reihenfolge an. Die separat instrumentierten Writes und
Callbacks bestätigen dieselbe verbleibende Write-Reihenfolge und
denselben Callback-Strom.

| Replay | Attribute | Listener | Callbacks vorher/nachher | Writes vorher → optional | Nur Attribute | Wertwechsel | Verfügbarkeit | `state_reported` vorher → optional |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Host-Wiederholungen | voll | 135 | 10800 | 9440 → 6720 | 0 | 0 | 0 | 9440 → 6720 |
| Host-Wiederholungen | reduziert | 135 | 10800 | 9440 → 6720 | 0 | 0 | 0 | 9440 → 6720 |
| Isolierter Meter | voll | 108 | 8640 | 8240 → 2080 | 1440 | 80 | 0 | 6720 → 560 |
| Isolierter Meter | reduziert | 108 | 8640 | 8240 → 2080 | 0 | 80 | 0 | 8160 → 2000 |
| Mix | voll | 135 | 10800 | 9440 → 3800 | 271 | 179 | 15 | 8975 → 3335 |
| Mix | reduziert | 135 | 10800 | 9440 → 3800 | 8 | 179 | 15 | 9238 → 3598 |
| Randfälle | voll | 135 | 1298 | 1360 → 920 | 70 | 22 | 298 | 970 → 530 |
| Randfälle | reduziert | 135 | 1298 | 1360 → 920 | 3 | 22 | 298 | 1037 → 597 |

Der Mix reproduziert die 10.800 Callbacks, 9.440 Writes und im
reduzierten Attributmodus 9.238 identischen Berichte aus Phase 3.
Der Filter spart 5.640 Writes (59,7 %) und ebenso viele
`state_reported`-Ereignisse. Die Einsparung durch weniger Callbacks
beträgt null. Die erste Erweiterungsstufe mit ausschließlich
Child-Sensoren sparte im Mix 2.136 Writes. Host-Sensoren lieferten
weitere 3.504 Einsparungen einschließlich Work Mode.

| Gruppe im Mix | Listener | Passende Wiederholungen voll / reduziert | Fremde Wiederholungen voll / reduziert | Entfallene Writes |
| --- | ---: | ---: | ---: | ---: |
| Host inkl. Work Mode | 73 | 2210 / 2210 | 3504 / 3504 | 3504 |
| SmartMeter | 19 | 163 / 426 | 1064 / 1064 | 1064 |
| CTs | 10 | 40 / 40 | 360 / 360 | 360 |
| Collector | 5 | 16 / 16 | 144 / 144 | 144 |
| Plug-Sensoren | 8 | 32 / 32 | 280 / 280 | 280 |
| Akkus | 4 | 32 / 32 | 288 / 288 | 288 |
| Switches, Selects, Numbers | 16 | 226 / 226 | 616 / 616 | 0 |

Die JSON-Ausgabe enthält dieselbe Herkunftsauflösung für die isolierten
Szenarien und die Anzahl übersprungener Meldungen je Entity. Beim
isolierten Meter zählen wiederholte Teilberichte für andere Felder
desselben Meters weiterhin als passend.

## Laufzeit und Dispatch-Entscheidung

Linux x86_64, Intel Core i3-9100T, Prozessbindung an CPU 2,
`PYTHONHASHSEED=0`. Python 3.13.5 nutzt HA 2026.2.3, Python 3.14.10
HA 2026.12.1. Je Szenario und Modus folgen auf einen Aufwärmdurchgang
neun Messdurchgänge mit jeweils 80 Nachrichten und neu initialisiertem
HA-Replay. `perf_counter_ns` misst den synchronen MQTT-Handler pro
Nachricht ohne Profiler und Ereigniszähler. Die deterministische Uhr
des Replays ist für diese Messung ebenfalls aktiv. Phase 1 (Observer)
ist dabei deaktiviert. Die letzte Spalte aktiviert die Filterarbeit
und erzwingt weiterhin Writes. Dazu verwirft der Messadapter bei
fremden Meldungen den Publikationsnachweis. Die Spalte enthält die
Adapterkosten und spart die letzten Gleichheitschecks, weshalb die
Differenz zum Standardmodus eine Größenordnung für den Filteraufwand
liefert.

| HA | Replay | Attribute | Baseline P50 / P95 / P99 (µs) | Standard | Optional | Filter mit Writes |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| 2026.2.3 | Host-Wiederholungen | voll | 1.385 / 1.439 / 1.511 | 1.414 / 1.466 / 1.546 | 1.348 / 1.396 / 1.419 | 1.803 / 2.083 / 2.216 |
| 2026.2.3 | Host-Wiederholungen | reduziert | 1.373 / 1.410 / 1.443 | 1.457 / 1.515 / 1.548 | 1.301 / 1.417 / 1.544 | 1.772 / 1.882 / 2.012 |
| 2026.2.3 | Isolierter Meter | voll | 1.143 / 1.179 / 1.211 | 1.164 / 1.201 / 1.223 | 944 / 1.062 / 1.204 | 1.688 / 1.852 / 1.991 |
| 2026.2.3 | Isolierter Meter | reduziert | 1.069 / 1.115 / 1.158 | 1.124 / 1.173 / 1.234 | 755 / 808 / 932 | 1.492 / 1.584 / 1.726 |
| 2026.2.3 | Mix | voll | 1.385 / 1.493 / 1.517 | 1.493 / 1.666 / 1.800 | 1.288 / 1.565 / 1.755 | 1.953 / 2.174 / 2.369 |
| 2026.2.3 | Mix | reduziert | 1.366 / 1.460 / 1.491 | 1.462 / 1.583 / 1.631 | 1.092 / 1.477 / 1.542 | 1.918 / 2.029 / 2.084 |
| 2026.12.1 | Host-Wiederholungen | voll | 2.274 / 2.479 / 2.566 | 2.129 / 2.198 / 2.267 | 1.792 / 1.859 / 1.897 | 2.530 / 2.599 / 6.870 |
| 2026.12.1 | Host-Wiederholungen | reduziert | 2.105 / 2.160 / 2.202 | 2.109 / 2.166 / 2.206 | 1.769 / 1.821 / 1.850 | 2.482 / 2.703 / 2.850 |
| 2026.12.1 | Isolierter Meter | voll | 1.871 / 1.979 / 2.164 | 1.783 / 1.828 / 1.865 | 1.154 / 1.187 / 1.215 | 2.393 / 2.446 / 2.493 |
| 2026.12.1 | Isolierter Meter | reduziert | 1.694 / 1.750 / 1.782 | 1.699 / 1.855 / 2.068 | 980 / 1.110 / 1.219 | 2.302 / 2.420 / 2.617 |
| 2026.12.1 | Mix | voll | 2.151 / 2.360 / 2.506 | 2.154 / 2.411 / 6.701 | 1.453 / 1.966 / 2.003 | 2.717 / 2.911 / 2.957 |
| 2026.12.1 | Mix | reduziert | 2.096 / 2.206 / 2.238 | 2.092 / 2.203 / 2.239 | 1.375 / 1.949 / 2.054 | 2.637 / 2.742 / 2.815 |

Der Mix mit reduzierten Attributen spart im Median gegenüber dem
vorgefundenen Stand rund 20 % unter HA 2026.2.3 und 34 % unter HA
2026.12.1. Die Tail-Latenz schwankt. Unter HA 2026.2.3 liegt beim Mix
der P99 trotz niedrigerem Median über der Baseline. Der Standardmodus
hat denselben Eventstrom, seine Laufzeitzahlen enthalten die zusätzlichen
Aufrufverzweigungen und Messschwankungen.

Für gezielten Dispatch wurden die 19 direkten Meter-Callbacks im
günstigsten fremden Fall separat gemessen. Die Vergleichsprobe löst
mit dem Phase-2-Lookup denselben Meter-Snapshot auf, prüft die
Gleichheit der Zeile und verifiziert Publikationsnachweis und
Metadaten. Beide Seiten nutzen den Write-Filter. Der Vergleich
verwendet 500 Messpaare nach 100 Aufwärmpaaren.

| HA | Attribute | Callbacks P50 in µs / 19 | Vergleich P50 in µs / 19 |
| --- | --- | ---: | ---: |
| 2026.2.3 | voll | 128,1 | 114,0 |
| 2026.2.3 | reduziert | 95,9 | 82,4 |
| 2026.12.1 | voll | 134,6 | 116,7 |
| 2026.12.1 | reduziert | 106,3 | 89,4 |

Die Vorprüfung braucht bereits rund 84–89 % der Callback-Zeit.
Sie misst den günstigen Treffer ohne Rückfall auf den vollständigen
Callback. Eine produktive Vorprüfung müsste zusätzlich die
Snapshot-Zuweisung und die Reihenfolge bei Reentrancy gewährleisten.
Bei CTs kommen Phasenauswahl, Groß-/Kleinschreibungs-Aliase und
Phasensummen hinzu, bei Plug- und Collector-Sensoren weitere
Attributabhängigkeiten und bei Host-Sensoren Netz-, WLAN- und
Energiequellenwechsel. Die gemessene Ersparnis des direkten
Meter-Falls von 13–18 µs je Gruppe rechtfertigt diese zusätzliche
Dispatcher-Logik derzeit nicht. Phase 4 filtert daher am Write.

## Issue #76

Ein eigener Durchlauf misst mit `perf_counter_ns` zwischen den beiden
Aufrufen von `homeassistant.helpers.entity.timer` um die synchrone
HA-Zustands- und Attributberechnung. Die Warnung verwendet dort unter
beiden HA-Versionen eine 0,4-s-Schwelle. Die Tabelle erfasst den
Mix mit reduzierten Attributen über 720 MQTT-Nachrichten. Summe und
Perzentile beziehen sich ausschließlich auf dieses HA-Fenster.
[Issue #76](https://github.com/fred-head/ha-jackery-solarvault-ng/issues/76),
[HA 2026.12.1, entity.py](https://github.com/home-assistant/core/blob/2026.12.1/homeassistant/helpers/entity.py#L1248-L1315)

| HA | Modus | Fenster | P50 / P95 / P99 (µs) | Maximum (µs) | Summe (ms) |
| --- | --- | ---: | ---: | ---: | ---: |
| 2026.2.3 | Baseline | 84960 | 4,7 / 8,2 / 11,6 | 42,7 | 438,2 |
| 2026.2.3 | Standard | 84960 | 5,0 / 8,9 / 12,8 | 586,7 | 475,7 |
| 2026.2.3 | Optional | 34200 | 4,8 / 9,0 / 13,7 | 58,8 | 178,5 |
| 2026.12.1 | Baseline | 84960 | 6,1 / 10,3 / 13,7 | 903,8 | 561,7 |
| 2026.12.1 | Standard | 84960 | 5,9 / 10,1 / 13,3 | 38,9 | 544,3 |
| 2026.12.1 | Optional | 34200 | 5,7 / 10,0 / 15,1 | 4940,8 | 220,4 |

Weniger Writes bedeuten weniger Aufrufe des HA-Berechnungsfensters.
Die Dauer der verbleibenden Aufrufe sinkt dabei nicht systematisch.
Auch der größte gemessene Ausreißer liegt deutlich unter den
0,934–1,095 Sekunden aus Issue #76. Die Offline-Daten erklären die
Warnungen auf dem Raspberry Pi nicht. Es fehlen eine vergleichbare
ARM64-Installation, zeitgleiche passive Produktionsmessungen und
Daten zum Recorder samt Datenbank. Die Summen beschreiben Rechenzeit
im HA-Fenster, keine Recorder-Zeilen oder Datenbanklast.

## Prüfungen und Reproduktion

| Prüfung | Baseline | Phase 4 |
| --- | --- | --- |
| pytest vollständig mit Coverage | 1.890 bestanden, 1 Skip, 92,36 % | 1.898 bestanden, 1 Skip, 92,31 % |
| Gezielte Tests | Teil der Suite | 316 bestanden ohne Coverage |
| Ruff, mypy, Übersetzungen de/en/fr, Release-Vertrag, `git diff --check` | bestanden | bestanden |
| Hassfest mit lokalem HA Core 2026.10.4 | 1 Integration, 0 ungültig | 1 Integration, 0 ungültig |
| HACS | Docker-Socket verweigert Zugriff | ebenso. Die HACS-Action ist im CI konfiguriert |

Der Skip betrifft die erst in neuerem HA verfügbare
`ChildDeviceEntry`-API. Der Observer-Vergleich (917 Schritte),
der Device-Vergleich (263 Schritte) und der Attribut-Vergleich
(81 Schritte) bestehen auf beiden HA-Versionen. Die Optionsflow- und
Registry-Tests verwenden echte HA-Plattformen. Sie prüfen alle vier
Optionskombinationen, Zeitstempel und Ereignisse, Reload und isolierte
Config Entries, Registry-Metadaten, Einheiten, `force_update`,
reentranten Dispatch, HTTP-Freshness, periodischen Quellenwechsel
und optimistische Serviceaufrufe.

```bash
set -eu
export TMPDIR=/home/fredmin/.cache/tmp
export TEMP="$TMPDIR" TMP="$TMPDIR" PYTHONHASHSEED=0
test -w "$TMPDIR"
.venv/bin/python -c 'import os, tempfile; assert tempfile.gettempdir() == os.environ["TMPDIR"]'
phase4_baseline=$(mktemp -d "$TMPDIR/phase4-baseline.XXXXXXXX")
git archive a70cd2580fd3b404c1cdd4b36fa1ccb7cd49b86b | tar -x -C "$phase4_baseline"
taskset -c 2 .venv/bin/python tools/compare_entity_updates.py "$phase4_baseline" --rounds 9
.venv/bin/python -m pytest -q --no-cov tests/test_mqtt_state_writes.py
```

Für den zweiten Lauf eine Python-3.14-Umgebung mit HA 2026.12.1 und
einen verfügbaren CPU-Kern wählen.
