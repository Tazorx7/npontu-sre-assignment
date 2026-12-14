# Root Cause Analysis

## Incident Summary
- **Service:** npontu-sre-app (Go) + PostgreSQL (docker.io/library/postgres:16-alpine)
- **Environment:** local Podman/podman-compose simulation (podman 5.7.0, podman-compose 1.6.0); app exposed on `localhost:8090` (8080 reserved by local llama-server)
- **Impact:** `GET /items` latency rose from ~1-4ms to ~1-2s, then 53.33% of requests failed with HTTP 504 (request timeout) under ramping load.
- **Detection:** k6 threshold failures + structured log error-rate/latency analysis.
- **Start / End (UTC, from logs):** degradation observed 2026-12-14T07:58:46Z (incident run start) -> recovery verified 2026-12-14T08:02:xxZ after config restore (see verification).

## Timeline (UTC)
| Time | Event | Evidence |
|---|---|---|
| 07:57:13Z | Baseline app started (normal config: `SLOW_QUERY_MS=0`, `DB_MAX_OPEN_CONNS=5`, `REQUEST_TIMEOUT=2s`) | `logs/baseline.log` startup line |
| 07:57:27Z | Baseline k6 run (5 VUs, 30s) — all 200 | `k6 run load-tests/baseline.js` output; `analysis/baseline_summary.txt` |
| 07:58:41Z | Incident app started with degraded config (`SLOW_QUERY_MS=500`, same pool/timeout) | `logs/incident.log` startup line |
| 07:59:00Z | Latency climbs as load ramps (p95 ~1.1s, 0% errors yet) | `analysis/incident_summary.txt` 10s buckets |
| 07:59:10Z | First 504 timeouts appear (11% error rate) | `logs/incident.log`, analysis buckets |
| 07:59:40Z-08:00:30Z | Sustained saturation: 58-72% error rate, p95 ~2001ms, max ~2012ms | `analysis/incident_summary.txt` |
| 08:01:06Z | Mitigation: `SLOW_QUERY_MS` restored to `0`, app container recreated | `docker-compose.yml` + `podman compose up -d` |
| 08:01:39Z | Post-fix verification: single request 200 in 20ms; baseline k6 passed (0% errors, p95 9.03ms) | curl + k6 baseline rerun |

## Observed Symptoms
- Baseline (normal): 731 requests, 0 errors, p50 1ms / p95 3ms / max 80ms (`analysis/baseline_summary.txt`). k6: 730 reqs, p95 8.63ms, 0% failures.
- Incident (degraded): 2209 requests, 1178 failures (53.33%), HTTP 200=1031 / 504=1178. Overall p50 2000ms / p95 2001ms / max 2012ms. Successful requests during incident: p95 1903.5ms (vs 3ms baseline). k6: 46.64% checks passed, 53.35% HTTP failures, p95 2s.

## Evidence
- **Logs:** `logs/baseline.log` (733 lines), `logs/incident.log` (2211 lines) — structured JSON (`slog`) with `request_id`, `status`, `duration_ms`, `db_max_open_conns`, `slow_query_ms`, `error`.
- **Load tests:** `load-tests/baseline.js` (5 VUs, 30s), `load-tests/incident.js` (ramp to 60 VUs, 2m). k6 outputs captured in terminal.
- **Analysis:** `analysis/baseline_summary.txt`, `analysis/incident_summary.txt` (generated with `analysis/analyze_logs.py`).
- **Key error signatures (incident):** `context deadline exceeded` (1015) and `timeout: context deadline exceeded` (163).
- **DB/app snapshot:** Postgres healthy (`pg_isready` OK), app healthy before/after; failure mode was request timeouts, not container crash.

## Root Cause
**Primary root cause:** simulated slow DB execution (`pg_sleep(0.5s)` per query, enabled by `SLOW_QUERY_MS=500`) combined with a small DB connection pool (`DB_MAX_OPEN_CONNS=5`) exhausted the app's available DB connections under ramping concurrency (up to 60 VUs), causing request queueing until the 2s request context deadline was exceeded (HTTP 504).

**Mechanism:**
1. Each `/items` request held a pooled DB connection for ~500ms (`pg_sleep`).
2. With only 5 max open connections, only ~10 requests/sec could complete; additional concurrent requests waited for a free connection.
3. As k6 ramped VUs, wait time exceeded the app `REQUEST_TIMEOUT=2s`; the request context canceled with `context deadline exceeded` and the handler returned 504.
4. This produced the observed pattern: latency floor ~500ms, then rising to the 2s timeout ceiling, then majority 504s at peak load.

## Contributing Factors
- Small fixed connection pool (`DB_MAX_OPEN_CONNS=5`, `DB_MAX_IDLE_CONNS=5`) for the applied load.
- 2s hard request timeout (protective, but turns saturation into 504s — correct fail-fast behavior).
- No query/DB-side timeout (`statement_timeout`) or pool-wait timeout surfaced separately.

## Alternative Causes Considered & Ruled Out
| Hypothesis | Why considered | Evidence for/against | Verdict |
|---|---|---|---|
| DB unreachable / network to DB | causes 5xx | DB container healthy; successful 200 responses continued (1031) during incident; errors are timeouts, not connection refused | ruled out |
| App crash / restart loop | causes 5xx | Container stayed up; logs show continuous request handling | ruled out |
| Host CPU/memory exhaustion | can raise latency | Not directly measured via host metrics; but failures align exactly with timeout ceiling (2s) and stop immediately on config restore — consistent with pool/slow-query saturation, not resource exhaustion | unlikely / not evidenced |
| Connection pool exhaustion / slow DB queries | matches timeouts + latency ceiling + load correlation | `SLOW_QUERY_MS=500` configured; latency floor ~500ms; errors are `context deadline exceeded`; 5-conn pool vs 60 VUs; recovery immediate when `SLOW_QUERY_MS=0` | **confirmed (simulated root cause)** |

## Remediation
### Immediate (recovery)
- Restored `SLOW_QUERY_MS=0` in `docker-compose.yml` and recreated the app container (`podman rm -f ... && podman compose up -d`). Service returned to normal (200, ~20ms).

### Long-term (prevent recurrence)
- Set DB-side `statement_timeout` and app-side query/context deadlines appropriate to SLO.
- Size connection pools to workload (`DB_MAX_OPEN_CONNS`) and monitor pool wait/in-use metrics; consider a pooler (PgBouncer) for scale.
- Add latency/error-rate alerts (p95, 5xx/timeout rate) and DB active-session/pool-saturation dashboards.
- Load-test before release; keep this scenario as a reproducible drill.

## Verification of Fix
- Manual: `curl http://localhost:8090/items` -> HTTP 200, 0.0206s (post-fix).
- k6 baseline rerun (5 VUs, 30s): 730 requests, 0% failures, p95 9.03ms, avg 4.46ms — thresholds passed (`status is 200`, `p(95)<500`, `rate<0.01`).
- Behavior returned to baseline profile.

## Lessons / Action Items
- Structured logs with `request_id`, `duration_ms`, and config fields (`db_max_open_conns`, `slow_query_ms`) made correlation straightforward.
- Reproducible config-driven fault injection (`SLOW_QUERY_MS`) is effective for drills and runbook validation.
- Capture host/container resource metrics during incident next time (would strengthen "ruled out" evidence).
