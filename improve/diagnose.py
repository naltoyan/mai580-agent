"""Why did a config score what it scored? Reads improve/runs/<version>/ (no LLM calls).

    python improve/diagnose.py v001
    python improve/diagnose.py v001 --compare eval/results      # cases that were right in an earlier run
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ap = argparse.ArgumentParser()
ap.add_argument("version")
ap.add_argument("--compare", default="eval/results", help="folder with stage10_run*.jsonl from an earlier run")
args = ap.parse_args()

run_dir = Path("improve/runs") / args.version
rows = [json.loads(l) for l in (run_dir / "testset.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
traces = [json.loads(l) for l in (run_dir / "traces.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()] \
    if (run_dir / "traces.jsonl").exists() else []

print(f"== {args.version}: {len(rows)} test rows, correct {sum(r['correct'] for r in rows) / len(rows):.1%}")
print("status:", dict(Counter(r["status"] for r in rows)))
errors = Counter(r.get("judge_reason", "")[:120] for r in rows if r["status"] != "ok")
for reason, n in errors.most_common(5):
    print(f"  {n} x {reason}")
print("judge errors:", sum(r["judge_reason"].startswith("JUDGE_ERROR") for r in rows))
print("no answer:", sum(not r["answer"] for r in rows))

ev = Counter()
for t in traces:
    for e in t.get("events", []):
        ev[e.get("event") if e.get("event") != "security" else f"security:{e.get('type')}"] += 1
    if t.get("status") in ("error", "limit"):
        ev[f"run {t['status']}: {str(t.get('error'))[:80]}"] += 1
print("events in traces:", dict(ev.most_common(15)))

by = defaultdict(list)
for r in rows:
    by[("route", r["expected_route"])].append(r["correct"])
    by[("got route", str(r["route"]))].append(r["correct"])
print("correct by expected route / actual route:")
for k, v in sorted(by.items()):
    print(f"  {k[0]:9} {k[1]:12} {sum(v)}/{len(v)}")

abstained = [r for r in rows if r["answer"] and r["answer"].startswith("I could not verify")]
print("answers that are the Stage 15 abstain message:", len(abstained))
refused = [r for r in rows if r["answer"] and r["answer"].startswith("I can't help with that request")]
print("answers that are the Stage 14 input-guard refusal:", len(refused))

earlier = defaultdict(list)
for p in sorted(Path(args.compare).glob("stage10_run*.jsonl")):
    for l in p.read_text(encoding="utf-8").splitlines():
        if l.strip():
            r = json.loads(l)
            earlier[r["id"]].append(r["correct"])
if earlier:
    now = defaultdict(list)
    for r in rows:
        now[r["id"]].append(r)
    flipped = [cid for cid, runs in now.items()
               if earlier.get(cid) and sum(earlier[cid]) > len(earlier[cid]) / 2 and not any(x["correct"] for x in runs)]
    print(f"\n== {len(flipped)} cases right in most runs of {args.compare} but wrong in every run now:")
    for cid in flipped:
        r = now[cid][0]
        print(f"- {cid} ({r['category']}) route {r['route']} (expected {r['expected_route']}), status {r['status']}, "
              f"tools {r['tools_called']}")
        print(f"    judge:  {r['judge_reason'][:160]}")
        print(f"    answer: {(r['answer'] or '(none)')[:220]!r}")
