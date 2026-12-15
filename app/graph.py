"""All the wiring lives here.

Stage 11: the agent asks a human before running any tool in WRITE_TOOLS.
Stage 10: every earlier stage is a builder function that returns a compiled subgraph sharing State.
build_graph(version) assembles one of four systems from them:

    direct    load_profile -> direct LLM answer                    -> remember
    workflow  load_profile -> fixed workflow (router, RAG, data)   -> remember
    agent     load_profile -> ReAct agent (agent <-> tools)        -> remember
    hybrid    load_profile -> classify_complexity -> direct | workflow | planner -> remember
"""
from typing import Annotated

from langchain.agents import create_agent
from langchain_core.messages import AnyMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from langgraph.store.memory import InMemoryStore
from typing_extensions import TypedDict

from app.nodes import *
from app.planning import planner, make_executor, replanner, should_continue
from app.state import State, Context
from app.guard import (input_guard, route_after_input_guard, tool_authorization,
                       route_after_authorization, mark_untrusted, output_guard)   # Stage 14
from app.reflection import validate, route_after_validate, add_critique, abstain   # Stage 15
from app.config import load as load_config                                         # Stage 16

VERSIONS = ("direct", "workflow", "agent", "hybrid")


class Answer(TypedDict, total=False):
    """What a subgraph hands back to its parent: the reply (and the intent, for tracing).
    Not a second state, just a narrower view of State. It stops internal fields such as
    past_steps (an appending list) from being added to the parent's copy a second time."""
    messages: Annotated[list[AnyMessage], add_messages]
    intent: str


# ---------------------------------------------------------------------------
# Builders: one per stage, each returns a compiled subgraph (no checkpointer:
# a subgraph used as a node shares its parent's checkpointer)
# ---------------------------------------------------------------------------

def build_direct_graph():
    """Stage 2: a single LLM call, no tools."""
    g = StateGraph(State, output_schema=Answer)
    g.add_node("direct_answer", direct_answer)
    g.add_edge(START, "direct_answer")
    g.add_edge("direct_answer", END)
    return g.compile()


def build_rag_graph():
    """Stage 8: retrieve policy passages, then answer only from them."""
    g = StateGraph(State, output_schema=Answer)
    g.add_node("retrieve", retrieve)
    g.add_node("grounded_answer", grounded_answer)
    g.add_edge(START, "retrieve")
    g.add_edge("retrieve", "grounded_answer")
    g.add_edge("grounded_answer", END)
    return g.compile()


def build_workflow_graph():
    """Stage 3 router + Stage 8 RAG + a fixed data pipeline. Every path is fixed in code."""
    g = StateGraph(State, output_schema=Answer)
    g.add_node("classify", classify)
    g.add_node("answer_chitchat", answer_chitchat)
    g.add_node("answer_explain", answer_explain)
    g.add_node("answer_clarify", answer_clarify)
    g.add_node("answer_out_of_scope", answer_out_of_scope)
    g.add_node("rag", build_rag_graph())          # a compiled subgraph inside a subgraph
    g.add_node("data_pipeline", data_pipeline)

    g.add_edge(START, "classify")
    g.add_conditional_edges("classify", route_by_intent, {
        "chitchat":     "answer_chitchat",
        "policy":       "rag",
        "explain":      "answer_explain",
        "clarify":      "answer_clarify",
        "out_of_scope": "answer_out_of_scope",
        "lookup":       "data_pipeline",
        "analysis":     "data_pipeline",
        "discovery":    "data_pipeline",
        "refine":       "data_pipeline",
        "report":       "data_pipeline",
    })
    for name in ["answer_chitchat", "answer_explain", "answer_clarify",
                 "answer_out_of_scope", "rag", "data_pipeline"]:
        g.add_edge(name, END)
    return g.compile()


def build_agent_graph():
    """Stages 4-6 + 11: the ReAct loop, with a human approval step before any write tool."""
    g = StateGraph(State, output_schema=Answer)
    g.add_node("agent", agent)
    g.add_node("authorize", tool_authorization)              # Stage 14: role, arguments, budget
    g.add_node("tools", ToolNode(AGENT_TOOLS))
    g.add_node("mark_untrusted", mark_untrusted)             # Stage 14: tool results are data
    # approval returns Command(goto=...), so its edges are declared here for the diagram
    g.add_node("approval", approval, destinations=("tools", "agent"))
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", route_after_agent,      # every tool call is checked first
                            {"tools": "authorize", "approval": "authorize", END: END})
    g.add_conditional_edges("authorize", route_after_authorization,
                            {"agent": "agent", "approval": "approval", "tools": "tools"})
    g.add_edge("tools", "mark_untrusted")
    g.add_edge("mark_untrusted", "agent")
    return g.compile()


def build_planner_graph(agent_graph=None):
    """Stage 9: plan -> execute each step with the agent -> replan, until done."""
    agent_graph = agent_graph or build_agent_graph()
    g = StateGraph(State, output_schema=Answer)
    g.add_node("planner", planner)
    g.add_node("executor", make_executor(agent_graph))
    g.add_node("replanner", replanner)
    g.add_edge(START, "planner")
    g.add_edge("planner", "executor")
    g.add_edge("executor", "replanner")
    g.add_conditional_edges("replanner", should_continue, {"executor": "executor", "__end__": END})
    return g.compile()


# Older names, kept so earlier scripts (eval_planning.py, Stage 9 code) still work
build_react_graph = build_agent_graph


def build_pre():
    return create_agent(model, tools=AGENT_TOOLS, system_prompt=load_config()["agent_prompt"])


# ---------------------------------------------------------------------------
# Systems: Stage 7 memory around a core, plus a checkpointer
# ---------------------------------------------------------------------------

def _compile(builder, checkpointer, store):
    return builder.compile(checkpointer=checkpointer or InMemorySaver(),
                           store=store or InMemoryStore())


def add_reflection(b, core_name: str) -> None:
    """Stage 15: core's final answer -> validate -> output_guard, or back to core with a critique,
    or abstain. Used for the agent (and planner), the parts that can fix an answer with tools."""
    b.add_node("validate", validate)
    b.add_node("add_critique", add_critique)
    b.add_node("abstain", abstain)
    b.add_edge(core_name, "validate")
    b.add_conditional_edges("validate", route_after_validate, {
        "respond": "output_guard", "add_critique": "add_critique", "abstain": "abstain"})
    b.add_edge("add_critique", core_name)
    b.add_edge("abstain", "output_guard")


def build_single(name: str, core, checkpointer=None, store=None):
    """input_guard -> load_profile -> core subgraph [-> validate] -> output_guard -> remember."""
    b = StateGraph(State, context_schema=Context)
    b.add_node("input_guard", input_guard)
    b.add_node("load_profile", load_profile)
    b.add_node(name, core)
    b.add_node("output_guard", output_guard)
    b.add_node("remember", remember)
    b.add_edge(START, "input_guard")
    b.add_conditional_edges("input_guard", route_after_input_guard, {"blocked": END, "ok": "load_profile"})
    b.add_edge("load_profile", name)
    if name == "agent":                     # Stage 15: only the agent can use tools to fix an answer
        add_reflection(b, name)
    else:
        b.add_edge(name, "output_guard")
    b.add_edge("output_guard", "remember")
    b.add_edge("remember", END)
    return _compile(b, checkpointer, store)


def build_hybrid_graph(checkpointer=None, store=None, complex_arch="planner"):
    """Route each request to the cheapest architecture that can solve it.
    complex_arch: "planner" (Stage 9) or "agent" (Stages 4-6) for complex requests."""
    complex_graph = build_planner_graph() if complex_arch == "planner" else build_agent_graph()

    b = StateGraph(State, context_schema=Context)
    b.add_node("input_guard", input_guard)                  # Stage 14
    b.add_node("load_profile", load_profile)
    b.add_node("classify_complexity", classify_complexity)
    b.add_node("direct_answer", direct_answer)
    b.add_node("workflow", build_workflow_graph())   # compiled graph used as a node
    b.add_node(complex_arch, complex_graph)
    b.add_node("output_guard", output_guard)                # Stage 14
    b.add_node("remember", remember)

    b.add_edge(START, "input_guard")
    b.add_conditional_edges("input_guard", route_after_input_guard,
                            {"blocked": END, "ok": "load_profile"})   # blocked: refusal, nothing remembered
    b.add_edge("load_profile", "classify_complexity")
    b.add_conditional_edges("classify_complexity", route_by_complexity, {
        "simple":      "direct_answer",
        "predictable": "workflow",
        "complex":     complex_arch,
    })
    for name in ["direct_answer", "workflow"]:
        b.add_edge(name, "output_guard")
    add_reflection(b, complex_arch)                     # Stage 15: agent -> validate -> output_guard
    b.add_edge("output_guard", "remember")
    b.add_edge("remember", END)
    return _compile(b, checkpointer, store)


def build_graph(version: str = "hybrid", checkpointer=None, store=None, complex_arch="planner",
                config: str | dict | None = None):
    """Build one of the four systems: direct, workflow, agent, hybrid.
    config (Stage 16): a config version ("v002", "candidate") or dict; None = config/current.txt."""
    agent_config = load_config(config)
    if version == "hybrid":
        graph = build_hybrid_graph(checkpointer, store, complex_arch)
    else:
        cores = {"direct": build_direct_graph, "workflow": build_workflow_graph, "agent": build_agent_graph}
        if version not in cores:
            raise ValueError(f"version must be one of {VERSIONS}, got {version!r}")
        graph = build_single(version, cores[version](), checkpointer, store)
    # Every node, subgraph and tool of this graph reads this config with app.config.cfg()
    return graph.with_config({"configurable": {"agent_config": agent_config}})
