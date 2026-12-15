"""Stage 12: trace every request to eval/traces.jsonl (and to LangSmith when tracing is on)."""
import json
import time
import uuid
from pathlib import Path

from langchain_core.callbacks import BaseCallbackHandler
from langgraph.errors import GraphRecursionError

PRICE_PER_1M = {"input": 0.40, "output": 1.60}   # check your model's current price
LOG = "eval/traces.jsonl"
RECURSION_LIMIT = 50     # Stage 14: graph steps per run (LangGraph's default is 25)
MAX_COST_USD = 0.05      # Stage 14: stop a run that costs more than this
# (the tool-call limit is in app/guard.py, MAX_TOOL_CALLS, so the agent can still answer)


class BudgetExceeded(Exception):
    pass


class _Usage(BaseCallbackHandler):
    """Sees every model call and every tool that runs in this request, at any depth:
    classifiers, memory, the planner, and calls inside subgraphs."""

    raise_error = True       # Stage 14: an exception here (BudgetExceeded) stops the run

    def __init__(self):
        self.tokens_in = self.tokens_out = self.llm_calls = 0
        self.tool_calls: list[dict] = []

    @property
    def cost(self) -> float:
        return self.tokens_in / 1e6 * PRICE_PER_1M["input"] + self.tokens_out / 1e6 * PRICE_PER_1M["output"]

    def on_llm_end(self, response, **kwargs):
        self.llm_calls += 1
        for gens in response.generations:
            for g in gens:
                u = getattr(getattr(g, "message", None), "usage_metadata", None) or {}
                self.tokens_in += u.get("input_tokens", 0)
                self.tokens_out += u.get("output_tokens", 0)
        if self.cost > MAX_COST_USD:
            raise BudgetExceeded(f"cost limit of ${MAX_COST_USD} per run reached")

    def on_tool_start(self, serialized, input_str, **kwargs):
        name = (serialized or {}).get("name") or kwargs.get("name") or "?"
        self.tool_calls.append({"name": name, "args": input_str})


def run_traced(graph, inputs, config, context, log=LOG, verbose=False):
    """Run one request (or one resume) and append a trace line to `log`.
    The same run_id is used for the LangSmith trace, so a line in the log can be found there."""
    usage = _Usage()
    run_uuid = uuid.uuid4()
    run = {"run_id": str(run_uuid),
           "time": time.strftime("%Y-%m-%d %H:%M:%S"),
           "thread_id": config.get("configurable", {}).get("thread_id"),
           "input": inputs["messages"][-1].content if isinstance(inputs, dict) else "(resume)",
           "nodes": [], "events": []}
    traced_config = {"recursion_limit": RECURSION_LIMIT, **config, "callbacks": [usage], "run_id": run_uuid,
                     "run_name": "agent_request" if isinstance(inputs, dict) else "agent_resume",
                     "metadata": {**config.get("metadata", {}), "trace_run_id": str(run_uuid)}}
    start = time.perf_counter()
    try:
        for ns, mode, chunk in graph.stream(inputs, traced_config, context=context,
                                            stream_mode=["updates", "custom"], subgraphs=True):
            if mode == "custom":              # monitoring events (retrieval, approval, retry, ...)
                run["events"].append(chunk)
                if verbose:
                    print("[monitor]", chunk)
                continue
            if ns:                            # updates inside subgraphs: the parent node reports them
                continue
            for node, update in chunk.items():
                if node == "__interrupt__":   # paused for human approval
                    run["pending_approval"] = update[0].value
                    continue
                run["nodes"].append(node)
                if verbose:
                    print(f"[{node}]")
        run["status"] = "interrupted" if "pending_approval" in run else "ok"
    except (BudgetExceeded, GraphRecursionError) as e:          # Stage 14: a limit stopped the run
        run["status"], run["error"] = "limit", str(e).splitlines()[0][:200]
        run["events"].append({"event": "security", "type": "limit_reached",
                              "limit": "cost" if isinstance(e, BudgetExceeded) else "recursion"})
    except Exception as e:
        run["status"], run["error"] = "error", repr(e)

    run["latency_s"] = round(time.perf_counter() - start, 2)
    run["llm_calls"] = usage.llm_calls
    run["tokens_in"], run["tokens_out"] = usage.tokens_in, usage.tokens_out
    run["tool_calls"] = usage.tool_calls          # tools that actually ran (not ones awaiting approval)
    run["cost_usd"] = round(usage.cost, 5)

    try:
        state = graph.get_state(config).values
    except Exception:
        state = {}
    run["route"] = state.get("complexity")        # the hybrid's routing decision
    run["intent"] = state.get("intent")           # the workflow's intent, if the workflow ran
    run["answer"] = (state["messages"][-1].content
                     if state.get("messages") and run["status"] == "ok" else None)

    Path(log).parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps(run, ensure_ascii=False, default=str) + "\n")
    return run
