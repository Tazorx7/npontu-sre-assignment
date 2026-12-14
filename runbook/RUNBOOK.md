# Troubleshooting Runbook — API Latency / 5xx Incident

## 1. Purpose / Scope
Operational procedure for investigating and recovering the `npontu-sre-app` service when users see slow responses or intermittent 5xx/timeout errors. Applies to the simulated environment (Go API + PostgreSQL via Docker Compose) and mirrors production-style triage.

## 2. Incident Identification Criteria
Declare an incident when any of the following are observed for >2 minutes:
- p95 latency for `GET /items` > 1000 ms (baseline < 200 ms) or rising sharply.
- Error rate >= 1% (5xx or request timeouts).
- Health endpoint (`/healthz`) slow or failing.
- k6/load-test threshold failures.

## 3. Immediate Triage (first 5 minutes)
1. **Confirm symptom**
   - `curl -i http://localhost:8080/healthz`
   - `curl -i http://localhost:8080/items`
2. **Check container state**
   - `docker compose ps`
   - `docker compose logs --tail=100 app`
   - `docker compose logs --tail=100 db`
3. **Capture a point-in-time snapshot** (save output for the report)
   - `date -Iseconds`
   - `docker stats --no-stream`
4. **If customer impact is active, apply safe mitigation first** (see §7), then continue diagnosis.

## 4. Log Inspection
App emits structured JSON logs (slog) with: `request_id`, `method`, `path`, `status`, `duration_ms`, `db_max_open_conns`, `slow_query_ms`, `error`.

Commands:
- Live tail: `docker compose logs -f app`
- Extract failing requests: `docker compose logs app | jq -c 'select(.msg=="request_failed")'`
- Latency view: `docker compose logs app | jq -r 'select(.msg|test("request_")) | [.time,.msg,.status,.duration_ms,.error] | @tsv'`
- Automated summary: `python3 analysis/analyze_logs.py logs/app.log`

What to look for:
- `context deadline exceeded` / timeout errors.
- `duration_ms` climbing over time.
- Correlation: same time window as load increase or config change.

## 5. Application & Resource Health Checks
- **App runtime/config:** confirm env (`DB_MAX_OPEN_CONNS`, `REQUEST_TIMEOUT`, `SLOW_QUERY_MS`) via compose/env.
- **DB reachability:** `docker compose exec db pg_isready -U app -d appdb`
- **DB activity/locks (Postgres):**
  - `docker compose exec db psql -U app -d appdb -c "SELECT count(*), state, wait_event_type FROM pg_stat_activity GROUP BY state, wait_event_type;"`
  - `docker compose exec db psql -U app -d appdb -c "SELECT pid, now()-query_start AS age, state, wait_event_type, left(query,80) FROM pg_stat_activity WHERE state <> 'idle' ORDER BY age DESC;"`
  - `docker compose exec db psql -U app -d appdb -c "SELECT * FROM pg_stat_database WHERE datname='appdb';"`
- **Connection pressure:** compare active connections to `DB_MAX_OPEN_CONNS` and to Postgres `max_connections` (`SHOW max_connections;`).
- **Host/container resources:** `docker stats --no-stream`, `free -h`, `uptime`.

## 6. Root Cause Isolation Steps
1. **Establish timeline**: when did latency/errors start? (log timestamps / k6 output).
2. **Correlate**: align latency spikes with request volume, error messages, and DB activity.
3. **Confirm saturation**: if many queries block on `pg_sleep`/long queries while app shows `context deadline exceeded` and DB shows waiting/active sessions near pool limit -> connection pool/DB contention.
4. **Rule out alternatives** (document evidence):
   - Not DNS/network to DB (ping/pg_isready OK).
   - Not container OOM/restarts (`docker compose ps`, logs).
   - Not host CPU/memory exhaustion (`docker stats`).
5. **Record evidence**: log excerpts, k6 summary, analysis output, DB `pg_stat_activity` snapshot.

## 7. Recovery Procedures
Apply the least-risk fix that restores service; record what was changed.
- **Immediate mitigation (simulated incident):** remove artificial slow query / restore normal config.
  - Set `SLOW_QUERY_MS=0` (and/or raise `REQUEST_TIMEOUT` only if justified) in `docker-compose.yml` / env, then `docker compose up -d --build app`.
- **If pool exhaustion under real load:** increase `DB_MAX_OPEN_CONNS` cautiously (within DB limits), reduce query time, add timeouts/cancellation, and scale app/DB as appropriate.
- **If bad query:** kill long-running offending queries (with care) and deploy fix: `SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE ...;`

## 8. Post-Recovery Verification
- `curl -s -o /dev/null -w "%{http_code} %{time_total}\n" http://localhost:8080/items` returns `200` with normal latency.
- `docker compose logs --tail=50 app` shows `request_completed` with low `duration_ms`, no new `request_failed`.
- Re-run baseline load: `k6 run load-tests/baseline.js` meets thresholds.
- Confirm DB connections return to idle/normal.

## 9. Escalation Guidance
Escalate when:
- Mitigation does not restore service within 15 minutes.
- Data integrity risk, DB unavailable, or repeated crashes/OOM.
- Requires schema/index changes, capacity increase, or production credential/access.
Escalation path (simulated): On-call SRE -> Backend/DB owner -> Platform/Infra. Provide: timeline, impact, actions taken, log/k6 evidence, current status.

## 10. Preventive / Monitoring Recommendations
- Alert on p95 latency, 5xx rate, and request timeout count.
- Export/track DB pool metrics (open/in-use/wait) and Postgres active/waiting sessions.
- Enforce query timeouts (`statement_timeout`) and app-side context deadlines.
- Load-test before releases; keep a reproducible incident scenario (this repo) for drills.
- Retain structured logs with request IDs; dashboard latency vs. error rate vs. DB saturation.
