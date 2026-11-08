"""build_graph(): all the wiring lives here. You write this file."""
from langchain.agents import create_agent
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import StateGraph, START, END
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.store.memory import InMemoryStore

from app.nodes import *
from app.planning import planner, make_executor, replanner, should_continue
from app.state import State, Context


def build_pre():
    return create_agent(model, tools=AGENT_TOOLS, system_prompt=AGENT_PROMPT)


def build_react_graph():
    """Stage 5 agent compiled on its own: agent <-> tools, no checkpointer, no store, no memory.
    The executor runs each plan step through this graph."""
    g = StateGraph(State)
    g.add_node("agent", agent)
    g.add_node("tools", ToolNode(AGENT_TOOLS))
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", tools_condition)   # tool call -> tools, final answer -> END
    g.add_edge("tools", "agent")
    return g.compile()                                   # no checkpointer


def build_graph(checkpointer=None, store=None):
    builder = StateGraph(State, context_schema=Context)

    # Stage 7: memory
    builder.add_node("load_profile", load_profile)
    builder.add_node("remember", remember)

    # Stage 3: routing
    builder.add_node("classify", classify)

    # Stage 4-5: tool-using agent
    builder.add_node("agent", agent)
    builder.add_node("tools", ToolNode(AGENT_TOOLS))

    # Direct answers
    builder.add_node("answer_chitchat", answer_chitchat)
    builder.add_node("answer_explain", answer_explain)
    builder.add_node("answer_clarify", answer_clarify)
    builder.add_node("answer_out_of_scope", answer_out_of_scope)

    # Stage 8: policy RAG
    builder.add_node("retrieve", retrieve)
    builder.add_node("grounded_answer", grounded_answer)

    # Stage 9: plan and execute
    builder.add_node("planner", planner)
    builder.add_node("executor", make_executor(build_react_graph()))
    builder.add_node("replanner", replanner)

    builder.add_edge(START, "load_profile")
    builder.add_edge("load_profile", "classify")
    builder.add_conditional_edges("classify", route_by_intent, {
        "chitchat":     "answer_chitchat",
        "policy":       "retrieve",
        "report":       "planner",        # planning intent -> plan-and-execute sub-flow
        "lookup":       "agent",
        "analysis":     "agent",
        "discovery":    "agent",
        "refine":       "agent",
        "explain":      "answer_explain",
        "clarify":      "answer_clarify",
        "out_of_scope": "answer_out_of_scope",
    })

    # Agent loop
    builder.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: "remember"})
    builder.add_edge("tools", "agent")

    # Policy branch
    builder.add_edge("retrieve", "grounded_answer")
    builder.add_edge("grounded_answer", "remember")

    # Plan-and-execute: planner -> executor -> replanner -> (executor again | remember)
    builder.add_edge("planner", "executor")
    builder.add_edge("executor", "replanner")
    builder.add_conditional_edges("replanner", should_continue,
                                  {"executor": "executor", "__end__": "remember"})

    for name in ["answer_chitchat", "answer_explain", "answer_clarify", "answer_out_of_scope"]:
        builder.add_edge(name, "remember")
    builder.add_edge("remember", END)

    return builder.compile(
        checkpointer=checkpointer or InMemorySaver(),
        store=store or InMemoryStore(),
    )