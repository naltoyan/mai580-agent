
import time
import uuid
from pathlib import Path

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.store.memory import InMemoryStore

from app.graph import build_graph, VERSIONS
from app.state import Context

user_id = input("User ID: ").strip() or "u123"
context = Context(user_id=user_id)
config = {"configurable": {"thread_id": str(uuid.uuid4())}}
store = InMemoryStore()
version = "hybrid"

with SqliteSaver.from_conn_string("memory.db") as saver:
    graph = build_graph(version, checkpointer=saver, store=store)
    print(f"Using: {version}. Commands: /arch <{' | '.join(VERSIONS)}>, /new, /forget, quit")

    while True:
        question = input(f"\n[{version}] You: ")
        if question.lower() in ("exit", "quit"):
            break

        if question.startswith("/arch"):
            parts = question.split()
            if len(parts) == 2 and parts[1] in VERSIONS:
                version = parts[1]
                graph = build_graph(version, checkpointer=saver, store=store)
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

        trace = []
        for chunk in graph.stream({"messages": [HumanMessage(question)]}, config,
                                  context=context, stream_mode="updates"):
            for node, update in chunk.items():
                print(f"[{node}]", update)
                trace.append(f"## {node}\n\n{update}\n")

        answer = graph.get_state(config).values["messages"][-1].content
        print("\nAssistant:", answer)

        if any(t.startswith("## planner") for t in trace):
            Path("notes").mkdir(exist_ok=True)
            path = Path("notes") / f"plan_trace_{time.strftime('%Y%m%d_%H%M%S')}.md"
            path.write_text(f"# Plan trace\n\nRequest: {question}\n\n" + "\n".join(trace)
                            + f"\n## Final answer\n\n{answer}\n", encoding="utf-8")
            print("Trace saved:", path)