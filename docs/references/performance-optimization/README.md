# Performance optimization

Each phase has its own measurements and compatibility checks. The
[December audit](../performance-audit-2026-12-08/report.md) records the release
comparison. [Issue #76](https://github.com/fred-head/ha-jackery-solarvault-ng/issues/76)
tracks the separate investigation into sporadic HA state calculation warnings.

| Phase | Scope | Status |
| --- | --- | --- |
| 1 | [Protocol Observer and capture persistence](01-protocol-observer.md) | Implemented and measured offline |
| 2 | [Per-device processing, lookups and cache copies](02-device-processing.md) | Implemented and measured offline |
| 3 | [Smartmeter attributes and redundant state-changed events](03-smartmeter-attributes.md) | Implemented and measured offline |
| 4 | [Targeted entity updates and redundant HA writes](04-entity-updates.md) | Opt-in write reduction measured offline |

Before changing later phases, measure the affected path independently. Preserve
listener order, device isolation, history, attribute-dependent templates and
HA reporting semantics. The phase 1 benchmark isolates the observer and cannot
estimate the end-to-end benefit of any later phase.
