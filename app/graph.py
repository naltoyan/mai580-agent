"""build_graph(): all the wiring lives here. You write this file."""
from langgraph.graph import StateGraph, START, END

from app.nodes import call_model, analyze, generate, review
from app.state import State


def build_graph():
    # Stage 2: START -> analyze -> generate -> review -> END, then compile.
    _analyze = "analyze"
    _generate = "generate"
    _review = "review"
    builder = StateGraph(State)
    builder.add_node(_analyze, analyze)
    builder.add_node(_generate, generate) 
    builder.add_node(_review, review) 
    builder.add_edge(START, _analyze)
    builder.add_edge(_analyze, _generate)
    builder.add_edge(_generate, _review)
    builder.add_edge(_review, END)
    return builder.compile()
