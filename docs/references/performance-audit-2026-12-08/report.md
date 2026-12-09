# Performance- und Regressionsanalyse: Jackery v3.1.1–v3.1.3

Analyse: 08.12.2026. Auftrag ausschließlich analytisch. Ausgangs-HEAD und Tag v3.1.3: `ae99b749f06fff535bb51137db3c599c45beab80`. Der Git-Arbeitsbaum war zu Beginn sauber. Produktivcode, bestehende Tests, Abhängigkeiten und produktive HA-Instanz wurden nicht verändert. Keine Commits, externen Nachrichten oder Releases.

## 1. Executive Summary

**Ein neuer Fehler im laufenden MQTT-/Sensor-Update-Code zwischen v3.1.1 und v3.1.2 ist nicht nachweisbar: Dieser Code ist bytegleich. Eine indirekte Änderung des Laufzeitbestands durch die korrigierte Child-Migration ist dagegen reproduziert. Die Ursache der sporadischen Warnings bleibt offen.**

Die wichtigsten Ergebnisse, nach Bedeutung für die Interpretation der Warnings:

1. **CONFIRMED:** HA Core 2026.11.3 misst bei dieser Warning ausschließlich die synchrone Berechnung von State und Attributen. Die Uhr ist `time.time()`, die Grenze liegt bei **mehr als 0,4 s**. MQTT-Verarbeitung, Observer, Cache-Merge, Coordinator-Dispatch und Jackery-Wertkonvertierung davor sind außerhalb; das Schreiben in die HA State Machine und Recorder-Verarbeitung danach ebenfalls. Die Warning ist pro Entity-Objekt einmalig unterdrückt [H1].
2. **CONFIRMED:** Jeder akzeptierte Status-/Event-Envelope durchläuft den globalen MQTT-Fan-out. Bereits bekannte Sensorwerte werden häufig ohne Änderungsprüfung erneut geschrieben. Smartmeter-Sensoren kopieren und durchsuchen auch bei fremden Updates erneut ihre gecachten Gerätedaten. Das ist älteres Verhalten [S1–S6], kein neuer v3.1.2-Code.
3. **CONFIRMED, bedingt auf Registry-Ausgangslage:** Vorhandene Battery-`cloudfirmware`-Registry-Einträge können unter v3.1.1 die erneute Erstellung der gesamten betroffenen Battery-Sensorgruppe verhindern. v3.1.2 beseitigt genau diesen Blocker. Mit zwei Batteries sind dadurch **vier zusätzliche MQTT-Energiesensoren/-Listener** möglich; die separat angebundenen Firmware-Sensoren sind keine MQTT-Listener [S7–S10]. Der Registry-Harness reproduziert diesen Unterschied für alte und bereits gescopte IDs.
4. **HYPOTHESIS:** Dieser Bestandszuwachs könnte einen älteren Schwachpunkt stärker sichtbar machen. Es fehlen aber v3.1.1-Diagnostik, frühere Listenerzahlen und Registry-/Reload-Historie aus Produktion. Der mögliche Zuwachs ist relativ klein und erklärt aus sich heraus keine einzelne State-/Attributberechnung von rund einer Sekunde.
5. **CONFIRMED:** Der Observer hat synchronen Aufwand vor der Raw-Sampling-Entscheidung und kann bei neuen Captures zusätzliche Serialisierungsspitzen erzeugen. v3.1.3 reduziert bestimmte Shelly-Fehlklassifikationen, enthält aber keine allgemeine neue Sampling-/Speicheroptimierung [S11–S14]. **Seine Kausalität für die Warnings ist nicht belegt.**
6. **NOT REPRODUCED / eingeschränkter Testumfang:** Die Offline-Messungen zeigen keinen belastbaren neuen Verarbeitungskostensprung zwischen den drei Tags bei gleicher Konfiguration. Sie ersetzen weder den HA-2026.11.3-State-Write noch eine Langzeitmessung auf ARM64. Die tatsächliche Warning wurde mit diesem Harness nicht ausgeübt.

Die System-Monitor-Korrelation von 1.220 ms zusätzlicher Intervallzeit mit 1.095 ms Entity-Berechnungsdauer ist ein wichtiger Anlass für gemeinsame Zeitmessungen. Sie unterscheidet noch nicht zwischen GC, Thread-/Prozessunterbrechung, Uhrkorrektur oder anderem synchronem Aufwand. Weder „Jackery blockiert den Event Loop“ noch „eine andere Integration ist schuld“ ist damit bewiesen.

## 2. Tatsächliche Release-Unterschiede

### Untersuchte Git-Refs

| Tag | Aufgelöster Commit | Tatsächlicher Produktiv-Diff zum Vorgänger |
| --- | --- | --- |
| v3.1.1 | `9f02ac34c3526d8dc4c72fd2d900cff3f9b93fcf` | Gegen v3.1.0: zwei Optionsfelder optional statt erforderlich; Texte/Metadaten. Keine Änderung des laufenden Sensor-/Dispatch-Codes. |
| v3.1.2 | `54be6e018cd3ca9d6440d5ec71de3f13d43292f6` | `_known_field()` akzeptiert `sensor` + `battery` + `cloudfirmware`; Manifest-Version. Dazu Changelog und Migrationstests. |
| v3.1.3 | `ae99b749f06fff535bb51137db3c599c45beab80` | Observer-Kontextfelder `funForm`, `schePhase`, Type-23-Smartmeter-Subtyp 2; Diagnoseadapter/-schema und Cloud-Listener-Introspektion; Manifest-Version. Dazu Tests und Dokumentation. |

Die Vergleiche erfolgten mit `git diff v3.1.1 v3.1.2` und `git diff v3.1.2 v3.1.3`, nicht anhand von Release-Texten. `sensor.py` hat in allen drei Tags denselben SHA-256:

```text
5da426e94189ee51d96fdfb1144dba756db8c94cb7b00f52cbbe6de38307e664
```

Auch `protocol_capture.py`, `coordinator_state.py`, die untersuchten Plattformdateien, Transport und Sensordefinitionen sind in den drei Tags unverändert; vollständige Prüfsummen: [Release-Quellmanifest](release-source-manifest.json).

v3.1.3 ergänzt `CloudFirmwareMonitor.listener_count`/`has_listener`, verändert aber weder Listenerregistrierung noch Cloud-Pollintervall. Die zusätzlichen Registry-Konsistenzprüfungen laufen beim Abruf der Diagnostik, nicht bei jeder MQTT-Nachricht [S15]. Das kann einen Diagnoseabruf verteuern, ist aber keine neue dauerhafte MQTT-Arbeit. Ein Diagnoseabruf zur Zeit einer Produktionswarning ist nicht dokumentiert.

### Herkunft des relevanten älteren Verhaltens

`git blame`/Tagvergleich zeigen:

| Verhalten | Historische Evidenz |
| --- | --- |
| Globaler Fan-out | Bereits v3.0.0, `sensor.py:_distribute_data`, Zeile 1368; die heutige Callback-Auswahl stammt aus `806a91be` vom 11.09.2026. |
| Suche pro Child-Sensor | `b9721d9b` vom 26.01.2026; heutige Suchzeile 2165 enthält Anpassungen aus `a947e438`. |
| `dict(my_plug)` pro Sensor | `88b67acd` vom 02.02.2026; auch v3.0.0, Zeile 2098. |
| Wiederholter Expansion-Energy-Write | `1f9a15be` vom 10.07.2026; heute Zeilen 2143–2157. |
| Opt-in Discovery / persistentes Sampling | `136a828` vom 20.09.2026 / `7cf29b1` vom 28.10.2026. |
| Cloud-Firmware-Sensoren | `e5c8b90` vom 27.11.2026, bereits Bestandteil v3.1.0. |
| Reduzierte Observer-False-Positives | `5ba35e4` vom 27.11.2026, bereits Bestandteil v3.1.0 und damit aller drei untersuchten Tags. |

Das Vorhandensein in einem früheren Tag belegt die Implementierung, nicht deren damalige Aktivierung oder Last auf der Produktionsinstanz. Zwischen Tag-Erstellung, Release-Veröffentlichung und Installation wird unterschieden; der genaue v3.1.2-Installationszeitpunkt bleibt unbekannt.

Die gelieferte Chronik wurde unverändert als Beobachtung berücksichtigt: Veröffentlichung v3.1.2 am 28.11. um 09:30; erste dokumentierte Warning am selben Tag um 19:28, weitere am 30.11. um 13:28 und 02.12. um 15:37; Solar Forecast ML am 02.12. um 19:13 deaktiviert; weitere Warnings unter v3.1.3 am 07.12. gegen 23 Uhr und 08.12. gegen 10:53. Ohne Installations-/Restartzeitpunkte und vergleichbare Beobachtungsdauer vor v3.1.2 lässt sich daraus keine versionsabhängige Ereignisrate berechnen. Für die spätere v3.1.3-Phase wurde keine genaue HA-Core-Version angegeben; die geforderte Quellenprüfung gilt gezielt für den ersten Diagnosestand 2026.11.3.

## 3. Auswirkungen auf Laufzeit und Registries

### Was der v3.1.2-Migrationsfix tatsächlich ändert

`migrate_child_identities()` läuft bei jedem Setup vor den Plattformen. Es untersucht auch deaktivierte, bereits gescopte und anderweitig mit dem Child verknüpfte Registry-Zeilen. Ein unbekanntes Feld kann den gesamten Plan dieses Childs blockieren; die anderen Childs bleiben grundsätzlich separat behandelbar [S7, S8].

Die Cloud-Firmware-Entity verwendet schon seit v3.1.0 die gescopte Battery-ID mit Feldtoken `cloudfirmware`. Unter v3.1.1 war dieser Token bei der Migration nicht als Battery-Sensorfeld anerkannt. Ein solcher vorhandener Eintrag führt zum Konflikt `unknown-or-mismatched-entity-id`; `child_identity_allowed()` verhindert anschließend Ersatz-/Neuerstellung. v3.1.2 akzeptiert den bekannten Diagnoseeintrag im exakt passenden Kontext. Andere Konflikte, etwa fremde Eigentümerschaft oder unbekannte andere Felder, bleiben wirksam [S7–S10].

**Reproduziert mit echten HA-Testregistries und synthetischen Geräten:**

| Ausgangslage, jeweils zwei Batteries + ein Meter | v3.1.1: Battery-Sensorobjekte | v3.1.2 | v3.1.3 | Meter-Sensorobjekte |
| --- | ---: | ---: | ---: | ---: |
| Legacy-IDs ohne Cloud-Firmware-Zeilen | 4 | 4 | 4 | jeweils 19 |
| Legacy-IDs mit Cloud-Firmware-Zeilen | 0, beide Batteries blockiert | 4 | 4 | jeweils 19 |
| Gescopte IDs ohne Cloud-Firmware-Zeilen | 4 | 4 | 4 | jeweils 19 |
| Gescopte IDs mit Cloud-Firmware-Zeilen | 0, beide Batteries blockiert | 4 | 4 | jeweils 19 |

Je Tag vier Szenarien erfolgreich ausgeführt. Alle ursprünglichen Entity-IDs und die Menge der Registry-Einträge blieben im Probe erhalten. Der Probe misst freigegebene Sensorobjekterstellung; er richtet keine vollständigen HA-Plattformen oder Cloud-Polls ein. Harness: [registry_probe.py](registry_probe.py); Resultate: [registry-results.json](registry-results.json). Ergänzend deckt der bestehende Test `test_battery_cloud_firmware_entity_does_not_block_child_migration` den reparierten Fall ab [T1].

### Persistente und nicht persistente Effekte

Die Migration kann Device-Identifier und Entity-Unique-IDs in bestehenden Zeilen ändern. Dabei bleiben `entity_id`, Zuordnung und individuelle Einstellungen für reguläre erfolgreiche Pläne erhalten. Die Änderung setzt **kein** `disabled_by` zurück und aktiviert keine vom Nutzer deaktivierte Entity. Runtime-Listener entstehen erst durch `async_added_to_hass()` der tatsächlich hinzugefügten Entities [S8–S10]. Ein Registry-Eintrag, dessen `disabled_by` leer ist, beweist alleine noch kein vorhandenes Runtime-Objekt.

Das Migrationsergebnis samt Blockliste ist Laufzeitzustand; es gibt keinen einmaligen Versionsmarker als vollständigen Migrationsnachweis. Ein Downgrade auf v3.1.1 kann nach erneutem Setup weiterhin vorhandene gescopte Firmware-Zeilen erneut ablehnen. Ein Downgrade mit veränderter Registry wäre deshalb kein sauberer Vergleich gleicher Last. Registry-Dateien dürfen für eine Reproduktion nur in getrennten Testumgebungen geklont werden.

Eine frische Installation ohne vorhandene Child-Zeilen wird zunächst nicht von diesem Fall blockiert. Werden dabei Cloud-Firmware-Zeilen erzeugt, kann erst das nächste Setup unter v3.1.1 den Block auslösen. „Neuinstallation gegen Migration“ muss daher mindestens Erststart und zweiten Start unterscheiden. Bereits migrierte Installationen sind wegen ihrer gescopten Cloud-Zeilen ebenfalls betroffen; das Problem ist nicht auf alte ID-Formate beschränkt.

### Einordnung der Bestandszahlen

Der aktuelle Definitionsbestand ergibt bei genau der beschriebenen Ausstattung folgende konsistente Rekonstruktion [S5, S6, S9, S10, S16]:

| Gruppe | Registry | Aktiviert / MQTT-Listener bei Standardauswahl |
| --- | ---: | --- |
| Host-Sensoren | 76 | 72 MQTT; vier standardmäßig deaktiviert |
| Work-Mode-Sensor | 1 | 1 MQTT |
| Smartmeter-Sensoren | 19 | 19 MQTT |
| Zwei Expansion Batteries | 4 | 4 MQTT |
| Hauptgerät-Switches / Numbers / Selects | 5 / 5 / 2 | 12 MQTT |
| Cloud-Firmware Host + zwei Batteries | 3 | separat am Cloud-Monitor |
| Reboot-Button | 1 | kein MQTT-Listener |
| **Summe** | **116** | **112 aktiviert, davon 108 MQTT** |

Diese Übereinstimmung ist keine rückwirkende Messung des Produktionsbestands. Sie spricht gegen die Notwendigkeit, die 108 Listener durch einen Listener-Leak erklären zu müssen. Dass historisch keine doppelten/liegengebliebenen Objekte existierten, ist damit nicht bewiesen. Die automatische HTTP-Zielauswahl erkennt nur `devType=3, subType=5` (HTO907A), nicht den Shelly mit Subtyp 2; ein Shelly allein erzeugt daher über diesen Pfad keine zusätzlichen HTTP-Sensoren [S20]. Die tatsächliche HTTP-Option der Produktion wurde nicht ausgelesen.

Falls zuvor beide Battery-Gruppen tatsächlich blockiert waren und alles andere gleich blieb, beträgt der Zuwachs vier MQTT-Listener: **104 → 108, +3,85 %**. Zusätzlich können wieder zwei separat abonnierte Cloud-Entities entstehen. Der Fix erzeugt keine neue Smartmeter-Sensorgruppe und keinen neuen MQTT-Handler pro Entity.

## 4. Vollständiger MQTT- und Entity-Update-Pfad

```mermaid
flowchart TD
  A[HA MQTT: akzeptierte Nachricht] --> B[callback message_received]
  B --> C[_handle_message: Topic und JSON prüfen]
  C --> D[Host-Aktivität aktualisieren]
  D --> E[Optional: Observer und Raw Capture]
  E --> F[Route und Cache-Merge]
  F --> G[Energiefluss neu berechnen]
  G --> H[Child-Verfügbarkeit und Discovery prüfen]
  H --> I[_distribute_data: registrierte Entities durchlaufen]
  I --> J[Entity liest den gesamten Cache]
  J --> K[Wertkonvertierung und ggf. raw_data-Kopie]
  K --> L[async_write_ha_state]
  L --> M[HA berechnet State und Attribute: Warning-Messbereich]
  M --> N[HA Registry-Abgleich und State Machine]
  N --> O[Events und nachgelagerte Verarbeitung]
```

1. `async_start()` registriert einen mit `@callback` markierten Wrapper für die beiden Host-Status-/Eventtopics. Der Start ist gegen Mehrfachstart geschützt. HA ruft einen solchen Callback direkt im Event Loop auf [S17, H4]. Optionaler Alert-/BMS-Capture hat separate Pfade ohne normalen Fan-out.
2. `_handle_message()` verwirft ungültige Topics, fremde Hosts und nicht parsebare Envelopes. `parse_envelope()` dekodiert JSON, erlaubt etablierte Nested-/Flat-Varianten und bereinigt Child-Arrays. Akzeptierte Envelopes aktualisieren die Host-Aktivität [S1, S18].
3. Der optionale Observer läuft vor dem operativen Routing. Seine Raw-Deduplizierung dedupliziert **nicht** das normale Routing [S1, S11].
4. Routing: Type 23 aktualisiert Host-/Child-Statistik; 101 Child-Arrays; 102 Arrays oder Punktupdate; 106 Full-State mit bestehender Live-Priorität; 107 inkrementellen Hostcache; 123 gegebenenfalls Reauth; sonst normalisierter Merge [S2]. Ein erfolgreicher Envelope läuft anschließend grundsätzlich weiter zu Berechnung, Discovery und Fan-out, auch wenn seine Route keine neuen Messwerte geliefert hat.
5. Cache-Merges prüfen normalerweise keine Gleichheit des Gesamtergebnisses. Type-101-Listen werden nach Seriennummer zusammengeführt; Null-/Incremental-/Alias-Semantik bleibt relevant. `_calculate_energy_flow()` normalisiert zudem erneut den gesamten Cache über eine flache Dictionary-Kopie und berechnet Quellen/abgeleitete Werte erneut [S3, S4, S19].
6. `_check_for_new_plugs()` prüft jedes Mal Verfügbarkeit und durchläuft die vorhandenen Child-Listen. `plugs` und `plug` können dieselbe Liste referenzieren und deshalb beim Discovery-Scan doppelt vorkommen. Membership verhindert im Normalfall doppelte Entity-Erstellung. Die bereitgestellte Ausstattung hat keine Plugs; dieser Alias-Effekt ist daher kein primärer Kandidat für diesen Fall [S4].
7. `_distribute_data()` erstellt eine Liste der registrierten Objekte und durchläuft sie vollständig. Es ruft bei jedem Objekt mit `_update_from_coordinator` den Callback auf, soweit Child-Verfügbarkeit dies zulässt. HTTP-only-Objekte ohne diesen Callback werden übersprungen; offline Childs erhalten keine Cache-Rückbelebung. Online-Childs werden nicht nach dem in der Nachricht betroffenen Gerät gefiltert [S5].
8. Die Entity sucht ihren Wert im **gemergten Cache**, nicht nur im aktuellen Payload. Wenn der relevante Wert früher schon eingetroffen ist, führt auch eine Nachricht eines anderen Geräts häufig zu einem State-Write [S6, S9].
9. `async_write_ha_state()` führt synchron HA-Property-Abfragen, Validierung, Attributaufbau und danach State-Machine-Verarbeitung aus. Erst ein nachgelagertes State-Changed-/Reported-Event erreicht andere HA-Komponenten [H1–H3].

### Redundanz und Skalierung

Es gibt **einen** regulären `_distribute_data()`-Aufruf am Ende jedes erfolgreichen `_handle_message()`-Durchlaufs, keinen gefundenen zweiten globalen Dispatch pro Route. Zusätzlich sind begründete Einzelwrites durch Verfügbarkeitsübergänge möglich. Der periodische Polltimer kann bei veränderter Quellenwahl zwei abgeleitete Host-Sensoren aktualisieren; HTTP hat einen getrennten Dispatch [S1, S5, S20].

Eine inhaltlich identische erneut empfangene Nachricht wird erneut geparst, gemergt, berechnet und verteilt. Es gibt im operativen Pfad keine Inhalts-/Message-ID-Deduplizierung. Der Code beweist aber **keinen doppelten Empfang desselben Brokerpakets**. QoS 1, Geräteantworten, Geräte-Pushes oder ein anderer Publisher müssen auf Transportebene gezählt werden; gleiche Nutzdaten sind noch kein Transportduplikat.

Mit `N` Listenern, `D` bekannten Childs und `M` Geräten in einer ausgewerteten Liste:

| Operation | Aufwand aus dem Code |
| --- | --- |
| Fan-out-Snapshot und Schleife | O(N) |
| Verfügbarkeitsprüfung vor Discovery | O(D × N): `_entity_keys_for_subdevice()` scannt für jedes bekannte Child alle Listener |
| Child-Sensor-Suche | O(M) pro nicht-Battery-Child-Sensor; anschließend flache Kopie der Gerätefelder |
| Expansion-Energy-Lookup | Dictionary-Zugriff pro Sensor, danach Float-/Skalierung |
| Normalisierung/Berechnung | Kopie des Hostcaches, erneute Quellenauswahl und Child-Traversierung |
| Observer | begrenzte Traversierung plus Abhängigkeit von gespeicherten Signaturen/Captures |

Bei drei bekannten Childs und 108 Listenern sind allein in der Availability-Zuordnung etwa **324 Listenerprüfungen pro Nachricht**, plus 108 Fan-out-Iterationen. Die 19 Smartmeter-Sensoren durchsuchen bei einem Meter jeweils nur eine Listenposition. Eine ungünstige Skalierung bei sehr vielen Childs ist theoretisch sichtbar; ein großer Suchaufwand mit genau einem Meter ist damit nicht belegt.

**Rechnung aus den gelieferten Aggregaten, keine zusätzliche Messung:**

* 220.528 Routings / ungefähr 105 h = **0,583 Nachrichten/s** im Mittel.
* Bei dauerhaft 108 aktiven, online erreichbaren MQTT-Listenern: bis zu **23.817.024 Callback-Aufrufe** in dieser Zeit bzw. rund **63/s**. Historische Listenerzahl und tatsächliche Online-Zeit sind dafür Annahmen.
* Vier zusätzliche Battery-Sensoren: bis zu **882.112 zusätzliche Writes**, rund **2,33/s**.
* 19 Meter-Sensoren mit Cachetreffer: bis zu **4.190.032 flache `_raw_data`-Kopien** über den Zeitraum.

Routingzähler sind keine genaue Wire-Rate: verworfene/ungültige Nachrichten fehlen, Alert/BMS laufen getrennt, kurzfristige Bursts sind in diesem Mittel nicht erkennbar. Ausgehende Polls erzeugen außerdem nicht deterministisch genau eine Antwort: der Pollzyklus sendet Status, Settings, drei Child-Kategorien und jeden dritten Zyklus Full-State. Zu den 10 s Wartezeit kommen drei asynchrone 0,5-s-Abstände und Laufzeit hinzu [S20].

## 5. Entity-State-Updates und exakte HA-Warning

### Vergleich der Entity-Klassen

| Klasse / Pfad | Verhalten und Kosten | Lage zum HA-Messfenster |
| --- | --- | --- |
| `JackerySubDeviceSensor`, Battery | Zwei Energy-Sensoren pro Battery; Cache-Lookup, Float und Skalierung, Write bei gültigem Wert ohne Gleichheitsprüfung. Keine `_raw_data`-Kopie im Battery-Pfad. | Lookup/Konvertierung außerhalb; Extra-Attribute innerhalb. |
| `JackerySubDeviceSensor`, Smartmeter | Pro Sensor Listensuche, `dict(my_plug)`, Enum-/Float-Konvertierung und Write bei vorhandenem Feld. | Suche/Kopie/Konvertierung außerhalb. |
| Smartmeter-`extra_state_attributes` | Neues Dict mit 17 Einträgen: Identität/Kommunikation, Subtyp-Label, acht Phasen-/Gesamtleistungen und zwei Modusfelder. Zwischendict bei `update()`. | Innerhalb. Keine Netzwerk-/Dateioperation sichtbar. |
| Battery-`extra_state_attributes` | Gemeinsamer Getter erzeugt ohne `_raw_data` ein leeres Hilfsdict; die sechs Basisattribute plus vier Plug-Fallbackattribute ergeben zehn Einträge, meist `None` bei den Raw-Feldern. | Innerhalb; nicht dieselben Kopierkosten wie beim Meter. |
| `JackerySensor`, Host | Viele Fälle schreiben bei vorhandenem Cachewert erneut; Energie/Power-Umrechnung erneut. Extra-Attribute meist zwei Werte, bei Enum ein Raw-Wert, bei `func_enable` zusätzliche Bitflag-Dicts. | Umrechnung außerhalb; Getter/HA-Aufbereitung innerhalb. |
| Work-Mode-/HTTP-Sensor | Erneuter Write bei gültigem vorhandenem Wert; HTTP separat gepollt und separat verfügbar. | Getter/HA-Aufbereitung innerhalb. |
| Switches/Selects | Überwiegend Write nach Cachetreffer ohne umfassende Gleichheitsprüfung; Follow-Meter-Switch schreibt auch wiederholt „nicht verfügbar“ außerhalb passenden Work Modes. | Verarbeitung außerhalb; HA-Aufbereitung innerhalb. |
| Numbers | Änderungsprüfung berücksichtigt Wert, Verfügbarkeit und dynamische Grenzen. | Positives Vergleichsbeispiel, aber nicht unverändert auf Sensoren übertragbar. |
| Cloud-Firmware / Button | Cloud-Callback am eigenen Monitor; Button kein MQTT-Fan-out. | Eigenständige Trigger. |

Belege: [S6, S9, S10, S16, S21]. Der Konstruktor von `JackerySubDeviceSensor` erbt von `SensorEntity`, nicht `RestoreSensor`; seine `native_value`-Abfrage liest den gespeicherten Wert. Die HA-Sensorbasis prüft u. a. Enums, numerische Werte und Einheiten [H2]. Es wurde kein synchroner Netzwerkzugriff oder lang laufender Algorithmus in den betroffenen Jackery-Gettern gefunden. Das schließt globale Unterbrechungen während dieser kurzen Getter nicht aus.

**Wichtige Semantik:** Die Attribute eines Meter-Energiesensors enthalten auch aktuelle Leistungen. Ein identischer Energiewert bei geändertem Phasenleistungsattribut ist ein legitimes State-Update. Entsprechendes gilt für `comm_state`, Modusattribute, `raw_value`, Verfügbarkeit und Wiederverfügbarkeit. Native-Value-Gleichheit allein wäre ein falscher Filter. Auch Initialisierung, erster Write, erneutes Hinzufügen und etwaige HA-Restoration-/Lifecycle-Zustände müssen bei einem späteren Änderungsschutz berücksichtigt werden.

HA überspringt bei identischem State **und** identischen Attributen bereits die Erzeugung eines neuen normalen Zustandsänderungsobjekts und sendet stattdessen `state_reported` mit aktualisiertem `last_reported`. Die Property-/Attributberechnung wurde dann trotzdem durchgeführt. „Write“ bedeutet daher hier nicht automatisch Recorder-Zeile oder Automationsauslösung [H3]. Ein integrationseigener Filter würde auch die Reported-/Freshness-Semantik verändern.

### Was HA Core 2026.11.3 genau misst

Der öffentliche Quellcode wurde direkt am Tag `2026.11.3` abgerufen und mit SHA-256 gesichert; [Manifest mit URLs und Prüfsummen](ha-source-manifest.json). Es wurde nicht die installierte Entwicklungs-HA-Version als Ersatz für die Quellenprüfung verwendet.

`helpers/entity.py:_async_write_ha_state()`:

```python
state_calculate_start = timer()
(state, attr, original_name, capabilities,
 original_device_class, supported_features) = self.__async_calculate_state()
time_now = timer()
# ... Registry-Abgleich ...
if time_now - state_calculate_start > 0.4 and not self._slow_reported:
    self._slow_reported = True
    # "Updating state for ... took ... seconds"
```

`timer = time.time` steht in Zeile 71. `_slow_reported = False` ist der Default; der erste Treffer setzt ein Instanzattribut. Die Warning ist keine 10-s-Pollingwarning; `SLOW_UPDATE_WARNING = 10` gehört zu `async_device_update()` und ist ein anderer Mechanismus [H1]. Ein Restart/Reload mit neuem Entity-Objekt erlaubt erneutes Warnen. Die seltene Zahl dokumentierter Warnings ist deshalb keine Messung der tatsächlichen Zahl langsamer Berechnungen.

| Im gemessenen Intervall | Außerhalb des Intervalls |
| --- | --- |
| Capability-Attribute und deren Kopien | Wartezeit des MQTT-Jobs vor seinem Aufruf |
| Verfügbarkeit, `state`, Stringformatierung und Sensorbasis-Validierung/-Einheitenkonvertierung | JSON, Observer, Cache-Merges, Energiefluss, Discovery, globaler Fan-out |
| `state_attributes`, Jackery-`extra_state_attributes` und Dict-Merges | Jackery-`_raw_data`-Kopie und Native-Value-Konvertierung vor `async_write_ha_state()` |
| Unit, Icon, Device Class, Name/Friendly-Name-/Registry-Lesezugriffe, Features | Registry-**Schreibabgleich** nach dem zweiten Timer, Customization-Merge |
| Jede Unterbrechung oder Uhrveränderung zwischen beiden Timerablesungen | `states.async_set_internal`, Events, spätere Recorder-/Automationsarbeit |

Die Registry-Schreibprüfung steht zwar vor der Logzeile, aber **nach** `time_now`; sie kann die ausgegebene Dauer nicht direkt erhöhen. Ebenso ist eine davor bereits abgelaufene Observer-Pause nicht nachträglich Teil der Dauer eines späteren State-Writes.

Da der Berechnungspfad synchron ist und kein `await` enthält, läuft ein anderer regulärer Event-Loop-Callback nicht mitten in diesem Abschnitt weiter. Möglich sind dennoch GC im laufenden Python-Aufruf, GIL-/Thread-Einflüsse, OS-Descheduling oder ein Vorwärtssprung der nicht monotonen Systemuhr. Sie werden nicht von CPU-Rechenzeit getrennt. Das sind **HYPOTHESES**, keine auf Produktion gemessenen Ereignisse. Eine reine Warteschlange anderer Callbacks vor dem Start dieses Abschnitts kann die Warning-Dauer dagegen nicht direkt erklären.

### Bewertung der gelieferten Systemdaten

4 % CPU, 36 % RAM, 35 °C und Load 0,27 widersprechen dauerhaft hoher Systemlast. Sie schließen kurze Pausen oder einen kurz beanspruchten Kern nicht aus; 15-s-Aggregation und niedriger mittlerer Druck sind kein Subsekundenprofil. Die gemeinsame Verzögerung von System-Monitor und Entity kann aus einer gemeinsamen Unterbrechung stammen; auch die jeweiligen Zeitbasen sind für einen Uhrkorrekturvergleich zu verifizieren. Es liegen keine synchronen GC-, Thread-CPU-, Scheduler- oder Clock-Offset-Daten vor.

Die Warnings betreffen sowohl Battery- als auch Meter-Sensoren. Das spricht für die Untersuchung ihres gemeinsamen HA-Berechnungspfads; es beweist keine gemeinsame Ursache. Insbesondere trifft die Meter-`dict()`-Kopie auf den Battery-Pfad nicht zu und liegt ohnehin vor der HA-Zeitmessung.

## 6. Observer-Overhead

### Dauerhafter Aufwand

Der aktive `ProtocolDiscoveryCapture.observe()` führt **vor** einer Raw-Sampling-Entscheidung aus [S11–S13]:

* Topic-/Hostprüfung und vollständigen Snapshot der bisherigen Discovery-Buckets.
* Message-/Command-/Gerätekontextprüfung sowie Traversierung von Envelope, Body, Child-Arrays und bekannten PV-Unterobjekten. Mappings sind auf 64 Einträge, Arrays auf 16 Items je Container und unbekannte Strukturformen auf Tiefe 3 begrenzt.
* Pro Strukturprüfung temporäre Listen, Counter und Mismatch-/Shape-Sammlungen. Unbekannte Strukturen erzeugen abstrahierte Schlüssel und JSON-Signaturen.
* `enforce_storage_budget()`: Bei vorhandenen strukturellen Signaturen wird `to_storage()` aufgebaut und JSON serialisiert, um die 32-KiB-Grenze zu prüfen. Das passiert auch, wenn die aktuelle Nachricht keinen neuen Raw-Capture rechtfertigt.
* Zweiten vollständigen Snapshot und Gleichheitsvergleich. Bei gefüllten Signaturbeständen entstehen sortierte Dataclasses/Tuples, selbst wenn anschließend kein Raw-Payload gespeichert wird.

Nur bei Findings folgt `_consider_payload()`. Es serialisiert die Finding-Identität und berechnet SHA-256 sowohl darüber als auch über die **vollständigen** Payloadbytes, bevor Digest-/Zeit-Sampling ablehnen kann. Der 4-KiB-Capturedeckel begrenzt die gespeicherten Bytes, nicht vorheriges JSON-Parsing oder das Hashing der empfangenen Gesamtnachricht. „Sampled out“ bedeutet deshalb nicht „billig vollständig übersprungen“.

Bei zugelassenem Capture kommen Timestampformatierung, Base64 und Eventdict hinzu. `_enforce_limits()` serialisiert mehrfach Strukturen/Sampling/Raw-Store zum Größenvergleich und kann ältere Einträge in Schleifen entfernen. Der Ring ist eine begrenzte Python-Liste mit `pop(0)`, keine `deque`; die Obergrenze ist klein, die wiederholte Store-Serialisierung ist hier der wichtigere messbare Kandidat.

### Grenzen, Persistenz und Lastspitzen

| Grenze / Regel | Wert |
| --- | --- |
| Events | maximal 100, oft weniger wegen Bytebudget |
| Payload pro Event | maximal 4 KiB gespeichert |
| Raw-Storage / Struktur / Sampling / gesamter Store | 256 / 32 / 32 / 320 KiB |
| Sampling-Buckets / Digests je Bucket | 128 / 4 |
| Initialsamples / Abstand weiterer Samples | vier unterschiedliche Beispiele; danach eine Stunde |
| Delayed Save | eine Sekunde, wiederholte Aufrufe werden zusammengeführt/verschoben |

Ein identischer Digest wird weiter abgelehnt, solange er in den letzten vier Digests enthalten ist; eine Stunde allein erzwingt deshalb keinen neuen Capture. `async_delay_save()` kann auch bei abgelehnten Samples aufgerufen werden, weil Zähler aktualisiert wurden. Es bedeutet nicht einen sofortigen Disk-Write pro Nachricht.

Der private HA-Store wird mit dem Standard `serialize_in_event_loop=True` erstellt. Der verzögerte Datenaufbau und die JSON-Aufbereitung laufen in HA 2026.11.3 damit synchron im Event Loop; die eigentliche Datei-I/O wird vom Storage-Unterbau in den Executor ausgelagert [S14, H5]. Diese verzögerte Serialisierung ist ein separater Callback und kann nicht gleichzeitig in der synchronen HA-Entity-Berechnung laufen. Globaler Allokations-/GC-Einfluss bleibt als indirekte Hypothese möglich.

Die frühere Observer-Überarbeitung `5ba35e4` erkennt zusätzliche bekannte Feldkontexte und vermeidet insbesondere die doppelte Expansion-Energy-Fehlklassifikation. Sie spart auf diesem Weg Signaturen, Hashing, Captures und Saves. Die grundlegenden Snapshot-/Traversal-/Budgetprüfungen bleiben. Diese Verbesserung war bereits vor v3.1.1 vorhanden.

v3.1.3 akzeptiert zusätzlich `funForm`/`schePhase` im unterstützten Meterkontext und Type-23-Energien für Shelly `devType=3, subType=2`. Dadurch entfallen entsprechende **neue** Findings/Captures. Historische strukturelle Signaturen bleiben im gespeicherten Zustand erhalten und können ohne Feldnamen nicht rückwirkend reklassifiziert werden. Daher garantiert ein Upgrade keinen sofort leeren oder minimal teuren Observer-Store [S13, D1].

## 7. Benchmarks und Validierung

### Vorgehen und Grenzen

Der separate [Benchmark-Harness](benchmark.py) exportiert `custom_components` jedes Tags per `git archive` in den persistenten Cache und startet je Tag einen frischen Python-Prozess. Er nutzt reale Coordinator-/Entity-Methoden, die aktuelle Definition von 108 MQTT-Listenern, zwei Batteries und einen Shelly-Pro-3EM-Kontext. Nachrichten sind synthetisch, an vorhandene Felder/Tests angelehnt, mit numerischen Nullwerten, unveränderten Werten und selektiv geänderten Leistungen. **Es sind keine aufgezeichneten Originalpakete aus dieser Produktion.** JSON-`null` wird durch bestehende Funktionstests abgedeckt, gehört aber nicht zu diesem Performance-Payloadmix.

Messhost laut `lscpu`: **Intel Core i3-9100T, vier Kerne, x86_64**, dynamische CPU-Frequenz; Linux `6.12.115+deb13.1`. Es wurden lokale Python-Prozesse auf dem Entwicklungshost gemessen, keine laufende PreProd-HA-Containerinstanz. Diese Messung ist daher auch bei ähnlicher Hardware kein vollständiger PreProd-Test.

Szenarien: identische Hostnachricht; wiederholte Mischung aus Host-Type-2, Type-106, Meter-Type-101 und zwei Battery-Type-23; dieselbe Mischung mit wechselnden Host-/Meterleistungen. Der Mix ist gleich gewichtet und kein aus Produktionsdaten abgeleitetes Ratenprofil. 200 Warm-up-Nachrichten pro Szenario gehen der Messung voraus.

Zwei Abgrenzungen sind für jede Zahl zwingend:

* Der HA-State-Write wird durch einen In-Memory-Sink ersetzt, der Native Value, Extra-Attribute, Verfügbarkeit und Select-Option liest und vergleicht. **Keine vollständige HA-Stateberechnung, keine echten Registry-Friendly-Names, State Machine, Recorder, MQTT-Queue oder Automationen.** Die Redundanzzählung ist damit nur ein Native-/Extra-/Availability-Vergleich, kein Beweis, dass ein vollständiger HA-Write entfallen darf.
* Observer-Speicherscheduling ist durch einen Zähler ersetzt. Strukturprüfung, Hashing, Base64 und unmittelbare Budgetprüfungen laufen echt; HA-Timerverwaltung, verzögerte Store-Aufbereitung und Disk-I/O sind nicht in den MQTT-Zeiten enthalten. Eine separate Serialisierungsmessung verwendet Python-`json.dumps`, nicht den exakten HA-JSON-Encoder.

GC bleibt aktiv; `gc.callbacks` misst während der erfassten Nachrichten. Wall-Zeit wird mit `perf_counter_ns()`, Thread-CPU mit `thread_time_ns()` erfasst. Prozentile stammen aus Einzelnachrichten, nicht aus Paketdurchschnittswerten. Aggregierte Tabellen zeigen den Median der drei jeweiligen Lauf-Prozentile, nicht ein gepooltes Perzentil. Reihenfolge der Tags rotiert. Hardware-/Scheduler-Isolation und fest gepinnte CPU-Frequenz fehlen; kleine Unterschiede sind keine belastbare Versionsrangfolge. Kurze separate Validierungsprozesse liefen während eines Teils der ersten Messserie.

### Messserie A: vorhandene Projektumgebung

Python **3.13.5**, HA-Bibliotheken **2026.2.3**, Linux **x86_64**. Pro Szenario/Tag drei Läufe mit jeweils **3.000 Nachrichten**. Gemessen wird `_handle_message()` einschließlich des beschriebenen Sinks. Einheit: **µs pro Nachricht**.

| Szenario, 108 Listener | v3.1.1 P50 / P95 / P99 | v3.1.2 P50 / P95 / P99 | v3.1.3 P50 / P95 / P99 |
| --- | --- | --- | --- |
| Identischer Host, Observer aus | 444 / 484 / 528 | 445 / 486 / 516 | 447 / 487 / 527 |
| Identischer Mix, Observer aus | 409 / 467 / 499 | 413 / 470 / 504 | 413 / 474 / 513 |
| Veränderter Mix, Observer aus | 414 / 469 / 501 | 418 / 475 / 511 | 422 / 499 / 532 |
| Identischer Host, Observer an | 598 / 655 / 710 | 606 / 680 / 749 | 592 / 649 / 691 |
| Identischer Mix, Observer an | 510 / 622 / 663 | 511 / 618 / 671 | 500 / 608 / 650 |
| Veränderter Mix, Observer an | 512 / 624 / 656 | 522 / 641 / 682 | 497 / 606 / 650 |

Der größte einzelne Wall-Wert aller normalen Szenarien lag bei **4,05 ms**. Die Thread-CPU-Perzentile liegen nahe an den Wall-Perzentilen; sie sind in den [vollständigen Ergebnissen](benchmark-results-py313.json) enthalten. Diese Zahlen sind keine Vorhersage für einen Raspberry Pi oder HA-Stateberechnungsdauer.

Im identischen Hostfall erzeugten alle Tags pro Nachricht **103 Sink-Writes**, davon **23 Child-Writes**. Alle 103 hatten nach dem Warm-up die gleichen verglichenen Werte/Attribute. Fünf Numbers schrieben wegen ihrer Änderungsprüfung nicht. Im veränderten Mix blieben pro 3.000 Nachrichten 293.400 von 309.000 Sink-Writes gleich; der genaue Anteil ist vom künstlichen Payloadmix abhängig.

Im Gegenmodell ohne vier Battery-Listener liefen dieselben Payloads weiter durch den Cache. Mit 104 Listenern lagen die Host-P50 bei rund **426–428 µs**, statt **444–447 µs**. Es entfielen genau vier Writes pro Nachricht. Das isoliert einen kleinen realen Zusatzaufwand in diesem Harness; es ist **keine historische v3.1.1-Messung mit nachgebauter Produktionsregistry**.

Observer an/aus unterscheidet sich im identischen Hostfall um ungefähr **145–161 µs P50**. In der v3.1.3-Mischung wurden nach Warm-up plus 3.000 Messnachrichten nur vier statt acht Raw-Samples gespeichert und 637 statt 1.274 relevante Nachrichten ausgesampelt. Das passt zur weggefallenen Meter-Fehlklassifikation. Der künstlich breit befüllte Hostpayload enthält weiterhin Observer-Findings.

GC: In Serie A wurden insgesamt neun Collections während erfasster Szenarien beobachtet, jeweils eine im identischen Hostfall mit Observer pro Lauf; Maximum **34,84 µs**. Es wurde keine Sekundenspitze beobachtet. Der kleine isolierte Heap enthält keinen lang laufenden HA-Gesamtheap. Daraus folgt kein Ausschluss von GC in Produktion.

### Seltene Capture-Spitze als getrenntes synthetisches Grenzszenario

140 unterschiedliche, etwa 3,9-KiB-große Payloads mit einem unbekannten Feld wurden mit simuliert mehr als einer Stunde Abstand übergeben. So wird Raw-Sampling absichtlich zugelassen und der Ring gefüllt. Das ist **kein realistisches MQTT-Ratenmodell** und wurde ausschließlich offline ausgeführt.

Der Bytegrenzwert hielt hier **48 Events** statt 100; 92 alte Events wurden verdrängt. Bei den letzten 40 Captures lagen die P50 in den Läufen bei ungefähr **4 ms**, mit deutlich mehr Aufwand als bei abgelehntem Sampling. Die separate Serialisierung des gefüllten Stores lag bei ungefähr **0,7 ms P50** in Serie A. Eine Übertragung dieser Desktopwerte auf die Produktionswarning ist unzulässig: anderer Zeitpunkt, andere Messgrenze, andere Hardware und anderer HA-Heap.

### Messserie B und Prüfergebnisse

Eine zweite Serie verwendet die bereits vorhandene Kompatibilitätsumgebung mit Python **3.14.10** und HA-Bibliotheken **2026.10.4**, ebenfalls auf x86_64. Damit wird die Pythonversion der Produktion zusätzlich berücksichtigt; HA 2026.11.3 wird auch dadurch nicht vollständig reproduziert. Pro Szenario/Tag drei Läufe mit jeweils **1.000 Nachrichten**, ohne parallel gestartete Tests. Die Resultate werden separat ausgewiesen und nicht mit Serie A gepoolt. Einheit weiterhin **µs pro Nachricht**, 108 Listener:

| Szenario | v3.1.1 P50 / P95 / P99 | v3.1.2 P50 / P95 / P99 | v3.1.3 P50 / P95 / P99 |
| --- | --- | --- | --- |
| Identischer Host, Observer aus | 454 / 502 / 547 | 464 / 494 / 525 | 451 / 500 / 533 |
| Identischer Mix, Observer aus | 416 / 462 / 497 | 425 / 472 / 511 | 415 / 473 / 515 |
| Veränderter Mix, Observer aus | 416 / 466 / 498 | 425 / 476 / 507 | 415 / 465 / 522 |
| Identischer Host, Observer an | 602 / 655 / 698 | 615 / 650 / 696 | 590 / 640 / 740 |
| Identischer Mix, Observer an | 519 / 629 / 675 | 515 / 619 / 649 | 501 / 607 / 656 |
| Veränderter Mix, Observer an | 506 / 611 / 639 | 520 / 635 / 672 | 491 / 605 / 631 |

Das größte einzelne normale Wall-Intervall lag bei **4,34 ms**. Während der erfassten Nachrichten gab es in Serie B keine GC-Callbacks; Warm-up und Grenzszenario sind darin nicht enthalten. Die P50 der zugelassenen Captures am vollen Ring lagen in den drei ersten Läufen bei **2,71–2,86 ms**, die separate Python-JSON-Serialisierung bei **0,75–0,76 ms**. Der Unterschied zu Serie A lässt sich wegen zugleich anderer Python-, HA-Bibliotheks- und Buildumgebung nicht allein der Pythonversion zuschreiben. Vollständige Thread-CPU-, Maximal- und Rundendaten: [Serie B](benchmark-results-py314.json).

Der vollständige unveränderte Repository-Testlauf auf v3.1.3 ergab **1.849 bestanden, 1 übersprungen in 25,88 s**, ohne Coverage-Neuberechnung. Der erste Sandbox-Lauf blieb im ersten HA-Fixture-Test stehen und wurde abgebrochen; ein vergleichbarer Sandbox-/Teardown-Effekt ist bereits in `docs/archive/baseline-test-results.md` dokumentiert. Der erfolgreiche Lauf außerhalb der Sandbox hatte keine Teständerungen oder Filter.

Weitere Prüfungen: Ruff für Integration, bestehende Tests/Tools und neue Analyseharnesses erfolgreich; mypy erfolgreich für 42 Produktivquelldateien; Übersetzungsprüfung de/en/fr erfolgreich. Hassfest/HACS wurden für diesen reinen Analyseauftrag nicht neu ausgeführt; es gibt keine Produktiv- oder Manifeständerung. Das ist keine neue vollständige Release-/CI-Zertifizierung.

Alle Test-/Archiv-/Messdaten verwenden `/home/fredmin/.cache/tmp`; Schreibbarkeit, `tempfile.gettempdir()` und ext4 wurden vor dem Testlauf geprüft. Keine Testumgebung oder Coverage wurde nach `/tmp` verlegt.

Vorhandene Tests sind gute funktionale Ausgangspunkte [T1–T4], messen aber weder die beobachtete Langzeitlatenz noch GC am HA-Gesamtheap. Die eingecheckten JSON-Fixtures betreffen Registry-Upgrades. In dieser Arbeitskopie liegt kein vollständiger sanitierter Produktions-MQTT-Stream dieser Anlage vor; ältere Capture-Replays sind in der Dokumentation beschrieben, ihre Originaldaten aber nicht eingecheckt [D1].

## 8. Priorisierte Findings und Optimierungskandidaten

### Evidenzklassen

**CONFIRMED**: direkt aus geprüftem Quellcode oder hier reproduzierter Beobachtung. **LIKELY**: starke Indizien, noch keine unmittelbare Bestätigung. **HYPOTHESIS**: plausibel, Messdaten fehlen. **NOT REPRODUCED**: im ausdrücklich angegebenen Versuch nicht beobachtet. **RULED OUT**: nur der konkret beschriebene Mechanismus ist durch Quellen/Versuchsbedingungen ausgeschlossen. Keine Klasse ist eine pauschale Hardware- oder Produktionsfreigabe.

| Priorität | Finding | Klasse / Bezug zur Warning | Evidenz |
| --- | --- | --- | --- |
| 1 | Die Warning misst HA-State-/Attributberechnung mit Systemzeit; sie ist kein MQTT-Gesamtlaufzeitzähler. | CONFIRMED, unmittelbar relevant für jede weitere Messung. | H1–H3 |
| 1 | Gemeinsame globale Unterbrechung, GC, Scheduling oder Uhränderung im Berechnungsfenster. | HYPOTHESIS; Korrelation rechtfertigt Instrumentierung, keine davon ausgewählt. | H1 plus gelieferte Zeitdaten |
| 2 | Große Zahl wiederholter Entity-Writes und Attributaufbauten. | CONFIRMED als Kostenquelle; Ursache der Sekundenspitzen unbestätigt. | S1, S5, S6, S9, S21; Benchmarks |
| 2 | v3.1.2 kann vier Battery-MQTT-Listener wiederherstellen. | CONFIRMED für passende Registry; historische Produktionsauswirkung HYPOTHESIS. | S7–S10, Registry-Probe |
| 2 | Observer kostet auch vor Sampling und bei abgelehnten Samples; voller Raw-Ring hat höhere Capturekosten. | CONFIRMED; direkter zeitlicher Einschluss in die Entitywarning RULED OUT. Indirekter GC-/Gesamtlastbeitrag HYPOTHESIS. | S11–S14, H1, Benchmarks |
| 3 | Neue langsame Getter-/MQTT-Schleife durch den v3.1.2-Diff. | RULED OUT innerhalb des geprüften Integration-Diffs; unveränderte Quelldateien. | Release-Manifest, S7 |
| 3 | Ein neuer v3.1.3-Diagnoseadapter wird pro MQTT-Nachricht ausgeführt. | RULED OUT; Aufruf gehört zum Diagnoseabruf. | S15 |
| 3 | Sekundenspike im isolierten Integration-/Attribut-Sink. | NOT REPRODUCED; kein Test des echten HA-Warningfensters. | Serie A/B |
| 3 | Ein Listener-Leak ist für den heutigen Bestand von 108 erforderlich. | RULED OUT als notwendige Erklärung; Definitionen ergeben exakt diesen Bestand. Ein historischer Leak ist nicht vollständig ausgeschlossen. | S16, Bestandsrechnung |
| 4 | Solar Forecast ML als alleinige notwendige Ursache. | Durch erneute Warnings nach Deaktivierung nicht gestützt; kein allgemeiner Ausschluss anderer Interaktionen. | Gelieferte Ereignischronik |

Es gibt derzeit keine hinreichende Grundlage, eine konkrete Produktionsursache als **LIKELY** zu benennen. Die mechanischen Mehrkosten sind belegt, die Brücke zur seltenen Ein-Sekunden-Unterbrechung fehlt.

### Kandidaten erst nach gezielter Messung

1. **Write-Unterdrückung mit vollständiger Semantik prüfen**, falls Messung viele teure wirklich gleichartige Writes zeigt. Verglichen werden müssten State, relevante Attribute, Availability, dynamische Capability-Metadaten und Initialisierungszustand. `last_reported`-Semantik explizit entscheiden. Akzeptanz: gleiche Verfügbarkeits-/Attribut-/Restore-/Recovery-Ergebnisse und messbare Reduktion der HA-Berechnungszeit, nicht nur weniger Funktionsaufrufe.
2. **Observer-Hotpath und Budgetprüfungen untersuchen**, falls dessen CPU-/Allokationsanteil oder GC-Korrelation relevant ist. Mögliche Ansatzpunkte sind weniger Vollsnapshots/Größenserialisierungen und frühere Sampling-Ablehnung, soweit bestehende Zähler-/Captureverträge unverändert erhalten werden. Die Messung des vollen Rings macht dies zu einem begründeten Kandidaten; sie beweist keinen Warnungsfix.
3. **Gerätebezogenen Dispatch und Lookup-Caches prüfen**, falls Fan-out bei realen Bursts dominiert. Host-Derivationen hängen auch vom Meter ab; nicht nur das direkt betroffene Gerät braucht Aktualisierung. Verfügbarkeit und Attributänderungen sind Abhängigkeiten. Bei nur einem Meter ist ein eigener Suchindex isoliert noch nicht als vorrangige Optimierung gerechtfertigt.
4. **Availability-Zuordnung O(D × N) und erneute Gesamtnormalisierung prüfen**, falls Phasenmessungen dort einen relevanten Anteil zeigen. Zusätzliche Cache-/Invalidierungslogik ohne diesen Nachweis würde Komplexität schaffen.

Keine dieser Maßnahmen wurde implementiert. Ein bloßes Anheben der Warnschwelle, Deaktivieren benötigter Sensoren oder Entfernen von Diagnoseattributen ist durch die bisherigen Messungen nicht gerechtfertigt.

## 9. Vorschlag für optionale Laufzeitinstrumentierung

**Nur Konzept; keine Instrumentierung dieses Abschnitts wurde im Produktivcode implementiert.**

Eine standardmäßig deaktivierte Option aktiviert pro Config Entry einen kleinen Messzustand. Kein zusätzlicher MQTT-Subscriber und kein Timer pro Entity. Im ausgeschalteten Zustand keine Histogramme, GC-Callbacks oder per-Entity-Zeitablesungen. Ein periodischer Sammler genügt; Lifecycle und Aufräumen sind an Setup/Unload gebunden.

### Messpunkte

| Punkt | Messung / Trennung |
| --- | --- |
| MQTT-Eintritt/-Austritt | `perf_counter_ns()` und `thread_time_ns()`, Type/Route, Payloadlänge, Burstzähler; Queuealter nur bei überprüfter Herkunft/Zeitbasis des Receive-Timestamps |
| Parse / Observer / Merge / Energy / Discovery+Availability | getrennte Phasendauern und Aufrufzahlen |
| `_distribute_data` | Gesamtdauer, Zahl erreichbarer/übersprungener Listener, Child-/Hostgruppe |
| `_update_from_coordinator` | Gesamtdauer und darin ausgelöste Writes; Exklusivzeit durch Abzug verschachtelter Writezeit |
| `async_write_ha_state` | komplette Write-Dauer, gesondert vom HA-Warningfenster |
| Exaktes HA-Berechnungsfenster | nur nach versionsgeprüftem Adapter um den privaten HA-Berechnungsaufruf oder zeitlich deckungsgleichem HA-Profiling; nicht mit dem ganzen Write gleichsetzen |
| Attribute / Stategetter | gezielte, optional gesampelte Unterteilung; keine doppelte Getterauswertung zu Messzwecken |
| HA-Ausgang | vorhandenen berechneten State und Attribute nutzen, um unveränderte Writes von Attribut-/Availability-Änderungen zu unterscheiden |
| Observer | Findings-/Sampled-out-/Captured-Zahlen, Struktur-/Raw-Storegröße, unmittelbare und verzögerte Serializezeit getrennt |
| GC | `gc.callbacks`: Generation, Start/Stop mit monotoner Uhr, Collections und Dauer; keine Payloads und keine Formatierung im Callback |
| Event Loop | ein Heartbeat mit absoluten monotonen Sollterminen, z. B. 250 ms; Überschreitung protokollieren, nicht driftend „jetzt + Intervall“ neu starten |
| Systemuhr | Unterschied `time.time_ns()` gegen monotonen Verlauf am Intervallrand; Vorwärts-/Rücksprünge erfassen |

Ein globaler HA-Monkeypatch wäre für den Dauerbetrieb zu invasiv. Falls der private HA-Adapter überhaupt gewählt wird, muss er auf die geprüfte HA-Version begrenzt, auf die betroffenen Jackery-Objekte beschränkt und vollständig rückbaubar sein. Alternativ zunächst Integration-Writezeit und Getterzeiten erfassen und das exakte HA-Fenster in PreProd mit einem temporären Profiling-Build untersuchen. Ohne exakte Grenze bleibt das Write-Intervall ausdrücklich ein Oberintervall.

### Aggregation, Kosten und Interpretation

Pro Phase/Entitygruppe feste Histogramm-Buckets für P50/P95/P99, Zähler und Maximum. Ein kleiner begrenzter Ausreißerring enthält nur Zeitwerte, Gruppen, Nachrichtentyp, Listenerzahl und überlappende GC-/Heartbeat-Ereignisse. Keine vollständigen State-/Attribut-Dicts für jedes Ereignis speichern; das würde den zu untersuchenden Allokationseffekt selbst verändern. Exakte Gleichheitszählung kann auf vorhandenen Ergebnissen oder kleinen kontrollierten Stichproben beruhen; reine Hashgleichheit ist kein endgültiger semantischer Nachweis.

Langsame Ereignisse lokal mit kurzlebigen anonymen Entitytokens korrelieren. Keine Seriennummern, Tokens, WLAN-Namen, Rohpayloads oder URLs in Logs/Messdateien. In regelmäßigen Abständen ausschließlich Aggregate ausgeben/exportieren; keine Nachricht-für-Nachricht-Logs. GC-Callbacks und mögliche globale Hooks auf Unload sicher entfernen, Mehrfachregistrierung ausschließen.

Erwarteter Zusatzaufwand: mehrere Zeitablesungen und Histogramm-/Zählerupdates pro gemessenem Abschnitt, zusätzliche Arbeit bei GC-Ereignissen. **Es liegt noch keine belastbare µs- oder Prozentzahl für diesen Entwurf vor.** Auf Desktop und Pi separat durch A/B-Selbstmessung kalibrieren. Zielgrößen, noch keine Zusagen: im deaktivierten Zustand vernachlässigbar; aktiv unter 1 % mittlerer CPU-Zusatzlast und ohne relevante Veränderung der GC-/Tail-Verteilung. Falls verfehlt, Detailmessung sampeln, Gesamtdauern und Ausreißer weiter vollständig erfassen.

Wall groß + Thread-CPU klein weist auf Unterbrechung/Wartezeit hin; Wall und CPU gemeinsam groß auf CPU-Arbeit einschließlich GC. GC-Overlap beweist noch keine GC-Dauer von gleicher Größe. Fehlende GC-Überlappung bei vollständig aktiver Messung schwächt genau diese Hypothese. Eine Systemuhränderung bei normaler monotoner Laufzeit würde eine reine Timingverzerrung belegen. Selbst perfekte zeitliche Überlappung benötigt eine saubere Zuordnung, bevor eine Integration als Verursacher gilt.

## 10. Reproduktions- und Validierungsstrategie

### PreProd

1. Aktuellen Stand samt HA-/Pythonversion dokumentieren; reale Produktionsregistry niemals direkt verwenden. Synthetische Registry-Snapshots mit gleicher Entityauswahl, Cloud-Zeilen, Benutzeroptionen und zwei Batteries/einem Shelly erstellen.
2. Drei Tags mit identischer HA-Version und gleichem Nachrichteneingang isoliert vergleichen. Für die spätere entscheidende Messung HA **2026.11.3 / Python 3.14.10** verwenden. Jede Registry-Szene aus demselben Ausgangssnapshot starten: frisch, zweiter Start nach Firmware-Erstellung, Legacy mit/ohne Firmware, bereits gescopt mit/ohne Firmware, deaktivierte Entities und Konfliktfälle.
3. Vor/nach Setup registrierte Zeilen, Runtime-Objekte und echte Callback-Anmeldungen getrennt zählen. Entity-ID-/History-Zuordnung prüfen. v3.1.1 mit absichtlich vier fehlenden Battery-Entities darf nicht als gleiche Konfiguration gegen v3.1.2 ausgewertet werden.
4. Einen vom Maintainer sanitisierten MQTT-Stream mit Zeitabständen, Typeverteilung, Paketgrößen und Bursts replayen. Identische Pakete, geändert/unverändert, Pointupdates, Null-/Zero-Werte und Availability-Wechsel separat prüfen. Fehlende historische Pakete bleiben als Lücke dokumentiert.
5. Observer aus/an, jeweils leerer und geklonter historischer Struktur-/Raw-Store. Die Option-Deaktivierung löscht gegenwärtig die Observerdaten; vor Reset sichern und Szenarien trennen. Store-Neustart und Upload/Diagnoseabruf als eigene Ereignisse markieren.
6. Echte HA-Entities, Registry-Namen/Unit-Optionen, State Machine und zunächst Recorder aktivieren; danach repräsentative Automationen. Erst mit gemessenem Profil weitere Last ergänzen. Ein gleichartiger Pi wäre für Hardwarevergleich nützlicher als ein willkürlicher CPU-Drosselfaktor auf dem Intel-System.
7. Ergebnis anhand funktionaler Äquivalenz und Verteilungen bewerten, insbesondere P99/Maximum und GC-/Scheduler-Korrelation. Bei vier bis sechs Warnings in vielen Tagen reicht ein kurzer Lasttest ohne Treffer nicht zum Ausschluss.

PreProd unterscheidet sich von Produktion in CPU-Architektur, Hardwareleistung, Integrationsbestand, Systemlast und Registry-Historie. Keine Warning dort ist ein negativer Befund unter anderen Bedingungen, kein Beweis eines fehlerfreien Pi-Pfads.

### Produktion: ausschließlich passive Beobachtung nach gesonderter Entscheidung

In diesem Auftrag wurde auf Produktion nichts ausgeführt. Als nächster Schritt wäre ein begrenztes passives Messfenster über mehrere Tage sinnvoll, mit dokumentierten Restarts/Reloads, HA-/Integrationsversionen und einer Zeitbasis für Warning, Heartbeat, GC und Uhrkorrektur. Keine künstlichen MQTT-Bursts oder Belastungstests.

Vor einem späteren kontrollierten Observer-A/B-Versuch vorhandene Observerdaten lokal sichern; das Ausschalten entfernt sie nach aktueller Implementierung. Nur eine Variable je Fenster ändern und unterschiedliche Laufzeiten/Messagecounts berücksichtigen. Keine Registry- oder Sensorbereinigung als vermeintliche Performancekorrektur. System-Monitor-Werte ergänzen die feineren Daten, ersetzen sie aber nicht.

Historisch hilfreich wären bereits vorhandene lokale Backups/Diagnostiken vor dem Upgrade, Startlogs mit Child-Migrationskonflikten, Zeitpunkt der Cloud-Firmware-Aktivierung und Runtime-/Listenerzahlen nach Reload. Geheimnisse müssen lokal bleiben; für diese Analyse wurde kein Zugriff darauf verlangt oder vorgenommen.

## 11. Abschließende Regressionsbewertung

**Direkte Regression im normalen Update-Code v3.1.1 → v3.1.2: innerhalb dieses Diffs ausgeschlossen.** Der einzige funktionale Produktivcode-Diff repariert einen Setup-/Registry-Prüffall. Es gibt keinen neuen Getter, keine neue MQTT-Schleife und keinen neuen Observeralgorithmus in v3.1.2.

**Indirekte Laständerung durch erfolgreichen Setup-/Migrationspfad: bestätigt möglich und reproduziert.** Sie betrifft bei zwei zuvor blockierten Batteries vier MQTT-Energiesensoren plus gegebenenfalls ihre separat angebundenen Cloud-Firmware-Entities. Die Anwendung auf die konkrete Produktionshistorie ist unbestätigt.

**Ein älterer Schwachpunkt, der dadurch sichtbar wird: weiterhin Hypothese.** Der globale Fan-out, häufige identische Writes und Observer-Vorarbeit liefern nachvollziehbare Kostenquellen. Die Benchmarks zeigen messbare Mehrkosten, aber keinen Sekundensprung. Noch fehlt eine Produktionserfassung, die das HA-Berechnungsfenster mit tatsächlicher CPU-Arbeit, GC, Descheduling oder Systemuhränderung verbindet.

**v3.1.3 behebt die beobachtete Warning nicht nachweislich und führt im untersuchten Diff keinen neuen allgemeinen MQTT-Sensorpfad ein.** Die Änderungen verbessern vor allem Diagnoseeinordnung und bestimmte Observer-False-Positives. Dass danach weitere Warnings auftreten, passt sowohl zu einem fortbestehenden älteren Kostenfaktor als auch zu einer globalen Laufzeitunterbrechung; es unterscheidet diese Ursachen nicht.

Die nächste belastbare Entscheidung ist die Auswahl einer gezielten passiven Messung. Eine Performancekorrektur lässt sich aus dieser Untersuchung noch nicht verantwortbar festlegen.

## Quellenregister und Reproduktion

Alle S-Quellen beziehen sich auf `custom_components/jackery/`. Wo „alle drei“ angegeben ist, wurde die entsprechende Datei in den drei Tags bytegleich geprüft. Die Links führen auf den festgehaltenen v3.1.3-Commit, nicht auf einen beweglichen Branch.

| ID | Git-Ref, Datei, Funktion und Zeilen |
| --- | --- |
| S1 | alle drei: [sensor.py, `_handle_message`, 563–674](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/sensor.py#L563-L674) |
| S2 | alle drei: [sensor.py, `_apply_message_route` und Typehandler, 700–960](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/sensor.py#L700-L960) |
| S3 | alle drei: [sensor.py, `_calculate_energy_flow`, 1339–1377](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/sensor.py#L1339-L1377) |
| S4 | alle drei: [sensor.py, `_entity_keys_for_subdevice`, 1047–1053; `_check_for_new_plugs`, 1115–1203](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/sensor.py#L1047-L1203) |
| S5 | alle drei: [sensor.py, `_update_subdevice_availability`, `_distribute_data`, `_mark_all_offline`, 1388–1432](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/sensor.py#L1388-L1432) |
| S6 | alle drei: [sensor.py, `JackerySensor._update_from_coordinator` / `extra_state_attributes`, 1855–2055; WorkMode, 1774–1800](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/sensor.py#L1774-L2055) |
| S7 | v3.1.1: [child_migration.py, `_known_field`, 205–213](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/9f02ac34c3526d8dc4c72fd2d900cff3f9b93fcf/custom_components/jackery/child_migration.py#L205-L213); v3.1.2/v3.1.3: [205–216](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/54be6e018cd3ca9d6440d5ec71de3f13d43292f6/custom_components/jackery/child_migration.py#L205-L216) |
| S8 | v3.1.2/v3.1.3: [child_migration.py, `ChildMigrationResult.allows` / `_conflict`, 44–83; `migrate_child_identities`, 262–579](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/child_migration.py#L262-L579); alle drei: [__init__.py, `async_setup_entry`, 393–452](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/__init__.py#L393-L452) |
| S9 | alle drei: [sensor.py, `JackerySubDeviceSensor`, Registrierung 2132–2139, Update 2141–2303, Attribute 2306–2354](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/sensor.py#L2132-L2354) |
| S10 | alle drei: [sensor.py, `child_identity_allowed`, 1055–1058; Battery-/Firmware-Erstellung, 1205–1273](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/sensor.py#L1205-L1273); [entities/cloud_firmware.py, Konstruktor und Listener, 26–122](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/entities/cloud_firmware.py#L26-L122) |
| S11 | alle drei: [protocol_capture.py, `observe`, `_consider_payload`, 265–399](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/protocol_capture.py#L265-L399) |
| S12 | alle drei: [protocol_capture.py, Konstanten 33–47, `_schedule_save`/`_serialize`/`_enforce_limits`, 436–485](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/protocol_capture.py#L436-L485) |
| S13 | v3.1.3: [protocol_discovery.py, `_observe_structure`, 537–587; `observe`, 675–809; `snapshot`/`enforce_storage_budget`, 1062–1135](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/protocol_discovery.py#L675-L809). Diff v3.1.2→v3.1.3: Feldlisten 129/205 und `_device_payload_fields`, 602. |
| S14 | alle drei: [capture_storage.py, `private_entry_store` / `compact_size`, 69–90](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/capture_storage.py#L69-L90) |
| S15 | v3.1.3: [diagnostics_adapter.py, `_registry_inputs`, 654–992 und `collect_diagnostics_inputs`, 1020–1052](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/diagnostics_adapter.py#L654-L1052); [diagnostics.py, `async_get_config_entry_diagnostics`, 54–83](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/diagnostics.py#L54-L83); [cloud_firmware.py, `listener_count`/`has_listener`, 92–99](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/cloud_firmware.py#L92-L99) |
| S16 | alle drei: [entities/sensor_definitions.py, `SENSORS`, 95–796; `SUBDEVICE_SENSORS`, 799–1072](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/entities/sensor_definitions.py#L799-L1072); [sensor.py, `async_setup_entry`, 1676–1730](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/sensor.py#L1676-L1730); Plattform-Setups S21 |
| S17 | alle drei: [sensor.py, `async_start`, 419–467](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/sensor.py#L419-L467); [transport/mqtt.py, `async_subscribe`, 30–47](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/transport/mqtt.py#L30-L47) |
| S18 | alle drei: [protocol/routing.py, `parse_envelope`, 163–191](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/protocol/routing.py#L163-L191) |
| S19 | alle drei: [protocol/normalization.py, `normalize_payload_fields`, 37–53](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/protocol/normalization.py#L37-L53); [coordinator_state.py, Merges, 36–72](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/coordinator_state.py#L36-L72) |
| S20 | alle drei: [sensor.py, `_periodic_data_request` / `_send_poll_requests`, 1434–1541; HTTP-Dispatch 1660–1673](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/sensor.py#L1434-L1541); Konstanten 139–140; HTTP-Zielauswahl 1543–1555 |
| S21 | alle drei: [number.py, `JackeryMainNumber._update_from_coordinator`, 163–202; Setup 86–118](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/number.py#L163-L202); [switch.py, Setups 30–99 und Updates 152–175 / 274–285 / 318–340](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/switch.py#L274-L340); [select.py, Setup und Updates 32–159](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/custom_components/jackery/select.py#L32-L159); HTTP-Sensor `sensor.py:2405–2423` |

| ID | Geprüfte Home-Assistant-Quelle, Git-Ref `2026.11.3` |
| --- | --- |
| H1 | [helpers/entity.py, `timer`, 71; `_slow_reported`, 538; `async_write_ha_state`, 1093–1103; `__async_calculate_state`, 1126–1221; `_async_write_ha_state`, 1224–1344; andere Pollwarning, 1388–1428](https://github.com/home-assistant/core/blob/2026.11.3/homeassistant/helpers/entity.py#L1224-L1344) |
| H2 | [components/sensor/entity.py, `capability_attributes`, 303–311; `state_attributes`, 393–411; `native_value`, 414–416; `state`, 528–730; `RestoreSensor`, 955–965](https://github.com/home-assistant/core/blob/2026.11.3/homeassistant/components/sensor/entity.py#L528-L730) |
| H3 | [core.py, `StateMachine.async_set_internal`, 2489–2607, insbesondere Gleichheitsfall 2545–2563](https://github.com/home-assistant/core/blob/2026.11.3/homeassistant/core.py#L2489-L2607) |
| H4 | [components/mqtt/client.py, `_async_mqtt_on_message`, 1324–1419, direkter Callback-Aufruf 1407–1410](https://github.com/home-assistant/core/blob/2026.11.3/homeassistant/components/mqtt/client.py#L1324-L1419) |
| H5 | [helpers/storage.py, `Store.__init__`, 296–324; `async_delay_save`, 533–585; `_async_write_data` / `_prepare_data`, 644–658; Executor-I/O, 251–253](https://github.com/home-assistant/core/blob/2026.11.3/homeassistant/helpers/storage.py#L644-L658) |

| ID | Vorhandene Tests und Dokumentation an v3.1.3 |
| --- | --- |
| T1 | `tests/test_child_migration.py`: `test_cloud_firmware_is_known_only_in_battery_sensor_context`, 29; `test_battery_cloud_firmware_entity_does_not_block_child_migration`, 112; Einstellungen-/ID-Erhalt, 81 ff. |
| T2 | `tests/test_mqtt_routing.py`, `tests/test_mqtt_lifecycle.py`, `tests/test_mqtt_transport.py`: Routing, Cache, Subscriptions/Lifecycle. |
| T3 | `tests/test_subdevice_entity.py`, `tests/test_subdevice_availability.py`, `tests/test_availability_freshness.py`, `tests/test_switch_select_cache.py`: Werte, Null, Verfügbarkeit und Cacheverträge. |
| T4 | `tests/test_protocol_capture.py`: Sampling, 184; Limits, 216; Restore, 240; Unload/Clear, 396. `tests/test_protocol_discovery.py`: Kontexte und Grenzen. |
| D1 | [Protocol Discovery am untersuchten Commit](https://github.com/fred-head/ha-jackery-solarvault-ng/blob/ae99b749f06fff535bb51137db3c599c45beab80/docs/references/protocol-discovery.md): Replay 27.11., Shelly-Aggregate 30.11., historische Signaturen und Resetverhalten. Ergänzend Architektur, Diagnosearchitektur und Upgrade-Dokumentation im selben Tag. |

Beispiel für die Wiederholung der Messserie A, vom Repository aus:

```bash
export TMPDIR=/home/fredmin/.cache/tmp
export TEMP=/home/fredmin/.cache/tmp
export TMP=/home/fredmin/.cache/tmp
.venv/bin/python docs/references/performance-audit-2026-12-08/benchmark.py \
  --workspace /home/fredmin/.cache/tmp/jackery-audit-replay \
  --count 3000 --rounds 3
```

Registry-Probe je Tag: dessen `custom_components` wie im Benchmark archivieren; aus diesem Archivroot mit `PYTHONPATH=<Archivroot>:<Repository>` den absoluten Pfad zu `registry_probe.py` explizit an pytest übergeben, mit `-o addopts= -o asyncio_mode=auto --confcutdir <Archivroot> --basetemp <persistenter-neuer-Testpfad> --timeout=30 -q -s`. Die Probe verwendet vorhandene Repository-Fixtures und benötigt deren Abhängigkeiten. Im eingeschränkten Sandboxprofil war für HA-Testläufe die dokumentierte Ausführung außerhalb der Sandbox erforderlich.

Ausführliche lokale Logs und heruntergeladene HA-Quellen liegen unter `/home/fredmin/.cache/tmp/jackery-performance-audit-2026-12-08/`; die portablen Resultate und Quellmanifeste sind diesem Report beigelegt.

Prüfprotokoll mit Umgebung, Befehlen und Harness-Prüfsummen: [validation-results.json](validation-results.json).
