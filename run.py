import os
os.environ["NO_PROXY"] = "localhost,127.0.0.1"

import uuid
from pathlib import Path

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.store.memory import InMemoryStore

from app.graph import build_graph
from app.state import Context

THREAD_FILE = Path("current_thread.txt")

user_id = input("User ID: ").strip() or "s123"
context = Context(user_id=user_id)

thread_id = str(uuid.uuid4())
THREAD_FILE.write_text(thread_id)
config = {"configurable": {"thread_id": thread_id}}

store = InMemoryStore()

with SqliteSaver.from_conn_string("memory.db") as saver:
    graph = build_graph(checkpointer=saver, store=store)

    while True:
        question = input("You: ")
        if question.lower() in ("exit", "quit"):
            break

        if question == "/new":
            thread_id = str(uuid.uuid4())
            THREAD_FILE.write_text(thread_id)
            config = {"configurable": {"thread_id": thread_id}}
            print(f"New thread: {thread_id}")
            continue

        if question == "/forget":
            store.delete(("users", user_id), "profile")
            print(f"Profile for {user_id} deleted.")
            continue

        result = graph.invoke({"messages": [HumanMessage(question)]}, config, context=context)
        print("Assistant:", result["messages"][-1].content)
        #print("[intent]", result.get("intent"))
        #print("[profile]", store.get(("users", user_id), "profile"))

        # turns = sum(isinstance(m, HumanMessage) for m in result["messages"])
        # if turns == 3:
        #     print("\n--- State ---")
        #     print("Values:", graph.get_state(config).values)
        #     print("History length:", len(list(graph.get_state_history(config))))
        #     print("-------------\n")