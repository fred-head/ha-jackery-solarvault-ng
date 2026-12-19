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
Der Selbstvergleich auf beiden Interpretern ergab 262 identische Schritte.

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
| `_entity_keys_for_subdevice` | 3 Scans, 108 Listener je Child, jeder Listener dreimal | 49,90 / 296 | O(DN), Reihenfolge, Ersetzungen, HTTP |
| `_update_subdevice_availability` | einmal, 3 Child-Prüfungen plus Zuordnung | 54,24 / 416 | Startfrist und Recovery können Writes auslösen |
| `child_is_available` | insgesamt 27, davon 1 für Energie und 23 im Dispatch | in jeweiligen Phasen | O(1) je Prüfung, Uhr und last_seen können wechseln |
| `_check_for_new_plugs` | einmal inkl. Availability, ein bekanntes Meter klassifiziert | 58,19 / 472 | O(M) zusätzlich, Plug-Alias verdoppelt Arbeit, Reihenfolge bestimmt Discovery |
| `_calculate_energy_flow` | einmal inkl. vollständiger Normalisierung, unabhängig von N | 12,77 / 3360 | O(Hostfelder + M), Null-Aliase und Quellenpriorität |
| `JackerySubDeviceSensor._update_from_coordinator` | 19 Suchen je Meter, eine je Sensor | 0,38 / 416 je Suche | O(M), erstes sn oder deviceSn, Listenaustausch |
| `dict(my_plug)` | 19 Kopien je Meter, eine je Sensor, 15.808 B gebunden | 0,27 / 864 je Kopie | O(K), Isolation auch bei fehlendem Messwert |
| Meter-Dispatch ohne HA | 19 Callbacks inkl. Zeitprüfung, Suche und Kopie | 38,75 / 1120 | zusätzlich 4 Akku-Callbacks im Gesamtdispatch lesen direkt per Schlüssel |
| `JackeryPlugSwitch` | nur Szenario D, vier Switches, je eine Snapshot-Kopie | 8,21 für alle vier | erneuter Live-Lookup in `_plug_item` für aktuelle Freigabe |
| `_distribute_data` | einmal, 108 Callbacks, 103 Writes bei wiederholtem Hoststatus | 139,55 / 1824 ohne HA | O(N) plus Suchen, HA aktualisiert auch last_reported |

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
