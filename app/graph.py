"""build_graph(): all the wiring lives here. You write this file."""
from langgraph.graph import StateGraph, START, END
from langgraph.prebuilt import ToolNode, tools_condition
from langchain.agents import create_agent

from app.nodes import *

from app.state import State

from langgraph.checkpoint.memory import InMemorySaver #stage 6

def build_pre():
  return create_agent(model, tools=AGENT_TOOLS, system_prompt=AGENT_PROMPT)


from langgraph.store.memory import InMemoryStore


def build_graph(checkpointer=None, store=None):
    builder = StateGraph(State, context_schema=Context)

    builder.add_node("load_profile", load_profile)
    builder.add_node("classify", classify)
    builder.add_node("agent", agent)
    builder.add_node("tools", ToolNode(AGENT_TOOLS))
    builder.add_node("answer_chitchat", answer_chitchat)
    builder.add_node("answer_explain", answer_explain)
    builder.add_node("answer_clarify", answer_clarify)
    builder.add_node("answer_out_of_scope", answer_out_of_scope)
    builder.add_node("remember", remember) #stage 7
    builder.add_node("retrieve", retrieve) #stage 8
    builder.add_node("grounded_answer", grounded_answer) #stage 8

    builder.add_edge(START, "load_profile")
    builder.add_edge("load_profile", "classify")
    builder.add_conditional_edges("classify", route_by_intent, {
        "chitchat":     "answer_chitchat",
        "policy":       "retrieve", #stage 8
        "lookup":       "agent",
        "analysis":     "agent",
        "report":       "agent",
        "discovery":    "agent",
        "refine":       "agent",
        "explain":      "answer_explain",
        "clarify":      "answer_clarify",
        "out_of_scope": "answer_out_of_scope",
    })

    # agent: tool call -> tools, final answer -> remember
    builder.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: "remember"})
    builder.add_edge("tools", "agent")


    for name in ["answer_chitchat", "answer_explain", "answer_clarify", "answer_out_of_scope"]:
        builder.add_edge(name, "remember")

    builder.add_edge("retrieve", "grounded_answer") #stage 8
    builder.add_edge("grounded_answer", "remember") #stage 8
    builder.add_edge("remember", END)

    return builder.compile(
        checkpointer=checkpointer or InMemorySaver(),
        store=store or InMemoryStore(),
    )