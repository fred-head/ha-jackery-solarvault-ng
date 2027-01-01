# Changelog

All notable user-facing changes to Jackery SolarVault NG are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

Changes in **Unreleased** are planned for a future release.

## [Unreleased]

## [3.3.0-rc.2] - 2027-01-01

### Removed

- Withdraw the unverified BP2500 per-pack cell temperature sensor until a real
  Type-101 hardware capture confirms that expansion packs report `cellTemp`.

## [3.3.0-rc.1] - 2027-01-01

### Added

- Expose the per-pack cell temperature reported by Type-101 `batteryPacks`
  telemetry when the `cellTemp` field is present.

### Changed

- The `maxFeedGrid` number uses the reported `maxInvStdPw` as its upper limit
  when available, with 2500 W as the initial fallback. [Upstream PR #46](https://github.com/csoscd/ha-solarvault/pull/46)

### Fixed

- Ignore empty Type-23, Type-101, Type-102, Type-106 and Type-107 message bodies
  so they do not replace telemetry or refresh host freshness during polling or
  reconnects.
- Restore cumulative energy sensor values after a Home Assistant restart while
  keeping live measurements dependent on fresh device telemetry.

## [3.2.0] - 2026-12-29

### Added

- Add local Custom-mode charge and discharge schedules and one-off Storm Warning
  charging windows, with calendars, controls and Home Assistant actions. The
  integration reads the device's settings back after writes and skips confirmed
  unchanged settings. [Upstream PR #39](https://github.com/csoscd/ha-solarvault/pull/39)
- Expose the highest and lowest battery cell temperatures and voltages, the
  scheduled charging power and the Ethernet MAC address reported by the SolarVault.
- Show live state of charge, charging power and discharging power for each
  BP2500 expansion battery that responds to the local MQTT battery poll.
  Thanks to csoscd for the original implementation. [Upstream PR #38](https://github.com/csoscd/ha-solarvault/pull/38)
- Add optional local HTTP polling for the HTO906A SmartMeter 1P with nine
  single-phase measurement and energy sensors. The option is disabled by default
  and shares the existing SmartMeter poll interval.
- Add the Auto-Aus Insel Timer with the four Jackery app choices and a
  selector that follows the device-reported `offGridTime` state.
- Add disabled-by-default measured total battery charge/discharge sensors from
  Type-106 samples. Keep the existing calculated totals and label both sources
  clearly. [Upstream PR #43](https://github.com/csoscd/ha-solarvault/pull/43)

### Changed

- Reduce repeated child listener scans, device lookups and shallow copies
  during MQTT updates while keeping entity reporting and attributes intact.
- Reduce synchronous work in the optional Protocol Observer for known MQTT
  messages and sampled captures. Preserve discovery counters, storage formats
  and sampling intervals.
- Rename `offGridDown` from the misleading grid-outage fallback label to
  Auto-Aus Insel and use the statically identified type-108/cmd-121 path for
  both off-grid shutdown settings. Correct the reported timer sensor to
  seconds based on the firmware's minute-valued status field.
- The `maxOutPw` number uses the reported `maxInvStdPw` as its upper limit when
  available, with 2500 W as the initial fallback until a valid limit arrives.
  [Upstream PR #43](https://github.com/csoscd/ha-solarvault/pull/43)

### Fixed

- Child reports with `commState=0` no longer refresh last-seen. Partial reports
  inherit the cached offline state, and an explicit online report restores
  freshness. [Upstream PR #43](https://github.com/csoscd/ha-solarvault/pull/43)

### Removed

- Withdraw the two experimental performance options from the development
  branch. MQTT three-phase meters expose the full attribute set and entity
  reporting keeps its existing cadence. Previously saved settings for these
  options are ignored.

## [3.2.0-rc.2] - 2026-12-26

### Added

- Add the Auto-Aus Insel Timer with the four Jackery app choices and a
  selector that follows the device-reported `offGridTime` state.
- Add disabled-by-default measured total battery charge/discharge sensors from
  Type-106 samples. Keep the existing calculated totals and label both sources
  clearly. [Upstream PR #43](https://github.com/csoscd/ha-solarvault/pull/43)

### Fixed

- Child reports with `commState=0` no longer refresh last-seen. Partial reports
  inherit the cached offline state, and an explicit online report restores
  freshness. [Upstream PR #43](https://github.com/csoscd/ha-solarvault/pull/43)

### Changed

- Rename `offGridDown` from the misleading grid-outage fallback label to
  Auto-Aus Insel and use the statically identified type-108/cmd-121 path for
  both off-grid shutdown settings. Correct the reported timer sensor to
  seconds based on the firmware's minute-valued status field.
- The `maxOutPw` number uses the reported `maxInvStdPw` as its upper limit when
  available, with 2500 W as the initial fallback until a valid limit arrives.
  [Upstream PR #43](https://github.com/csoscd/ha-solarvault/pull/43)

## [3.2.0-rc.1] - 2026-12-25

### Added

- Show live state of charge, charging power and discharging power for each
  BP2500 expansion battery that responds to the local MQTT battery poll.
  Thanks to csoscd for the original implementation. [Upstream PR #38](https://github.com/csoscd/ha-solarvault/pull/38)
- Add optional local HTTP polling for the HTO906A SmartMeter 1P with nine
  single-phase measurement and energy sensors. The option is disabled by default
  and shares the existing SmartMeter poll interval.

### Changed

- Reduce repeated child listener scans, device lookups and shallow copies
  during MQTT updates while keeping entity reporting and attributes intact.
- Reduce synchronous work in the optional Protocol Observer for known MQTT
  messages and sampled captures. Preserve discovery counters, storage formats
  and sampling intervals.

### Removed

- Withdraw the two experimental performance options from the development
  branch. MQTT three-phase meters expose the full attribute set and entity
  reporting keeps its existing cadence. Previously saved settings for these
  options are ignored.

## [3.1.3] - 2026-12-03

### Fixed

- Correct Protocol Discovery's Shelly Pro 3EM contracts: recognize integer
  `funForm` and `schePhase` on Type-101 children and the existing eight-field
  Type-23 energy set for `devType=3`, `subType=2`, while retaining field,
  type, subtype, and message-context checks.
- Count verified Cloud Firmware Monitor callbacks as a distinct entity
  update source; report missing subscriptions and callbacks without a live
  entity. Diagnostics schema version 5 adds aggregate listener counts without
  initiating cloud requests.
- Classify a fully initialized, never-pressed Reboot button's normal
  `unknown` state as `expected_no_action`, export the safe key `reboot`, and
  retain its raw unknown-state count. Diagnostics schema version 6 adds the
  classification without changing Reboot behavior.

## [3.1.2] - 2026-11-28

### Fixed

- Preserve expansion-battery Cloud Firmware sensor identities during child
  registry migration so their presence does not block MQTT battery sensors.

## [3.1.1] - 2026-11-27

### Fixed

- Keep the Jackery account and region optional when cloud firmware checks are
  disabled, so unrelated option changes do not require cloud credentials.

## [3.1.0] - 2026-11-27

### Added

- Add optional, disabled-by-default Jackery cloud firmware checks for the main
  SolarVault and discovered expansion batteries. The integration checks each
  serial separately every 24 hours and notifies once when the API reports an
  offered update. Warn users that the cloud login signs them out of the
  official Jackery app because Jackery allows only one active login.

### Changed

- Reduce Protocol Discovery false positives with context-scoped host and child
  field sets, validated field types, explicit unknown-command records, and a
  single Type-23 expansion-battery observation path. Real-capture fields are
  accepted only in their observed message contexts; existing discovery data
  migrates without deleting or reclassifying historical signatures.

## [3.0.1] - 2026-11-26

### Added

- Package the integration as `jackery.zip` for each published GitHub release so
  HACS and the Home Assistant Marketplace can count release asset downloads.

### Changed

- Classify registered entities by their diagnostic cause and compare registry
  entries with live Home Assistant runtime objects across entity platforms.
- Treat Wi-Fi and Ethernet as independent links, clear cached IP values after
  proven link changes, and never interpret `wsig=0` as a measured dBm value.
- Create CT import/export energy sensors disabled by default on new registry
  entries while preserving their protocol fields, scaling, and identities.

## [3.0.0] - 2026-11-23

### Added

- Promote the 3.0.0 release-candidate functionality to stable, including
  Home Assistant diagnostics, optional protocol and BMS capture, expanded
  device status sensors, and installation, upgrade, and troubleshooting guides.

### Changed

- Complete the incremental protocol, transport, device-classification,
  calculation, coordinator, and entity refactors while preserving established
  behavior and Home Assistant entity identities.
- Improve translated operating, battery, network, and EPS status displays;
  retain raw protocol values for diagnostics.

### Fixed

- Remove the retired Auto Standby number entity during setup while preserving
  the current selector.
- Recognize integer `cmd` values during optional protocol discovery and safely
  record non-integer values as payload type mismatches.
- Preserve existing devices, entities, settings, and history across the tested
  upgrade paths, with automatic recovery from stale MQTT and HTTP readings.

## [3.0.0-rc.4] - 2026-11-21

### Changed

- Display `batState=0` as Neutral, since the Jackery app hides the status label
  when the battery is neither charging nor discharging.
- Expose the read-only Operating Mode sensor alongside the writable selector on
  new installations as well as upgrades. Codes `2`, `4`, `7`, and `8` display
  translated labels; unknown codes display as Unknown, with the original
  `workMode` value retained in `raw_value`.

## [3.0.0-rc.3] - 2026-11-21

### Added

- Add a translated Wi-Fi signal quality sensor while retaining the numeric dBm
  sensor, and present explicit Wi-Fi name/IP absence sentinels as readable
  network states.
- Display Ethernet connection as a translated Yes/No state and distinguish a
  disconnected port from a connected port without a reported IP address.

### Changed

- Display battery status as Charging, Discharging, or Unknown while retaining
  the raw protocol value for diagnostics.
- Display both EPS switch fields as translated Off/On states, preserving their
  existing sensor entities and identities.

### Fixed

- Remove four obsolete Jackery sensor registry entries during setup migration,
  while retaining current replacement sensors and controls.

## [3.0.0-rc.2] - 2026-11-20

### Added

- Document the successful 3.0.0-rc.1 Marketplace install and restart test, plus
  the tested Marketplace ownership workaround for an existing Jackery Official
  installation.

### Fixed

- Recover the known duplicate Jackery CT records inherited from an Official
  1.0-to-2.0 upgrade, including installations already blocked after installing
  NG RC1. Migrate the active meter in place and retain the old device and sensor
  entries with a review label and a dismissible explanation. Users can remove
  the verified old device through Home Assistant after checking references;
  ambiguous or foreign records remain protected.

## [3.0.0-rc.1] - 2026-11-19

### Added

- Add a downloadable Home Assistant diagnostics report for the integration,
  including connection freshness, child-device and entity health information.
  The standard report is bounded and designed to omit or redact sensitive
  identifiers.
- Add optional, disabled-by-default protocol, alert, and BMS log capture for
  targeted troubleshooting. These features can retain raw device data; review
  their diagnostic output before sharing it.
- Add dedicated user guides for installation, upgrades, devices and entities,
  and troubleshooting. The device reference includes per-device detection,
  transports, validation evidence, and entity ranges and options.

### Changed

- Refactor the original integration’s core, moving key protocol, calculation,
  device-classification, transport, runtime-state, discovery, and
  entity-definition responsibilities into dedicated modules. Preserve
  established behavior and Home Assistant entity identities while providing a
  more maintainable foundation for future development.
- Expose Forced Charging as an on/off switch. It does not set a charge
  percentage.
- Set the default charge-limit range to 50–100% and the discharge-limit range
  to 5–49%; use device-reported bounds when available.
- Allow the public-grid export limit control to reach 2500 W. This is separate
  from the SolarVault's OnGrid AC output limit.
- Apply changed connection and polling options by reloading the integration
  entry.
- Keep Home Assistant 2025.8.0 as the minimum version while supporting newer
  device-registry APIs.

### Fixed

- Restore HTTP SmartMeter entities whose unique IDs were stripped by an older
  Community migration. Keep the original entity and history; remove only a
  verified, untouched generated `_2` duplicate and leave ambiguous conflicts
  intact for review.
- Confirm lowercase device serial numbers in uppercase before creating MQTT
  subscriptions. Missing MQTT replies now create a repair warning instead of
  assuming the token is invalid and starting reauthentication.
- Preserve existing Home Assistant devices, entities, user settings, and
  history across the tested upgrade paths from Jackery Official, the Community
  integration, and earlier NG installations.
- Keep child devices with the same serial number under different SolarVaults
  separate, and avoid creating replacement entities when an existing record
  can be migrated safely.
- Improve MQTT recovery: stale main-unit and child-device readings become
  unavailable, and valid reports restore them automatically.
- Prevent unrelated or malformed MQTT messages from refreshing the configured
  SolarVault's status or interrupting updates to other entities.
- Keep SmartMeter HTTP availability independent from MQTT updates. Repeated
  HTTP failures mark its readings unavailable, and valid measurements restore
  them.
- Improve grid and home-consumption calculations when meter readings expire or
  are absent, while preserving valid zero-valued measurements.
- Block Smart Plug commands when the plug is not in local/LAN communication
  mode.
- Keep re-authentication tied to the active Home Assistant entry so a refreshed
  token can restart communication cleanly.

---

## Earlier releases

The entries below summarize user-visible changes from versions before 3.0.0.
Historical behavior may have changed since those releases; see the current
user guides for supported devices, controls, and setup instructions.
The former 2.3.0 section was marked unreleased; applicable changes from it have
been consolidated into the 3.0.0 release-candidate notes above.

## [2.2.0] - 2026-07-27

### Added

- Add support for the Jackery D0 Reader (HTO910A), including total grid import
  and export readings.
- Use D0 Reader measurements as a grid source when a SmartMeter 3P is not
  available.

## [2.1.0] - 2026-07-27

### Added

- Add a writable public-grid export limit control, separate from the
  SolarVault's OnGrid output limit.

## [2.0.3] - 2026-07-26

### Added

- Add the SolarVault's Wi-Fi IP address as a sensor.

## [2.0.2] - 2026-07-25

### Fixed

- Restore SmartMeter and expansion-battery entities after Home Assistant
  restarts, and prevent duplicate unavailable entities after migration.

### Added

- Add the 1200 W output option for SolarVault 3 Pro devices.

## [2.0.1] - 2026-07-24

### Fixed

- Prevent calculated home-consumption power from showing negative values.

## [2.0.0] - 2026-07-23

### Added

- Support multiple SolarVaults in one Home Assistant installation.
- Add a re-authentication flow for an expired or rejected device token.
- Show the detected device model, firmware, and human-readable status readings.

### Changed

- Include the SolarVault serial number in entity identities so multiple units
  can be configured independently.
- Block Smart Plug control while the plug uses cloud-relay communication.

## [1.3.9] - 2026-07-17

### Fixed

- Keep expansion-battery energy entities available between their infrequent
  reports instead of repeatedly removing and recreating them.

## [1.3.8] - 2026-07-17

### Fixed

- Preserve the last valid expansion-battery energy reading when the device
  reports a null value.

## [1.3.7] - 2026-07-17

### Changed

- Restrict the SolarVault OnGrid output setting to the values supported by the
  Jackery app at that time.

## [1.3.6] - 2026-07-17

### Fixed

- Keep BP2500 expansion-battery sensors available between reports.

## [1.3.5] - 2026-07-17

### Fixed

- Correctly display the SmartMeter communication mode as LAN or Cloud.

## [1.3.4] - 2026-07-17

### Added

- Add English and German names for sensors and controls, plus readable device
  and connection status values.

## [1.3.3] - 2026-07-17

### Added

- Add translations for controls and the configuration flow.

### Changed

- Replace German Work Mode option values with translated values. Automations
  that used the old option strings needed to be updated.

## [1.3.2] - 2026-07-17

### Changed

- Reduce the delay before app-initiated operating-mode changes appear in Home
  Assistant.

## [1.3.1] - 2026-07-17

### Fixed

- Keep changes made with supported controls from reverting to the previous
  displayed value while waiting for device updates.

## [1.3.0] - 2026-07-17

### Added

- Add controls for operating mode, default output power, grid-outage fallback,
  and meter-following behavior.

### Changed

- Replace the read-only Work Mode sensor with a selectable operating-mode
  control.

### Removed

- Remove obsolete read-only sensors that duplicated the new controls.

## [1.2.1] - 2026-07-15

### Added

- Add additional grid, inverter, PV-limit, standby, and system power readings
  reported by the SolarVault.

## [1.2.0] - 2026-07-15

### Added

- Add a Home Assistant restart button, an Automatic Standby selector, device
  status readings, and support for meter-reader sub-devices.

## [1.1.70] - 2026-07-15

### Fixed

- Correct the home-consumption calculation for balanced grid export.

## [1.1.69] - 2026-07-15

### Added

- Add Wi-Fi, Ethernet, device-capability, and SmartMeter communication
  diagnostic readings.

## [1.1.67] - 2026-07-14

### Added

- Add an experimental numeric forced-charge target. Its meaning was not fully
  established and the control has since been superseded by the on/off switch
  described under Unreleased.

## [1.1.66] - 2026-07-14

### Added

- Add cumulative CT import and export energy readings.

## [1.1.65] - 2026-07-10

### Added

- Add cumulative BP2500 charge and discharge energy readings.

### Fixed

- Prevent SmartMeter and CT entities from disappearing when the SolarVault
  reports a different sub-device category.

## [1.1.64] - 2026-07-10

### Added

- Add cumulative SmartMeter 3P import and export energy readings for each phase.

## [1.1.63] - 2026-07-10

### Added

- Start the community fork of the Jackery Official integration, adding
  SolarVault 3 Pro Max readings and correcting SmartMeter 3P device detection.
