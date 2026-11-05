"""build_graph(): all the wiring lives here. You write this file."""
from langgraph.graph import StateGraph, START, END
from langgraph.prebuilt import ToolNode, tools_condition
from langchain.agents import create_agent

from app.nodes import *

from app.state import State

from langgraph.checkpoint.memory import InMemorySaver #stage 6

def build_pre():
  return create_agent(model, tools=AGENT_TOOLS, system_prompt=AGENT_PROMPT)
  

def build_graph(checkpointer=None):
    builder = StateGraph(State)
    #Stage 4
    builder.add_node("classify", classify)
    builder.add_node("agent", agent)
    builder.add_node("tools", ToolNode(AGENT_TOOLS))
    builder.add_node("answer_explain", answer_explain)
    builder.add_node("answer_clarify", answer_clarify)
    builder.add_node("answer_out_of_scope", answer_out_of_scope)
    builder.add_edge(START, "classify")
    builder.add_conditional_edges("classify", route_by_intent, {
    "lookup":       "agent",
    "analysis":     "agent",
    "report":       "agent",
    "discovery":    "agent",
    "refine":       "agent",
    "explain":      "answer_explain",
    "clarify":      "answer_clarify",
    "out_of_scope": "answer_out_of_scope",
    })

    builder.add_conditional_edges("agent", tools_condition)   # -> "tools" or END
    builder.add_edge("tools", "agent")               # was: "tools" -> "final_answer"
    for name in ["answer_explain", "answer_clarify", "answer_out_of_scope"]:
        builder.add_edge(name, END)

    return builder.compile(checkpointer=checkpointer or InMemorySaver())
