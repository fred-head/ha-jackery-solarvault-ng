# Performance optimization

Each phase has its own measurements and compatibility checks. The
[December audit](../performance-audit-2026-12-08/report.md) records the release
comparison. [Issue #76](https://github.com/fred-head/ha-jackery-solarvault-ng/issues/76)
tracks the separate investigation into sporadic HA state calculation warnings.

| Phase | Scope | Status |
| --- | --- | --- |
| 1 | [Protocol Observer and capture persistence](01-protocol-observer.md) | Implemented and measured offline |
| 2 | [Per-device processing, lookups and cache copies](02-device-processing.md) | Implemented and measured offline |
| 3 | [Smartmeter attributes and redundant state-changed events](03-smartmeter-attributes.md) | Withdrawn. Historical measurements |
| 4 | [Targeted entity updates and redundant HA writes](04-entity-updates.md) | Withdrawn. Historical measurements |

Phases 1 and 2 provide the current internal optimizations. No performance
setting is required. MQTT SmartMeters expose the full attribute set and Home
Assistant receives repeated reports with the same cadence as at the Phase 2
reference `4efd292`. Config entries from the experimental builds continue to
load with their saved options. The retired settings have no effect.
