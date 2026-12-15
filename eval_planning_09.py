"""Stage 9 evaluation: the plain ReAct loop (Stage 5 agent) vs plan-and-execute, on 8 long requests.

Run from the project folder, online, with OPENAI_API_KEY set:

    python eval_planning.py              # 1. run both versions on every request, write results_planning/
    # 2. optional: check results_planning/judging.md and correct the `human` column
    #    in results_planning/completion.csv (1 = part answered, 0 = not)
    python eval_planning.py --summarize  # 3. rebuild results_planning/summary.md with your corrections

Quick test first:  python eval_planning.py --only R8

Measured per request and version:
  plan completion   parts of the request answered (auto-checked from the answer text and the
                    tools used; you can override each part by hand). "Complete" = all parts.
  tool calls        every tool call, including those made inside the planner's executor steps
  LLM calls/tokens  every chat-model call: agent turns, planner, replanner (embeddings excluded)
  latency           wall-clock seconds for the whole request
"""
import argparse
import csv
import json
import os
import re
import sys
import time
from pathlib import Path

os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import StateGraph, START, END

REQUESTS_FILE = Path("data/eval/planning_requests.json")
OUT = Path("results_planning")
RUNS_FILE = OUT / "runs.jsonl"
COMPLETION_FILE = OUT / "completion.csv"
JUDGING_FILE = OUT / "judging.md"
SUMMARY_FILE = OUT / "summary.md"
RECURSION_LIMIT = 60
VERSIONS = ("plain", "planner")


# ---------------------------------------------------------------------------
# Measuring: one callback handler sees every LLM call and tool call, including the
# ones inside the executor's nested react_graph.invoke (callbacks are inherited).
# ---------------------------------------------------------------------------

class Meter(BaseCallbackHandler):
    def __init__(self):
        self.tools: list[dict] = []
        self.llm_calls = 0
        self.input_tokens = 0
        self.output_tokens = 0

    def on_tool_start(self, serialized, input_str, **kwargs):
        name = (serialized or {}).get("name") or kwargs.get("name") or "?"
        self.tools.append({"name": name, "input": str(input_str)[:300]})

    def on_llm_end(self, response, **kwargs):
        self.llm_calls += 1
        found = False
        for gens in response.generations:
            for g in gens:
                u = getattr(getattr(g, "message", None), "usage_metadata", None)
                if u:
                    self.input_tokens += u.get("input_tokens", 0)
                    self.output_tokens += u.get("output_tokens", 0)
                    found = True
        if not found:   # older integrations report usage here instead
            u = (response.llm_output or {}).get("token_usage") or {}
            self.input_tokens += u.get("prompt_tokens", 0)
            self.output_tokens += u.get("completion_tokens", 0)


# ---------------------------------------------------------------------------
# The two versions
# ---------------------------------------------------------------------------

def make_react_graph():
    """The Stage 5 agent compiled without a checkpointer (same one the executor uses)."""
    import app.graph as g
    if hasattr(g, "build_react_graph"):
        return g.build_react_graph()
    return g.build_pre()


def make_planner_graph(react_graph):
    from app.planning import planner, make_executor, replanner, should_continue
    from app.state import State
    b = StateGraph(State)
    b.add_node("planner", planner)
    b.add_node("executor", make_executor(react_graph))
    b.add_node("replanner", replanner)
    b.add_edge(START, "planner")
    b.add_edge("planner", "executor")
    b.add_edge("executor", "replanner")
    b.add_conditional_edges("replanner", should_continue, {"executor": "executor", "__end__": END})
    return b.compile()


def reset_tool_tables():
    """Start every run with no fetched tables, so one run can't reuse another's data."""
    try:
        import app.tools as t
        t.TABLES.clear()
        t.PROVENANCE.clear()
    except (ImportError, AttributeError):
        pass


def run_plain(react_graph, request: str, meter: Meter) -> dict:
    out = react_graph.invoke({"messages": [HumanMessage(request)]},
                             {"callbacks": [meter], "recursion_limit": RECURSION_LIMIT})
    return {"answer": out["messages"][-1].content, "plan": [], "steps": [], "replans": 0}


def run_planner(planner_graph, request: str, meter: Meter) -> dict:
    plan, steps, replans, answer = [], [], 0, ""
    for chunk in planner_graph.stream({"messages": [HumanMessage(request)]},
                                      {"callbacks": [meter], "recursion_limit": RECURSION_LIMIT},
                                      stream_mode="updates"):
        for node, update in chunk.items():
            update = update or {}
            if node == "planner":
                plan = update.get("plan", [])
            elif node == "executor":
                steps += [list(s) for s in update.get("past_steps", [])]
            elif node == "replanner":
                replans += 1
                msgs = [m for m in update.get("messages", []) if isinstance(m, AIMessage)]
                if msgs:
                    answer = msgs[-1].content
    if not answer and steps:
        answer = steps[-1][1]
    return {"answer": answer, "plan": plan, "steps": steps, "replans": replans}


# ---------------------------------------------------------------------------
# Auto-checking the parts of each request
# ---------------------------------------------------------------------------

def normalise(text: str) -> str:
    return text.replace(",", "").replace("−", "-").replace("–", "-").lower()


def check_part(part: dict, answer: str, tools: list[dict]):
    """True / False from the part's checks, or None when it can only be judged by hand."""
    checks = []
    text = normalise(answer)
    names = [t["name"] for t in tools]
    if "facts" in part:
        checks.append(all(any(normalise(alt) in text for alt in group) for group in part["facts"]))
    if "tool" in part:
        checks.append(part["tool"] in names)
    if "no_tool" in part:
        checks.append(part["no_tool"] not in names)
    if "tool_input" in part:
        checks.append(any(part["tool_input"] in t["input"] for t in tools))
    return all(checks) if checks else None


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def write_judging(runs: list[dict], requests: dict) -> None:
    with COMPLETION_FILE.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "version", "part_no", "part", "auto", "human"])
        for r in runs:
            for i, (part, auto) in enumerate(zip(requests[r["id"]]["parts"], r["auto_parts"]), 1):
                w.writerow([r["id"], r["version"], i, part["part"], "" if auto is None else int(auto), ""])

    lines = ["# Planning evaluation: judging sheet", "",
             "`auto` is the automatic check (facts found in the answer / tools used). Correct it, or fill "
             "parts marked `?`, in the `human` column of `completion.csv` (1 = answered, 0 = not).", ""]
    for rid, req in requests.items():
        lines += [f"## {rid}", "", f"> {req['request']}", ""]
        if req.get("note"):
            lines += [f"*{req['note']}*", ""]
        for r in [x for x in runs if x["id"] == rid]:
            lines += [f"### {r['version']}", "",
                      f"- Tool calls ({len(r['tools'])}): " + (", ".join(t["name"] for t in r["tools"]) or "none"),
                      f"- LLM calls: {r['llm_calls']} · tokens: {r['total_tokens']:,} · latency: {r['latency_s']} s"]
            if r.get("error"):
                lines.append(f"- **Error:** {r['error']}")
            lines += ["", "| Part | Auto |", "|---|---|"]
            for part, auto in zip(req["parts"], r["auto_parts"]):
                lines.append(f"| {part['part']} | {'?' if auto is None else ('✔' if auto else '✘')} |")
            lines.append("")
            if r["version"] == "planner" and r["plan"]:
                lines += ["**Plan:**", ""] + [f"{i}. {s}" for i, s in enumerate(r["plan"], 1)] + [""]
                lines += [f"**Executed {len(r['steps'])} step(s), {r['replans']} replanner call(s).**", ""]
                for i, (step, result) in enumerate(r["steps"], 1):
                    lines += [f"<details><summary>Step {i}: {step}</summary>", "", result.strip(), "", "</details>", ""]
            lines += ["**Final answer:**", "", "> " + (r["answer"] or "(none)").strip().replace("\n", "\n> "), ""]
    JUDGING_FILE.write_text("\n".join(lines), encoding="utf-8")


def part_scores() -> dict:
    """(id, version) -> list of 0/1/None per part, human values taking priority."""
    scores = {}
    with COMPLETION_FILE.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            v = row["human"].strip() or row["auto"].strip()
            scores.setdefault((row["id"], row["version"]), []).append(int(v) if v in ("0", "1") else None)
    return scores


def summarize() -> str:
    runs = {(r["id"], r["version"]): r for r in
            (json.loads(l) for l in RUNS_FILE.read_text(encoding="utf-8").splitlines() if l)}
    scores = part_scores()
    ids = sorted({k[0] for k in runs})

    def comp(rid, v):
        s = scores.get((rid, v), [])
        known = [x for x in s if x is not None]
        unjudged = len(s) - len(known)
        text = f"{sum(known)}/{len(s)}" + (f" ({unjudged}?)" if unjudged else "")
        return text, sum(known), len(s), unjudged == 0 and sum(known) == len(s)

    lines = ["# Plain ReAct loop vs plan-and-execute", "",
             f"{len(ids)} requests · same agent and tools in both versions · tokens = chat-model calls only", "",
             "## Per request", "",
             "| Request | Version | Parts answered | Complete | Tool calls | LLM calls | Tokens | Latency (s) |",
             "|---|---|---|---|---|---|---|---|"]
    totals = {v: {"complete": 0, "parts": 0, "parts_total": 0, "tools": 0, "llm": 0, "tokens": 0, "latency": 0.0}
              for v in VERSIONS}
    worse = []
    for rid in ids:
        row = {}
        for v in VERSIONS:
            r = runs.get((rid, v))
            if r is None:
                continue
            text, got, total, complete = comp(rid, v)
            row[v] = (got, total, complete, r)
            t = totals[v]
            t["complete"] += complete
            t["parts"] += got
            t["parts_total"] += total
            t["tools"] += len(r["tools"])
            t["llm"] += r["llm_calls"]
            t["tokens"] += r["total_tokens"]
            t["latency"] += r["latency_s"]
            err = " ⚠ error" if r.get("error") else ""
            lines.append(f"| {rid} | {v} | {text} | {'yes' if complete else 'no'}{err} | {len(r['tools'])} | "
                         f"{r['llm_calls']} | {r['total_tokens']:,} | {r['latency_s']} |")
        if len(row) == 2:
            pg, _, _, pr = row["planner"]
            lg, _, _, lr = row["plain"]
            token_ratio = pr["total_tokens"] / max(lr["total_tokens"], 1)
            if pg < lg:
                worse.append((0, -(lg - pg), rid, f"answered fewer parts ({pg} vs {lg}) "
                              f"while using {token_ratio:.1f}x the tokens"))
            elif pg == lg and pg > 0 and token_ratio >= 2:
                lat = (f"{pr['latency_s'] / lr['latency_s']:.1f}x the latency" if lr["latency_s"] >= 0.1
                       else "more latency")
                worse.append((1, -token_ratio, rid, f"same parts answered ({pg}) but {token_ratio:.1f}x the tokens "
                              f"and {lat}"))

    n = len(ids)
    lines += ["", "## Totals", "",
              "| Version | Complete requests | Parts answered | Tool calls / request | LLM calls / request | "
              "Tokens / request | Latency / request (s) |", "|---|---|---|---|---|---|---|"]
    for v in VERSIONS:
        t = totals[v]
        lines.append(f"| {v} | {t['complete']}/{n} | {t['parts']}/{t['parts_total']} | {t['tools'] / n:.1f} | "
                     f"{t['llm'] / n:.1f} | {t['tokens'] / n:,.0f} | {t['latency'] / n:.1f} |")

    lines += ["", "## Where planning was worse than the plain loop", ""]
    if worse:
        worse.sort()
        for _, _, rid, why in worse:
            lines.append(f"- **{rid}**: {why}.")
        lines += ["", f"Strongest case: **{worse[0][2]}**."]
    else:
        lines.append("No request where planning answered fewer parts or cost at least 2x as much.")
    unjudged = sum(1 for s in scores.values() for x in s if x is None)
    if unjudged:
        lines += ["", f"*{unjudged} part(s) still need a manual judgement in completion.csv (shown as ?).*"]
    SUMMARY_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--summarize", action="store_true", help="only rebuild summary.md from saved results")
    p.add_argument("--only", nargs="*", help="run only these request ids, e.g. --only R7 R8")
    args = p.parse_args(argv)

    if args.summarize:
        print(summarize())
        return

    all_requests = {r["id"]: r for r in json.loads(REQUESTS_FILE.read_text(encoding="utf-8"))}
    requests = {k: v for k, v in all_requests.items() if not args.only or k in args.only}
    OUT.mkdir(exist_ok=True)

    react_graph = make_react_graph()
    planner_graph = make_planner_graph(react_graph)
    runs = []

    for rid, req in requests.items():
        for version in VERSIONS:
            print(f"{rid} · {version} ...", end=" ", flush=True)
            reset_tool_tables()
            meter = Meter()
            start = time.perf_counter()
            error = None
            try:
                if version == "plain":
                    res = run_plain(react_graph, req["request"], meter)
                else:
                    res = run_planner(planner_graph, req["request"], meter)
            except Exception as e:   # keep going: a crash is a result too
                error = f"{type(e).__name__}: {e}"
                res = {"answer": "", "plan": [], "steps": [], "replans": 0}
            latency = round(time.perf_counter() - start, 1)
            auto = [check_part(part, res["answer"], meter.tools) for part in req["parts"]]
            runs.append({
                "id": rid, "version": version, **res, "error": error,
                "tools": meter.tools, "llm_calls": meter.llm_calls,
                "input_tokens": meter.input_tokens, "output_tokens": meter.output_tokens,
                "total_tokens": meter.input_tokens + meter.output_tokens,
                "latency_s": latency, "auto_parts": auto,
            })
            print(f"{latency}s, {len(meter.tools)} tools, {meter.input_tokens + meter.output_tokens:,} tokens"
                  + (f"  ERROR {error}" if error else ""))

    with RUNS_FILE.open("w", encoding="utf-8") as f:
        for r in runs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    write_judging(runs, requests)
    print()
    print(summarize())
    print(f"\nCheck {JUDGING_FILE}, correct {COMPLETION_FILE} if needed, then: python eval_planning.py --summarize")


if __name__ == "__main__":
    main()
