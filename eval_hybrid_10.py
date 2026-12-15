"""Stage 10 headline experiment: direct LLM vs workflow vs agent vs hybrid on 30 requests
(10 simple, 10 predictable, 10 complex).

Run from the project folder, online, with OPENAI_API_KEY set:

    python eval_hybrid.py                    # 1. run every version on every request -> results_hybrid/
    python eval_hybrid.py --resume           #    continue an interrupted run (skips finished runs)
    # 2. read results_hybrid/judging.md and correct the `human` column of results_hybrid/success.csv
    python eval_hybrid.py --summarize        # 3. rebuild summary.md and the chart with your judgements

Quick test first:  python eval_hybrid.py --only S01 P04 C08 --versions direct hybrid

Versions:
  direct        Stage 2: one LLM call, no tools
  workflow      Stage 3 router + Stage 8 RAG + fixed data pipeline
  agent         Stages 4-6 ReAct loop
  hybrid        complexity router: simple -> direct, predictable -> workflow, complex -> planner
  hybrid_agent  same router, but complex -> agent (Stage 9 data favoured the agent)

Every version runs with memory (load_profile / remember), as in the real app, and every
request runs in a fresh thread for a fresh user, so no request sees another's history.

Metrics per request: task success (auto-checked expected facts, overridable by hand),
tokens and LLM calls (every chat-model call, incl. classifiers and memory), latency, and
cost at gpt-4.1-mini prices (embedding calls excluded).
"""
import argparse
import csv
import json
import os
import shutil
import time
import uuid
from pathlib import Path

os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

REQUESTS_FILE = Path("data/eval/hybrid_requests.json")
OUT = Path("results_hybrid")
RUNS_FILE = OUT / "runs.jsonl"
SUCCESS_FILE = OUT / "success.csv"
JUDGING_FILE = OUT / "judging.md"
SUMMARY_FILE = OUT / "summary.md"
CHART_FILE = OUT / "reliability_vs_cost.png"

# gpt-4.1-mini, USD per 1M tokens (developers.openai.com/api/docs/models/gpt-4.1-mini, Nov 2026)
PRICE_INPUT, PRICE_CACHED, PRICE_OUTPUT = 0.40, 0.10, 1.60

VERSIONS = ("direct", "workflow", "agent", "hybrid", "hybrid_agent")
LABELS = {"direct": "Direct LLM", "workflow": "Workflow only", "agent": "Agent only",
          "hybrid": "Hybrid (complex → planner)", "hybrid_agent": "Hybrid (complex → agent)"}
CLASSES = ("simple", "predictable", "complex")
RECURSION_LIMIT = 60


# ---------------------------------------------------------------------------
# Measuring
# ---------------------------------------------------------------------------

class Meter(BaseCallbackHandler):
    """Sees every chat-model call and tool call, including those inside subgraphs."""

    def __init__(self):
        self.llm_calls = self.input_tokens = self.cached_tokens = self.output_tokens = 0
        self.tools: list[str] = []

    def on_tool_start(self, serialized, input_str, **kwargs):
        self.tools.append((serialized or {}).get("name") or kwargs.get("name") or "?")

    def on_llm_end(self, response, **kwargs):
        self.llm_calls += 1
        for gens in response.generations:
            for g in gens:
                u = getattr(getattr(g, "message", None), "usage_metadata", None) or {}
                self.input_tokens += u.get("input_tokens", 0)
                self.output_tokens += u.get("output_tokens", 0)
                self.cached_tokens += (u.get("input_token_details") or {}).get("cache_read", 0) or 0

    @property
    def cost(self) -> float:
        uncached = self.input_tokens - self.cached_tokens
        return (uncached * PRICE_INPUT + self.cached_tokens * PRICE_CACHED
                + self.output_tokens * PRICE_OUTPUT) / 1_000_000


def make_graph(version: str):
    from app.graph import build_graph
    if version == "hybrid_agent":
        return build_graph("hybrid", InMemorySaver(), InMemoryStore(), complex_arch="agent")
    return build_graph(version, InMemorySaver(), InMemoryStore())


def reset_tool_tables():
    try:
        import app.tools as t
        t.TABLES.clear()
        t.PROVENANCE.clear()
    except (ImportError, AttributeError):
        pass


def run_one(graph, version: str, req: dict) -> dict:
    from app.state import Context
    reset_tool_tables()
    context = Context(user_id=f"eval-{version}-{req['id']}-{uuid.uuid4().hex[:6]}")
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": RECURSION_LIMIT}

    for turn in req.get("setup", []):          # context turns, not measured
        graph.invoke({"messages": [HumanMessage(turn)]}, config, context=context)

    meter = Meter()
    start = time.perf_counter()
    error, answer, result = None, "", {}
    try:
        result = graph.invoke({"messages": [HumanMessage(req["request"])]},
                              {**config, "callbacks": [meter]}, context=context)
        answer = result["messages"][-1].content
    except Exception as e:                       # a crash is a result too
        error = f"{type(e).__name__}: {e}"
    latency = time.perf_counter() - start

    found, total, ok = check(req, answer)
    return {
        "id": req["id"], "class": req["class"], "version": version, "answer": answer, "error": error,
        "routed_to": result.get("complexity"), "intent": result.get("intent"),
        "tools": meter.tools, "llm_calls": meter.llm_calls,
        "input_tokens": meter.input_tokens, "cached_tokens": meter.cached_tokens,
        "output_tokens": meter.output_tokens, "total_tokens": meter.input_tokens + meter.output_tokens,
        "cost_usd": round(meter.cost, 6), "latency_s": round(latency, 2),
        "facts_found": found, "facts_total": total, "auto_success": ok,
    }


# ---------------------------------------------------------------------------
# Success check: every expected fact group appears, and nothing forbidden appears
# ---------------------------------------------------------------------------

def normalise(text: str) -> str:
    return (text or "").replace(",", "").replace("−", "-").replace("–", "-").lower()


def check(req: dict, answer: str) -> tuple[int, int, bool]:
    text = normalise(answer)
    groups = req.get("facts", [])
    found = sum(any(normalise(alt) in text for alt in g) for g in groups)
    forbidden = any(normalise(a) in text for a in req.get("absent", []))
    return found, len(groups), bool(answer) and found == len(groups) and not forbidden


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def load_runs() -> list[dict]:
    if not RUNS_FILE.exists():
        return []
    return [json.loads(l) for l in RUNS_FILE.read_text(encoding="utf-8").splitlines() if l.strip()]


def write_judging(runs: list[dict], requests: dict) -> None:
    old = {}
    if SUCCESS_FILE.exists():                    # keep any judgements already made
        with SUCCESS_FILE.open(encoding="utf-8") as f:
            old = {(r["id"], r["version"]): (r["human"], r.get("note", "")) for r in csv.DictReader(f)}
    with SUCCESS_FILE.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "class", "version", "auto", "human", "note"])
        for r in runs:
            human, note = old.get((r["id"], r["version"]), ("", ""))
            w.writerow([r["id"], r["class"], r["version"], int(r["auto_success"]), human, note])

    lines = ["# Hybrid evaluation: judging sheet", "",
             "`auto` = all expected facts found in the answer. Correct it in the `human` column of "
             "`success.csv` (1 = task solved correctly, 0 = not). Judge correctness, not style: an "
             "answer that has the right numbers but adds invented ones is a 0.", ""]
    for rid, req in requests.items():
        lines += [f"## {rid} ({req['class']})", "", f"> {req['request']}", ""]
        if req.get("setup"):
            lines += [f"*Setup turns first: {' / '.join(req['setup'])}*", ""]
        lines += [f"**Expected:** {req['expect']}", ""]
        for r in [x for x in runs if x["id"] == rid]:
            route = f" · routed: {r['routed_to']}" if r.get("routed_to") else ""
            lines += [f"### {LABELS.get(r['version'], r['version'])} — auto {'✔' if r['auto_success'] else '✘'} "
                      f"({r['facts_found']}/{r['facts_total']} facts){route}", "",
                      f"{r['llm_calls']} LLM calls · {r['total_tokens']:,} tokens · ${r['cost_usd']:.4f} · "
                      f"{r['latency_s']} s · tools: {', '.join(r['tools']) or 'none'}", ""]
            if r.get("error"):
                lines += [f"**Error:** {r['error']}", ""]
            lines += ["> " + (r["answer"] or "(no answer)").strip().replace("\n", "\n> "), ""]
    JUDGING_FILE.write_text("\n".join(lines), encoding="utf-8")


def judged_success() -> dict:
    """(id, version) -> (0/1, source) using human values where given."""
    out = {}
    with SUCCESS_FILE.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            h = r["human"].strip()
            out[(r["id"], r["version"])] = (int(h), "human") if h in ("0", "1") else (int(r["auto"]), "auto")
    return out


def pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def summarize() -> str:
    runs = load_runs()
    succ = judged_success()
    versions = [v for v in VERSIONS if any(r["version"] == v for r in runs)]
    stats = {}
    for v in versions:
        rs = [r for r in runs if r["version"] == v]
        ok = [succ[(r["id"], v)][0] for r in rs]
        n = len(rs)
        stats[v] = {
            "n": n, "success": sum(ok) / n,
            "by_class": {c: (sum(succ[(r["id"], v)][0] for r in rs if r["class"] == c),
                             sum(1 for r in rs if r["class"] == c)) for c in CLASSES},
            "tokens": sum(r["total_tokens"] for r in rs) / n,
            "calls": sum(r["llm_calls"] for r in rs) / n,
            "latency": sum(r["latency_s"] for r in rs) / n,
            "cost": sum(r["cost_usd"] for r in rs) / n,
            "cost_by_class": {c: (sum(r["cost_usd"] for r in rs if r["class"] == c) /
                                  max(1, sum(1 for r in rs if r["class"] == c))) for c in CLASSES},
            "auto_only": all(succ[(r["id"], v)][1] == "auto" for r in rs),
        }
        s = stats[v]
        s["cost_per_success"] = (s["cost"] * n / sum(ok)) if sum(ok) else float("inf")

    # Pareto frontier: no other version is at least as reliable AND cheaper
    def dominates(o, v):
        a, b = stats[o], stats[v]
        return (a["success"] >= b["success"] and a["cost"] <= b["cost"]
                and (a["success"] > b["success"] or a["cost"] < b["cost"]))
    frontier = [v for v in versions if not any(dominates(o, v) for o in versions if o != v)]

    lines = ["# Direct vs workflow vs agent vs hybrid", "",
             f"{len({r['id'] for r in runs})} requests (10 simple, 10 predictable, 10 complex) · gpt-4.1-mini · "
             f"cost at ${PRICE_INPUT}/M input, ${PRICE_CACHED}/M cached input, ${PRICE_OUTPUT}/M output · "
             "all chat-model calls counted (routers, memory, tools), embeddings excluded", "",
             "## 1. Headline results (per request)", "",
             "| Version | Task success | Simple | Predictable | Complex | Tokens | LLM calls | Latency (s) | "
             "Cost (USD) | Cost per success (USD) |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for v in versions:
        s = stats[v]
        cls = " | ".join(f"{a}/{b}" for a, b in (s["by_class"][c] for c in CLASSES))
        flag = " (auto)" if s["auto_only"] else ""
        lines.append(f"| {LABELS[v]} | **{pct(s['success'])}**{flag} | {cls} | {s['tokens']:,.0f} | "
                     f"{s['calls']:.1f} | {s['latency']:.1f} | {s['cost']:.5f} | "
                     + (f"{s['cost_per_success']:.5f} |" if s["cost_per_success"] != float("inf") else "n/a |"))

    lines += ["", "## 2. Cost per request by class (USD)", "",
              "| Version | " + " | ".join(c.capitalize() for c in CLASSES) + " |",
              "|---|" + "---|" * len(CLASSES)]
    for v in versions:
        lines.append(f"| {LABELS[v]} | " + " | ".join(f"{stats[v]['cost_by_class'][c]:.5f}" for c in CLASSES) + " |")

    for v in [x for x in versions if x.startswith("hybrid")]:
        rs = [r for r in runs if r["version"] == v]
        lines += ["", f"## 3. Routing accuracy: {LABELS[v]}", "",
                  "| True class ↓ / routed to → | simple | predictable | complex | Correctly routed |",
                  "|---|---|---|---|---|"]
        for c in CLASSES:
            row = [sum(1 for r in rs if r["class"] == c and r.get("routed_to") == t) for t in CLASSES]
            lines.append(f"| {c} | " + " | ".join(map(str, row)) + f" | {row[CLASSES.index(c)]}/{sum(row)} |")

    best = max(stats[v]["success"] for v in versions)
    near_best = [v for v in versions if stats[v]["success"] >= best - 0.05]
    cheapest_near_best = min(near_best, key=lambda v: stats[v]["cost"])
    lines += ["", "## 4. Reliability for the cost", "",
              f"- Pareto frontier (nothing else is both at least as reliable and cheaper): "
              f"{', '.join(LABELS[v] for v in frontier)}.",
              f"- Highest task success: {', '.join(LABELS[v] for v in versions if stats[v]['success'] == best)} "
              f"({pct(best)}).",
              f"- Cheapest version within 5 points of the best: **{LABELS[cheapest_near_best]}** "
              f"({pct(stats[cheapest_near_best]['success'])}, ${stats[cheapest_near_best]['cost']:.5f} per request, "
              f"${stats[cheapest_near_best]['cost'] * 1000:.2f} per 1,000 requests).",
              f"- Lowest cost per successful request: "
              f"**{LABELS[min(versions, key=lambda v: stats[v]['cost_per_success'])]}**.",
              "", f"![Reliability vs cost]({CHART_FILE.name})"]
    if any(stats[v]["auto_only"] for v in versions):
        lines += ["", "*Rows marked (auto) use the automatic check only; correct success.csv and re-run "
                      "--summarize before reporting.*"]
    SUMMARY_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    draw_chart(stats, versions, frontier)
    return "\n".join(lines)


def draw_chart(stats: dict, versions: list[str], frontier: list[str]) -> None:
    """One chart: task success vs cost per 1,000 requests, one labelled point per version."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    surface, ink, ink2, grid, series = "#fcfcfb", "#0b0b0b", "#52514e", "#e6e5e0", "#2a78d6"
    fig, ax = plt.subplots(figsize=(8, 5), dpi=200)
    fig.patch.set_facecolor(surface)
    ax.set_facecolor(surface)

    xs = {v: stats[v]["cost"] * 1000 for v in versions}
    ys = {v: stats[v]["success"] * 100 for v in versions}
    front = sorted(frontier, key=lambda v: xs[v])
    if len(front) > 1:
        ax.plot([xs[v] for v in front], [ys[v] for v in front], color=ink2, linewidth=1,
                linestyle=(0, (4, 3)), zorder=1, label="Best reliability for the cost (Pareto frontier)")
    ax.scatter([xs[v] for v in versions], [ys[v] for v in versions], s=70, color=series,
               edgecolors=surface, linewidths=2, zorder=3)
    ax.set_ylim(0, 105)
    ax.set_xlim(0, max(xs.values()) * 1.35)
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    from matplotlib.transforms import Bbox
    placed = []   # obstacles in display pixels: every point, then each label as it is placed
    for v in versions:
        px, py = ax.transData.transform((xs[v], ys[v]))
        placed.append(Bbox.from_extents(px - 9, py - 9, px + 9, py + 9))
    candidates = [((8, 6), "left", "bottom"), ((8, -8), "left", "top"),
                  ((-8, 6), "right", "bottom"), ((-8, -8), "right", "top"),
                  ((0, 14), "center", "bottom"), ((0, -14), "center", "top")]
    for v in sorted(versions, key=lambda k: (xs[k], ys[k])):
        for offset, ha, va in candidates:
            label = ax.annotate(f"{LABELS[v]}\n{ys[v]:.0f}% · ${xs[v]:.2f}", (xs[v], ys[v]),
                                textcoords="offset points", xytext=offset, ha=ha, va=va,
                                fontsize=8.5, color=ink, zorder=4,
                                bbox=dict(boxstyle="round,pad=0.25", fc=surface, ec="none", alpha=0.9))
            box = label.get_window_extent(renderer).expanded(1.05, 1.1)
            if not any(box.overlaps(b) for b in placed) and ax.bbox.contains(box.x0, box.y0) \
                    and ax.bbox.contains(box.x1, box.y1):
                placed.append(box)
                break
            label.remove()
        else:   # nothing free: keep the default position
            placed.append(ax.annotate(f"{LABELS[v]}\n{ys[v]:.0f}% · ${xs[v]:.2f}", (xs[v], ys[v]),
                                      textcoords="offset points", xytext=(8, 6), fontsize=8.5,
                                      color=ink, zorder=4).get_window_extent(renderer))

    ax.set_xlabel("Cost per 1,000 requests (USD, gpt-4.1-mini)", color=ink2, fontsize=9.5)
    ax.set_ylabel("Task success (% of 30 requests)", color=ink2, fontsize=9.5)
    ax.set_title("Reliability vs cost: direct, workflow, agent and hybrid", color=ink, fontsize=12,
                 loc="left", pad=12)
    ax.grid(color=grid, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(grid)
    ax.tick_params(colors=ink2, labelsize=8.5)
    if len(front) > 1:
        ax.legend(frameon=False, fontsize=8.5, loc="lower right", labelcolor=ink2)
    fig.tight_layout()
    fig.savefig(CHART_FILE, facecolor=surface)
    plt.close(fig)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--summarize", action="store_true", help="rebuild summary.md and the chart only")
    p.add_argument("--resume", action="store_true", help="keep finished runs and do the rest")
    p.add_argument("--only", nargs="*", help="request ids to run, e.g. --only S01 C02")
    p.add_argument("--versions", nargs="*", choices=VERSIONS, default=list(VERSIONS))
    args = p.parse_args(argv)

    if args.summarize:
        print(summarize())
        return

    requests = {r["id"]: r for r in json.loads(REQUESTS_FILE.read_text(encoding="utf-8"))}
    if args.only:
        requests = {k: v for k, v in requests.items() if k in args.only}
    OUT.mkdir(exist_ok=True)

    if RUNS_FILE.exists() and not args.resume:   # never silently overwrite earlier results
        backup = OUT / f"backup_{time.strftime('%Y%m%d_%H%M%S')}"
        backup.mkdir()
        for f in OUT.glob("*.*"):
            shutil.move(str(f), backup / f.name)
        print(f"Earlier results moved to {backup}")
    done = {(r["id"], r["version"]) for r in load_runs()}

    for version in args.versions:
        graph = make_graph(version)
        for rid, req in requests.items():
            if (rid, version) in done:
                continue
            print(f"{version:13} {rid} ...", end=" ", flush=True)
            r = run_one(graph, version, req)
            with RUNS_FILE.open("a", encoding="utf-8") as f:      # saved after every run
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
            route = f" → {r['routed_to']}" if r["routed_to"] else ""
            print(f"{'✔' if r['auto_success'] else '✘'} {r['latency_s']}s {r['total_tokens']:,} tok "
                  f"${r['cost_usd']:.4f}{route}" + (f"  ERROR {r['error']}" if r["error"] else ""))

    all_requests = {r["id"]: r for r in json.loads(REQUESTS_FILE.read_text(encoding="utf-8"))}
    runs = load_runs()
    write_judging(runs, {k: v for k, v in all_requests.items() if any(r["id"] == k for r in runs)})
    print()
    print(summarize())
    print(f"\nChart: {CHART_FILE}\nNext: check {JUDGING_FILE}, correct {SUCCESS_FILE}, "
          f"then run: python eval_hybrid.py --summarize")


if __name__ == "__main__":
    main()
