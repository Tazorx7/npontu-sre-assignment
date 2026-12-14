# Application Performance Incident Analysis & SRE Runbook

Npontu Technologies SRE assignment: simulate an application performance incident, investigate it with structured logs and reproducible evidence, identify the root cause, and produce a reusable troubleshooting runbook.

## Project Goal

Demonstrate a complete incident investigation lifecycle:

- detection
- diagnosis
- root cause identification
- remediation
- verification
- operational documentation

## Planned Structure

```text
npontu-sre-assignment/
├── app/            # Go HTTP service (incident simulation target)
├── database/       # PostgreSQL schema/init/config for the scenario
├── logs/           # Sample structured logs (normal + degraded)
├── analysis/       # Python/Pandas log analysis scripts and outputs
├── load-tests/     # k6 scripts and captured results
├── monitoring/     # Optional Prometheus/Grafana assets
├── runbook/        # Operational troubleshooting runbook and RCA
└── README.md
```

## Scope Notes

- The incident will be simulated and reproducible (no fabricated production claims).
- Prometheus/Grafana are optional supporting tools; the core deliverable is evidence-backed diagnosis and a practical runbook.
- Source assignment documents (`PRD.md`, `TECH_STACK.md`, PDF) are intentionally gitignored and not part of the deliverable.

## Status

Project structure initialized. Implementation, simulation, analysis, and runbook content to follow.
