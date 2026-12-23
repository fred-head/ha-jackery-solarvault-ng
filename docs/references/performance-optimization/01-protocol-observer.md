# Phase 1 – Protocol Observer und Capture-Persistenz

## Umfang und Ausgangslage

Der Branch `feature/performance-optimization` beginnt auf dem abgerufenen
`origin/main` bei `504a3c7755457d285a1f4d50dbbf12a67cb049cd`. Ein neuer
Worktree isolierte die Messungen von lokalen Diagnoseänderungen. Die
Baseline enthält ausschließlich den Produktionscode dieses Commits.

[Issue #76](https://github.com/fred-head/ha-jackery-solarvault-ng/issues/76)
dokumentiert auf einem Raspberry Pi 4B sporadische Warnungen über 0,934,
1,085 und 1,095 Sekunden bei Smartmeter- und Akkusensoren. Laut
[Audit](../performance-audit-2026-12-08/report.md) misst HA dabei die synchrone
Berechnung von Zustand und Attributen. Die Beobachtung im MQTT-Callback
liegt vor diesem Zeitfenster. Eine Ursache der Warnungen ist weiterhin offen.
Die lokale Nachuntersuchung und der private Diagnose-Build dienten als
Hinweise für Messpunkte. Die hier beschriebenen Werte stammen aus separaten
Offline-Läufen ohne private Instrumentierung.

## Verarbeitung und Kompatibilität

Bisher erzeugte der Capture-Owner vor und nach jedem akzeptierten Envelope
vollständig sortierte Snapshots und verglich die verschachtelten Objekte.
Schon eine gespeicherte Struktur löste zusätzlich bei jeder Nachricht eine
Budgetprüfung mit Snapshot, Storage-Dictionaries und JSON aus. Bei einem
zugelassenen Beispiel folgten erneut die Strukturprüfung und mehrere Kopien
und Serialisierungen des Rings. Bei Befunden planten sowohl die
Payload-Verarbeitung als auch ihr Aufrufer eine Speicherung.

Jetzt bleibt die Topic- und Hostprüfung vor der unveränderten inhaltlichen
Prüfung. Eine lokale Revision in `ProtocolDiscoveryState` erfasst Einträge,
Zähleränderungen, Zeitstempel, verworfene Elemente und Budgetverdrängung.
Nur die Änderung des Tokens ist relevant. Bei saturiertem Zähler kann sich
weiterhin die letzte Beobachtungszeit ändern. Ein gekürztes Child-Array kann
ohne Signal eine Speicherung auslösen. Bei gleicher Revision entfällt die
Strukturprüfung auf Speichergröße. Bei Befunden läuft die Sampling-Logik
auch dann, wenn alle Discovery-Zähler bereits gesättigt sind.

Die beiden Einstiegspunkte planen jeweils höchstens einen verzögerten
Save. Auch abgelehnte und nicht verwertbare Payloads zählen weiterhin.
Ein gesperrtes Zeitfenster erspart den Payload-Hash. Die ersten vier
unterschiedlichen Beispiele, das Stundenintervall, die vier letzten
Digests und der Hash über die vollständigen Bytes bleiben erhalten.
Eine identische Payload bleibt nach Ablauf der Stunde gesperrt, solange
ihr Digest im Fenster liegt.

Bei Restore und neuen Beispielen überprüft der Owner die Sampling-Größe
ohne Eventkopien und entfernt zuerst überzählige Einträge in FIFO-Reihenfolge.
Für kompaktes UTF-8-JSON lässt sich die Gesamtgröße exakt aus den Teilen
berechnen. Der Owner ersetzt die leeren Platzhalter für Rohdaten und Events,
berücksichtigt die Kommas und misst nach jeder Verdrängung die Zähler
erneut. Die Größe des gesamten Event-Arrays wird pro Aufnahme einmal
ermittelt. Es gibt keinen dauerhaften Größen-Cache. Der getrennte
Storage-Snapshot für den tatsächlichen Save bleibt vom Live-Zustand gelöst.

Die Formate bleiben Capture v1 und Discovery v2 mit dem vorhandenen
v1-Leser. Es gelten weiterhin 64 Struktursignaturen, 128 Sampling-Buckets,
100 Events, 4 KiB je Payload, je 32 KiB für Struktur und Sampling,
256 KiB für Raw einschließlich Sampling und 320 KiB gesamt. Die Reihenfolge
der Snapshots, Hostbindung, Redaction, Exportgrenzen, Flush und Clear mit
Schutz gegen ausstehende Saves bleiben erhalten. Siehe
[Discovery-Vertrag](../protocol-discovery.md). Es gibt keine Änderungen an
Routing, Plattformen, IDs, Entitäten, HA-Writes oder Integrationsversion.

Die lokale HA-Implementierung von `Store` in 2026.12.1 ruft bei
`serialize_in_event_loop=False` auch die verzögerte Datenfunktion im
Worker auf. Diese liest Live-Zustand. Eine sichere Übergabe bräuchte
vorher einen konsistenten, abgetrennten Stand und eine entsprechende
Koordination mit Flush und Clear. Der bisherige Store-Lebenszyklus
bleibt erhalten. Es gibt keine neuen Tasks, Locks, Timer oder Threads.

## Messverfahren

Gemessen am 19.12.2026 unter Linux x86_64 auf einem Intel Core i3-9100T
mit vier logischen CPUs, Prozess auf CPU 2, `PYTHONHASHSEED=0`.
Die Projektumgebung nutzt Python 3.13.5 mit HA 2026.2.3, der zusätzliche
Lauf Python 3.14.10 mit HA 2026.12.1. Je Szenario und Version gab es
480 Aufwärmnachrichten und drei Durchgänge zu 480 Messungen, insgesamt
23.040 Zeitmessungen je Interpreter und Stand. Die beiden Läufe verwenden
dieselbe Benchmark-Datei. Der optimierte Produktionsstand ist `c936b01`.

Die Eingaben und Vorbelegungen entstehen außerhalb der Zeitmessung.
Der Benchmark ruft den echten Capture-Owner mit bereits geparsten
synthetischen Nachrichten auf. Ein Store-Ersatz zählt Anfragen. Broker,
HA-Dispatch, Datei-I/O und tatsächliches späteres Speichern fehlen.
Deaktiviert misst nur die leere Verzweigung des Harness. Die Prüfung
am echten Coordinator erfolgt im Test. `perf_counter_ns` misst die
Wandzeit, `thread_time_ns` umschließt zusätzlich beide Wandzeitabfragen.
Der Durchsatz verwendet die Summe der Wandzeiten. Perzentile beziehen
sich auf alle Messungen, P95 und P99 auf den nächsten Rang nach oben.
GC-Callbacks erfassen Anzahl und Dauer je Generation während der Messung
mit unveränderten GC-Einstellungen.

Bekannte Nachrichten enthalten `batSoc` und `pvPw`. Der Mix beginnt mit
32 Signaturen und wiederholt sieben Nachrichten mit Hoststatus, Shelly
Pro 3EM und zwei Akkus in den Typen 2, 101, 102, 106, 107, 23 und 23.
Neue Signaturen, zugelassene Beispiele und übergroße Payloads starten
alle 48 Nachrichten mit leerem Zustand. Die übrigen Szenarien starten
pro Durchgang neu. Der Ring startet bei 100 Events, das Raw-Budget mit
60 vorangegangenen großen Beispielen und das Strukturbudget mit 48
verschachtelten Varianten. Assertions prüfen die beabsichtigte Sättigung.
Der wiederholte Befund trifft auf 64 vorhandene Signaturen. Identische
Payloads und wechselnde Payloads im gesperrten Intervall sind getrennt.

## Gemessene Ergebnisse

Wandzeit P50 in µs pro Nachricht. Ersparnis aus ungerundeten Medianen.
Die JSON-Dateien enthalten je Szenario auch P95, P99, Maximum, Summen,
Thread-CPU, Nachrichten/s, Operationen, Speicher und GC.

| Szenario | 3.13 vorher | 3.13 nachher | Δ µs | weniger | 3.14 vorher | 3.14 nachher | Δ µs | weniger |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `disabled` | 0.091 | 0.090 | 0.001 | 1.10 % | 0.087 | 0.084 | 0.003 | 3.45 % |
| `empty` | 14.655 | 6.886 | 7.769 | 53.01 % | 14.426 | 6.739 | 7.687 | 53.29 % |
| `known` | 35.999 | 6.729 | 29.270 | 81.31 % | 33.007 | 6.754 | 26.253 | 79.54 % |
| `known10` | 99.525 | 6.748 | 92.776 | 93.22 % | 94.442 | 6.856 | 87.586 | 92.74 % |
| `known32` | 243.887 | 6.758 | 237.129 | 97.23 % | 235.007 | 6.814 | 228.194 | 97.10 % |
| `known64` | 456.875 | 6.677 | 450.198 | 98.54 % | 440.434 | 6.780 | 433.654 | 98.46 % |
| `repeat` | 475.047 | 315.226 | 159.821 | 33.64 % | 456.450 | 309.289 | 147.161 | 32.24 % |
| `new` | 947.058 | 502.072 | 444.986 | 46.99 % | 843.456 | 451.796 | 391.660 | 46.44 % |
| `identical` | 55.191 | 43.473 | 11.718 | 21.23 % | 49.636 | 38.964 | 10.672 | 21.50 % |
| `sampled` | 55.245 | 42.462 | 12.783 | 23.14 % | 49.906 | 38.255 | 11.651 | 23.35 % |
| `admitted` | 312.872 | 177.910 | 134.962 | 43.14 % | 285.717 | 162.408 | 123.309 | 43.16 % |
| `full` | 780.745 | 397.234 | 383.512 | 49.12 % | 697.588 | 353.456 | 344.132 | 49.33 % |
| `raw_budget` | 4011.319 | 1442.322 | 2568.997 | 64.04 % | 2698.690 | 970.493 | 1728.197 | 64.04 % |
| `oversize` | 1579.574 | 822.912 | 756.662 | 47.90 % | 1080.477 | 570.991 | 509.486 | 47.15 % |
| `structure_budget` | 576.149 | 479.058 | 97.091 | 16.85 % | 564.928 | 469.384 | 95.543 | 16.91 % |
| `mixed` | 250.209 | 8.296 | 241.913 | 96.68 % | 240.098 | 8.002 | 232.096 | 96.67 % |

[3.13 vorher](before-3.13.json) · [3.13 nachher](optimized-3.13.json) ·
[3.14 vorher](before-3.14.json) · [3.14 nachher](optimized-3.14.json)

### Aufrufe und Speicher

Jeweils separate Durchläufe für Aufrufzähler und für `tracemalloc`.
Die folgende Tabelle zeigt Summen über die angegebene Stichprobe unter
Python 3.14. „Storage“ zählt `to_storage`, „Budget“ die Strukturprüfung,
„Raw“ vollständige `_raw_storage`-Aufbauten und „Save“ die Anforderungen
an `async_delay_save`. „JSON“ enthält auch kleine Identitäts- und
Größenberechnungen. Der Peak ist der Median der zusätzlich belegten
Python-Bytes über dem Stand unmittelbar vor dem einzelnen Aufruf.
Er umfasst auch neue bleibende Daten und Messaufwand. Er misst weder
RSS noch die Gesamtzahl aller Allokationen.

| Szenario | n | Snapshot | Storage | JSON | Budget | Raw | Save | Peak in Bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `empty` | 96 | 192 → 0 | 0 → 0 | 0 → 0 | 96 → 0 | 0 → 0 | 0 → 0 | 912 → 616 |
| `known64` | 96 | 288 → 0 | 96 → 0 | 96 → 0 | 96 → 0 | 0 → 0 | 0 → 0 | 51183 → 584 |
| `repeat` | 96 | 288 → 96 | 96 → 96 | 288 → 288 | 96 → 96 | 0 → 0 | 192 → 96 | 51310 → 43950 |
| `new` | 48 | 240 → 96 | 144 → 96 | 336 → 336 | 96 → 48 | 144 → 0 | 96 → 48 | 68682 → 28733 |
| `full` | 96 | 480 → 192 | 288 → 192 | 672 → 672 | 192 → 96 | 288 → 0 | 192 → 96 | 95037 → 63227 |
| `raw_budget` | 96 | 480 → 192 | 288 → 192 | 768 → 864 | 192 → 96 | 384 → 0 | 192 → 96 | 547087 → 531359 |
| `mixed` | 96 | 288 → 0 | 96 → 0 | 96 → 0 | 96 → 0 | 0 → 0 | 0 → 0 | 24873 → 616 |

Bei 64 Signaturen übertrifft der gemessene Rückgang das 80-%-Ziel auf
beiden Interpretern. Auf 3.14 fällt P99 von 486,92 auf 8,13 µs, P50 der
Thread-CPU von 441,54 auf 7,65 µs und der gemessene Durchsatz steigt
von 2.257 auf 145.752 Nachrichten/s. Unter 3.13 fällt P50 der CPU von
458,02 auf 7,56 µs. Die lokale Voruntersuchung mit etwa 480 bis 498 µs
und ihrem Prototyp mit 7 µs liegt in derselben Größenordnung.
Unbekannte Nachrichten zeigen keinen Anstieg des Medians. Die wenigen
Nanosekunden Differenz bei deaktiviertem Observer fallen ins Messrauschen.

Bei Byteverdrängung steigt die Zahl der JSON-Aufrufe um einen pro
Nachricht. Kleine Messungen von Header und entferntem Event ersetzen
die wiederholte Kodierung des gesamten Rings. Die Laufzeit sinkt um
64 %, die Spitze in diesem Extremfall nur um rund 3 %. Der Ring wird
weiterhin einmal vollständig kodiert. Für tatsächliche Befunde verbleiben
außerdem sortierte Struktur-Snapshots für die exakten Budgetprüfungen.
Eine weitere Optimierung müsste Größen über Restore, Sättigung und
Verdrängung hinweg konsistent halten. Der einzige neue dauerhafte Zustand
ist eine Revisionszahl pro Discovery-Instanz.

### Garbage Collection und Grenzen

Über die gemessenen Intervalle aller Szenarien ergaben sich folgende
Collections in den Generationen 0/1/2 und summierte GC-Zeiten.

| Python | Vorher | Nachher |
| --- | --- | --- |
| 3.13 | 3/0/0 in 0,434 ms | 3/0/0 in 0,518 ms |
| 3.14 | 0/1/1 in 41,723 ms | 1/1/0 in 1,457 ms |

Alle Collections fielen in das Szenario mit neuen Signaturen. Der einzelne
Gen-2-Lauf dominiert die Baseline auf 3.14. Die Stichprobe erlaubt keine
zuverlässige Aussage über GC-Pausen. Weniger temporäre Objekte können
den Druck auf den Allocator verringern. Die Auswirkung auf einen lange
laufenden HA-Prozess auf ARM64 hängt von Nachrichtentakt, Befunden,
Heap und den übrigen Integrationen ab. Die Signaturzahl auf dem Pi
ist unbekannt. Es gab keinen Lasttest auf Produktion. Ein direkter
Effekt auf die Warnungen in #76 ist nicht belegt.

## Äquivalenz und Prüfungen

Der Vergleich verwendet getrennte Interpreterprozesse für beide Stände,
feste Zeitstempel und synthetische Nachrichten. Die vorhandenen JSON-Fixtures
unter `tests/fixtures/upgrades` beschreiben Registry-Upgrades. Für diesen
Replay wurden die Nachrichtenkontexte der Discovery-Tests und die Sequenz
der lokalen Voruntersuchung nachgebildet. Der Vergleich prüft nach jedem
Schritt einen SHA-256-Digest über die geordnete JSON-Darstellung von
Rückgabe, Signalen, Discovery-Snapshot, Raw-Snapshot und Speicherzustand
einschließlich Zählern, Digest-Fenstern und Bucket-Reihenfolge.
Er enthält ungültige Bytes, fremde Topics, Typabweichungen, Limits,
Wiederholungen, Zeitrücksprünge, Flush/Restore und Clear.

Auf beiden Interpretern stimmten 917 von 917 Schritten überein.
Die Save-Anfragen sanken von 1.765 auf 888, im ursprünglichen Abschnitt
von 411 auf 207 bei 210 Schritten. Das Maximum sank von zwei auf eine.
HA kann mehrere Anfragen zusammenfassen. Dateizugriffe wurden nicht gemessen.

Die neuen Tests prüfen die Mutation auch ohne Signal, gesättigte Zähler,
Zeitstempel, alle Overflow-Klassen, Sampling-Grenzen, vermiedene Aufrufe,
exakte UTF-8-Bytegrenzen mit wechselnden Ziffernlängen, Reihenfolge beim
Verdrängen, deaktivierte Beobachtung und die Lebensdauer bis zum Stop,
Reload und Clear. Die bestehenden Tests zur v1-Migration, Hostbindung,
Redaction und zum Schutz vor verspäteten Saves liefen mit.

| Prüfung | Baseline | Endstand |
| --- | --- | --- |
| pytest mit Coverage | 1.849 bestanden, 1 Skip, 92,01 % | 1.865 bestanden, 1 Skip, 92,23 % |
| Observer-Tests mit `--no-cov` | Teil der Suite | 113 bestanden |
| Ruff, mypy, Übersetzungen de/en/fr, Release Contract | bestanden | bestanden |
| Hassfest, lokaler Core `357cae5`, HA 2026.10.4 und Ruff 0.17.6 | 1 Integration, 0 ungültig | 1 Integration, 0 ungültig |
| HACS | Docker-Zugriff verweigert | weiterhin lokal nicht verfügbar |

Auf der Baseline gab es keine fehlgeschlagenen Tests. Der Skip in
`test_official_residue.py` betrifft die neuere HA-API für
`ChildDeviceEntry`. Der erste isolierte Testlauf hing bei der HA-Fixture.
Die vollständigen Läufe erfolgten außerhalb der Sandbox. Hassfest
benötigte ebenfalls lokale Socket-Rechte und eine neuere Ruff-Version
als die Projektumgebung. Die HACS-Action bleibt als CI-Prüfung offen.

## Reproduktion

Vom Repository aus mit vorhandener Projekt-`.venv`, den beiden
angegebenen Commits und einem freien CPU-Kern ausführen. Auf dem
Entwicklungshost ist die zusätzliche HA-Umgebung bereits vorhanden.
Für eine neue Projektumgebung zuerst `uv sync --frozen --group test --group lint`
nach der Prüfung des temporären Verzeichnisses ausführen. Den
uv-Cache unter `~/.cache/uv` belassen.

```bash
set -eu
export TMPDIR=/home/fredmin/.cache/tmp
export TEMP="$TMPDIR" TMP="$TMPDIR" PYTHONHASHSEED=0
test -w "$TMPDIR"
findmnt -T "$TMPDIR"
python3 -c 'import tempfile, os; assert tempfile.gettempdir() == os.environ["TMPDIR"]'
project="$PWD/.venv/bin/python"
compat="$TMPDIR/jackery-perf-ha2026.12.1/bin/python"
out=$(mktemp -d "$TMPDIR/observer.XXXXXXXX")
git worktree add --detach "$out/before" 504a3c7755457d285a1f4d50dbbf12a67cb049cd
git worktree add --detach "$out/optimized" c936b011d0507847a8a707771cab3e3c970fe97d
bench="$out/optimized/tools/benchmark_protocol_observer.py"
for stage in before optimized; do
  for py in "$project" "$compat"; do
    version=$("$py" -c 'import sys; print(sys.version_info.minor)')
    (cd "$out/$stage" && taskset -c 2 "$py" "$bench" --rounds 3 --count 480) \
      > "$out/$stage-3.$version.json"
  done
done
for py in "$project" "$compat"; do
  (cd "$out/optimized" && "$py" tools/compare_protocol_observer.py "$out/before")
done
export PATH="$PWD/.venv/bin:$PATH"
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
done
(cd "$out/optimized" && "$project" -m pytest -q --no-cov tests/test_protocol_{capture,discovery}.py)
git diff --check 504a3c7 c936b01
for stage in before optimized; do
  (cd "$TMPDIR/issue-58-hassfest-core" && PATH="$(dirname "$compat"):$PATH" \
    "$TMPDIR/issue-58-ha2026.10/bin/python" -m script.hassfest \
    --integration-path "$out/$stage/custom_components/jackery")
done
```

Der Benchmark lädt den zu messenden Produktionscode aus dem aktuellen
Arbeitsverzeichnis. Die Baseline benötigt keine Kopie des Skripts. Die
Ergebnisdateien liegen unter `$out`. Laufzeiten einzelner Operationen
variieren mit CPU, Systemlast und Interpreter. Zeitgrenzen sind kein
CI-Kriterium. Für HACS gilt der Job `validate` in
[`validate.yml`](../../../.github/workflows/validate.yml).

## Nächster Schritt

Für Phase 2 zuerst Gerätesuche und Kopien je Nachricht und Gerät getrennt
messen. Cache-Isolation und Reihenfolge der Updates müssen erhalten
bleiben. Attributumfang und HA-Writes gehören zu späteren Phasen.
