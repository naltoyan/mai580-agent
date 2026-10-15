"""build_graph(): all the wiring lives here. You write this file."""
from langgraph.graph import StateGraph, START, END

from app.nodes import *

from app.state import State



def build_graph():
    # Stage 3
    _classify = "classify"
    _state_node = {"lookup":      "answer_lookup", 
             "analysis":    "answer_analysis",
             "report":      "answer_report", 
             "discovery":   "answer_discovery",
             "explain":      "answer_explain",
             "refine":       "answer_refine",
             "clarify":      "answer_clarify",
             "out_of_scope": "answer_out_of_scope"}
   
    builder = StateGraph(State)

    ## nodes
    builder.add_node(_classify, classify)
    builder.add_node(_state_node["lookup"], answer_lookup)
    builder.add_node(_state_node["analysis"], answer_analysis)
    builder.add_node(_state_node["report"], answer_report)
    builder.add_node(_state_node["discovery"], answer_discovery)
    builder.add_node(_state_node["explain"], answer_explain)
    builder.add_node(_state_node["refine"], answer_refine)
    builder.add_node(_state_node["clarify"], answer_clarify)
    builder.add_node(_state_node["out_of_scope"], answer_out_of_scope)

    ##edges
    builder.add_edge(START, _classify)
    builder.add_conditional_edges(
        _classify,
        route_by_intent,
        _state_node,
    )
    for name in _state_node.values():
        builder.add_edge(name, END)

    return builder.compile()


