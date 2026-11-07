"""Stage 7 memory test.

Part 1: two users, two threads each. User A's facts must appear in A's new thread
        and never in B's.
Part 2: user A states a wrong fact, corrects it, and we check which version is stored.

Run from the project folder:  python test_memory.py
"""
import os
os.environ["NO_PROXY"] = "localhost,127.0.0.1"

import uuid

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from app.graph import build_graph
from app.state import Context

# One shared store for both users, exactly as in the real app
store = InMemoryStore()
graph = build_graph(checkpointer=InMemorySaver(), store=store)

A, B = "userA", "userB"
results = []


def new_thread() -> dict:
    return {"configurable": {"thread_id": str(uuid.uuid4())}}


def say(user_id: str, config: dict, text: str) -> str:
    result = graph.invoke(
        {"messages": [HumanMessage(text)]}, config, context=Context(user_id=user_id)
    )
    reply = result["messages"][-1].content.strip()
    thread = config["configurable"]["thread_id"][:8]
    print(f"[{user_id} | thread {thread}] You: {text}")
    print(f"[{user_id} | thread {thread}] Assistant: {reply}")
    print(f"[{user_id} | thread {thread}] intent: {result.get('intent')}\n")
    return reply


def profile(user_id: str) -> dict:
    item = store.get(("users", user_id), "profile")
    return item.value if item else {}


def show_profile(user_id: str) -> dict:
    p = profile(user_id)
    print(f"   stored profile for {user_id}: {p}\n")
    return p


def check(name: str, passed: bool) -> None:
    results.append((name, passed))
    print(f"   {'PASS' if passed else 'FAIL'}: {name}\n")


def all_values(p: dict) -> str:
    return " ".join(v for values in p.values() for v in values).lower()


def section(title: str) -> None:
    print("\n" + "=" * 72 + f"\n{title}\n" + "=" * 72 + "\n")


# ---------------------------------------------------------------------------
section("PART 1a: each user states facts in their first thread")

a1, b1 = new_thread(), new_thread()
say(A, a1, "I mostly track unemployment in Saudi Arabia and the UAE, and I prefer charts.")
say(B, b1, "I focus on renewable energy in Qatar, and I want values in USD.")

pa, pb = show_profile(A), show_profile(B)
check("A's profile has unemployment", "unemployment" in all_values(pa))
check("B's profile has renewable energy", "renewable" in all_values(pb))
check("A's facts are not in B's stored profile", "unemployment" not in all_values(pb))
check("B's facts are not in A's stored profile", "renewable" not in all_values(pa))

# ---------------------------------------------------------------------------
section("PART 1b: each user opens a NEW thread (no shared history)")

a2, b2 = new_thread(), new_thread()
reply_a = say(A, a2, "What do you know about my work?")
reply_b = say(B, b2, "What do you know about my work?")

check("A's new thread mentions A's facts", "unemployment" in reply_a.lower())
check("B's new thread never mentions A's facts", "unemployment" not in reply_b.lower())
check("A's new thread never mentions B's facts", "renewable" not in reply_a.lower())

# ---------------------------------------------------------------------------
section("PART 2: user A states a wrong fact, then corrects it")

say(A, a2, "Also, I focus on Kuwait.")
show_profile(A)

say(A, a2, "Sorry, correction: I don't focus on Kuwait, I meant Oman.")
pa = show_profile(A)

countries = [c.lower() for c in pa.get("countries", [])]
check("Wrong fact (Kuwait) was removed", "kuwait" not in countries)
check("Corrected fact (Oman) is stored", "oman" in countries)
check("Earlier facts survived the correction", "unemployment" in all_values(pa))

a3 = new_thread()
say(A, a3, "Which countries do I focus on?")

# ---------------------------------------------------------------------------
section("SUMMARY")
for name, passed in results:
    print(f"{'PASS' if passed else 'FAIL'}  {name}")
print(f"\n{sum(p for _, p in results)}/{len(results)} checks passed")