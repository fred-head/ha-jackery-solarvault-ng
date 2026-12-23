# Maintainer references

These documents record implementation and compatibility details for project
maintenance. They are not the user setup guides; use the documents in the
parent `docs` directory for installation, upgrades, supported entities,
dashboards, and troubleshooting.

| Area | Maintained reference |
| --- | --- |
| Architecture | [Implemented architecture](architecture.md) |
| Protocol and calculations | [MQTT protocol inventory](mqtt-protocol-inventory.md), [routing and command contract](protocol-routing-commands.md), [energy-source policy](energy-source-policy.md) |
| Device support | [Public device and entity matrix](../devices-and-entities.md) |
| Diagnostics | [Diagnostics architecture](diagnostics-architecture.md), [Protocol Discovery](protocol-discovery.md) |
| Performance investigation | [v3.1.1–v3.1.3 audit, 2026-12-08](performance-audit-2026-12-08/report.md), [captured GC pause, 2026-12-22](performance-audit-2026-12-08/incident-2026-12-22.md) |
| Performance optimization | [Phase overview and measurements](performance-optimization/README.md) |
| Upstream comparison | [Feature matrix](upstream-feature-matrix.md) |

Keep these references aligned with the implementation. Historical plans,
baselines, audits, and source documents that have been superseded are in the
[archive](../archive/README.md).

Implementation plan and validation checklist:
[Issue #58 Official child reconciliation](../plans/issue-58-official-child-reconciliation.md).
