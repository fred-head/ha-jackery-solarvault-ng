# Phase 2 · Geräteauflösung und Cache-Kopien

## Bestandsaufnahme vor den Änderungen

Baseline auf `feature/performance-optimization` ist der unveränderte Abschluss
von Phase 1, `2e0730810aa4cc79092273464c9d5f9d00358b8d`. Keine späteren
Commits. Die .venv wurde aus dem Lockfile offline wiederhergestellt.
Vor dem ersten Produktionseingriff bestanden 1.865 Tests mit 92,23 % Coverage,
ein bekannter Skip (ChildDeviceEntry). Ruff, mypy, Übersetzungen,
Release Contract und Hassfest bestanden. HACS war wegen des verweigerten
Docker-Zugriffs nicht lokal ausführbar.

Die [Untersuchung zu #76](https://github.com/fred-head/ha-jackery-solarvault-ng/issues/76),
das [Audit](../performance-audit-2026-12-08/report.md) und der lokale
Recheck vom 19.12. lieferten die Hypothesen. Die folgende Messung verwendet
eigene synthetische Nachrichten und den öffentlichen Integrationscode.
Der erste Selbstvergleich auf beiden Interpretern ergab 262 identische Schritte.
Der endgültige Vergleich ergänzt einen separaten L1-Schritt.

```mermaid
flowchart TD
    MQTT --> parse_envelope --> Observer --> Route
    Route --> Merge --> Energiequellen --> Availability
    Availability -->|je Child alle Listener| Discovery
    Discovery -->|alle Listener in Reihenfolge| Dispatch
    Dispatch -->|je Sensor| Suche --> Kopie --> Umrechnung --> HA
```

B bezeichnet 108 Listener mit einem Shelly und zwei Akkus. P50 in µs
unter Python 3.14.10, Peak-Zuwachs in Bytes aus separatem tracemalloc-Lauf.
Inklusive Kosten überschneiden sich. Einzeloperationen enthalten Messaufwand.
D bezeichnet in der Komplexitätsanalyse die Child-Anzahl, N die Listenerzahl,
M die Listenlänge und K die Feldanzahl eines Eintrags.

| Funktion | pro Nachricht, Gerät und Entity in B | µs / Peak | Aufwand und Risiko |
| --- | --- | ---: | --- |
| `_entity_keys_for_subdevice` | 3 Scans, 108 Listener je Child, jeder Listener dreimal | 49,81 / 296 | O(DN), Reihenfolge, Ersetzungen, HTTP |
| `_update_subdevice_availability` | einmal, 3 Child-Prüfungen plus Zuordnung | 54,12 / 416 | Startfrist und Recovery können Writes auslösen |
| `child_is_available` | insgesamt 27, davon 1 für Energie und 23 im Dispatch | in jeweiligen Phasen | O(1) je Prüfung, Uhr und last_seen können wechseln |
| `_check_for_new_plugs` | einmal inkl. Availability, ein bekanntes Meter klassifiziert | 58,24 / 472 | O(M) zusätzlich, Plug-Alias verdoppelt Arbeit, Reihenfolge bestimmt Discovery |
| `_calculate_energy_flow` | einmal inkl. vollständiger Normalisierung, unabhängig von N | 12,55 / 3360 | O(Hostfelder + M), Null-Aliase und Quellenpriorität |
| `JackerySubDeviceSensor._update_from_coordinator` | 19 Suchen je Meter, eine je Sensor | 0,40 / 416 je Suche | O(M), erstes sn oder deviceSn, Listenaustausch |
| `dict(my_plug)` | 19 Kopien je Meter, eine je Sensor, 15.808 B gebunden | 0,28 / 864 je Kopie | O(K), Isolation auch bei fehlendem Messwert |
| Meter-Dispatch ohne HA | 19 Callbacks inkl. Zeitprüfung, Suche und Kopie | 39,27 / 1120 | zusätzlich 4 Akku-Callbacks im Gesamtdispatch lesen direkt per Schlüssel |
| `JackeryPlugSwitch` | nur Szenario D, vier Switches, je eine Snapshot-Kopie | 8,19 für alle vier | erneuter Live-Lookup in `_plug_item` für aktuelle Freigabe |
| `_distribute_data` | einmal, 108 Callbacks, 103 Writes bei wiederholtem Hoststatus | 137,26 / 1824 ohne HA | O(N) plus Suchen, HA aktualisiert auch last_reported |

`parse_topic` und `parse_envelope` validieren und rekonstruieren flache
Nachrichten. Nach Beobachtung und Hostfilter folgen Array-Merge (101),
Arrays oder Punktpatch (102), Statistik (23), Snapshot (106) oder laufende
Felder (u. a. 107). 101 ersetzt Listen, 102 patcht bekannte Einträge ohne
Nullwerte, 23 mutiert auch bestehende Objekte und erneuert Zeitstempel.
`plug` und `plugs` können identisch sein. `ct` ist Eingabealias, `cts`
das reguläre Sensorziel. Collectors fehlen absichtlich in der 23-Suche.
`get_subdevices` bevorzugt die Plug-Liste vor CTs. Expansion-Daten liegen
getrennt nach Seriennummer vor. Number, Select und Hauptschalter lesen
Hostfelder direkt, optimistische Controls schreiben teils in den Hostcache.
HTTP verteilt per eigenem Schlüssel, unabhängig von MQTT. Der MQTT-Transport
liefert Nachrichten und führt keine Entity-Auswahl durch.

## Umsetzung und Grenzen

```mermaid
flowchart TD
    MQTT --> Route --> Merge --> Aliase --> Energiequellen
    Registrierung -->|Gruppierung verwerfen| Gruppen
    Energiequellen --> Availability
    Availability -->|bei Bedarf einmal gruppieren| Gruppen
    Gruppen --> Discovery --> Dispatch
    Dispatch -->|frische Zeit je Child-Listener| Sensor
    Sensor -->|erster Treffer| Snapshot
    Sensor -->|passender Folgeaufruf| Snapshot
    Snapshot --> Umrechnung --> HA
    Dispatch -->|anderer Callback| Live
    Live --> HA
```

- Der Coordinator gruppiert Schlüssel aus `_sensors.items()` beim ersten
  Bedarf in Registrierungsreihenfolge. Beide Seriennummernfelder der
  Listener (`_plug_sn`, `_sm_sn`) sind über ihre Registrierung konstant.
  Auch Ersetzen mit demselben Schlüssel verwirft den Index. Der laufende
  Child-Durchlauf behält seine alte Schlüsselliste, die nächste Abfrage
  sieht die neue Registrierung. Auch Removal verwendet diese Abfrage.
  Keine Entity-Referenzen im Index. Direkte Änderungen an der privaten
  Registry außerhalb von register/unregister sind kein unterstützter Pfad.
  O(N) beim Neuaufbau, danach O(D + Anzahl zugeordneter Schlüssel) für
  die Availability-Schleife. Wiederholte Registry-Änderungen können
  wiederholte Neuaufbauten auslösen. Eine Gruppierung pro Nachricht würde
  auch bei unverändertem Bestand immer wieder alle Hauptsensoren prüfen.
- Der Fan-out iteriert weiterhin eine Liste aller registrierten Objekte.
  Nur aufeinanderfolgende eingebaute Listensensoren erhalten einen
  gemeinsamen `SensorLookup` aus `devices/lookup.py`. Das lokale Objekt
  hält höchstens einen Treffer. Neue Nachricht, fremder Callback,
  Offline-Zweig und rekursiver Dispatch beenden die Wiederverwendung.
  Der Coordinator zählt Dispatches zur Erkennung von Rekursion. Kein
  Lookup verbleibt nach Rückkehr oder Exception am Coordinator.
  Der erste Treffer in der gewählten Liste zählt, auch bei widersprüchlichen
  Feldern. Ungültige Identitätswerte müssen nicht hashbar sein. Bei
  ausgetauschter Liste, anderem Eintrag an derselben Position oder
  verändertem Dictionary wird neu gesucht. Ein MappingProxy schützt
  eine abgetrennte flache Kopie. Die Referenzen auf verschachtelte Werte
  bleiben wie bisher bestehen. Die Entity behält den letzten Snapshot,
  auch wenn der Messwert fehlt. Die Daten werden bei jedem Dispatch
  neu gelesen, unabhängig von Objektidentität und Wertgleichheit.
- Für S aufeinanderfolgende Sensoren desselben Geräts sinken die Suchen
  von O(SM) auf O(M + S), die kopierten Felder von O(SK) auf O(K).
  Der zusätzliche Inhaltsvergleich kostet bis zu O(K) je Folgesensor.
  Bei unterbrochenen Gruppen kann erneut gesucht werden. Für viele
  verschiedene Geräte bleibt im ungünstigsten Fall O(DM). Ein vollständiger
  Seriennummernindex würde pro Liste zusätzliche Arbeit auch für nicht
  benötigte Einträge und eine eigene Behandlung ungültiger Felder erfordern.
  Ein Versuch mit vollständigen Schlüssel-Tupeln und Identitätsvergleich
  aller Werte erhöhte die isolierte Meterzeit auf rund 50 µs unter 3.13.
  Die Gültigkeitsprüfung setzt voraus, dass externe Komponenten nicht
  innerhalb eines HA-Writes ohne neuen Dispatch direkt den privaten
  Coordinator-Cache umsortieren oder Python-gleiche Werte typfremd ersetzen.
  Fremde MQTT-Listener bilden unabhängig vom Inhalt immer eine Grenze.
- Bei Discovery und der erfolglosen Punktsuche entfällt nur die Wiederholung
  für dieselbe Plug-Liste. Gleichwertige getrennte Listen bleiben getrennt.
  Bereits bekannte Geräte brauchen keine Entity-Klassifikation. Bei
  Array-Merges wird die Klassifikation nur für fehlende Typen gebraucht.
  Die Type-23-Schleife bleibt wegen ihrer separaten Uhrabfragen erhalten.
  Für die drei kanonischen Aliase genügt direktes Ergänzen im eigenen
  Cache statt Kopie plus Update. Im isolierten Vorversuch mit 76 Feldern
  sank diese Arbeit von rund 1,91 auf 0,15 µs. Die öffentliche Normalisierung
  liefert weiterhin eine flache Kopie. Quellenwahl und Formeln bleiben gleich.
- Keine Zusammenlegung von Availability-Prüfungen. Auch zwischen zwei
  Callbacks kann die Grenze überschritten werden. Startup, Akku-Retention
  und HTTP bleiben separat. Die Switches behalten ihren eigenen Snapshot
  und den vorrangigen aktuellen Coordinator-Lookup in `_plug_item`.
  Der Zusatznutzen einer gemeinsamen Ansicht rechtfertigt das Risiko einer
  veralteten Freigabe nicht. Keine Änderung an IDs, Migrationen, Attributen,
  Schreibentscheidungen, Timern oder Transporten.

## Messverfahren

`tools/benchmark_device_processing.py` lädt den Produktionscode aus dem
aktuellen Arbeitsverzeichnis. x86-64, Python 3.13.5 mit HA 2026.2.3 und
Python 3.14.10 mit HA 2026.12.1. Ein Warm-up und drei Durchläufe zu je 240
Operationen. F reduziert die Anzahl pro Durchlauf auf
`max(12, 240 // max(1, Geräte // 5))`. Hohe Perzentile der kleinen
Stichproben sind entsprechend unsicher. Eine Operation ist eine Nachricht
oder der jeweils genannte Funktionsblock. Die Mikrozeiten enthalten
Timer- und Aufrufkosten. Die Dateien enthalten Wall- und Thread-CPU-Zeit
in ns (P50/P95/P99/Maximum/Summe), Laufmediane, Durchsatz und automatische
GC-Läufe mit Gesamtdauer je Generation. Keine Änderung an GC-Schwellen.

| Kürzel | synthetischer Aufbau |
| --- | --- |
| A | Host allein |
| B | Shelly Pro 3EM und zwei Akkus, 108 Listener |
| C | HTO907A und zwei Akkus, zusätzlich 16 HTTP-Entities |
| D | B plus vier Plugs mit Switches |
| E | D plus CT-Untertypen 1 bis 5 und Collector |
| F | 1/5/10/25/50/100 Meter, ausschließlich Skalierungsversuch |
| G | zwei B-Coordinatoren, alternierende Nachrichten und gleiche Child-Seriennummern |

Echte Jackery-Klassen, Parser, Merge, Discovery und HA-State-Machine.
Synthetische Namen und stabile IDs, direkte Registrierung statt
Plattform-Setup, leere Device Registry beim Entfernen. Keine MQTT-Verbindung,
HTTP-Netzwerkzugriffe, Übersetzungsauflösung, Automationen oder Recorder-DB.
Observer aus oder mit zehn vorab beobachteten synthetischen Strukturen
als Modell eines befüllten Zustands. Die Speicherplanung endet an einem
Store-Ersatz. Der tatsächliche Bestand auf dem Pi ist unbekannt.
`mqtt` ersetzt HA-Writes durch eine leere Funktion. `ha` führt sie aus.
Die Mischfolge läuft synchron als Burst mit wiederholtem Hoststatus,
wechselnden Leistungen, Full State, flachem Incremental, vollständigen
Arrays, Phasen-Punktupdates, Meter- und Akku-Statistik und je nach Aufbau
Plug-Updates. In D zusätzlich Setup mit erster Meter-Discovery (B,
48 je Runde) und Offline/Recovery sowie Entfernen/Wiederentdecken
(je 96). Discovery enthält Availability, diese enthält Zuordnung.
`lookup_and_copy` misst den Meter-Dispatch mit fehlendem Zielwert.
`single_search` und `single_copy` sind konstante Referenzoperationen.

Separat instrumentierte Host- plus Meter-Nachricht für Aufrufe, Events,
Scans und Listenerprüfungen (A zweimal Host). Suchen und besuchte Elemente
zählt eine eigene Listenprobe für einen weiteren Fan-out. Die Zahl der
verschiedenen gehaltenen Raw-Objekte misst die materialisierten Snapshots.
Flache Größen über getsizeof einschließlich Proxy und Index-Container,
ohne ohnehin referenzierte Strings und Messwerte. Tracemalloc misst
separat den medianen Peak-Zuwachs von bis zu 16 Aufrufen. Das ist weder
die Summe aller Allokationen noch eine RSS-Messung.

## Ergebnisse

Stand des gemessenen Codes ist `17bba56ff3736ebc8257688252081bc26a7325af`.
Die abschließende Wiederholung lief ohne parallele Tests. Die erste
Messreihe mit gleichzeitig laufender Coverage-Suite im Nachher-Lauf
zeigte unter anderem für C mit HA und Observer 10,7 % bzw. 10,1 % längere
Zeiten. Die Bedingungen waren ungleich. Auch bei getrennter Messung
können CPU-Takt, Scheduling und Hintergrundlast kleine Effekte überlagern.
Die Zeitvergleiche zeigen P50 in µs. Positive Differenzen sind Einsparungen.

[3.13 vorher](device-before-3.13.json) · [3.13 nachher](device-optimized-3.13.json) ·
[3.14 vorher](device-before-3.14.json) · [3.14 nachher](device-optimized-3.14.json)

### Einzelpfade in B, Switches und Übergänge in D

| Pfad | 3.13 vorher → nachher | Δ µs | weniger | 3.14 vorher → nachher | Δ µs | weniger |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| associate | 38.29 → 0.51 | +37.78 | +98.7 % | 49.81 → 0.55 | +49.26 | +98.9 % |
| availability | 42.58 → 4.41 | +38.17 | +89.6 % | 54.12 → 4.74 | +49.38 | +91.2 % |
| discovery | 46.48 → 6.83 | +39.66 | +85.3 % | 58.24 → 7.31 | +50.93 | +87.5 % |
| energy | 12.15 → 9.77 | +2.38 | +19.6 % | 12.55 → 10.38 | +2.17 | +17.3 % |
| dispatch | 127.32 → 130.17 | -2.86 | -2.2 % | 137.26 → 140.96 | -3.70 | -2.7 % |
| meter | 36.08 → 36.88 | -0.80 | -2.2 % | 39.27 → 39.54 | -0.27 | -0.7 % |
| lookup_and_copy | 24.18 → 26.50 | -2.31 | -9.6 % | 26.43 → 27.61 | -1.17 | -4.4 % |
| switches | 7.58 → 7.57 | +0.01 | +0.1 % | 8.19 → 8.68 | -0.49 | -6.0 % |
| initial_with_setup | 3270.17 → 3366.95 | -96.79 | -3.0 % | 3618.50 → 3398.06 | +220.44 | +6.1 % |
| offline_recovery | 2085.11 → 1856.80 | +228.31 | +10.9 % | 2997.36 → 2747.16 | +250.20 | +8.3 % |
| remove_rediscover | 1958.59 → 1852.72 | +105.86 | +5.4 % | 2634.52 → 2571.43 | +63.10 | +2.4 % |

### MQTT und HA

| Pfad | 3.13 vorher → nachher | Δ µs | weniger | 3.14 vorher → nachher | Δ µs | weniger |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A mqtt on | 258.81 → 255.92 | +2.89 | +1.1 % | 257.18 → 257.74 | -0.56 | -0.2 % |
| A ha off | 826.24 → 826.99 | -0.75 | -0.1 % | 1259.10 → 1270.17 | -11.07 | -0.9 % |
| A ha on | 955.59 → 1002.64 | -47.05 | -4.9 % | 1413.52 → 1437.28 | -23.76 | -1.7 % |
| B mqtt on | 309.12 → 263.30 | +45.82 | +14.8 % | 329.12 → 281.79 | +47.33 | +14.4 % |
| B ha off | 1227.98 → 1190.74 | +37.25 | +3.0 % | 1844.50 → 1821.32 | +23.18 | +1.3 % |
| B ha on | 1335.88 → 1293.41 | +42.48 | +3.2 % | 1953.60 → 1913.22 | +40.38 | +2.1 % |
| C mqtt on | 317.18 → 264.18 | +53.00 | +16.7 % | 334.93 → 274.55 | +60.38 | +18.0 % |
| C ha off | 1249.91 → 1193.87 | +56.04 | +4.5 % | 1883.87 → 1820.15 | +63.72 | +3.4 % |
| C ha on | 1345.16 → 1285.79 | +59.36 | +4.4 % | 1967.25 → 1925.45 | +41.80 | +2.1 % |
| D mqtt on | 505.10 → 390.68 | +114.42 | +22.7 % | 522.01 → 385.15 | +136.86 | +26.2 % |
| D ha off | 1429.21 → 1309.17 | +120.04 | +8.4 % | 2113.99 → 2022.59 | +91.40 | +4.3 % |
| D ha on | 1590.89 → 1478.50 | +112.40 | +7.1 % | 2281.66 → 2191.18 | +90.48 | +4.0 % |
| E mqtt on | 682.34 → 448.52 | +233.82 | +34.3 % | 737.14 → 468.06 | +269.08 | +36.5 % |
| E ha off | 1686.83 → 1462.42 | +224.41 | +13.3 % | 2448.54 → 2206.25 | +242.29 | +9.9 % |
| E ha on | 1843.52 → 1627.02 | +216.50 | +11.7 % | 2591.72 → 2358.53 | +233.20 | +9.0 % |
| G mqtt on | 305.63 → 261.09 | +44.54 | +14.6 % | 327.05 → 269.16 | +57.89 | +17.7 % |
| G ha off | 1245.05 → 1203.41 | +41.64 | +3.3 % | 1853.98 → 1831.96 | +22.02 | +1.2 % |
| G ha on | 1336.58 → 1285.70 | +50.88 | +3.8 % | 1973.69 → 1905.61 | +68.07 | +3.4 % |

### Synthetische Skalierung mit HA und Observer

| Pfad | 3.13 vorher → nachher | Δ µs | weniger | 3.14 vorher → nachher | Δ µs | weniger |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| F1 | 1302.74 → 1289.95 | +12.79 | +1.0 % | 1895.35 → 1892.47 | +2.87 | +0.2 % |
| F5 | 2511.12 → 2367.16 | +143.97 | +5.7 % | 3672.18 → 3573.99 | +98.18 | +2.7 % |
| F10 | 4032.29 → 3686.03 | +346.25 | +8.6 % | 6040.61 → 5525.82 | +514.79 | +8.5 % |
| F25 | 9811.23 → 7474.24 | +2336.99 | +23.8 % | 14290.14 → 11130.44 | +3159.70 | +22.1 % |
| F50 | 23303.62 → 13952.86 | +9350.77 | +40.1 % | 32298.84 → 20790.31 | +11508.53 | +35.6 % |
| F100 | 63129.31 → 26895.82 | +36233.50 | +57.4 % | 79311.73 → 40296.33 | +39015.41 | +49.2 % |

### CPU, Durchsatz und Speicher in B

Observer aktiv. Zeiten in µs, Durchsatz in Nachrichten/s, Peak in Bytes.

| Python | Pfad | CPU-P50 | Wall-P95 | Wall-P99 | Maximum | Durchsatz | Peak | GC 0/1/2 | GC ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| 3.13 | mqtt vorher | 310.45 | 495.69 | 505.14 | 1303.96 | 2806 | 9316.5 | 0/0/0 | 0.0 |
| 3.13 | mqtt nachher | 264.76 | 453.61 | 460.92 | 3944.33 | 3177 | 9314.0 | 0/0/0 | 0.0 |
| 3.13 | ha vorher | 1337.47 | 1520.93 | 1589.96 | 1963.58 | 744 | 10920.5 | 0/0/0 | 0.0 |
| 3.13 | ha nachher | 1294.98 | 1487.39 | 1511.13 | 1545.63 | 768 | 10917.0 | 0/0/0 | 0.0 |
| 3.14 | mqtt vorher | 330.62 | 520.57 | 526.57 | 552.48 | 2669 | 9216.0 | 0/0/0 | 0.0 |
| 3.14 | mqtt nachher | 283.33 | 470.10 | 536.40 | 567.55 | 3046 | 9211.5 | 0/0/0 | 0.0 |
| 3.14 | ha vorher | 1955.46 | 2140.90 | 2166.29 | 2215.71 | 512 | 10691.0 | 0/0/0 | 0.0 |
| 3.14 | ha nachher | 1914.21 | 2129.14 | 2149.45 | 2188.59 | 520 | 10692.5 | 0/0/0 | 0.0 |

### Operationen und belegte Container

| Fall 3.14 | Scans / geprüfte Listener je Nachricht | Klassifikationen je Hoststatus | Suchen / Elemente je Dispatch | Raw-Kopien | Raw-Bytes | zusätzliche Index-Bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A vorher | 0 / 0 | 0 | 0 / 0 | 0 | 0 | 0 |
| A nachher | 0 / 0 | 0 | 0 / 0 | 0 | 0 | 0 |
| B vorher | 3 / 324 | 1 | 19 / 19 | 19 | 15808 | 0 |
| B nachher | 0 / 0 | 0 | 1 / 1 | 1 | 872 | 608 |
| C vorher | 3 / 372 | 1 | 19 / 19 | 19 | 15808 | 0 |
| C nachher | 0 / 0 | 0 | 1 / 1 | 1 | 872 | 736 |
| D vorher | 7 / 840 | 9 | 35 / 59 | 31 | 19072 | 0 |
| D nachher | 0 / 0 | 0 | 13 / 31 | 9 | 3208 | 1048 |
| E vorher | 13 / 1755 | 15 | 50 / 104 | 46 | 21832 | 0 |
| E nachher | 0 / 0 | 0 | 19 / 52 | 15 | 4552 | 1800 |
| F100 vorher | 100 / 198500 | 100 | 1900 / 95950 | 1900 | 1580800 | 0 |
| F100 nachher | 0 / 0 | 0 | 100 / 5050 | 100 | 87200 | 28128 |

### Kontrolle von Phase 1

Separater Observer-Benchmark, 3 × 480 Nachrichten nach Warm-up,
gleicher Observer-Code und identische instrumentierte Aufrufzahlen in
allen 16 Szenarien. Die Zeitwerte stammen aus zwei Läufen mit
unterschiedlicher Nebenlast und sind kein isolierter Nachweis einer
Änderung im Observer.

| Pfad | 3.13 vorher → nachher | Δ µs | weniger | 3.14 vorher → nachher | Δ µs | weniger |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| known32 | 6.44 → 6.61 | -0.17 | -2.6 % | 6.81 → 7.08 | -0.27 | -3.9 % |
| known64 | 6.40 → 6.68 | -0.28 | -4.4 % | 6.81 → 7.04 | -0.23 | -3.4 % |
| repeat | 307.19 → 316.09 | -8.90 | -2.9 % | 308.60 → 318.02 | -9.42 | -3.1 % |
| sampled | 35.42 → 36.03 | -0.62 | -1.7 % | 38.75 → 39.43 | -0.68 | -1.7 % |
| mixed | 7.57 → 8.03 | -0.46 | -6.1 % | 8.06 → 8.37 | -0.31 | -3.9 % |

### Interpretation

In B entfallen 18 von 19 Suchen und Kopien je Metergruppe (94,7 %).
Die Zeitersparnis kommt hauptsächlich aus der Listener-Zuordnung.
Bei einem einzelnen Meter kostet die Prüfung auf unveränderte Daten
fast so viel wie die eingesparte Suche und Kopie. Der isolierte
Meter-Dispatch wird sogar um 0,80 bzw. 0,27 µs langsamer. Die geringere
Speicherbelegung und die ersparten Listenbesuche bei mehreren Geräten
sprechen für die begrenzte Wiederverwendung. Im F100-Versuch sinken
die besuchten Elemente pro Dispatch von 95.950 auf 5.050.

In B sind 14.936 Bytes weniger für Sensor-Rohdaten gebunden. Dem stehen
608 Bytes für den Index gegenüber, zusammen rund 14 KiB weniger für
die betrachteten Container. Hinzu kommt ein einzelner Dispatch-Zähler.
Die Energie-Berechnung senkt den Peak von 3.328 auf 608 bzw. von 3.360
auf 512 Bytes. Bei der Availability sinkt er von 432 auf 216 bzw. von
416 auf 120 Bytes. Beim Meter steigt er durch das temporäre Lookup-Objekt
und seine Verarbeitung um 192 bzw. 144 Bytes. End-to-End ist der Peak
in B praktisch unverändert. Zwischen den gemessenen Nachrichten werden
die bereits gehaltenen Snapshots ersetzt, daher bildet der inkrementelle
Peak die verringerte Dauerbelegung nur unvollständig ab.

Kein automatischer GC-Lauf im gemessenen B-Hauptpfad. Beim separaten
Erstaufbau mit Observer unter 3.14 gab es 46/4/0 Collections in 31,68 ms
gegenüber 45/4/0 in 31,12 ms. Ein Effekt auf seltene GC-Pausen lässt sich
daraus nicht ableiten. Ein zusätzlicher lokaler Weakref-Versuch über
zehn Coordinatoren und je hundert Zyklen pro Interpreter bestätigte die
Freigabe ersetzter Rohdaten (Testobjekt im flachen Snapshot), aller
19 entfernten Meter-Entities und nach Stop und GC auch der Coordinatoren.

### Kontrolle der Minimalinstallation

A zeigte mit HA und aktivem Observer im Gesamtlauf 4,9 % bzw. 1,7 %
höhere Medianzeiten. Deshalb zusätzlich je vier Prozesspaare mit
`--cases A` bei sonst gleicher Konfiguration, abwechselnd Baseline
oder optimierter Stand zuerst. Median der vier P50-Werte in µs.

| Pfad A | 3.13 vorher → nachher | 3.14 vorher → nachher |
| --- | ---: | ---: |
| Dispatch ohne HA | 81,84 → 82,82 | 87,75 → 88,81 |
| Energie | 10,80 → 8,62 | 11,20 → 9,09 |
| MQTT mit Observer ohne HA | 258,61 → 248,65 | 260,72 → 260,65 |
| HA ohne Observer | 820,46 → 837,10 | 1264,06 → 1267,06 |
| HA mit Observer | 964,76 → 988,72 | 1395,82 → 1401,90 |

Der gemessene End-to-End-Nachteil mit Observer beträgt hier 2,5 % bzw.
0,4 %. Die zusätzliche Verzweigung im Dispatch kostet in dieser Messung
rund 1 µs. Ohne HA ist im MQTT-Gesamtpfad keine entsprechende Zunahme
erkennbar. Für A gibt es keine Child-Gruppierung und keinen SensorLookup.
Ein kleiner Nachteil mit HA ist möglich, eine Ursache für die gesamte
Differenz lässt sich aus den Einzelzeiten nicht belegen.

## Funktionaler Vergleich

`tools/compare_device_processing.py` führt pro Interpreter zwei Prozesse
mit gleichem Hash-Seed, kontrollierter Systemzeit und kontrolliertem
HA-Entity-Timer aus. Nach jedem Schritt vergleicht es getrennte Digests
der geordneten Aufrufe und der Zustände. Erfasst sind der vollständige
CoordinatorRuntimeState einschließlich Cache, Last Seen, 106-Evidenz und
Quellenwahl, Discovery-Mitgliedschaft, geordnete Schlüssel, Entity- und
Unique-IDs, Availability, Messwerte, Enum-Rohwerte, Attribute, Rohdaten,
Plug-Freigabe und HA-States mit allen drei Zeitstempeln. EventBus-Aufrufe
werden synchron vor Weitergabe beobachtet. Zufällige Context-IDs sind
ausgenommen. Ein selbst abmeldender Listener ändert die Daten und
registriert einen anderen Listener erneut. Direkt davor und danach werden
Zwischenstände verglichen. Weitere Schritte umfassen Null und Nullleistung,
Identitätskonflikte, HTTP-Ausfall und Erholung, Entfernung, erneute
Discovery und Stop. HA-Setup und Reload sind zusätzlich Teil der Testsuite.

| Beobachtung je Interpreter | vorher | nachher |
| --- | ---: | ---: |
| identische Schritte | 263 | 263 |
| MQTT-Callbacks | 24.606 | 24.606 |
| HTTP-Callbacks | 32 | 32 |
| HA-State-Writes | 22.864 | 22.864 |
| state_changed | 2.165 | 2.165 |
| state_reported | 20.699 | 20.699 |
| Observer-Vergleichsschritte | 917 | 917 |
| Observer-Speicheranforderungen | 888 | 888 |

Die erste Fassung der Messhilfe vergab synthetische IDs über die aktuelle
Registry-Länge. Bei erneuter Discovery waren dadurch Kollisionen möglich.
Die Endmessung verwendet stabile Zuordnungen und prüft die Eindeutigkeit.
Der zusätzliche L1-Schritt bestätigt 19 State-Changed-Events am Meter.
Die Zähler des Benchmarks stimmen für sämtliche Szenarien und beide
Observer-Modi bei Callbacks, Writes, Events und Availability-Prüfungen
überein. Das belegt Äquivalenz für die geprüften Abläufe. Ein
Langzeitnachweis auf realer Hardware steht aus.

## Prüfungen

- Projektumgebung mit vollständiger Coverage und unveränderten CI-Regeln.
  1.883 bestanden, ein bekannter Skip, 92,35 %. Die gezielten Läufe
  enthalten auch beide Protocol-Observer-Module. Ruff, mypy (43 Module),
  de/en/fr, Release Contract, Hassfest (eine Integration, null ungültig)
  und `git diff --check` bestanden. Für HA-Fixtures und Hassfest waren
  lokale Socket-Rechte außerhalb der Sandbox erforderlich. HACS bleibt
  dem CI-Job in [validate.yml](../../../.github/workflows/validate.yml)
  vorbehalten, da Docker lokal den Socket-Zugriff verweigert.
- Unter HA 2026.12.1 importiert das vorhandene HA-pytest-Plugin das
  entfernte `_clear_logger_overwrites`. Separater Zusatzlauf ohne
  dieses inkompatible Plugin für fünf davon unabhängige Testmodule.
  64 bestanden, eine HA/aiohttp-DeprecationWarning. Beide Benchmarks
  und beide Differentialwerkzeuge laufen dort mit echter HA-Laufzeit.
- Lebensdauertests prüfen je 3 Coordinatoren mit je 4 Discovery-,
  Update- und Entfernungszyklen sowie freigegebene Entity-Weakrefs.
  Performance-Verträge zählen Suchläufe, Snapshot-Identitäten,
  Registry-Durchläufe und Writes ohne Zeitlimits. Ein verschachtelter
  Dispatch konnte im ersten Entwurf einen früheren neuen Treffer
  übersehen. Ein eigener Regressionstest prüft jetzt diesen Fall.

## Reproduktion

Vom Optimierungs-Worktree mit vorhandener .venv ausführen. Die Messhilfe
bleibt im aktuellen Worktree, die beiden Codeversionen werden separat
ausgecheckt. Keine Produktionssysteme erforderlich. Die CPU-Nummern
gegebenenfalls an freie Kerne anpassen. Während der Zeitmessungen keine
anderen Tests starten.

```bash
set -eu
export TMPDIR=/home/fredmin/.cache/tmp
export TEMP="$TMPDIR" TMP="$TMPDIR" PYTHONHASHSEED=0
test -w "$TMPDIR"
findmnt -T "$TMPDIR"
python3 -c 'import tempfile, os; assert tempfile.gettempdir() == os.environ["TMPDIR"]'
export PATH="$PWD/.venv/bin:$PATH"
compat="$TMPDIR/jackery-perf-ha2026.12.1/bin/python"
out=$(mktemp -d "$TMPDIR/device.XXXXXXXX")
git worktree add --detach "$out/before" 2e0730810aa4cc79092273464c9d5f9d00358b8d
git worktree add --detach "$out/optimized" 17bba56ff3736ebc8257688252081bc26a7325af
bench="$PWD/tools/benchmark_device_processing.py"
for stage in before optimized; do
  (
    cd "$out/$stage"
    taskset -c 2 python "$bench" > "$out/device-$stage-3.13.json" &
    pid=$!
    taskset -c 3 "$compat" "$bench" > "$out/device-$stage-3.14.json"
    wait "$pid"
  )
done
for py in python "$compat"; do
  v=$("$py" -c 'import sys; print(sys.version_info.minor)')
  "$py" tools/compare_device_processing.py "$out/before"
  "$py" tools/compare_protocol_observer.py "$out/before"
  for stage in before optimized; do
    (cd "$out/$stage" && taskset -c 1 "$py" tools/benchmark_protocol_observer.py \
      --rounds 3 --count 480) > "$out/observer-$stage-$v.json"
  done
done
for stage in before optimized; do
  (
    cd "$out/$stage"
    export COVERAGE_FILE="$out/$stage.coverage"
    python -c 'import tempfile, os; assert tempfile.gettempdir() == os.environ["TMPDIR"]'
    python -m pytest -q -rs
    ruff check custom_components/jackery tests tools
    mypy custom_components/jackery/
    python tools/check_translations.py
    python tools/check_release_contract.py
  )
  (cd "$TMPDIR/issue-58-hassfest-core" && PATH="$(dirname "$compat"):$PATH" \
    "$TMPDIR/issue-58-ha2026.10/bin/python" -m script.hassfest \
    --integration-path "$out/$stage/custom_components/jackery")
done
python -m pytest -q --no-cov tests/test_{protocol_capture,protocol_discovery,device_processing}.py
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 "$compat" -m pytest -p pytest_asyncio.plugin \
  -p pytest_cov.plugin -q --no-cov \
  tests/test_{protocol_normalization,device_processing,subdevice_entity,child_discovery,coordinator_state}.py
git diff --check 2e07308 HEAD
```

## Einordnung für Issue #76 und die nächsten Phasen

Weniger Arbeit im synchronen MQTT-Pfad ist auch auf dem Raspberry Pi 4
plausibel. Aus diesen x86-Messungen lässt sich keine ARM-Laufzeit ableiten.
Zuordnung, Lookup und Snapshot liegen vor dem in HA gemessenen
Warnfenster. Eine indirekte Wirkung über Allokationen oder Scheduling
bleibt hypothetisch. Die sporadischen 0,934 bis 1,095 Sekunden wurden
nicht erklärt. Dafür wäre eine zeitgleiche passive Messung auf dem Pi
erforderlich.

Phase 3 sollte zuerst attributbedingte Änderungen pro Entity und die
Nutzung von Phasenattributen durch Templates und Automationen erfassen.
Der beobachtete L1-Fall ist ein reproduzierbarer Vergleichspunkt.
Phase 4 muss insbesondere die Wirkung gleicher Writes auf
`last_reported` und `state_reported` berücksichtigen. Beide Schritte
bleiben offen. Aus dem Replay folgt keine Aussage über Recorder-Zeilen.
