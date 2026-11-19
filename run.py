import json
import time
import uuid
from pathlib import Path

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from app.graph import build_graph, VERSIONS
from app.state import Context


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


user_id = input("User ID: ").strip() or "u123"
context = Context(user_id=user_id)
config = {"configurable": {"thread_id": str(uuid.uuid4())}}
store = InMemoryStore()
version = "hybrid"

with SqliteSaver.from_conn_string("memory.db") as saver:
    graph = build_graph(version, checkpointer=saver, store=store, complex_arch="agent")
    print(f"Using: {version}. Commands: /arch <{' | '.join(VERSIONS)}>, /new, /forget, quit")

    while True:
        question = input(f"\n[{version}] You: ")
        if question.lower() in ("exit", "quit"):
            break

        if question.startswith("/arch"):
            parts = question.split()
            if len(parts) == 2 and parts[1] in VERSIONS:
                version = parts[1]
                graph = build_graph(version, checkpointer=saver, store=store, complex_arch="agent")
                print(f"Now using: {version}")
            else:
                print(f"Usage: /arch {' | '.join(VERSIONS)}  (current: {version})")
            continue

        if question == "/new":
            config = {"configurable": {"thread_id": str(uuid.uuid4())}}
            print("New thread.")
            continue

        if question == "/forget":
            store.delete(("users", user_id), "profile")
            print("Profile deleted.")
            continue

        # Run until the graph finishes; each pause for approval resumes with Command(resume=...)
        trace = []
        inputs = {"messages": [HumanMessage(question)]}
        while True:
            pending = None
            for chunk in graph.stream(inputs, config, context=context, stream_mode="updates"):
                for node, update in chunk.items():
                    if node == "__interrupt__":
                        pending = update[0].value
                        continue
                    print(f"[{node}]", update)
                    trace.append(f"## {node}\n\n{update}\n")
            if pending is None:
                break
            decision = ask_decision(pending)
            trace.append(f"## human decision\n\n{decision}\n")
            inputs = Command(resume=decision)

        answer = graph.get_state(config).values["messages"][-1].content
        print("\nAssistant:", answer)

        if any(t.startswith("## planner") for t in trace):
            Path("notes").mkdir(exist_ok=True)
            path = Path("notes") / f"plan_trace_{time.strftime('%Y%m%d_%H%M%S')}.md"
            path.write_text(f"# Plan trace\n\nRequest: {question}\n\n" + "\n".join(trace)
                            + f"\n## Final answer\n\n{answer}\n", encoding="utf-8")
            print("Trace saved:", path)
