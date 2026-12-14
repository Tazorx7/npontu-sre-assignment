# Application Performance Incident Analysis & SRE Runbook

Npontu Technologies SRE assignment: simulate an application performance incident, investigate it with structured logs and reproducible evidence, identify the root cause, and produce a reusable troubleshooting runbook.

## Project Goal

Demonstrate a complete incident investigation lifecycle: detection, diagnosis, root cause identification, remediation, verification, and operational documentation.

## Stack (used)

- **App:** Go (`net/http` + `database/sql` + `pgx`) — `app/`
- **DB:** PostgreSQL 16 (alpine) — `database/init.sql`
- **Logging:** structured JSON via Go `log/slog` (request_id, status, duration_ms, error)
- **Load:** k6 — `load-tests/`
- **Analysis:** Python stdlib script — `analysis/analyze_logs.py`
- **Runtime:** Podman + podman-compose (`docker-compose.yml`) on Ubuntu/Linux
- **Docs:** Markdown — `runbook/`

## Repository Structure

```text
npontu-sre-assignment/
├── app/                    # Go HTTP service (fault-injection via SLOW_QUERY_MS)
├── database/init.sql       # schema + seed data
├── docker-compose.yml      # app + postgres (Podman/Docker compatible)
├── load-tests/             # k6 baseline.js, incident.js
├── logs/                   # captured baseline.log, incident.log
├── analysis/               # analyze_logs.py + summaries
├── runbook/
│   ├── RUNBOOK.md          # operational troubleshooting runbook
│   └── ROOT_CAUSE_ANALYSIS.md  # evidence-backed RCA
└── README.md
```

## Reproduce (Podman)

> Port 8090 is used on the host (8080 was occupied locally). The app listens on 8080 inside the container.

```bash
# 1) Start (normal/baseline)
podman compose -f docker-compose.yml up -d --build
curl -s http://localhost:8090/healthz
curl -s http://localhost:8090/items | head

# 2) Baseline load + capture logs
k6 run load-tests/baseline.js
podman compose -f docker-compose.yml logs --no-color app > logs/baseline.log
python3 analysis/analyze_logs.py logs/baseline.log

# 3) Induce incident (slow query + small pool) — edit docker-compose.yml:
#      SLOW_QUERY_MS: "500"   (DB_MAX_OPEN_CONNS stays 5, REQUEST_TIMEOUT 2s)
podman rm -f npontu-sre-assignment_app_1
podman compose -f docker-compose.yml up -d

# 4) Run incident load + capture evidence
k6 run load-tests/incident.js
podman compose -f docker-compose.yml logs --no-color app > logs/incident.log
python3 analysis/analyze_logs.py logs/incident.log

# 5) Recover (restore SLOW_QUERY_MS=0), recreate app, re-run baseline to verify
podman rm -f npontu-sre-assignment_app_1
podman compose -f docker-compose.yml up -d
k6 run load-tests/baseline.js
```

## Measured Results (this run)

| Scenario | Requests | Error rate | p50 | p95 | max |
|---|---:|---:|---:|---:|---:|
| Baseline (5 VUs, 30s) | 731 | 0.00% | 1 ms | 3 ms | 80 ms |
| Incident (ramp→60 VUs, 2m, SLOW_QUERY_MS=500, pool=5) | 2209 | 53.33% (504) | 2000 ms | 2001 ms | 2012 ms |
| Post-fix baseline | 730 | 0.00% | ~3.7 ms | 9.03 ms | 93.7 ms |

Root cause: per-request `pg_sleep(500ms)` held pooled DB connections (max 5) under ramping concurrency, exhausting the pool so requests hit the 2s context deadline (`context deadline exceeded`, HTTP 504). Confirmed by immediate recovery after restoring `SLOW_QUERY_MS=0`. Full evidence: `runbook/ROOT_CAUSE_ANALYSIS.md`.

## Notes

- Simulation uses Podman (`podman-compose`) rather than Docker; commands are equivalent (`docker` -> `podman`).
- Prometheus/Grafana not required for this diagnosis; structured logs + k6 + log analysis provided the evidence.
- Assignment source docs (`PRD.md`, `TECH_STACK.md`, PDF) are intentionally gitignored.
