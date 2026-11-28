# Evidence directory

Evidence comes from real tool invocations and authenticated review records for a particular build, driver, or baseline.

- [Omniverse 30-day self-management and repair review](omniverse-history/20261029-20261128/README.md) includes the offline evidence catalog and analysis tables for Astra.

Mandatory files for the example quality gate:
- `metrics.json` matching `templates/metrics.example.json` (real hardware/ELF evidence)
- `trace.json` matching `templates/trace.example.json` (approved links)
- `checks.json` matching `templates/checks.example.json` (tool and reviewer evidence)

Until verified real inputs exist, the factory must fail with `RELEASE_BLOCKED`.
