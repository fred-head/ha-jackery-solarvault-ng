# Phase 3 diagnostics architecture

## 1. Foundation baseline

This document is the binding technical basis for Phase 3. It was audited
against `refactor/v3-foundation` at
`ccaa100bbbea88d3d01904d7548aaf934c1b9a07`. The accepted Phase 2/2.5
architecture is a constraint, not a subject of this phase.

P3.3 adds a config-entry-only `diagnostics.py` endpoint on top of the P3.1
snapshot builder and P3.2 observation record. The integration retains distinct
owners for protocol/runtime state, child membership, transport mechanics and
Home Assistant effects. Diagnostics observes those owners without consolidating
or moving their state.

The Home Assistant integration currently stores entry runtime data in
`hass.data[DOMAIN][entry_id]`, not `ConfigEntry.runtime_data`. A later
diagnostics adapter must follow the repository's implemented setup boundary; a
runtime-data migration is outside Phase 3.

The current Home Assistant diagnostics contract supports a config-entry
function in `diagnostics.py` and optionally a device function. Home Assistant's
redaction helper is useful as a final defense, but it does not replace the
allowlist defined here. See the
[Home Assistant diagnostics documentation](https://developers.home-assistant.io/docs/core/integration/diagnostics/).

## 2. Goals and non-goals

Phase 3 diagnostics must provide a bounded, deterministic and JSON-serializable
snapshot that helps users and maintainers understand:

- integration and entry lifecycle state;
- host and child communication freshness;
- configured and active transport lifecycles;
- protocol cache shape and source-selection evidence;
- child membership and classification;
- SmartMeter MQTT and HTTP health;
- aggregate Home Assistant entity/device health;
- fixed, safe reason codes for degraded state.

The snapshot must be safe to attach to a public issue by default. Creating it
must be observational: it must not publish MQTT, make HTTP requests, start a
poll, run discovery, write entity state, mutate a registry, start reauth or
change any runtime collection.

Phase 3 diagnostics does not:

- redesign coordinator, runtime-state or discovery ownership;
- change routing, freshness, availability or source priority;
- add command acknowledgement or broker-connectivity semantics;
- expose a protocol command interface;
- dump raw cache, payload, config-entry, entity-state or registry objects;
- certify hardware capabilities from field presence;
- implement a permanent MQTT trace or packet capture;
- replace the separate logging policy;
- reopen Phase 2/2.5 architectural decisions.

## 3. Current state owners

### 3.1 Ownership inventory

"Authoritative" below means authoritative for the integration's current
runtime decision, not an assertion that the device or network has a particular
physical state.

| Owner | Current information | Nature | Diagnostics use | Redaction or later observation need |
| --- | --- | --- | --- | --- |
| `CoordinatorRuntimeState.data_cache` | Main raw/normalized keys, derived calculation keys, child containers, expansion-battery map and optimistic control writes | Authoritative current integration cache, but heterogeneous and not a message log | Read only through explicit semantic selectors and bounded structural counts | Never export the mapping, arbitrary keys or raw child dictionaries |
| `CoordinatorRuntimeState.last_update_time`, `start_time`, `ever_received` | Accepted host-topic activity and coordinator start reference | Authoritative communication freshness | Export non-negative ages, stale decision and ever-received flag | Never export absolute timestamps |
| `CoordinatorRuntimeState.subdevice_last_seen` | Last accepted activity per validated child serial | Authoritative child communication freshness, not per-measurement freshness | Join through child aliases and export age/availability | Serial keys require aliases; do not imply every cached measurement is fresh |
| `CoordinatorRuntimeState.power_live_seen` | Preferred live field to message-type/receipt-time evidence | Authoritative Type-106 arbitration evidence | Summarize only the fixed preferred-field set and ages | No arbitrary keys; no absolute timestamps |
| `CoordinatorRuntimeState.power_106_samples` | Most recent Type-106 value/time for preferred fields | Authoritative snapshot evidence | Report presence and age for fixed fields; numeric sample values are not needed in the default export | Copy first; no raw mapping |
| `CoordinatorRuntimeState.energy_sources` | Calculation-owned source-decision metadata | Derived current source provenance | Export a schema-checked semantic summary, currently the `grid` decision | Accept only fixed source/reason enums and finite numeric/count fields |
| `ChildDiscoveryState.known_children` | Children for which dynamic discovery has registered membership | Authoritative in-memory discovery membership | Build the child identity universe and membership flags | Serial values become snapshot-local aliases |
| `ChildDiscoveryState.expansion_batteries` | Once-discovered expansion membership | Authoritative discovery policy input | Export boolean/family information and the retained-freshness policy | Serial values become aliases |
| `ChildDiscoveryState.missing_since` | Missing-list timers | Authoritative current removal-timer state, derived from reconciliation policy | Export age and due/not-due semantic state | Serial keys require aliases; absolute timestamps are forbidden |
| Coordinator host fields | `_device_sn`, `_device_type`, `_soft_ver`, configured topic/token/host inputs | Current host identity and captured metadata | Export host alias, identity origin, validated device type/model and a bounded firmware value | Never export serial, token, MQTT host or topic prefix; firmware is untrusted text |
| Coordinator reauth and migration fields | `_reauth_started`, `_child_migration` | Current HA workflow guard and child-identity safety result | Export guard boolean and aggregate conflict counts/categories | Do not export entry/entity IDs, serials, protected sets or existing hash references |
| Coordinator listener/callback fields | `_sensors`, dynamic-add callbacks | HA runtime references, not the full entity registry | At most aggregate callback-capability/listener counts for consistency checks | Never serialize entities, listener keys, unique IDs or callback objects |
| Cloud Firmware Monitor listeners | Registered callbacks for cloud firmware entities | Read-only callback count and exact membership checks for a runtime entity's own update callback | Never export callback objects or inspect credentials, records, cloud responses, or task state |
| Coordinator task/lifecycle fields | `_data_task`, `_smartmeter_http_task`, `_subscribed`, `_poll_105_counter`, lifecycle lock | Application lifecycle and scheduling state | Export normalized task/lifecycle enums and configured cadence | `_subscribed` means startup completed, not broker connected; lock/counter internals are not exported |
| Coordinator HTTP creation state | `_http_sm_sensor_sns_created` | Set of meter serials whose HTTP entity sets were created | Export alias count/list and duplicate-prevention state | Serial values require the same child alias map |
| MQTT transport | Per-instance unsubscribe callbacks and their count | Authoritative ownership of active HA MQTT listener handles | Export owned-handle count only | Handles are not connectivity, broker health or successful subscription delivery |
| SmartMeter HTTP transport | Injected session and one call's URL/status/data result | Request-local mechanics only | No transport object or response is exported | URL/status are not persistently observable; never retain or export URL/IP/raw data |
| P3.2 diagnostics observation state | Selected HTTP target, attempt/success times, consecutive failures, bounded outcome/replacement/health and bounded protocol counters | Passive per-coordinator mirror of existing transitions with no operational authority | Copy the immutable observation snapshot into explicit P3.1 inputs | Never export request data, exception text, raw message types or identities; the target identifier enters only the shared alias relation |
| Config entry | Configuration data/options, entry state, source and title | HA configuration truth | Export only schema-derived booleans, bounded interval and safe entry-state enum | Never copy `entry.data`/`entry.options`; omit title, IDs and all raw strings |
| HA entity registry/state machine | Entry-owned entity records, disabled status and current HA states | Authoritative HA registration/state view | Aggregate counts by fixed platform and availability bucket | IDs, unique IDs, names, areas, state attributes and values are not exported |
| HA device registry | Entry-owned main/child device records and relationships | Authoritative HA device registration view | Aggregate device counts/roles only | Never export device IDs, identifiers, names, areas or `via_device` identifiers |

The Issue #58 reconciliation can deliberately retain historical device/entity
entries without runtime sensors. Existing registry inventory and state counts
include those entries, so unknown states or a registry/listener count mismatch
can reflect retained inventory rather than a new transport failure. The
`historical_devices` migration map and its per-entry storage are not exported:
device registry IDs, label IDs and notification acknowledgements remain local.

### 3.2 Corrected assumptions from the Phase 0/1 plan

The earlier plan predates several accepted fixes and extractions. Phase 3 uses
these current facts:

- host activity and `ever_received` advance only after exact topic ownership and
  a structurally accepted JSON envelope; malformed JSON and foreign host topics
  do not refresh the host;
- MQTT unsubscribe callbacks are retained by `JackeryMqttTransport`, unwound on
  partial start and attempted exactly once on stop;
- `_subscribed` records successful coordinator application startup only and must
  never be labeled broker connectivity;
- runtime state already persists Type-106 live/snapshot evidence and selected
  energy-source metadata;
- runtime cache/freshness and child discovery membership have separate
  Home-Assistant-independent owners;
- HTTP and MQTT entity health are isolated, and MQTT fan-out deliberately skips
  HTTP-only listeners;
- HTTP replacement serials receive distinct entity sets and old meter entities
  remain registered but unavailable;
- child freshness is communication freshness, not field-level measurement age;
- P3.2 passively mirrors the HTTP failure counter, selected meter and bounded
  outcome/health transitions without changing the poll loop's authority;
- P3.2 provides fixed-cardinality route/error counters and an unknown-message
  count; command outcome history and broker-connection state remain unavailable.

## 4. Diagnostics data contract

### 4.1 Contract rules

The root object has exactly these stable logical sections:

```text
integration
host
transport
protocol
freshness
children
smartmeter
entities
health
```

Every field is explicitly declared by the snapshot schema. The cause-oriented
entity classification is schema version 3; schema version 4 adds bounded
unknown-command records to opt-in Protocol Discovery. Schema version 5 adds
Cloud Firmware Monitor listener counts and an orphan-listener consistency
finding. Schema version 6 adds the expected `expected_no_action`
classification for a fully initialized, active Reboot button whose Home
Assistant state is `unknown` because it has never been pressed, and allows its
fixed `reboot` key in safe entity details. Version 2 consumers must account for
the entity health and
registry/runtime fields added in version 3. Missing information uses
`null`, an empty collection or the fixed enum `unknown`; it is never guessed as
healthy. Booleans and numbers keep their types. Non-finite numbers are rejected.
Absolute wall-clock times are converted to rounded, non-negative ages.

Implementation class names, private attribute names, callback objects and task
representations are not contract fields. A future internal rename should require
only an input-adapter change, not a diagnostics schema change.

### 4.2 Section contract

| Section | Purpose and source of truth | Allowed fields | Derived fields | Explicitly forbidden |
| --- | --- | --- | --- | --- |
| `integration` | Manifest plus HA/config-entry adapter | diagnostics schema version; manifest version; HA/Python versions; fixed entry-state enum; booleans for configured host/token/custom topic/legacy MQTT host; HTTP enabled; bounded poll interval; snapshot truncation counters | `identity_mode` as `configured`, `adopted` or `unknown`; configuration-presence booleans | Entry data/options dump, title, entry ID, unique ID, source data, tokens, topic prefix value, host value |
| `host` | Coordinator metadata and runtime state | alias `host`; safe numeric device type; code-owned model label; bounded firmware value; cache initialized flag | identity origin; fixed capability-presence tokens derived only from known fields | Host serial, network names/addresses, raw metadata, inferred hardware certification |
| `transport` | Coordinator lifecycle/tasks and MQTT handle count | MQTT lifecycle enum, owned subscription count, poll-task enum, HTTP-task enum, fixed QoS/retain facts, configured cadence and timeout | consistency flags such as `running_without_owned_subscriptions` | Broker URL/host, topic/prefix, callbacks, task repr, exception text; any claim that handles imply broker connectivity |
| `protocol` | Allowlisted views of runtime cache/evidence | bounded known semantic measurement values; known/unknown field counts; child-container counts; Type-106 evidence presence/ages; fixed route/error counters when later observed; energy-source metadata | semantic cache-shape flags and source status | `_data_cache`, raw wire keys not in the schema, raw payload/body, arbitrary unknown keys/values, message IDs, device timestamps |
| `freshness` | Runtime clocks plus discovery timers | host age/stale/ever-received; per-child alias, activity age, availability, missing age and retention policy | fixed availability and missing-state reason codes using existing timeout policy | Absolute timestamps, per-field age claims, serial-keyed mappings |
| `children` | Discovery membership joined to allowlisted cache classification | child alias; fixed family/model enums; numeric `devType`/`subType` when type-safe; fixed cache-container tokens; known/expansion flags; communication mode/state when type-safe | deterministic family and safe measurement-presence flags | Serial, name/scanName, IP, complete child dictionary, arbitrary metadata, writable capability inferred from unknown types |
| `smartmeter` | Child classifications, HTTP options/task and passive HTTP observation | MQTT SmartMeter aliases/count; HTTP enabled/task; target alias; created-set aliases/count; interval/timeout/threshold; last attempt/success ages; failure count; fixed last-outcome enum | `target_discovered`, source replacement state and bounded HTTP health status | IP, URL, serial, raw response, HTTP entity values, exception text; claim that an HTTP task or created entity means reachable |
| `entities` | HA entity/device registries, runtime entity platforms and state machine, scoped to the config entry | registry and enabled counts; raw HA state buckets; one primary cause classification per registry entity; bounded safe details for non-available classifications; device counts; runtime entity, MQTT, HTTP, and Cloud Firmware listener counts; missing and orphaned listener consistency details; registry/runtime consistency categories | mutually exclusive `available`, `disabled`, `expected_no_data`, `expected_inactive`, `pending_initialization`, `unexpected_unknown`, and `unexpected_unavailable` counts; corrected mismatch count | Entity/device/registry IDs, unique IDs, names, areas, state values, attributes, `raw_data` |
| `health` | Pure summary derived from the other sections | overall fixed enum; sorted fixed reason-code list; reauth guard; migration block-all flag, blocked-child count and conflict-category counts | `ok`, `degraded`, `unavailable` or `unknown` from documented reason precedence | Free-form reason text, exception strings, credentials, identities, claims of command confirmation or broker connectivity |

### 4.3 Entity health and registry/runtime consistency

`entities.classification_counts` is the primary, mutually exclusive view. Every
entry-owned registry entity contributes exactly once, so known counts sum to
`registry_total` when the adapter can read the registry. Classification uses
`disabled_by`, the HA state object, the known entity definition, copied current
protocol cache values, and setup lifecycle facts:

- `available`: the enabled entity has a state other than `unknown` or
  `unavailable`;
- `disabled`: the registry entry is disabled, regardless of a retained state;
- `expected_no_data`: current protocol evidence proves the interface supplying
  the Wi-Fi RSSI sample is absent because the interface is proven disconnected;
- `expected_inactive`: a valid canonical `workMode` other than 4 explains the
  unavailable Follow Meter switch;
- `expected_no_action`: the active, fully initialized Jackery Reboot button is
  `unknown` because it has never been pressed; this exception requires the live
  runtime object to be a `JackeryRebootButton`, and does not apply to a missing
  runtime object, disabled button, unavailable state or another button type;
- `integration_inactive`: the config entry is explicitly not loaded or is
  unloading, so its registered entities are not expected to have live states;
- `pending_initialization`: the config entry or its platform is still setting
  up, and the state is not yet usable;
- `unexpected_unknown` / `unexpected_unavailable`: no known cause explains the
  enabled entity's state.

The older `state_counts` field remains as a raw HA state-object view for
compatibility. Home Assistant's `ButtonEntity.state` is the last-press timestamp;
before the first press it is `None`, which Home Assistant exports as `unknown`.
That raw count remains `unknown` even when the active Reboot button is safely
classified as `expected_no_action`. A missing state object is also counted as raw
`unknown`; its primary classification separately uses runtime and lifecycle facts
to determine whether that state is expected. `classification_details` includes
only non-available causes and uses code-owned entity keys, fixed platform and
classification tokens. Details group repeated entries by fixed classification, platform and safe
entity key, and are capped at 32 groups. Each group carries a count; total and
omitted entity counts remain explicit. No entity IDs, unique IDs, user names,
device identifiers or state values enter the export.

`runtime_entity_count` comes from entry-owned Home Assistant entity platform
objects plus coordinator listener objects, joined by exact runtime `entity_id`
only inside the adapter. `expected_non_listener_entities` counts registered
button entities that correctly have no coordinator update listener. A missing
runtime object, extra runtime object, unresolved identity, or missing required
update listener is reported separately. `runtime_listener_counts` reports the
actual MQTT coordinator, HTTP coordinator, and Cloud Firmware Monitor callback
counts. Cloud Firmware sensors are satisfied only when the entity references
this config entry's monitor and that monitor confirms the entity's exact update
callback is registered. A monitor's existence alone does not satisfy a sensor.
The read-only check exposes only callback membership and aggregate count; it
does not trigger cloud requests or expose callback objects.

The legacy `missing_coordinator_listeners` field counts required update
listeners across these sources. An `orphaned_cloud_firmware_listener`
consistency detail reports monitor callbacks that no live runtime Cloud
Firmware entity owns, such as a callback retained after entity removal; its
group count is the number of orphaned callbacks. `mismatch_count` includes
missing and orphaned listeners with the existing missing-runtime,
unregistered-runtime, and unresolved-identity categories. Expected buttons,
and a disabled monitor with no Cloud Firmware entities, do not increase it.
Pending platform initialization is excluded from missing-runtime counts until
setup completes. All details are bounded and omit entity identity.

`workMode` is the classification input. The established protocol normalizer
may populate it from `workModel` for the known Type-106 selector alias; the
classifier itself does not fall back to `workModel` or equate arbitrary fields.
Missing or invalid mode evidence leaves the Follow Meter switch unexplained.

### 4.4 Semantic protocol fields

The default export may include a deliberately small numeric measurement set to
make source and formula failures diagnosable. The contract uses semantic names,
not a raw cache copy. Initial candidates are solar power, main battery charge and
discharge power, grid import/export power, EPS input/output power, and the
derived grid, battery and home net values. Each selector must accept only a
finite numeric value and must preserve zero.

Child entries expose whether known power/energy fields are present, not their
complete values. HTTP measurements remain entity-owned and are not copied into
the default diagnostics export. Expanding either allowlist requires a reviewed
schema change and full-output privacy tests.

The current energy-source record permits only:

- source: `cts`, `collectors`, `system` or `unavailable`;
- non-negative activity age or `null`;
- non-negative `skipped_stale` and `skipped_missing` counts;
- a code-owned reason enum derived from the current fixed reason text.

Arbitrary mappings added to `energy_sources` in the future do not automatically
become diagnostics fields.

### 4.5 Observation availability

P3.2 supplies bounded passive observations to the P3.3 adapter. Fields without
an authoritative owner remain `unknown`/`null`; the endpoint does not synthesize
them:

| Desired field | P3.3 status and source |
| --- | --- |
| HTTP last attempt/success age | Available from the coordinator HTTP-observation record |
| HTTP consecutive failures and last outcome | Available from the coordinator HTTP-observation record |
| HTTP last status category | Available as the bounded P3.2 outcome category |
| Accepted route/error counters | Available from the HA-independent protocol-observation record |
| Unknown-message count | Available as a count from the protocol-observation record; no raw type string |
| MQTT broker connectivity | `unknown`; the integration owns no stable public connection state |
| Publish/command outcome history | Omitted; the transport retains no outcome state or correlation |

## 5. Privacy, redaction and aliasing

### 5.1 Allowlist first

The builder constructs a new object from declared fields. It must never sanitize
an arbitrary object and then assume the remainder is safe. Home Assistant's
`async_redact_data` may be applied to the completed allowlisted object as a final
defense only.

The following handling is mandatory:

| Data class | Rule |
| --- | --- |
| Tokens, passwords, credentials, API keys, authorization/cookies, private keys/certificates | Never copy, compare only for a boolean such as `token_configured` when useful |
| Host and child serials | Replace with one snapshot-local alias map; never expose full, partial or hashed serials |
| Config-entry IDs and unique IDs | Never export; use no persistent entry alias |
| Entity, device and registry IDs | Use internally only for scoped lookups; export counts, never identifiers |
| Entity IDs and entity unique IDs | Never export, including dictionary keys |
| IP addresses, MAC/BSSID and hostnames | Never export or partially redact |
| MQTT topics and topic prefixes | Never export configured values; at most emit the constant shape `{prefix}/device/{host}/status|event` |
| SSIDs and network names | Never export |
| User-defined device/entity names, `name`, `scanName`, area/location | Never export |
| URLs and query strings | Never export, including HTTP measurement URLs |
| Exception text | Never export; map only at the catch site to fixed code-owned categories |
| Raw MQTT/HTTP payloads and cache dictionaries | Never export |
| `extra_state_attributes["raw_data"]` and all entity attributes | Never use as diagnostics input |
| Firmware string | Accept only a short, conservative version-token form; otherwise use `null` plus a fixed invalid-value flag |
| Model/family/source/status strings | Accept only code-owned enum values, never arbitrary protocol strings |

### 5.2 Snapshot-local aliases

Alias assignment occurs before any section is built:

1. The active host is always `host`.
2. Collect child serials from copied discovery membership, copied freshness keys,
   allowlisted child containers, expansion membership and HTTP creation/target
   state.
3. Sort the raw serials only in memory and assign `child_001`, `child_002`, ... .
4. Reuse that same alias everywhere in `freshness`, `children`, `smartmeter`,
   source metadata and health summaries.
5. Discard the reverse map before returning the snapshot.

Aliases are deterministic for identical input within a snapshot. They are not
persisted and are not intended to remain stable after membership changes or
reload. A stable hash is prohibited because it enables correlation and can make
guessable serials recoverable. If a malformed record has no validated serial,
it contributes only to aggregate counts and receives no identity alias.

### 5.3 Unknown and untrusted data

- Unknown values never pass through, even when their key resembles a known key.
- Unknown keys are counted only after comparison with a maintained known-field
  set. Their raw names are not exported.
- Strings of unknown origin are omitted. Code-owned enums are emitted from a
  closed mapping, not by stringifying the input.
- Type mismatches increment a bounded invalid-value count; their values and
  exception text are dropped.
- Booleans are not accepted as numeric protocol measurements.
- NaN, infinity and values outside a field's documented representation are
  rejected.
- Collections are copied before iteration. Sets become sorted lists; mappings
  receive new string keys from the output schema only.
- The builder must not call a generic `default=str` JSON fallback.

### 5.4 Bounds

Initial contract limits are:

- 100 child summaries, with total and omitted counts;
- 50 route/message counter buckets;
- 100 structural protocol-observation buckets;
- 64 characters for any permitted untrusted string;
- 64 KiB for compact UTF-8 JSON of the complete result.

All truncation is deterministic and is reported through aggregate counts in
`integration`. If fixed collection limits are insufficient to stay under 64
KiB, the builder drops lower-priority detail in this order: protocol observation
details, children beyond the retained summary count, then per-platform entity
detail. It retains schema/version, host/transport/freshness/health summaries and
all truncation counters. It never truncates a secret into a supposedly safe
fragment.

## 6. Snapshot architecture

### 6.1 Pure layer

A later `diagnostics_snapshot.py` should contain only standard-library code:

```text
copied owner views + one supplied now value
                  |
                  v
        typed SnapshotInput records
                  |
                  v
     alias assignment and allowlisted selectors
                  |
                  v
      bounded JSON-safe diagnostics dictionary
```

The pure builder:

- accepts already copied primitive collections and a caller-supplied clock;
- has no `HomeAssistant`, config-entry, coordinator, entity or transport import;
- never awaits and never retains a reference to input collections;
- calculates all ages from one `now` value;
- returns only dictionaries, lists, strings, finite numbers, booleans and null;
- sorts every unordered collection and reason list;
- enforces the contract and output-size budget;
- produces identical output for identical input and `now`.

The input model is intentionally separate from the output schema. It may reflect
current owners, while the output remains stable if private runtime fields move or
are renamed later.

#### P3.1 concrete contract decisions

P3.1 implements the pure boundary in
`custom_components/jackery/diagnostics_snapshot.py`. The module uses only the
Python standard library and exposes frozen, typed input records plus
`build_diagnostics_snapshot(inputs, *, now)`. It has no coordinator, transport,
protocol or Home Assistant runtime import. The returned dictionary has exactly
the nine sections in section 4.1; fields that require P3.2 observation remain
`unknown`, `null` or an empty fixed counter mapping.

The firmware/version validator accepts 1 to 32 ASCII characters from
`A-Z`, `a-z`, `0-9`, `.`, `+` and `-`, requires the first character to be
alphanumeric, at least one digit and at least one version separator (`.`, `+` or
`-`). Values outside that deliberately narrow token form become `null` with
`firmware_valid: false`; a missing value uses `null` for both fields. This rejects
spaces, paths, URLs and undelimited serial-like strings without introducing a
general string sanitizer.

The alias universe is the union of validated identifiers supplied through child
summaries, child freshness, MQTT SmartMeter membership and HTTP target/created
state. The host identifier is removed from that universe. Remaining raw values
are sorted only in local memory and assigned `child_001`, `child_002`, ... in one
shared namespace, including SmartMeters. Duplicate identities therefore reuse
one alias across all sections. No raw-to-alias mapping is returned or retained.

P3.1 retains at most 100 aliases in ascending alias order and enforces a 64 KiB
compact UTF-8 JSON limit. Protocol observation detail is currently the mandated
empty/neutral P3.2 placeholder, so there is no observation detail to discard.
If the fixed child cap is still too large, aliases are removed deterministically
from the end; per-platform entity and listener detail is removed next. Aggregate
counts and truncation metadata remain. The builder fails closed rather than
returning an over-budget object if the fixed core alone cannot fit.

### 6.2 Runtime collection

Snapshot collection runs on Home Assistant's event-loop thread and makes a
best-effort point-in-time copy without awaiting between owner reads. It must:

- shallow/deep copy only the collections required by the allowlist;
- never expose a live set/list/dict through an input record;
- tolerate an entity unregistering or a task completing after the copy;
- avoid the coordinator lifecycle lock, because diagnostics must not delay start
  or stop and does not need a transactionally atomic runtime view;
- label internally inconsistent best-effort observations with fixed consistency
  flags instead of mutating state to repair them.

No snapshot accessor may trigger `_find_smartmeter_ip_and_sn`, discovery,
calculation, availability writes or transport methods if doing so has side
effects. Pure classification and fixed-field selection over copied data are
allowed.

### 6.3 Passive observation state

Information missing today must be added later only as bounded observation state.
Recording may occur at existing decision points, but must not alter their
conditions or ordering. The observation record stores timestamps, counts and
fixed enums, never payloads, URLs, IPs, serials outside the owner that already
requires them, or exception strings.

HTTP observation remains coordinator policy because the coordinator owns target
selection, failures, threshold and replacement behavior. MQTT subscription
handle count remains transport-owned. Protocol route/error counters may live in
a small Home-Assistant-independent observation record; they do not belong in
the raw cache and must not turn routing into a diagnostics concern.

### 6.4 P3.2 passive observability decisions

P3.2 composes one standard-library-only `DiagnosticsObservationState` into each
`JackeryDataCoordinator`. It is separate from `CoordinatorRuntimeState`, because
cache, freshness and source evidence remain operational runtime truths while the
new record contains only diagnostic history. The state is created and discarded
with its coordinator; there is no module-global state, persistence or transfer on
reload. Stop/unload does not synthesize HTTP or protocol observations.

The coordinator exposes `diagnostics_observation()`, which returns frozen records
and sorted tuples copied from all mutable counter mappings. P3.3 may translate
that view into the P3.1 input records without reaching into private dictionaries.
The HTTP target identifier in this internal view exists only to join the selected
meter to P3.1's snapshot-local alias map. It is not export-safe and must never be
returned directly by a Home Assistant diagnostics endpoint.

SmartMeter HTTP request outcomes are classified at the transport result boundary
as `success`, `timeout`, `client_error`, `http_status_error`, `invalid_json` or
`invalid_payload`. The coordinator additionally records `no_target` and
`unexpected_error`; the initial value is `unknown`. Only the fixed code is stored.
URLs, IP addresses, response bodies and exception text remain request-local. The
observation mirrors the poll loop's existing consecutive-failure counter after
each iteration, its current target, last attempt/success receipt timestamps and
the last target-selection transition (`initial`, `unchanged` or `replaced`).
`healthy`, `degraded`, `unavailable` and `unknown` are diagnostic summaries of
that mirrored counter and outcome. The operative three-failure threshold remains
the unchanged local poll-loop decision and never reads observation state.

Protocol counters use only these fixed accepted-route buckets:
`type_23`, `type_101`, `type_102`, `type_106`, `type_107`, `type_123`,
`generic_known` (currently types 2 and 25), and `generic_unknown`. An accepted
route increments only after route application, calculations, discovery and
entity fan-out complete. `unknown_message_count` increments with a successfully
handled `generic_unknown` route and never stores the raw message type. Fixed
error buckets are `invalid_topic`, `foreign_host`, `invalid_json`,
`invalid_envelope` and `handler_error`; each is recorded at the existing
rejection/failure boundary. Counters saturate at 2,147,483,647 and their key
cardinality cannot grow.

P3.1 now accepts these fixed counter and HTTP-observation values through explicit
allowlisted input fields and converts receipt timestamps to ages using the one
supplied snapshot clock. No production code invokes the snapshot builder yet;
P3.3 remains responsible for constructing the complete input and exposing the HA
endpoint. MQTT broker connectivity remains `unknown`: subscription ownership,
application lifecycle and `_subscribed` are still not connectivity evidence.

## 7. Home Assistant integration boundary

The later `diagnostics.py` should be a thin adapter:

```text
HA ConfigEntry and hass.data runtime lookup
        +
entry-scoped entity/device registry aggregates
        +
manifest and HA version metadata
        |
        v
copied SnapshotInput
        |
        v
pure snapshot builder
        |
        v
final allowlisted/redacted diagnostics dictionary
```

The first endpoint should be config-entry diagnostics only. Home Assistant uses
entry diagnostics as the fallback from a device page when no device-specific
function exists, so a device endpoint is not required to make the initial
feature useful. Device diagnostics may be added later only if it can filter the
same snapshot without exposing registry identifiers or creating a second
contract.

Registry queries belong exclusively in this HA adapter. The pure layer receives
aggregate counts and fixed state buckets, not registry entries. The adapter must
scope every query to the config entry and must not scan/export unrelated entries.

The adapter must work for a loaded entry with no accepted message, partial child
state, reauth requested and degraded transports. If the coordinator is absent
because setup did not complete or the entry is unloaded, it returns a minimal
safe snapshot with fixed `runtime_unavailable` health, not a stack trace or raw
entry data.

### 7.1 P3.3 Home Assistant adapter decisions

P3.3 implements Home Assistant's current config-entry diagnostics signature:

```python
async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry)
```

The public function in `diagnostics.py` loads only the integration manifest
version, resolves the entry-scoped coordinator through the repository's existing
`hass.data[DOMAIN][entry_id]` boundary, reads one snapshot clock and invokes
`build_diagnostics_snapshot()` exactly once. The larger explicit owner mapping
lives in `diagnostics_adapter.py`; it is read-only Home Assistant adapter code,
not a state owner or a second serialization layer. The completed P3.1 dictionary
receives Home Assistant's key-based redaction helper only as a final defense.

The adapter copies fixed fields from `CoordinatorRuntimeState`,
`ChildDiscoveryState` and the P3.2 immutable observation snapshot. It supplies
only the P3.1 semantic measurement allowlist, fixed cache/container counts,
Type-106 evidence, grid-source metadata, child summaries and freshness inputs.
The internal host, child and selected HTTP target identifiers are passed only as
P3.1 input relations; P3.1 remains the sole aliasing boundary. The raw cache,
complete child dictionaries, topics, network addresses, HTTP data, exception
text and entity attributes are never inputs.

Entity and device registry reads use the current entry-scoped Home Assistant
helpers. Output contains fixed-platform counts, raw HA state buckets, one
cause-oriented primary classification per registry entity, bounded safe details,
host/child device counts, runtime entity and listener counts, and separate
registry/runtime consistency categories. Entity IDs are used transiently to
match runtime objects and retrieve a state; the adapter reads only normalized
state strings and never reads attributes, including `raw_data`. Registry IDs,
identities, names, labels and areas are not passed to P3.1. Schema version 3
records these added fields and the corrected `mismatch_count` semantics; version
4 adds the discovery command subsection; version 5 records Cloud Firmware
listener counts and orphan-listener consistency; version 6 adds the narrowly
scoped Reboot button `expected_no_action` classification and safe `reboot` key.

Coordinator application state is normalized from the config-entry state and
the existing `_subscribed` application flag. MQTT and HTTP tasks become only
`absent`, `cancelled`, `done` or `running`; task/coroutine representations,
exception objects and function names are never inspected. MQTT owned-handle
count remains transport-owned evidence and is not broker connectivity. Broker
connectivity therefore remains `unknown`.

Runtime receipt and freshness values use the foundation's wall-clock
`time.time()` basis. The endpoint reads that clock once after manifest loading
and supplies the same value to every age decision and the P3.1 builder. An
unloaded or partially initialized entry uses explicit neutral inputs and
`runtime_unavailable` without catching unexpected programming errors. P3.3 adds
no polling, refresh, discovery, registry mutation, task creation, device-specific
endpoint or protocol-discovery behavior.

### 7.2 P3.4 adversarial hardening decisions

P3.4 exercises the complete adapter and pure builder with canaries in config,
coordinator metadata, runtime/cache state, child discovery, HTTP target
relations, device/entity registries, areas, labels, HA states and attributes.
The compact P3.1 result is verified before Home Assistant key redaction as well
as after the public endpoint returns. Both results exclude every raw identity,
registry ID and canary, confirming that P3.1 remains the privacy boundary and
HA redaction remains defense in depth.

The largest fixed-contract stress case supplies 2,000 valid 256-character child
identifiers, maximal child details, every semantic measurement, Type-106 field,
route/error counter, registry aggregate and maximum-length version token. The
deterministic result is 61,018 UTF-8 bytes, below the 65,536-byte limit. It keeps
the first 100 sorted snapshot-local aliases and records 1,900 omissions. Child,
freshness and SmartMeter alias references are removed together. The established
priority remains authoritative: remove aliases from the end, then omit optional
per-platform/listener entity detail, then fail closed if the fixed core alone
cannot fit. Host, transport, protocol, freshness, health and truncation metadata
remain present.

Alias tests cover empty and overlong identifiers, Unicode, duplicates,
host/child collisions, shared Child/SmartMeter relations, reversed input order
and consecutive independent snapshots. Invalid identifiers are ignored, the
host identity is excluded from the child namespace, duplicates reuse one alias,
and every snapshot starts again at `child_001`; no alias map is retained.

The HA adapter now takes immediate built-in shallow copies of the coordinator
cache, discovery sets/timers, freshness map, HTTP-created set, listener map and
protocol/source evidence. Child lists, expansion mappings and allowlisted child
payload views are likewise copied before iteration. This prevents normal
collection mutation from changing owner state through diagnostics or raising a
changed-size iteration error. Registry helper results were already converted to
tuples, and disappearing entity states remain an `unknown` aggregate. No lock is
added: reads across distinct owners remain a best-effort, non-transactional
snapshot, and unexpected programming errors continue to propagate.

Registry stress uses 300 entry-owned plus 300 foreign entities and 100
entry-owned plus 100 foreign devices. Only requested-entry aggregates affect the
result, which remains below 5 KiB regardless of registry object detail. A
separate endpoint case joins 1,000 discovery identities, including 500 retained
expansion batteries, while preserving the 100-alias and 64-KiB bounds.

Side-effect tests retain active tasks and compare cache, freshness, source,
discovery, missing-timer and observation owners before and after the call. No
publish, poll, discovery, reauth, registry write, entity write, task creation or
task cancellation occurs. P3.4 adds no protocol discovery, persistence, broker
connectivity, command outcome tracking or device diagnostics.

## 8. Diagnostics versus protocol discovery

### 8.1 Standard diagnostics

Standard diagnostics is always safe-by-default output for users, support and
public issue reports. It contains current bounded semantic state and health. It
does not contain raw protocol values beyond the small numeric allowlist, unknown
field names, payload fragments or a traffic history.

### 8.2 Protocol discovery mode

Protocol discovery is the separate, explicitly enabled developer feature added
in P3.5. The `protocol_discovery_enabled` config-entry option defaults to
`false`; an entry without that option remains disabled. Options changes use the
existing entry lifecycle, so the mode takes effect on reload. Enabled entries
create a `ProtocolDiscoveryState` and a separate HA storage owner;
disabled entries create neither and delete this feature's stored data. The
structural observer remains Home-Assistant-independent and observes:

- counts of unknown MQTT message-type categories;
- counts of unknown numeric `devType`/`subType` combinations;
- unknown-field counts at fixed structural paths;
- observed JSON primitive/container type signatures;
- occurrence count and first/last-seen ages;
- bounded differences from known structural schemas;
- unknown command identifiers in established message-type namespaces.

Its valid-message observation point is in `JackeryDataCoordinator._handle_message`,
after exact topic/host ownership and successful JSON/envelope validation,
immediately before route application. The adjacent raw recorder receives the
original MQTT payload bytes at that point. Foreign-host traffic is rejected
before either owner sees it. Invalid JSON and invalid envelopes can be sampled
only when the configured host serial already matches the exact status/event
topic; a host adopted from incoming traffic is never enough to authorize a raw
capture. Enabled and disabled coordinators execute the same route, cache,
freshness, child-discovery, calculation and entity fan-out code.

Unknown message types that are safe integers may be bucketed numerically.
Arbitrary string/object message types are bucketed by primitive type, not value.
Unknown field names are compared transiently with context-specific, code-owned
allowlists at the fixed paths `envelope`, `payload`, `child_item`,
`expansion_item` and `pv_item`; neither raw
names nor aliases/hashes/fragments are retained. A structural signature contains
only the path token, unknown-field count, JSON value-type multiset, bounded
container shapes and code-owned known-field/type mismatches. Unknown scalar
values are never retained. Serial-like fields, credentials, network fields and
dynamic strings are represented only by a JSON type when they occur in an
unknown field.

Safe numeric message types and numeric `devType`/`subType` identifiers use the
inclusive range 0..65,535. Non-numeric or out-of-range message types are bucketed
only by JSON type. Known message types are `2`, `23`, `25`, `101`, `102`, `106`,
`107` and `123`; device types already handled by classification (`1`, `2`, `3`,
`4`, `6`) do not create unknown-combination records. Bucket counts saturate at
2,147,483,647.

Command IDs are tracked only for Type 2 (`106`, `107`), Type 23 (`0`), Type 101
(`110`) and Type 106 (`120`). Missing commands remain valid. A new command is
reported without making its payload fields known in another message context.

Bounds are fixed at 32 unknown-message buckets, 32 unknown-command buckets,
64 unknown-device-pair buckets, 64 structural signatures, 64 mapping entries,
16 array items, three structural levels and 16 nested shapes per signature. Existing buckets keep counting after
a collection fills; new buckets increment the corresponding overflow count.
Traversal beyond a shape bound increments `traversal_dropped`. This deliberately
simple first-observed retention policy is deterministic for an identical message
stream and does not introduce an LRU or persistent identity.

Diagnostics schema version 2 adds `protocol.discovery_enabled`. When disabled,
there is no `protocol.discovery` object. When enabled, the versioned discovery
object contains the fixed limits, unknown-message records, unknown-command
records, unknown-device-pair records, structural records, first/last-seen ages, overflow counts, traversal
drops and deterministic omitted-record count. The immutable state snapshot is
translated into explicit P3.1 input records; it is never serialized generically.
Discovery has an 8-KiB detail budget inside the unchanged 64-KiB complete budget.
Structural records are removed first, then command, device-pair and message-type
records. Omission/overflow metadata remains, and complete-snapshot enforcement
drops discovery detail before existing child/entity details, preserving the
standard diagnostics core.

The immutable structural snapshot still contains no unknown names or scalar
values. Discovery storage version 2 migrates version-1 summaries without
deleting or reclassifying legacy signatures; the historical summaries do not
retain field names. The raw capture format remains version 1. State restores
across integration reloads and HA restarts. A separate
raw extension exists only under this experimental opt-in; its Base64 content is
intentionally not described as anonymous or safe to share. Structural canary
tests continue to inspect the internal snapshot and standard diagnostics before
the opt-in raw extension is appended.

### 8.2.1 Persistent raw examples and sampling

The same option enables the raw recorder; no second required option or MQTT
subscription is added. It captures only unknown message types, unknown device
type pairs, new commands, new structural signatures, and malformed envelopes. Regular known
status messages with no structural deviation are not retained. A finding
signature gets its first example and up to three additional distinct payloads.
After four samples, a new payload can be retained at most once per hour for that
signature. Recently repeated identical payload bytes are deduplicated. Sampling
metadata and digests have fixed entry and size limits; topic aliases, not
configured serials or prefixes, are used in the export.

The recorder stores the original payload bytes as Base64 without JSON
re-serialization. Each record includes receipt time, the private exact topic,
payload byte count, truncation status, QoS, retain and one fixed reason enum:
`unknown_message_type`, `unknown_command`, `unknown_device_type`,
`unknown_structure` or `invalid_envelope`. Payloads over 4 KiB keep the first 4 KiB and set an explicit
truncation flag. The raw ring buffer holds up to 100 events and has a 256-KiB
serialized budget. Structural state has a separate 32-KiB budget; sampling
metadata is also bounded. Writes are debounced and flushed during unload.

Both datasets use `Store(private=True)`, a versioned format and a key scoped to
the config entry. A namespaced SHA-256 fingerprint binds storage to the
configured host without storing the serial in binding metadata. Changing the
MQTT prefix preserves history; changing the host clears only this entry's
discovery data. Unknown host identity, corrupted formats and incompatible
versions fail closed. Deactivation drains pending writes and removes the store;
removing the config entry removes all entry-scoped capture stores. The shared
capture storage helper preserves the Alert Capture key and format.

The regular `protocol.discovery` summary and its 8-KiB detail budget remain
inside the unchanged 64-KiB standard snapshot. If enabled, diagnostics appends a
version-1 `experimental_protocol_capture` extension with a separate 24-KiB
budget, privacy warning, topic aliases, bounded counters and `export_omitted_count`.
Each raw section has a 24-KiB maximum. Raw sections share the 112-KiB
complete-output limit (64 KiB standard diagnostics plus at most 48 KiB of raw
sections); the available raw-section allowance is divided across the enabled
captures. Older raw events are omitted first and counted. Raw sections cannot
displace standard diagnostic sections. With an option off, its raw data and
experimental extension are not loaded or exported.

### 8.3 Experimental persistent alert capture

The alert_capture_enabled setting is separate and disabled by default. When
enabled and a literal configured host serial is available, the coordinator
adds one exact subscription for
<configured-prefix>/device/<configured-serial>/alert. A missing or unsafe
host/prefix fails closed; the observer never adopts a host from incoming
traffic. Its callback checks exact topic equality and sends the message to a
dedicated capture owner. Alert traffic does not enter the normal status/event
handler and cannot update cache, freshness, reauthentication, discovery,
availability or entities. The payload is never decoded or classified, and the
observer has no command, event-bus or alarm-entity behavior.

The capture owner uses Home Assistant Store with `private=True` and a key
scoped to one config entry. This flag is available in the supported HA 2025.8
API and keeps the existing Store key/path, so the file remains readable when
upgrading from the earlier non-private Store setting. Writes are debounced and
flushed before unload. Restore checks a versioned SHA-256 fingerprint of the
configured host serial; the serial itself is not added as binding metadata or
exported. The topic prefix is not part of the fingerprint, so changing the
prefix keeps the same host's history while the coordinator replaces its
subscription. A changed host fingerprint clears only that entry's old
capture. Missing or invalid host identity fails closed and also clears data
that cannot safely be assigned. Existing version-1 records without a host
binding are read but discarded for the same reason. New bound records restore
after Home Assistant restart and normal integration reload.

The serialized capture data is limited to 100 events, 4 KiB of stored payload
per event and 256 KiB in total. Payloads larger than 4 KiB retain only the
leading bytes and carry their original byte count plus an explicit truncation
flag. When the event or storage budget is reached, oldest records are evicted
and both drop and overflow counts increase. Disabling the option or removing
the config entry drains/cancels pending writes and deletes the persisted raw
records; a delayed save cannot recreate the file after deletion.

This is a deliberately separate exception to the safe-to-share P3 snapshot.
The nine standard root sections and their version-2 allowlists remain unchanged.
Only when the option is enabled, diagnostics.py appends the version-1
experimental_alert_capture extension. It explicitly warns that its Base64
payloads are raw, potentially sensitive data and should not be shared publicly
without review. Event topics are replaced with the fixed
{prefix}/device/{host}/alert alias. The extension is reduced within an
additional 24-KiB total-output budget before any standard diagnostics are
removed; export_omitted_count reports stored records left out of the download.
The full result remains within 112 KiB when both raw-capture options are
enabled: 64 KiB standard diagnostics plus one 24-KiB allowance per raw section.
With capture disabled, the output is unchanged.

Protocol Discovery and Alert Capture remain independent. Enabling, disabling or
clearing one does not enable, share state with or delete another capture's
records. An empty alert capture only says that no matching message was recorded
during the enabled period; it does not establish that the local broker never
publishes that topic.

### 8.4 Experimental persistent BMS log observation

`bmslog_capture_enabled` is a separate option, disabled by default. Enable
**Experimental BMS log capture** under the Jackery integration options to
observe exactly `<configured-prefix>/device/<configured-serial>/bmslog`. The
subscription has no wildcard, never adopts another host, and has a dedicated
callback. BMS log traffic does not enter protocol routing, status/event parsing,
freshness, discovery, caches or entity updates. The capture sends no MQTT
publish, request or control command and does not interpret payload content.

This experiment follows reverse-engineering finding `SVNG-015`, which records
that SolarVault firmware 1.6.0 contains an internal topic selector for
`hb/device/%s/bmslog`. That finding does not confirm that the firmware publishes
to the topic or that a local broker exposes it. The runtime topic behavior and
payload format remain unknown; an empty capture is not evidence that the topic
is unused.

Each config entry has a separate `Store(private=True)` ring buffer bound to a
namespaced hash of its validated host identity. It survives HA restart and
integration reload, but a host change clears that entry's old records. It keeps
up to 100 events, at most 4 KiB of each payload and at most 256 KiB serialized
in total. Payloads remain byte-for-byte Base64 data; larger payloads retain the
leading 4 KiB and report original size and truncation. Oldest stored events are
evicted on overflow. Disabling the option or removing the integration drains
pending writes and deletes the BMS log store.

When enabled, the ordinary Home Assistant config-entry diagnostics download
adds a separate `experimental_bmslog_capture` section. It uses the safe topic
alias `{prefix}/device/{host}/bmslog`, exports at most 24 KiB, reports omitted
records, and includes the same explicit raw-data privacy warning as Alert
Capture. The full diagnostics output remains within the shared 112-KiB bound;
with alert, BMS log and protocol captures enabled together, the 48-KiB raw
allowance is divided across the three extensions and older exported events are
omitted before any standard diagnostics are affected. Base64 raw
payloads may be sensitive and must be reviewed before sharing.

The alert capture records the separate `/alert` topic with its own option,
store, counters and diagnostics section. BMS log observation uses `/bmslog`,
its own option, store, counters and section. Neither capture changes the other.

## 9. Test strategy

### 9.1 Snapshot contract tests

- assert the exact root sections and versioned field schema;
- assert JSON serialization without custom encoders;
- assert deterministic output for identical inputs and clock;
- assert zero is preserved and NaN/infinity are rejected;
- mutate the result and prove runtime/input collections are unchanged;
- mutate runtime/input collections after construction and prove an existing
  snapshot is unchanged;
- cover empty, startup, stale, recovery, reauth, child-removal-timer, expansion
  retention, HTTP disabled and runtime-unavailable states.

### 9.2 Privacy and redaction tests

Inject distinct canaries into configuration, mapping keys and values, nested
lists, child records, registry records, names, IDs, URLs, exception text and
entity attributes, including at minimum:

```text
SUPER_SECRET_TOKEN_123
192.0.2.123
PRIVATE_SSID_CANARY
SERIAL_SECRET_CANARY
```

Serialize the complete final output and assert that no canary or encoded/partial
variant occurs anywhere in the normal export while capture is disabled, or in
the standard nine sections when capture is enabled. The separate opt-in alert
extension is covered by explicit privacy-warning, topic-alias, bounded-payload
and encoded-raw-data tests. Also assert that raw serial hashes, entity IDs,
topic prefixes and URL components remain absent outside that extension.
Testing only individual redaction helpers is insufficient.

### 9.3 Side-effect tests

Patch/count the actual MQTT publish/subscribe boundary, HTTP session/request
boundary, poll sender, discovery callbacks, entity `async_write_ha_state`, reauth
flow and entity/device registry mutation methods. Snapshot collection must call
none of them. It must leave caches, freshness clocks, membership sets, task
references, listener maps and registry contents equal to pre-snapshot copies.

### 9.4 Size and malformed-data tests

- more than 100 children and all supported families;
- large known and unknown cache collections;
- malformed/unhashable metadata and nested containers;
- unknown child/message types and very long strings/keys;
- duplicate serials across cache containers;
- missing runtime owner, missing registry records and entities removed during a
  best-effort snapshot;
- exact 64 KiB output enforcement and deterministic omitted counts.

### 9.5 HA adapter tests

- invoke the real config-entry diagnostics function for loaded, unloaded and
  partially initialized entries;
- use multiple config entries and prove registry/runtime aggregation is scoped;
- include disabled entities and devices without current state;
- prove each registry entity has exactly one primary health classification,
  including expected no-data/inactive causes and unexpected unknown/unavailable;
- compare sensor and non-sensor registry entries with runtime entities by exact
  stable identity, excluding disabled rows and expected non-listener buttons;
- exercise delayed platform setup and bounded, identifier-free anomaly details;
- prove device-page fallback needs no separate device contract;
- validate the installed HA diagnostics function signature and final redaction
  defense;
- rerun lifecycle, HTTP, freshness, discovery, identity/migration and full
  regression suites after passive observation hooks are added.

## 10. Phase 3 implementation plan

The original four-PR hypothesis is split into five PRs. The additional passive
observability PR is required because HTTP health and protocol counters are not
currently readable state. Combining those mutations with the pure serializer or
HA endpoint would blur both review and rollback boundaries.

### P3.1 - Diagnostics contract and pure snapshot layer

**Goal:** implement the versioned output model, snapshot input records,
snapshot-local aliasing, allowlisted selectors and deterministic bounds without a
Home Assistant endpoint.

**Scope:** new HA-independent `diagnostics_snapshot.py`; schema constants; pure
contract/privacy/copy/serialization/size tests based on synthetic owner views.

**Non-scope:** coordinator instrumentation, `diagnostics.py`, registry access,
network calls, protocol discovery, entity changes.

**Acceptance:** exact contract tests pass; full-output canaries are absent;
identical input/clock produces identical output; result is JSON-safe, <=64 KiB
and cannot mutate inputs; module imports only the standard library.

**Dependency:** this architecture document only.

### P3.2 - Passive runtime observability

**Goal:** make required HTTP health and bounded protocol/lifecycle facts readable
without changing operational decisions.

**Scope:** a small HA-independent observation record; updates at existing
coordinator HTTP/routing decision points; read-only copied views from runtime,
discovery and transport owners; fixed outcome/error enums; snapshot integration
tests over real state transitions.

**Non-scope:** HA diagnostics endpoint, registry aggregation, raw payload or
exception retention, source/freshness policy changes, broker connectivity,
command tracking, protocol discovery signatures.

**Affected modules:** likely `coordinator_state.py`, a new observation module,
minimal coordinator call sites in `sensor.py`, and narrowly scoped read views in
`transport/mqtt.py` if count/state normalization cannot stay in the adapter.

**Acceptance:** existing routing, HTTP replacement/failure/recovery, lifecycle,
freshness and source tests remain identical; new tests prove counters mirror
existing transitions and observation cannot influence them; no identifier or raw
data is retained.

**Dependency:** P3.1.

### P3.3 - Home Assistant diagnostics integration

**Goal:** expose config-entry diagnostics through the official HA entry point and
add safe entry-scoped registry/state aggregates.

**Scope:** `diagnostics.py`; runtime lookup through the implemented `hass.data`
boundary; config-presence/version metadata; registry aggregate adapter; final
redaction defense; HA endpoint tests.

**Non-scope:** device-specific endpoint, runtime-data migration, system-health
integration, polls/requests, registry writes, raw state values and attributes.

**Acceptance:** loaded/unloaded/partial and multi-entry tests pass; no IDs or
canaries appear in the full serialized endpoint output; no side-effect boundary
is called; official function signature matches the supported HA test version.

**Status:** completed by the config-entry endpoint and read-only HA adapter
described in section 7.1. Device diagnostics, broker-connectivity inference and
protocol discovery remain out of scope.

**Dependency:** P3.1 and P3.2.

### P3.4 - Diagnostics adversarial hardening

**Goal:** close privacy, mutation, concurrency, size and malformed-data gaps found
against the complete HA endpoint.

**Scope:** expanded canary matrix, fuzz-like malformed structures, collection
copy tests, deterministic truncation, multi-instance isolation, side-effect spies
and documented contract corrections if evidence requires them.

**Non-scope:** new diagnostics categories, protocol discovery, logging redesign,
runtime behavior changes.

**Acceptance:** complete-output privacy assertions pass for keys and values;
64 KiB and collection limits hold under adversarial input; snapshot leaves all
owners unchanged; full repository gates are green.

**Status:** completed by the endpoint and contract stress matrix described in
section 7.2. One live-collection iteration defect was corrected with local
copies at the existing P3.3 adapter boundary. The contract and observation
owners remain unchanged.

**Dependency:** P3.3.

### P3.5 - Opt-in protocol discovery mode

**Goal:** add bounded structural observations for reverse engineering.

**Scope:** explicit disabled-by-default option; safe type/signature counters,
first/last ages and overflow counts; separate export section when enabled;
privacy/size/lifecycle tests.

**Non-scope:** unknown-field values, automatic entity creation, new commands,
routing/classification changes and persistent cross-reload identity.

**Affected modules:** protocol observation model, narrow routing/coordinator
observation hooks, options flow/translation only as required for opt-in, snapshot
contract extension and tests.

**Acceptance:** disabled mode has no discovery processing or storage overhead;
enabled structural output remains bounded and value-free; routing/cache/entity
results are byte-for-byte or semantically identical to mode off.

**Status:** the original structural observer and P3.1 version-2 schema remain
as described in section 8.2. A later persistent extension is described in
sections 8.2.1 and 8.3; it adds a separate raw-data section without changing the
nine standard root sections.

**Dependency:** P3.4.

## 11. Open decisions and assumptions

The following decisions must be resolved in their named PR, with tests, before
expanding scope. The P3.1 decisions are resolved in section 6.1, the P3.2
ownership, counter and HTTP-outcome decisions in section 6.4, and the P3.3
adapter decisions in section 7.1. P3.3 deliberately leaves broker connectivity
`unknown` and exposes config-entry diagnostics only; subscription handles are
not connectivity evidence and no device-specific contract was justified.

- **Protocol discovery persistence:** the option remains the sole opt-in. Its
  config-entry storage is versioned and host-bound; no collected data is copied
  into entry options. Prefix changes preserve the same host's history; host
  changes and deactivation clear only this discovery store.

Assumptions are deliberately narrow: the HA event loop gives the collector a
non-awaiting best-effort copy window; wall-clock receipt timestamps remain the
accepted foundation behavior; and field-level freshness is unavailable unless a
later, separately reviewed state policy introduces it. None of these assumptions
permits diagnostics to rewrite runtime state.
