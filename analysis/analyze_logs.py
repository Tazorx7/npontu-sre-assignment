#!/usr/bin/env python3
"""Analyze structured app logs for latency/error patterns (stdlib only).

Usage:
  python3 analysis/analyze_logs.py logs/app.log
"""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path


def parse_ts(v: str) -> datetime | None:
    if not v:
        return None
    v = v.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(v)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    k = (len(s) - 1) * p / 100.0
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return float(s[int(k)])
    return float(s[f] + (s[c] - s[f]) * (k - f))


def stats(vals: list[float]) -> str:
    s = sorted(vals)
    n = len(s)
    mean = sum(s) / n
    return (
        f"count={n} min={s[0]:.1f} p50={pct(s,50):.1f} p90={pct(s,90):.1f} "
        f"p95={pct(s,95):.1f} p99={pct(s,99):.1f} max={s[-1]:.1f} mean={mean:.1f}"
    )


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: analyze_logs.py <logfile>", file=sys.stderr)
        return 2
    path = Path(sys.argv[1])
    rows = []
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line:
            continue
        # podman-compose prefixes lines like: "\x1b[0m[app] |\x1b[0m {json}"
        if "{" in line:
            line = line[line.find("{"):]
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("msg") in ("request_completed", "request_failed"):
            ts = parse_ts(str(obj.get("time", "")))
            if ts is None:
                continue
            try:
                dur = float(obj.get("duration_ms", 0))
                status = int(obj.get("status", 0))
            except (TypeError, ValueError):
                continue
            rows.append({"ts": ts, "duration_ms": dur, "status": status, "error": obj.get("error", ""), "request_id": obj.get("request_id", ""), "slow_query_ms": obj.get("slow_query_ms", 0), "db_max_open_conns": obj.get("db_max_open_conns", "")})

    if not rows:
        print("no request log records found")
        return 1

    rows.sort(key=lambda r: r["ts"])
    durs = [r["duration_ms"] for r in rows]
    statuses: dict[int, int] = defaultdict(int)
    for r in rows:
        statuses[r["status"]] += 1
    errs = [r for r in rows if r["status"] >= 500]
    oks = [r for r in rows if r["status"] < 500]

    print("=== summary ===")
    print(f"records: {len(rows)}")
    print(f"window:  {rows[0]['ts'].isoformat()} -> {rows[-1]['ts'].isoformat()}")
    print("status counts: " + ", ".join(f"{k}={statuses[k]}" for k in sorted(statuses)))
    print(f"error_rate: {len(errs)/len(rows)*100:.2f}% ({len(errs)}/{len(rows)})")
    print(f"overall_ms: {stats(durs)}")
    if oks:
        print(f"ok_ms:      {stats([r['duration_ms'] for r in oks])}")
    if errs:
        print(f"err_ms:     {stats([r['duration_ms'] for r in errs])}")
        err_msgs: dict[str, int] = defaultdict(int)
        for r in errs:
            err_msgs[str(r.get("error") or "(none)")] += 1
        print("top_errors:")
        for msg, n in sorted(err_msgs.items(), key=lambda x: -x[1])[:10]:
            print(f"  {n}x {msg}")

    print("\n=== 10s buckets ===")
    buckets: dict[datetime, list[dict]] = defaultdict(list)
    for r in rows:
        t = r["ts"]
        key = t.replace(second=(t.second // 10) * 10, microsecond=0)
        buckets[key].append(r)
    print(f"{'bucket_utc':<25} {'req':>5} {'err':>5} {'err%':>7} {'p95_ms':>8} {'max_ms':>8}")
    for k in sorted(buckets):
        b = buckets[k]
        bd = [x["duration_ms"] for x in b]
        be = sum(1 for x in b if x["status"] >= 500)
        er = be / len(b) * 100
        print(f"{k.isoformat():<25} {len(b):>5} {be:>5} {er:>6.2f}% {pct(bd,95):>8.1f} {max(bd):>8.1f}")

    slow = sorted(rows, key=lambda r: r["duration_ms"], reverse=True)[:10]
    print("\n=== slowest requests (top 10) ===")
    for r in slow:
        print(f"{r['ts'].isoformat()} status={r['status']} dur_ms={r['duration_ms']:.1f} req={r['request_id']} err={r.get('error','')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
