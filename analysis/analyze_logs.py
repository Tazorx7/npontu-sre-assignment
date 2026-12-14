#!/usr/bin/env python3
"""Analyze structured app logs for latency/error patterns.

Usage:
  python3 analysis/analyze_logs.py logs/app.log
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: analyze_logs.py <logfile>", file=sys.stderr)
        return 2
    path = Path(sys.argv[1])
    rows = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("msg") in ("request_completed", "request_failed"):
            rows.append(obj)
    if not rows:
        print("no request log records found")
        return 1

    df = pd.DataFrame(rows)
    df["time"] = pd.to_datetime(df["time"], errors="coerce")
    df["duration_ms"] = pd.to_numeric(df.get("duration_ms"), errors="coerce")
    df["status"] = pd.to_numeric(df.get("status"), errors="coerce")
    df = df.dropna(subset=["time", "duration_ms", "status"])
    df = df.set_index("time").sort_index()

    print("=== summary ===")
    print(f"records: {len(df)}")
    print(f"window:  {df.index.min()} -> {df.index.max()}")
    print(f"status counts:\n{df['status'].value_counts().sort_index().to_string()}")

    ok = df[df["status"] < 500]
    err = df[df["status"] >= 500]
    if not ok.empty:
        print("\n=== latency (ms, status < 500) ===")
        print(ok["duration_ms"].describe(percentiles=[0.5, 0.9, 0.95, 0.99]).to_string())
    if not err.empty:
        print("\n=== errors (status >= 500) ===")
        print(err["duration_ms"].describe(percentiles=[0.5, 0.9, 0.95, 0.99]).to_string())
        print("\nTop error messages:")
        if "error" in err.columns:
            print(err["error"].fillna("(none)").value_counts().head(10).to_string())

    print("\n=== 10s buckets ===")
    buckets = df.resample("10s").agg(
        requests=("status", "count"),
        errors=("status", lambda s: int((s >= 500).sum())),
        p95_ms=("duration_ms", lambda s: float(s.quantile(0.95)) if len(s) else 0.0),
        max_ms=("duration_ms", "max"),
    )
    buckets["error_rate_pct"] = (buckets["errors"] / buckets["requests"].replace(0, 1) * 100).round(2)
    print(buckets.to_string())

    slow = df[df["duration_ms"] >= 1000].sort_values("duration_ms", ascending=False).head(10)
    if not slow.empty:
        print("\n=== slowest requests (top 10) ===")
        cols = [c for c in ["request_id", "status", "duration_ms", "error", "db_max_open_conns", "slow_query_ms"] if c in slow.columns]
        print(slow[cols].to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
