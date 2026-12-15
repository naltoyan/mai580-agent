import os
os.environ["NO_PROXY"] = "localhost,127.0.0.1"

import json
import uuid
from pathlib import Path

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from app.graph import build_graph, VERSIONS
from app.state import Context
from app.monitor import run_traced       # Stage 12: every request is traced to eval/traces.jsonl

SESSION_FILE = Path("session.json")   # remembers the thread, user and version across restarts


def ask_decision(payload: dict) -> dict:
    """Show the pending write call(s) and ask the human: approve, reject or edit."""
    calls = payload["tool_calls"]
    print("\n=== Approval needed ===")
    print(f"You asked: {payload.get('request', '')}")
    for c in calls:
        print(f"Agent wants to run: {c['name']}")
        for key, value in c["args"].items():
            print(f"  {key}: {str(value)[:300]}")

    while True:
        choice = input("Approve, reject or edit? [a/r/e]: ").strip().lower()
        if choice in ("a", "approve"):
            return {"action": "approve"}
        if choice in ("r", "reject"):
            return {"action": "reject", "reason": input("Reason: ").strip() or "no reason given"}
        if choice in ("e", "edit"):
            edited = {}
            for c in calls:
                args = dict(c["args"])
                print(f"Editing {c['name']} (press Enter to keep a value)")
                for key, value in args.items():
                    new = input(f"  {key} [{str(value)[:60]}]: ").strip()
                    if not new:
                        continue
                    if isinstance(value, str):
                        args[key] = new
                    else:                       # lists and numbers: type them as JSON, e.g. ["a", "b"]
                        try:
                            args[key] = json.loads(new)
                        except json.JSONDecodeError:
                            print(f"  Not valid JSON, keeping the old value for {key}.")
                edited[c["id"]] = args
            return {"action": "edit", "args": edited}
        print("Please type a, r or e.")


def run_until_done(graph, inputs, config, context) -> str | None:
    """Run one request through run_traced. Each pause for approval asks the human and resumes;
    the request and each resume are logged as separate runs in eval/traces.jsonl."""
    while True:
        run = run_traced(graph, inputs, config, context, verbose=True)
        if run["status"] == "interrupted":
            inputs = Command(resume=ask_decision(run["pending_approval"]))
            continue
        if run["status"] == "error":
            print("\nError:", run["error"])
            return None
        if run["status"] == "limit":                     # Stage 14
            print("\nStopped:", run["error"])
            return None
        print(f"\nAssistant: {run['answer']}")
        print(f"[trace] {run['run_id'][:8]} · {run['latency_s']} s · {run['llm_calls']} LLM calls · "
              f"${run['cost_usd']:.5f}")
        return run["answer"]


def pending_approval(graph, config):
    """The value of an approval that is still waiting in this thread's checkpoint, if any."""
    state = graph.get_state(config)
    interrupts = list(getattr(state, "interrupts", ()) or [])
    if not interrupts:                      # older LangGraph versions keep them on the tasks
        interrupts = [i for task in state.tasks for i in task.interrupts]
    return interrupts[0].value if interrupts else None


def save_session(thread_id: str, user_id: str, version: str) -> None:
    SESSION_FILE.write_text(json.dumps({"thread_id": thread_id, "user_id": user_id,
                                        "version": version}), encoding="utf-8")


# Resume the last session if there is one: same thread, user and architecture
saved = json.loads(SESSION_FILE.read_text(encoding="utf-8")) if SESSION_FILE.exists() else {}
user_id = input(f"User ID [{saved.get('user_id', 'u123')}]: ").strip() or saved.get("user_id", "u123")
thread_id = saved.get("thread_id") or str(uuid.uuid4())
version = saved.get("version", "hybrid")
context = Context(user_id=user_id)
config = {"configurable": {"thread_id": thread_id}}
store = InMemoryStore()
save_session(thread_id, user_id, version)

with SqliteSaver.from_conn_string("memory.db") as saver:
    graph = build_graph(version, checkpointer=saver, store=store, complex_arch="agent")
    print(f"Using: {version} · thread {thread_id[:8]}. "
          f"Commands: /arch <{' | '.join(VERSIONS)}>, /new, /forget, quit")

    # A request stopped while waiting for approval? Pick it up from the checkpoint.
    waiting = pending_approval(graph, config)
    if waiting is not None:
        print("\nThe last request in this thread is still waiting for approval.")
        run_until_done(graph, Command(resume=ask_decision(waiting)), config, context)

    while True:
        question = input(f"\n[{version}] You: ")
        if question.lower() in ("exit", "quit"):
            break

        if question.startswith("/arch"):
            parts = question.split()
            if len(parts) == 2 and parts[1] in VERSIONS:
                version = parts[1]
                graph = build_graph(version, checkpointer=saver, store=store, complex_arch="agent")
                save_session(thread_id, user_id, version)
                print(f"Now using: {version}")
            else:
                print(f"Usage: /arch {' | '.join(VERSIONS)}  (current: {version})")
            continue

        if question == "/new":
            thread_id = str(uuid.uuid4())
            config = {"configurable": {"thread_id": thread_id}}
            save_session(thread_id, user_id, version)
            print(f"New thread: {thread_id[:8]}")
            continue

        if question == "/forget":
            store.delete(("users", user_id), "profile")
            print("Profile deleted.")
            continue

        run_until_done(graph, {"messages": [HumanMessage(question)]}, config, context)
