"""Stage 13: which cases fail in EVERY run of a version, and why (judge reason, tools, route, answer).

    python eval/failures.py                 # all versions
    python eval/failures.py --ids T22 T35   # only these cases
"""
import argparse
import sys
import json
from collections import defaultdict
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument("--ids", nargs="*")
args = p.parse_args()
sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # Arabic answers in a Windows console

rows = defaultdict(list)
for path in sorted(Path("eval/results").glob("*_run*.jsonl")):
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            rows[(r["version"], r["id"])].append(r)

for (version, case_id), runs in sorted(rows.items()):
    always_wrong = not any(r["correct"] for r in runs)
    if (args.ids and case_id not in args.ids) or (not args.ids and not always_wrong):
        continue
    r = runs[0]
    print(f"--- {version} {case_id} ({r['category']}): correct {sum(x['correct'] for x in runs)}/{len(runs)}, "
          f"route {r['route']} (expected {r['expected_route']}), tools_ok {r['tools_ok']}")
    print(f"    tools called: {r['tools_called']}   required: {r['tools_required']}")
    print(f"    judge: {r['judge_reason'][:250]}")
    print(f"    answer: {(r['answer'] or '(none)')[:300]!r}")
