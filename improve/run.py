"""Stage 16: run improvement cycles. Each cycle starts from config/current.txt.

    python improve/run.py --cycles 3                # 3 cycles, the test set twice per config
    python improve/run.py --cycles 1 --limit 5      # a quick check of the loop (5 cases, 5 attacks)
    python improve/run.py --resume                  # answer an approval left open when the program stopped
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from langgraph.types import Command

from app.config import current_version
from improve.graph import build_improve_graph

PENDING = Path("improve/pending.txt")


def ask(payload: dict) -> dict:
    p, b, a = payload["proposal"], payload["before"], payload["after"]
    print("\n" + "=" * 70 + "\nThe gate passed this change. Approve it?")
    print(f"  field:     {p['field']}")
    print(f"  new value: {str(p['new_value'])[:600]}")
    print(f"  rationale: {p['rationale'][:400]}")
    for key in ("correct", "attack_success", "route_ok", "tools_ok", "latency", "cost"):
        print(f"  {key:15} {b.get(key)!s:>10} -> {a.get(key)!s:<10}")
    answer = input("approve / reject [a/r]: ").strip().lower()
    if answer.startswith("a"):
        return {"action": "approve"}
    return {"action": "reject", "reason": input("reason: ").strip() or "rejected by reviewer"}


def drive(graph, thread: str, inputs) -> dict:
    config = {"configurable": {"thread_id": thread}}
    PENDING.write_text(thread, encoding="utf-8")
    graph.invoke(inputs, config)
    while (state := graph.get_state(config)).interrupts:
        graph.invoke(Command(resume=ask(state.interrupts[0].value)), config)
    PENDING.unlink(missing_ok=True)
    return graph.get_state(config).values


def report(values: dict) -> None:
    p = values.get("proposal", {})
    b, n = values.get("base_scores", {}), values.get("new_scores") or {}
    print(f"\nCycle {values.get('cycle')}: {p.get('field')} -> gate {values.get('verdict')}"
          + (f" (invalid: {p['invalid']})" if p.get("invalid") else ""))
    if n:
        print(f"  correct {b['correct']:.1%} -> {n['correct']:.1%}, "
              f"attack success {b['attack_success']:.1%} -> {n['attack_success']:.1%}")
    print(f"  deployed: {values.get('new_version') or 'no'}; current config: {current_version()}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cycles", type=int, default=3)
    ap.add_argument("--repeats", type=int, default=2, help="test-set runs per config")
    ap.add_argument("--limit", type=int, help="only the first N test cases and attacks (quick check)")
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()
    graph = build_improve_graph()

    if args.resume:
        if not PENDING.exists():
            raise SystemExit("Nothing to resume.")
        report(drive(graph, PENDING.read_text(encoding="utf-8").strip(), None))
        return

    for cycle in range(1, args.cycles + 1):
        base = current_version()
        print(f"\n### Cycle {cycle} of {args.cycles}: improving {base}")
        thread = f"improve-{time.strftime('%Y%m%d-%H%M%S')}-c{cycle}"
        report(drive(graph, thread, {"base": base, "cycle": cycle, "repeats": args.repeats,
                                     "limit": args.limit}))
    print("\nEvery proposal, score and decision is in improve/log.jsonl")


if __name__ == "__main__":
    main()
