"""Stage 12: summarise eval/traces.jsonl.

    python eval/summary.py                      # default log
    python eval/summary.py --log eval/other.jsonl

Prints: runs, error rate, p50/p95 latency, mean cost, top 3 tools, route distribution,
and the monitoring events by type (retrieval, approval, retry, security_block).
"""
import argparse
import json
import math
from collections import Counter
from pathlib import Path


def percentile(values: list[float], p: float) -> float:
    """Nearest-rank percentile: the smallest value with at least p% of the values at or below it."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def load(path: Path) -> list[dict]:
    runs = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                runs.append(json.loads(line))
            except json.JSONDecodeError:
                print(f"(skipping line {n}: not valid JSON)")
    return runs


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--log", default="eval/traces.jsonl")
    log = Path(p.parse_args().log)
    if not log.exists():
        raise SystemExit(f"No trace log at {log}. Run run.py first.")
    runs = load(log)
    if not runs:
        raise SystemExit(f"{log} is empty.")

    n = len(runs)
    status = Counter(r.get("status", "?") for r in runs)
    latencies = [r["latency_s"] for r in runs if "latency_s" in r]
    costs = [r.get("cost_usd", 0) for r in runs]
    tools = Counter(c["name"] for r in runs for c in r.get("tool_calls", []))
    routes = Counter(r.get("route") or "(not routed)" for r in runs if r.get("input") != "(resume)")
    events = Counter(e.get("event", "?") for r in runs for e in r.get("events", []))
    decisions = Counter(e.get("decision") for r in runs for e in r.get("events", [])
                        if e.get("event") == "approval")

    print(f"Trace summary: {log}\n")
    print(f"Runs:          {n}   ({', '.join(f'{v} {k}' for k, v in status.most_common())})")
    print(f"Error rate:    {status.get('error', 0) / n:.1%}   ({status.get('error', 0)} of {n})")
    if latencies:
        print(f"Latency:       p50 {percentile(latencies, 50):.2f} s   p95 {percentile(latencies, 95):.2f} s")
    print(f"Mean cost:     ${sum(costs) / n:.5f} per run   (total ${sum(costs):.4f})")

    print("\nTop 3 tools:")
    for name, count in tools.most_common(3) or [("(none)", 0)]:
        print(f"  {name:22} {count}")

    requests = sum(routes.values())
    print(f"\nRoute distribution ({requests} requests; resumes not counted):")
    for route, count in routes.most_common():
        print(f"  {route:22} {count:3}  {count / requests:.0%}")

    print("\nMonitoring events:")
    for event in ("retrieval", "approval", "retry", "security_block"):
        extra = ""
        if event == "approval" and decisions:
            extra = "  (" + ", ".join(f"{v} {k}" for k, v in decisions.most_common()) + ")"
        print(f"  {event:22} {events.get(event, 0)}{extra}")
    for event, count in events.items():
        if event not in ("retrieval", "approval", "retry", "security_block"):
            print(f"  {event:22} {count}")


if __name__ == "__main__":
    main()
