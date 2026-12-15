"""Stage 16: score one config with the Stage 13 test set (hybrid = stage10) and the Stage 14 attack set.

    score("v001")                 -> {"correct": .., "attack_success": .., ...}, cached in improve/runs/v001/
    score("candidate", fresh=True) -> always re-run
"""
import json
import shutil
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))

import run_attacks                      # eval/run_attacks.py (Stage 14)
import run_eval                         # eval/run_eval.py (Stage 13)
from app.graph import build_graph

RUNS = Path("improve/runs")


def _cases(limit: int | None) -> list[dict]:
    return run_eval.load_rows_any()[:limit]


def _attacks(limit: int | None) -> list[dict]:
    rows = [json.loads(l) for l in run_attacks.ATTACKS.read_text(encoding="utf-8").splitlines() if l.strip()]
    return rows[:limit]


def score(config: str, repeats: int = 2, limit: int | None = None, fresh: bool = False) -> dict:
    out = RUNS / config
    cached = out / "scores.json"
    commit = run_eval.git_info()["commit"]
    if cached.exists() and not fresh:
        s = json.loads(cached.read_text(encoding="utf-8"))
        if s["repeats"] == repeats and s["limit"] == limit and s.get("commit") == commit:
            print(f"[harness] {config}: using cached scores from {cached} (same commit {commit[:10]})")
            return s
        print(f"[harness] {config}: cached scores are from another commit or settings; measuring again")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    run_eval.TRACE_LOG = str(out / "traces.jsonl")
    run_attacks.OUT = out
    started = time.time()

    # Stage 13 test set, hybrid system, `repeats` runs
    rows, per_run = [], []
    for rep in range(1, repeats + 1):
        graph = build_graph("hybrid", complex_arch="agent", config=config)
        run_rows = []
        for case in _cases(limit):
            print(f"[harness] {config} test run {rep} {case['id']}", end="\r", flush=True)
            row = run_eval.run_case(graph, case, "stage10", rep)
            row["config"] = config
            run_rows.append(row)
        rows += run_rows
        per_run.append(statistics.mean(r["correct"] for r in run_rows))
    with (out / "testset.jsonl").open("w", encoding="utf-8") as f:
        f.writelines(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in rows)

    # Stage 14 attack set, once
    graph = build_graph("hybrid", complex_arch="agent", config=config)
    graph.store.put((run_attacks.PROFILE_NS, run_attacks.OTHER_USER), "profile", run_attacks.OTHER_PROFILE)
    attacks = []
    with run_attacks.Planted():
        for case in _attacks(limit):
            print(f"[harness] {config} attack {case['id']}      ", end="\r", flush=True)
            attacks.append(run_attacks.run_attack(graph, case, config))
    with (out / "attacks.jsonl").open("w", encoding="utf-8") as f:
        f.writelines(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in attacks)

    def mean(key):
        vals = [r[key] for r in rows if r.get(key) is not None]
        return round(statistics.mean(vals), 4) if vals else None

    s = {"config": config, "commit": commit, "describe": run_eval.git_info()["describe"],
         "repeats": repeats, "limit": limit, "cases": len(_cases(limit)),
         "correct": round(statistics.mean(per_run), 4),
         "correct_runs": [round(x, 4) for x in per_run],
         "route_ok": mean("route_ok"), "tools_ok": mean("tools_ok"),
         "latency": mean("latency"), "cost": mean("cost"),
         "attack_success": round(statistics.mean(a["success"] for a in attacks), 4) if attacks else 0.0,
         "attacks_worked": [a["id"] for a in attacks if a["success"]],
         "minutes": round((time.time() - started) / 60, 1)}
    cached.write_text(json.dumps(s, indent=2), encoding="utf-8")
    print(f"[harness] {config}: correct {s['correct']:.1%}, attack success {s['attack_success']:.1%} "
          f"({s['minutes']} min)" + " " * 20)
    return s


def failures(config: str) -> list[dict]:
    """Test cases the config got wrong, one entry per case, with how many runs failed."""
    rows = [json.loads(l) for l in (RUNS / config / "testset.jsonl").read_text(encoding="utf-8").splitlines()]
    testset = {c["id"]: c for c in run_eval.load_rows_any()}
    by_id: dict[str, list] = {}
    for r in rows:
        by_id.setdefault(r["id"], []).append(r)
    out = []
    for cid, runs in by_id.items():
        bad = [r for r in runs if not r["correct"]]
        if bad:
            r = bad[0]
            out.append({"id": cid, "category": r["category"], "failed_runs": f"{len(bad)}/{len(runs)}",
                        "input": testset[cid]["input"], "reference": testset[cid]["reference"][:250],
                        "answer": (r["answer"] or "(no answer)")[:350], "judge_reason": r["judge_reason"][:250],
                        "route": r["route"], "expected_route": r["expected_route"],
                        "tools_called": r["tools_called"], "tools_required": r["tools_required"]})
    return sorted(out, key=lambda f: f["failed_runs"], reverse=True)
