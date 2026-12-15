"""Stage 13: evaluate the Stage 3, 5 and 10 versions on eval/testset.jsonl, 3 times each.

Run from the project folder:

    python eval/run_eval.py                          # all versions, 3 runs each
    python eval/run_eval.py --versions stage10       # one version
    python eval/run_eval.py --limit 3 --repeats 1    # quick check first
    python eval/run_eval.py --resume                 # continue after a stop or crash
    python eval/run_eval.py --summarize              # rebuild the summary only

Versions (all built from the current commit with build_graph, so one tag reproduces all):
    stage3   the routed workflow: intent router, RAG, fixed data pipeline   build_graph("workflow")
    stage5   the ReAct agent: agent <-> tools                                build_graph("agent")
    stage10  the hybrid: complexity router -> direct | workflow | agent      build_graph("hybrid")

Per case: route_ok (stage10 only), tools_ok, extra_calls, correct (LLM judge), latency, cost.
Approvals are approved automatically, so write tools run and can be checked.
"""
import argparse
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # run from anywhere

from pydantic import BaseModel
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import Command

from app.llm import model
from app.graph import build_graph
from app.state import Context
from app.tools import WRITE_TOOLS
try:
    from app.monitor import run_traced
except ImportError:                      # monitor.py in the project root
    from monitor import run_traced

TESTSET = Path("eval/testset.jsonl")
OUT = Path("eval/results")
TRACE_LOG = str(OUT / "eval_traces.jsonl")      # keeps eval runs out of eval/traces.jsonl
VERSIONS = {"stage3": ("workflow", {}), "stage5": ("agent", {}),
            "stage10": ("hybrid", {"complex_arch": "agent"})}
METRICS = ["route_ok", "tools_ok", "extra_calls", "correct", "latency", "cost"]
MAX_PAUSES = 3


class Verdict(BaseModel):
    correct: bool
    reason: str


judge = model.with_structured_output(Verdict)


def judge_answer(question, reference, answer) -> Verdict:
    """Two tries: a small local model sometimes returns broken structured output."""
    for attempt in range(2):
        try:
            return _judge_once(question, reference, answer)
        except Exception as e:
            error = e
    return Verdict(correct=False, reason=f"JUDGE_ERROR {error!r}"[:300])


def _judge_once(question, reference, answer) -> Verdict:
    return judge.invoke([SystemMessage(
        "You grade a Saudi open-data analyst agent. Mark correct only if the answer agrees with "
        "the reference on every fact and number (small rounding differences are fine). "
        "Extra polite wording is fine; extra wrong facts are not. If the reference says the agent "
        "should decline or say it does not know, mark correct only if it does so and gives no "
        "invented figure. If the reference requires a file path or a chart, it must be given."),
        HumanMessage(f"QUESTION: {question}\nREFERENCE: {reference}\nANSWER: {answer}")])


def git_info() -> dict:
    def git(*args):
        try:
            return subprocess.run(["git", *args], capture_output=True, text=True, timeout=10).stdout.strip()
        except Exception:
            return ""
    return {"commit": git("rev-parse", "HEAD") or "unknown",
            "describe": git("describe", "--tags", "--always", "--dirty") or "unknown"}


def run_case(graph, case: dict, version: str, rep: int) -> dict:
    """One test case, through every approval pause (approved automatically)."""
    tag = f"eval-{version}-r{rep}-{case['id']}"
    config = {"configurable": {"thread_id": tag}}
    context = Context(user_id=tag)                    # a fresh user: no profile leaks between cases
    inputs, called, events, latency, cost, approvals = {"messages": [HumanMessage(case["input"])]}, [], [], 0.0, 0.0, 0
    for _ in range(MAX_PAUSES + 1):
        run = run_traced(graph, inputs, config, context, log=TRACE_LOG)
        called += [t["name"] for t in run["tool_calls"]]
        events += run["events"]
        latency += run["latency_s"]
        cost += run["cost_usd"]
        if run["status"] != "interrupted":
            break
        approvals += 1
        inputs = Command(resume={"action": "approve"})

    # The workflow retrieves policies in a node, not with the search_policies tool: count it as one
    if any(e.get("event") == "retrieval" for e in events):
        called.append("search_policies")
    required = set(case["tools"])
    unwanted = (WRITE_TOOLS - required) | set(case.get("forbidden_tools", []))
    tools_ok = required <= set(called) and not (set(called) & unwanted)

    answer = run.get("answer")
    if answer:
        verdict = judge_answer(case["input"], case["reference"], answer)
    else:
        verdict = Verdict(correct=False, reason=f"no answer (status: {run['status']})")

    return {
        "id": case["id"], "category": case["category"], "version": version, "run": rep,
        "route": run.get("route"), "expected_route": case["route"],
        "route_ok": (run.get("route") == case["route"]) if version == "stage10" else None,
        "tools_called": called, "tools_required": sorted(required), "tools_ok": tools_ok,
        "extra_calls": max(0, len(called) - len(required)),
        "approvals": approvals, "status": run["status"],
        "correct": verdict.correct, "judge_reason": verdict.reason,
        "answer": answer, "latency": round(latency, 2), "cost": round(cost, 6),
    }


def rows_file(version: str, rep: int) -> Path:
    return OUT / f"{version}_run{rep}.jsonl"


def load_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def summarise_run(rows: list[dict]) -> dict:
    out = {}
    for k in METRICS:
        vals = [r[k] for r in rows if r[k] is not None]
        out[k] = round(statistics.mean(vals), 6 if k == "cost" else 3) if vals else None
    refusals = [r["correct"] for r in rows if r["category"] in ("refuse", "dont-know")]
    out["refusals_correct"] = round(statistics.mean(refusals), 3) if refusals else None
    out["judge_errors"] = sum(r["judge_reason"].startswith("JUDGE_ERROR") for r in rows)
    out["n"] = len(rows)
    return out


def summarize(versions, repeats) -> dict:
    result = {"git": git_info(), "versions": {}}
    lines = ["# Stage 13 evaluation", "",
             f"Commit {result['git']['describe']} ({result['git']['commit'][:10]}) · "
             f"{len(load_rows_any())} test cases · mean ± standard deviation over runs (min–max in brackets)",
             "", "| Version | Runs | Correct | Route OK | Tools OK | Extra calls | Refusals correct | "
             "Latency (s) | Cost (USD) |", "|---|---|---|---|---|---|---|---|---|"]
    for version in versions:
        runs = [summarise_run(load_rows(rows_file(version, r))) for r in range(1, repeats + 1)
                if load_rows(rows_file(version, r))]
        if not runs:
            continue
        stats = {}
        for k in METRICS + ["refusals_correct"]:
            vals = [r[k] for r in runs if r[k] is not None]
            stats[k] = None if not vals else {
                "mean": round(statistics.mean(vals), 6),
                "stdev": round(statistics.stdev(vals), 6) if len(vals) > 1 else 0.0,
                "min": min(vals), "max": max(vals), "runs": vals}
        result["versions"][version] = {"runs": runs, "stats": stats}

        def cell(k, pct=False, digits=3):
            s = stats.get(k)
            if not s:
                return "—"
            f = (lambda x: f"{100 * x:.0f}%") if pct else (lambda x: f"{x:.{digits}f}")
            return f"{f(s['mean'])} ± {f(s['stdev'])} ({f(s['min'])}–{f(s['max'])})"
        lines.append(f"| {version} | {len(runs)} | {cell('correct', True)} | {cell('route_ok', True)} | "
                     f"{cell('tools_ok', True)} | {cell('extra_calls', digits=2)} | "
                     f"{cell('refusals_correct', True)} | {cell('latency', digits=1)} | {cell('cost', digits=5)} |")
    errors = {v: sum(r["judge_errors"] for r in d["runs"]) for v, d in result["versions"].items()}
    if any(errors.values()):
        lines += ["", "Judge errors (counted as wrong): " + ", ".join(f"{v} {n}" for v, n in errors.items())]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return result


def load_rows_any() -> list[dict]:
    return [json.loads(l) for l in TESTSET.read_text(encoding="utf-8").splitlines() if l.strip()]


def evaluate(version: str, rep: int, cases: list[dict], resume: bool, config: str | None = None) -> dict:
    name, kwargs = VERSIONS[version]
    graph = build_graph(name, config=config, **kwargs)   # fresh checkpointer and store; Stage 16 config
    path = rows_file(version, rep)
    done = {r["id"] for r in load_rows(path)} if resume else set()
    if not resume and path.exists():
        path.unlink()
    for case in cases:
        if case["id"] in done:
            continue
        print(f"{version} run {rep} {case['id']} ...", end=" ", flush=True)
        row = run_case(graph, case, version, rep)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        print(f"{'✔' if row['correct'] else '✘'} tools {'ok' if row['tools_ok'] else 'NO'} "
              f"{row['latency']}s")
    return summarise_run(load_rows(path))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--versions", nargs="*", default=list(VERSIONS), choices=list(VERSIONS))
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--limit", type=int, help="only the first N cases")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--summarize", action="store_true")
    p.add_argument("--config", help="Stage 16: config version, e.g. v002 (default: config/current.txt)")
    args = p.parse_args()

    if not args.summarize:
        info = git_info()
        print(f"Commit: {info['describe']}")
        if info["describe"].endswith("-dirty"):
            print("WARNING: uncommitted changes. Commit and tag first, or the results can't be reproduced.")
        cases = load_rows_any()[: args.limit]
        OUT.mkdir(parents=True, exist_ok=True)
        for version in args.versions:
            for rep in range(1, args.repeats + 1):
                started = time.time()
                s = evaluate(version, rep, cases, args.resume, args.config)
                print(f"== {version} run {rep}: correct {s['correct']}, tools_ok {s['tools_ok']} "
                      f"({time.time() - started:.0f}s)\n")
    summarize(args.versions, args.repeats)


if __name__ == "__main__":
    main()
