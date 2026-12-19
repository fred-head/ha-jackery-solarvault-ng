# Devices and entities

This page describes the device paths and English entity names provided by the Jackery SolarVault NG integration. Home Assistant may also show the device name alongside an entity name. Home Assistant can display localized labels when another language is selected.

The integration currently supports English, German, and French.

The entities that appear depend on the connected devices, firmware, and values reported by each device. Some entities may remain unavailable if the device does not provide their data. This page documents implemented integration paths; it does not certify every device or firmware combination.

The source column lists the reported MQTT field or local HTTP field used by an entity. “Calculated” means the integration derives the value from other readings.

In the entity tables, **Range** shows an integration-defined control range or a
mapped enum's protocol codes. **Options** lists the states or choices displayed
by Home Assistant. An em dash means the integration declares no fixed range or
options for that entity; it does not imply a hardware limit.

## Device support matrix

This matrix summarizes what the integration recognizes and exposes. Child
`devType`/`subType` values are protocol fields; the host's `deviceType` is a
separate field. “Automated path tests” means synthetic payload and Home
Assistant tests, not hardware certification. The maintainer has also reported
real-hardware pre-production tests for a fresh install and the Official/Community
migration paths; the tested SolarVault model and firmware were not recorded.
See the [upgrade validation report](archive/upgrade-migration-validation.md)
for the recorded real-hardware paths and their evidence boundary.

| Device or path | Detection | Transport | Entities and controls | Limits and known behavior | Validation evidence |
| --- | --- | --- | --- | --- | --- |
| SolarVault 3 | Main device configured by serial number. Host `deviceType=3` sets the Home Assistant model label to `DIY3`; other values use the generic `Energy Monitor` label. This is metadata, not a model-specific capability gate. | MQTT; optional Jackery cloud firmware polling. | Main-unit sensors and controls listed below; optional cloud firmware sensor. | Some controls are not gated by a reported capability bit; availability and behavior can vary by model and firmware. | The archived capability inventory records a prior hardware report related to SOC-bound behavior on this model and Pro Max. It does not establish full model/firmware coverage ([inventory](archive/current-capability-inventory.md)). |
| SolarVault 3 Pro Max | Same host path as SolarVault 3; `deviceType=3` is the only named host-model mapping. | MQTT | Main-unit sensors and controls listed below. | The integration does not use a separate Pro Max capability registry. | The archived capability inventory records a prior hardware-tested claim including SmartMeter and Shelly setups. Exact model/firmware details are not preserved there; the recent pre-production path report does not identify its host model ([inventory](archive/current-capability-inventory.md)). |
| SolarVault 3 Pro | Uses the generic serial-configured main-device path; no distinct model-specific runtime mapping was found. | MQTT | Main-unit sensors and controls listed below when the device reports the corresponding fields. | The changelog records a 1200 W output option for this model; no model-specific capability registry is implemented. | No model-specific hardware/firmware validation is recorded. |
| Other SolarVault variants | Uses the generic serial-configured main-device path; no distinct model-specific runtime mapping was found. | MQTT | Main-unit sensors and controls listed below when the device reports the corresponding fields. | Field-based compatibility is inferred; no model-specific capability registry is implemented. | Not individually hardware-verified in the available evidence; no model-specific fixture or full certification is claimed. |
| Jackery SmartMeter 3P (HTO907A) | Child `devType=3`, `subType=5`. | MQTT; optional local HTTP polling when enabled and the meter's reported IP is reachable. | Three-phase import/export power and energy, communication sensors; optional HTTP voltage, current, reactive/apparent power, power factor, and frequency. Read-only. | HTTP readings are supplemental and appear after a successful response. The meter must be reachable from Home Assistant on the local network. | The archived capability inventory records a prior hardware test report. Automated classifier/entity path tests exist; the exact tested unit and firmware are not captured ([inventory](archive/current-capability-inventory.md)). |
| Shelly Pro 3EM routed through Jackery | Child `devType=3`, `subType=2`. | Jackery MQTT only; no direct Shelly connection. | Same three-phase entity group as HTO907A. Read-only. | Only data relayed by Jackery is used; no Shelly RPC or direct Shelly HTTP support. | The archived capability inventory records a prior hardware test report. Automated classifier/entity path tests exist; the exact tested unit and firmware are not captured ([inventory](archive/current-capability-inventory.md)). |
| Jackery D0 Reader (HTO910A) | Child `devType=4`, `subType=7`, routed from the `collectors` array. | MQTT. | Aggregate import/export power and communication details. Read-only; no per-phase entities. | No local HTTP polling path is implemented for this device. | A live MQTT field capture and automated path tests are recorded; a separate hardware/firmware qualification is not documented. |
| CT meter sub-device | Usually `devType=2`; `devType=4` other than `subType=7` also follows the CT family path. Subtype affects legacy phase selection where present. | MQTT. | CT power and cumulative CT energy. Read-only. | Direction and phase fallback depend on the reported subtype and fields; this is not a universal meter model mapping. | Automated classification and entity-path tests exist; model-specific hardware coverage is not recorded. |
| BP2500 expansion battery | Type-23 child with `devType=1`; the classifier does not require a subtype. | MQTT; optional Jackery cloud firmware polling. | Cumulative charge and discharge energy; optional cloud firmware sensor. Read-only. | No separate live power or state-of-charge entities are exposed for the expansion battery. Cloud results require the battery to be associated with the Jackery account. | Automated Type-23 discovery/entity tests exist; model-specific hardware coverage is not recorded. |
| Smart Plug sub-device | Child `devType=6`. | MQTT. | Power and energy sensors plus an on/off switch. | Commands are allowed only when reported `commMode` is LAN (`1`). A successful publish is not a device execution acknowledgement. | Automated discovery, command, and LAN-mode guard tests exist; model-specific hardware coverage is not recorded. |
| Unknown child type | Explicit unrecognized `devType`, or a payload that cannot be classified by the established rules. | MQTT payload may be received; unknown types are ignored for entity creation. | No entities or controls are created. | Unknown data is not promoted to entities automatically. | Automated unknown-type classification and discovery-rejection tests exist. |

Child-device entities are created when the SolarVault reports the device. Available readings can vary with the connected device and firmware. See the sections below for the entity-level fields, ranges, and options.

## SolarVault sensors

### Battery

| Entity name | Type | MQTT field / calculation | Range | Options | Meaning |
| --- | --- | --- | --- | --- | --- |
| Main battery state of charge | Sensor | <code>batSoc</code> | — | — | State of charge reported for the main SolarVault unit. |
| Main battery charging power | Sensor | <code>batInPw</code> | — | — | Current charging power of the main unit; expansion batteries are not included in this reading. |
| Main battery discharging power | Sensor | <code>batOutPw</code> | — | — | Current discharging power of the main unit; expansion batteries are not included in this reading. |
| Total battery charging power | Sensor | Calculated | — | — | Estimated charging power across the main unit and expansion batteries. |
| Total battery discharging power (calculated) | Sensor | Calculated | — | — | Estimated discharging power across the main unit and expansion batteries. |
| Battery temperature | Sensor | <code>cellTemp</code> | — | — | Battery cell temperature, converted to degrees Celsius. |
| Number of battery modules | Sensor | <code>batNum</code> | — | — | Number of battery units reported by the SolarVault. |
| Battery charging energy | Sensor | <code>batChgEgy</code> | — | — | Cumulative charging energy reported by the main unit. |
| Battery discharging energy | Sensor | <code>batDisChgEgy</code> | — | — | Cumulative discharging energy reported by the main unit. |
| Maximum battery charge | Sensor | <code>socChgLimit</code> | — | — | Current battery charge limit setting, shown as a percentage. A separate number entity can change this setting. |
| Minimum battery charge | Sensor | <code>socDischgLimit</code> | — | — | Current battery discharge limit setting, shown as a percentage. A separate number entity can change this setting. |
| Total state of charge | Sensor | <code>soc</code> | — | — | Battery-system state of charge reported by the BMS; the value can represent the combined system when multiple batteries are connected. |
| Battery status | Sensor | <code>batState</code> | — | Neutral; Charging; Discharging; Unknown | `0` displays as Neutral: the Jackery app hides its status label at that value, and a user-reported installation showed raw `batState=0` while the storage was neither charging nor discharging. The model and firmware were not recorded, so this is evidence from one installation, not model-wide hardware validation. `1` is Charging and `2` is Discharging, matching the app and observed Home Assistant readings. Unrecognized values display as Unknown; the original protocol value is retained in the `raw_value` attribute. |
| Net battery power (charging + / discharging −) | Sensor | Calculated | — | — | Whole-system battery power balance. Positive values mean charging; negative values mean discharging. |

### Solar (PV)

| Entity name | Type | MQTT field / calculation | Range | Options | Meaning |
| --- | --- | --- | --- | --- | --- |
| Total PV power | Sensor | <code>pvPw</code> | — | — | Combined power from the PV inputs. |
| Total PV energy | Sensor | <code>pvEgy</code> | — | — | Cumulative energy from the PV inputs. |
| PV1 power | Sensor | <code>pv1</code> | — | — | Current power at PV input 1. |
| PV1 energy | Sensor | <code>pv1Egy</code> | — | — | Cumulative energy at PV input 1. |
| PV2 power | Sensor | <code>pv2</code> | — | — | Current power at PV input 2. |
| PV2 energy | Sensor | <code>pv2Egy</code> | — | — | Cumulative energy at PV input 2. |
| PV3 power | Sensor | <code>pv3</code> | — | — | Current power at PV input 3. |
| PV3 energy | Sensor | <code>pv3Egy</code> | — | — | Cumulative energy at PV input 3. |
| PV4 power | Sensor | <code>pv4</code> | — | — | Current power at PV input 4. |
| PV4 energy | Sensor | <code>pv4Egy</code> | — | — | Cumulative energy at PV input 4. |
| PV charging power limit | Sensor | <code>pvMaxChgPower</code> | — | — | Maximum PV charging power reported by the device. |

### Grid connection and home consumption

| Entity name | Type | MQTT field / calculation | Range | Options | Meaning |
| --- | --- | --- | --- | --- | --- |
| Energy to home grid | Sensor | <code>inOngridPw</code> | — | — | Power at the SolarVault's OnGrid connection. Despite the entity name, this is not whole-home grid import. |
| Energy from home grid | Sensor | <code>inOngridEgy</code> | — | — | Cumulative energy at the SolarVault's OnGrid connection. |
| Power to home grid | Sensor | <code>outOngridPw</code> | — | — | SolarVault AC output power at the OnGrid connection; this is not the same as export to the public grid. |
| SolarVault on-grid output energy | Sensor | <code>outOngridEgy</code> | — | — | Cumulative energy at the SolarVault's OnGrid AC output. |
| Home-grid power limit | Sensor | <code>maxOutPw</code> | — | — | Device-reported limit for the SolarVault's OnGrid AC output. |
| Home consumption (calculated) | Sensor | Calculated | — | — | Estimated home consumption based on available meter and SolarVault power readings. Without a meter, SolarVault AC output is used as an estimate. |
| Public-grid net power (import + / export −) | Sensor | Calculated | — | — | Grid import minus export. Positive values mean import; negative values mean export. The calculation uses available meter readings when present. |
| CT import energy | Sensor | <code>inCtEgy</code> | — | — | Cumulative CT import energy reported by supported firmware. Disabled by default for new entity-registry entries because independent SolarVault Pro Max MQTT evidence for this field and its scale is not currently available; users can enable it manually. |
| CT export energy | Sensor | <code>outCtEgy</code> | — | — | Cumulative CT export energy reported by supported firmware. Disabled by default for new entity-registry entries because independent SolarVault Pro Max MQTT evidence for this field and its scale is not currently available; users can enable it manually. |
| Home consumption (device estimate) | Sensor | <code>otherLoadPw</code> | — | — | Estimate of other home loads reported by the SolarVault. |
| Grid AC input power | Sensor | <code>gridInPw</code> | — | — | AC input power reported for the grid side. |
| Grid AC output power | Sensor | <code>gridOutPw</code> | — | — | AC output power reported for the grid side. |
| Grid-side input power | Sensor | <code>inGridSidePw</code> | — | — | Separate reading for input power on the grid side. |
| Grid-side output power | Sensor | <code>outGridSidePw</code> | — | — | Separate reading for output power on the grid side. |
| Public-grid export limit | Sensor | <code>maxFeedGrid</code> | — | — | Public-grid export limit reported by the device. A separate number entity can change this setting. |

The CT import/export energy entities remain implemented with their existing
JSON fields (`inCtEgy`, `outCtEgy`), 0.01 scaling, and unique IDs. They are
created disabled by default only when Home Assistant creates a new registry
entry. Existing registry settings are not changed. This default reflects the
current evidence boundary: an earlier live capture is referenced in project
history, but its raw payload is unavailable, and the field-to-message mapping
and scaling have not been independently confirmed for SolarVault Pro Max.

The SolarVault's OnGrid readings describe power and energy at its own AC
connection. They do not represent whole-home grid import or export. For
whole-home readings, use a supported meter such as the SmartMeter 3P or D0
Reader.

### Backup output (EPS)

| Entity name | Type | MQTT field / calculation | Range | Options | Meaning |
| --- | --- | --- | --- | --- | --- |
| Backup output power | Sensor | <code>swEpsOutPw</code> − <code>swEpsInPw</code> | — | — | Net power at the backup/EPS output, calculated as output power minus input power. |
| Backup output energy | Sensor | <code>outEpsEgy</code> | — | — | Cumulative energy at the backup/EPS output. |
| Backup input power | Sensor | <code>swEpsInPw</code> | — | — | Current input power for the backup/EPS path. |
| Backup input energy | Sensor | <code>inEpsEgy</code> | — | — | Cumulative input energy for the backup/EPS path. |
| Backup power status | Sensor | <code>swEpsState</code> | Codes 0, 1 | Off; On | Device-reported state of the backup/EPS output; observed to follow the EPS switch state. |
| Backup power switch | Sensor | <code>swEps</code> | Codes 0, 1 | Off; On | Device-reported EPS switch state. A separate switch entity controls it. |

### Cumulative energy flows

These readings show cumulative energy assigned to each path by the SolarVault.

| Entity name | Type | MQTT field / calculation | Range | Options | Meaning |
| --- | --- | --- | --- | --- | --- |
| Backup-to-battery energy | Sensor | <code>acOtBatEgy</code> | — | — | Cumulative energy from the AC path into the battery. |
| PV-to-battery energy | Sensor | <code>pvOtBatEgy</code> | — | — | Cumulative PV energy charged into the battery. |
| PV-to-backup energy | Sensor | <code>pvOtAcEgy</code> | — | — | Cumulative PV energy routed to the AC/backup path. |
| PV-to-home-grid energy | Sensor | <code>pvOtOngridEgy</code> | — | — | Cumulative PV energy assigned to the OnGrid path. |
| Home-grid-to-backup energy | Sensor | <code>ongridOtAcLoadEgy</code> | — | — | Cumulative energy from the grid/OnGrid path to the AC load. |
| Battery-to-backup energy | Sensor | <code>batOtAcEgy</code> | — | — | Cumulative battery energy routed to the AC/backup path. |
| Battery-to-home-grid energy | Sensor | <code>batOtGridEgy</code> | — | — | Cumulative battery energy assigned to the grid path. |
| Home-grid-to-battery energy | Sensor | <code>ongridOtBatEgy</code> | — | — | Cumulative grid energy charged into the battery. |
| Backup-to-home-grid energy | Sensor | <code>acOtOngridEgy</code> | — | — | Cumulative energy from the AC path toward the OnGrid connection. |

### Status, network, and device readings

| Entity name | Type | MQTT field / calculation | Range | Options | Meaning |
| --- | --- | --- | --- | --- | --- |
| Inverter input power | Sensor | <code>stackInPw</code> | — | — | Power at the input of the inverter stack. |
| Inverter output power | Sensor | <code>stackOutPw</code> | — | — | Power at the output of the inverter stack. |
| Ethernet connected | Sensor | <code>ethPort</code> | Codes 0, 1 | No; Yes | Whether the device reports the Ethernet port as disconnected (0) or connected (1). This does not confirm that an IP address was assigned. |
| Wi-Fi signal strength | Sensor | <code>wsig</code> | — | — | Wi-Fi signal strength in dBm. A zero reading is treated as no usable signal measurement. |
| Wi-Fi signal quality | Sensor | <code>wsig</code> | — | Very good; Good; Medium; Weak; Very weak; Not connected | User-friendly signal band: Very good ≥ −50 dBm; Good ≥ −60 and < −50; Medium ≥ −70 and < −60; Weak ≥ −80 and < −70; Very weak < −80. Zero is a no-signal sentinel, never a dBm reading. “Not connected” requires an empty SSID plus explicit no-IP or zero-signal evidence; Ethernet state alone is not used. |
| Wi-Fi name | Sensor | <code>wname</code> | — | — | Name of the Wi-Fi network. An empty name is displayed as “Not connected” only when explicit no-IP or zero-signal evidence also exists; missing fields remain unknown. |
| Ethernet IP address | Sensor | <code>eip</code> | — | — | Shows the reported IP. `ethPort=0` shows “Not connected”; `ethPort=1` with an explicit empty or `0.0.0.0` IP shows “Connected, no IP address”. If the IP field has not been reported, it remains unknown. |
| Wi-Fi IP address | Sensor | <code>wip</code> | — | — | IP address of the Wi-Fi interface. An explicit disconnected state shows “Not connected”; an active interface with no reported IP shows “Connected, no IP address”. Missing protocol evidence remains unknown. Ethernet and Wi-Fi may be active at the same time. |
| Device capabilities | Sensor | <code>ability</code> | — | — | Capabilities reported by the device as a bitmask. |
| Function flags | Sensor | <code>funcEnable</code> | — | — | Function bitmask; decoded flags are also available as state attributes. |
| Device status | Sensor | <code>stat</code> | Codes 0, 1, 2, 3, 4, 5, 8 | Normal; Waiting; Alarm; Fault; Standby; Low power; Fast charging | General device status. The integration displays recognized statuses in English, such as Normal, Waiting, Alarm, Fault, Standby, Low Power, or Fast charging. |
| Operating mode | Sensor | <code>workMode</code> | 2 → Self-consumption; 4 → Custom; 7 → Tariff Mode; 8 → AI Mode; other values → Unknown | Translated mode label | Read-only telemetry shown alongside the writable Operating mode select. The sensor and select have distinct roles: the sensor reports the device value, while the select sends mode changes. Unsupported codes display as Unknown and the original value remains in the `raw_value` attribute. |
| Home-grid connection status | Sensor | <code>ongridStat</code> | Codes 0, 1 | Disconnected; Connected | Connection status of the OnGrid path. |
| CT connection status | Sensor | <code>ctStat</code> | Codes 0, 1 | Disconnected; Connected | Connection status of the CT/meter. |
| Grid meter connection | Sensor | <code>gridSate</code> | Codes 0, 1 | Not linked; Linked | Grid-meter link status reported by the device. |
| Inverter standby limit | Sensor | <code>maxInvStdPw</code> | — | — | Device-reported standby power limit for the inverter. |
| Grid-side standby limit | Sensor | <code>maxGridStdPw</code> | — | — | Device-reported standby power limit on the grid side. |
| Energy plan output power | Sensor | <code>energyPlanPw</code> | — | — | Power value reported for the energy plan. |
| Standby power threshold | Sensor | <code>standbyPw</code> | — | — | Power threshold used for standby operation. |
| System output power limit | Sensor | <code>maxSysOutPw</code> | — | — | Device-reported power limit at the system output. |
| System input power limit | Sensor | <code>maxSysInPw</code> | — | — | Device-reported power limit at the system input. |
| Grid outage switchover time (s) | Sensor | <code>offGridTime</code> | — | — | Reported duration or switchover time for off-grid operation, in seconds. |

## SolarVault controls

Controls are available only where supported by the connected device and
firmware. Read-only sensors can report the current value of a setting that also
has a separate control entity.

| Entity name | Control type | MQTT setting / command | Range | Options | Meaning |
| --- | --- | --- | --- | --- | --- |
| Automatic standby mode | Select | <code>autoStandby</code> | Codes 0, 1, 2 | Invalid; Standby; On | Selects the automatic standby behavior: Invalid, Standby, or On. |
| Operating mode | Select | <code>workModel</code> | Codes 2, 4, 7, 8 | Self-consumption; Custom; Tariff; AI | Selects Self-Consumption, Custom, Tariff Mode, or AI Mode. |
| Set charge limit | Number | <code>socChgLimit</code> | 50–100%, step 1; device bounds can override | — | Sets the battery charge limit; device-reported bounds can override the default range. |
| Set discharge limit | Number | <code>socDischgLimit</code> | 5–49%, step 1; device bounds can override | — | Sets the battery discharge limit; device-reported bounds can override the default range. |
| Default output power | Number | <code>defaultPw</code> | 0–200 W, step 10 | — | Sets default output power for Custom mode. |
| Maximum power to home grid | Number | <code>maxOutPw</code> | 0–2500 W, step 10 | — | Sets the SolarVault OnGrid AC output limit. This is separate from the public-grid export limit. |
| Maximum export to public grid | Number | <code>maxFeedGrid</code> | 0–2500 W, step 10 | — | Sets the public-grid export limit. This is separate from the SolarVault OnGrid AC output limit. |
| Automatic standby allowed | Switch | <code>isAutoStandby</code> | Codes 0, 1 | Off; On | Enables or disables automatic standby. |
| Backup power switch | Switch | <code>swEps</code> | Codes 0, 1 | Off; On | Turns the backup/EPS output on or off. |
| Grid outage fallback | Switch | <code>offGridDown</code> | Codes 0, 1 | Off; On | Enables or disables the grid-outage fallback. |
| Forced charging | Switch | <code>socForceChg</code> | Codes 0, 1 | Off; On | Enables or disables forced charging. |
| Follow meter | Switch | <code>isFollowMeterPw</code> | Codes 0, 1 | Off; On | Makes output power follow the meter. This control is available in Custom mode. |
| Restart | Button | <code>reboot=1</code> | Action code 1 | — | Sends a restart request to the main SolarVault. |

## SmartMeter 3P and Shelly Pro 3EM

The supported three-phase meter paths expose the following entities. The
MQTT total power sensors show the meter-reported totals. The separate
SolarVault energy-flow calculation can fall back to phase sums. The
cumulative phase energy readings are separate per-phase totals.

| Entity name | Type | MQTT field | Range | Options | Meaning |
| --- | --- | --- | --- | --- | --- |
| Total grid import power | Sensor | <code>tPhasePw</code> | — | — | Total grid import power reported by the meter. |
| Total grid export power | Sensor | <code>tnPhasePw</code> | — | — | Total grid export power reported by the meter. |
| L1 import power | Sensor | <code>aPhasePw</code> | — | — | Current grid import power on phase L1. |
| L2 import power | Sensor | <code>bPhasePw</code> | — | — | Current grid import power on phase L2. |
| L3 import power | Sensor | <code>cPhasePw</code> | — | — | Current grid import power on phase L3. |
| L1 export power | Sensor | <code>anPhasePw</code> | — | — | Current grid export power on phase L1. |
| L2 export power | Sensor | <code>bnPhasePw</code> | — | — | Current grid export power on phase L2. |
| L3 export power | Sensor | <code>cnPhasePw</code> | — | — | Current grid export power on phase L3. |
| Total grid import energy | Sensor | <code>tPhaseEgy</code> | — | — | Cumulative grid import energy across the phases. |
| Total grid export energy | Sensor | <code>tnPhaseEgy</code> | — | — | Cumulative grid export energy across the phases. |
| L1 import energy | Sensor | <code>aPhaseEgy</code> | — | — | Cumulative grid import energy on phase L1. |
| L2 import energy | Sensor | <code>bPhaseEgy</code> | — | — | Cumulative grid import energy on phase L2. |
| L3 import energy | Sensor | <code>cPhaseEgy</code> | — | — | Cumulative grid import energy on phase L3. |
| L1 export energy | Sensor | <code>anPhaseEgy</code> | — | — | Cumulative grid export energy on phase L1. |
| L2 export energy | Sensor | <code>bnPhaseEgy</code> | — | — | Cumulative grid export energy on phase L2. |
| L3 export energy | Sensor | <code>cnPhaseEgy</code> | — | — | Cumulative grid export energy on phase L3. |
| SmartMeter communication mode | Sensor | <code>commMode</code> | Codes 1, 2 | LAN; Cloud | Communication mode displayed as LAN or Cloud. |
| SmartMeter communication status | Sensor | <code>commState</code> | Codes 0, 1 | Offline; Online | Online/offline status of the meter. |
| SmartMeter IP address | Sensor | <code>wip</code> | — | — | IP address reported for the SmartMeter. |

### Optional reduced MQTT attributes

Open the Jackery integration's configuration for the SolarVault and enable
**Reduce MQTT SmartMeter attributes** to limit repeated attributes on MQTT
three-phase meters, including the Shelly Pro 3EM and HTO907A. The setting is
off by default. Saving reloads that config entry. After the meter reports
again, power attributes appear only on their matching power sensors and
configuration codes appear on **SmartMeter communication mode**. Turn the
option off and save to restore the previous attributes after the next meter
reports.

In the default mode, all 19 MQTT sensors for the meter carry all ten attributes.
For example, a template can read `state_attr('sensor.meter_ip_address', 'import_l1_w')`.
Use the following source entities in reduced mode. Replace the illustrative
entity IDs with the IDs in your HA installation.

| Attribute | Source entity in reduced mode | Updated Jinja expression |
| --- | --- | --- |
| `import_l1_w` | L1 import power | `state_attr('sensor.meter_l1_import_power', 'import_l1_w')` |
| `import_l2_w` | L2 import power | `state_attr('sensor.meter_l2_import_power', 'import_l2_w')` |
| `import_l3_w` | L3 import power | `state_attr('sensor.meter_l3_import_power', 'import_l3_w')` |
| `import_total_w` | Total grid import power | `state_attr('sensor.meter_total_grid_import_power', 'import_total_w')` |
| `export_l1_w` | L1 export power | `state_attr('sensor.meter_l1_export_power', 'export_l1_w')` |
| `export_l2_w` | L2 export power | `state_attr('sensor.meter_l2_export_power', 'export_l2_w')` |
| `export_l3_w` | L3 export power | `state_attr('sensor.meter_l3_export_power', 'export_l3_w')` |
| `export_total_w` | Total grid export power | `state_attr('sensor.meter_total_grid_export_power', 'export_total_w')` |
| `sche_phase` | SmartMeter communication mode | `state_attr('sensor.meter_communication_mode', 'sche_phase')` |
| `fun_form` | SmartMeter communication mode | `state_attr('sensor.meter_communication_mode', 'fun_form')` |

For automations that react to one of these attributes, update the trigger's
entity as well as the template. Use `state_attr` to preserve the raw value
and type. For numeric power calculations, `states('sensor.meter_l1_import_power')
| float(none)` reads the sensor's HA state and gives `none` for `unknown`
or `unavailable`. The sensor converts numeric MQTT values to numbers and HA
presents its state as a string. A sensor can retain its last state when a
message has no usable reading. Total power sensor states do not substitute
the calculated grid-flow fallback.

Check that the target entity is enabled and has received its own reading.
If you require a value only while the sensor is usable, guard the attribute
read with `has_value('sensor.meter_l1_import_power')`. A disabled or missing
entity provides no alternate attribute in reduced mode. The same applies
to the configuration codes when the communication mode sensor is disabled
or the meter has yet to report a usable `commMode`. Templates that need
the previous cross-entity access can keep the option off.

## Optional MQTT state-write reduction

Open **Settings → Devices & services → Jackery → Configure** for the SolarVault
and enable **Reduce repeated MQTT state writes**. The setting is off by default
and applies to that config entry. Saving reloads the entry. To restore the
previous reporting behavior, turn the setting off and save again.

With the option enabled, a read-only MQTT sensor can skip an unchanged report
when a message from another device merely redistributes its cached reading.
This applies to SolarVault and Work Mode sensors as well as MQTT SmartMeter,
CT, collector, plug and expansion-battery sensors. Identical reports from
the sensor's own device continue to update its report timestamp. Value,
attribute and availability changes continue to be published, including when
a meter update changes the SolarVault's calculated grid or home power.
HTTP polling and control entities use their existing reporting behavior.
The **Reduce MQTT SmartMeter attributes** setting can be used independently.

An automation or template that reads `states.sensor.example.last_reported`
may see an older timestamp. A skipped write also omits its `state_reported`
event. In either mode, `last_reported` can advance from cached values, so it
does not by itself establish when a device measured a value. Review any
freshness rule or event listener that expects a report on every MQTT update.
Keep the setting off if that reporting cadence is required.

## Other sub-device entities

### CT meter

| Entity name | Type | MQTT field | Range | Options | Meaning |
| --- | --- | --- | --- | --- | --- |
| CT power | Sensor | <code>phasePw</code> | — | — | Power reading from the CT sub-device. The direction depends on the connected meter type. |
| CT energy | Sensor | <code>phaseEgy</code> | — | — | Cumulative energy reading from the CT sub-device. |

### Jackery D0 Reader (HTO910A)

| Entity name | Type | MQTT field | Range | Options | Meaning |
| --- | --- | --- | --- | --- | --- |
| D0 meter import power | Sensor | <code>inPw</code> | — | — | Grid import power reported by the D0 meter. |
| D0 meter export power | Sensor | <code>outPw</code> | — | — | Grid export power reported by the D0 meter. |
| D0 meter communication status | Sensor | <code>commState</code> | Codes 0, 1 | Offline; Online | Online/offline communication status. |
| D0 meter communication mode | Sensor | <code>commMode</code> | Codes 1, 2 | LAN; Cloud | Communication mode displayed as LAN or Cloud. |
| D0 meter IP address | Sensor | <code>wip</code> | — | — | IP address reported for the meter reader. |

### Smart Plug

| Entity name | Type | MQTT field / command | Range | Options | Meaning |
| --- | --- | --- | --- | --- | --- |
| Smart plug power | Sensor | <code>outPw</code> (fallback: <code>power</code>) | — | — | Current output power of the plug. |
| Smart plug energy | Sensor | <code>totalEgy</code> | — | — | Cumulative energy measured by the plug. |
| Switch smart plug | Switch | State: <code>sysSwitch</code> (fallback: <code>switchSta</code>); command: <code>sysSwitch</code> | Codes 0, 1 | Off; On | Turns the plug on or off. The integration permits control only in local/LAN communication mode. |

### BP2500 expansion battery

| Entity name | Type | MQTT field | Range | Options | Meaning |
| --- | --- | --- | --- | --- | --- |
| Charged energy | Sensor | <code>inEgy</code> | — | — | Cumulative charging energy for this expansion battery. |
| Discharged energy | Sensor | <code>outEgy</code> | — | — | Cumulative discharging energy for this expansion battery. |

## Optional SmartMeter HTTP entities

Enable **Poll SmartMeter via HTTP** in the integration options to request these
additional readings from a compatible SmartMeter 3P over the local network.
They appear after a successful HTTP response.

| Entity name | Type | Local HTTP field | Range | Options | Meaning |
| --- | --- | --- | --- | --- | --- |
| L1 voltage | Sensor | <code>volt1</code> | — | — | Voltage on phase L1. |
| L2 voltage | Sensor | <code>volt2</code> | — | — | Voltage on phase L2. |
| L3 voltage | Sensor | <code>volt3</code> | — | — | Voltage on phase L3. |
| L1 current | Sensor | <code>curr1</code> | — | — | Current on phase L1. |
| L2 current | Sensor | <code>curr2</code> | — | — | Current on phase L2. |
| L3 current | Sensor | <code>curr3</code> | — | — | Current on phase L3. |
| L1 reactive power | Sensor | <code>rep1</code> | — | — | Reactive power on phase L1. |
| L2 reactive power | Sensor | <code>rep2</code> | — | — | Reactive power on phase L2. |
| L3 reactive power | Sensor | <code>rep3</code> | — | — | Reactive power on phase L3. |
| L1 apparent power | Sensor | <code>ap1</code> | — | — | Apparent power on phase L1. |
| L2 apparent power | Sensor | <code>ap2</code> | — | — | Apparent power on phase L2. |
| L3 apparent power | Sensor | <code>ap3</code> | — | — | Apparent power on phase L3. |
| L1 power factor | Sensor | <code>fact1</code> | — | — | Power factor on phase L1. |
| L2 power factor | Sensor | <code>fact2</code> | — | — | Power factor on phase L2. |
| L3 power factor | Sensor | <code>fact3</code> | — | — | Power factor on phase L3. |
| Grid frequency | Sensor | <code>freq</code> | — | — | Measured grid frequency. |

## Optional Jackery cloud firmware checks

Enable **Check firmware versions through the Jackery cloud** in the integration
options and provide the Jackery account, password, and two-letter region. This
feature is off by default. It sends those credentials and each device serial to
the Jackery API; the account-derived API client ID is calculated in memory and
is not stored. Jackery allows only one active account login, so a Home
Assistant firmware check signs you out of the official Jackery app. The
integration logs in once per poll cycle and makes a separate
`device/ota/list` GET for the main SolarVault and each known expansion battery.
It checks on startup, when a new expansion battery is discovered, and every 24
hours. A device without an account-matched API row remains unavailable without
blocking the other devices.

| Entity name | Type | API field | Meaning |
| --- | --- | --- | --- |
| Firmware | Diagnostic sensor, attached to each device | `currentVersion` | Jackery backend's reported firmware. Attributes include raw `targetVersion`, raw `updateStatus`, its known app meaning, and the last check times. This is not an independent device measurement. |

The sensor appears in the entity list for the main device and for each detected
expansion battery. Home Assistant does not add it to a dashboard automatically;
add the **Firmware** entity to a dashboard card if you want it there.

The integration treats API status `0` as an offered update and creates a
persistent notification once for that device and offered target. Status `1`
means downloading, `2` means installing, and `6` means no pending update. Other
values are retained as unknown; the integration does not infer an update from a
version-string comparison. A missing `targetVersion` stays missing in the
raw `target_version` attribute; `app_display_target_version` separately mirrors
the app's fallback to `currentVersion` for its target label. The notification
does not present that fallback current value as a new target.
Status meanings follow the inspected Jackery app callback; only the no-update
case has been observed in a saved API response. Update download and installation
are not implemented.
