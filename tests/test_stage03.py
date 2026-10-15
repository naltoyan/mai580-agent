
from langchain_core.messages import HumanMessage
from app.graph import build_graph

import pytest

@pytest.mark.parametrize("text,intent", [
    ("KSA population in 2020?", "lookup"),
    ("What datasets cover water consumption?", "discovery"),
])
def test_router(text, intent):
    out = build_graph().invoke({"messages": [HumanMessage(text)]})
    assert out["intent"] == intent