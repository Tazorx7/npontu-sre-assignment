# Root Cause Analysis (Template)

> Status: TEMPLATE — fill with measured evidence after running the simulation. Do not fabricate timings or metrics.

## Incident Summary
- **Service:** npontu-sre-app (Go) + PostgreSQL
- **Impact:** <e.g., elevated latency / intermittent 5xx on GET /items>
- **Detection:** <how detected>
- **Start / End:** <timestamps>
- **Severity (simulated):** <e.g., SEV-2>

## Timeline (UTC/local)
| Time | Event | Evidence |
|---|---|---|
| T0 | Baseline normal | k6 baseline, logs |
| T1 | Degradation begins | latency/error increase |
| T2 | Investigation actions | commands/output refs |
| T3 | Mitigation applied | config change/restart |
| T4 | Recovery verified | k6 baseline passes |

## Observed Symptoms
- 

## Evidence
- Log excerpts (`logs/`): 
- k6 output (`load-tests/` results): 
- Analysis output (`analysis/`): 
- DB/app health snapshots: 

## Root Cause
**Primary root cause:** <one sentence>

**Mechanism (why it caused the symptom):**
- 

## Contributing Factors
- 

## Alternative Causes Considered & Ruled Out
| Hypothesis | Why considered | Evidence for/against | Verdict |
|---|---|---|---|
| Host CPU/memory exhaustion | can raise latency |  | ruled out / confirmed |
| DB/network unreachable | causes errors |  |  |
| App crash/restart loop | causes 5xx |  |  |
| Connection pool exhaustion / slow DB queries | matches timeouts + rising latency |  |  |

## Remediation
### Immediate (recovery)
- 

### Long-term (prevent recurrence)
- 

## Verification of Fix
- 

## Lessons / Action Items
- 
