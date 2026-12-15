"""Stage 16: roll the agent back to an earlier config version.

    python improve/rollback.py --list      # every version, its parent and what changed
    python improve/rollback.py v001        # make v001 current again, and show what changed
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import EDITABLE, current_version, load, set_current, versions
from improve.graph import log


def rollback(version: str) -> dict:
    """Point config/current.txt at an earlier version. Nothing is deleted, so it can be undone."""
    before = current_version()
    set_current(version)                       # refuses a version that does not exist
    log({"event": "rollback", "from": before, "to": version})
    return {"from": before, "to": version}


def diff(a: str, b: str) -> dict:
    ca, cb = load(a), load(b)
    return {k: (ca[k], cb[k]) for k in sorted(EDITABLE) if ca[k] != cb[k]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("version", nargs="?")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    if args.list or not args.version:
        cur = current_version()
        for v in versions():
            c = load(v)
            ch = c.get("change") or {}
            sc = (c.get("scores") or {}).get("after") or {}
            print(f"{'*' if v == cur else ' '} {v}  parent {c.get('parent') or '-':5}  "
                  f"changed {ch.get('field', '-'):20} correct {sc.get('correct', '-')}  "
                  f"attacks {sc.get('attack_success', '-')}")
        print("(* = current)")
        return

    r = rollback(args.version)
    print(f"Rolled back: {r['from']} -> {r['to']}   (config/current.txt now says {current_version()})")
    changed = diff(r["from"], r["to"])
    for field, (old, new) in changed.items():
        print(f"  {field}:\n    was: {str(old)[:150]}\n    now: {str(new)[:150]}")
    if not changed:
        print("  (no editable field differs)")

    # Show that a freshly built agent really uses the restored config
    from app.graph import build_graph
    graph = build_graph("hybrid", complex_arch="agent")
    bound = graph.config["configurable"]["agent_config"]
    print(f"build_graph() now uses {bound['version']}: retrieval_k={bound['retrieval_k']}, "
          f"max_retries={bound['max_retries']}")


if __name__ == "__main__":
    main()
