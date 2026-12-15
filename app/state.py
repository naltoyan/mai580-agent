"""ONE state class. Add a field when a stage needs it. Never start a new class."""
from dataclasses import dataclass
from typing import Annotated
from typing_extensions import TypedDict
from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
import operator
from langchain_core.messages import AnyMessage, HumanMessage      # add HumanMessage


class State(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]   # Stage 1
    intent: str        # Stage 3
    profile: dict      # Stage 7: loaded by load_profile, shown in the agent's prompt
    retrieved_docs: list[dict]   # Stage 8: policy sections from retrieve
    plan: list[str]                                     # Stage 9
    past_steps: Annotated[list[tuple[str, str]], operator.add]   # Stage 9
    complexity: str    # stage 10
    safety_status: str          # Stage 14: ok | blocked | tool_denied
    evaluation_score: float     # Stage 15: 1.0 = answer supported by the evidence
    critique: list[str]         # Stage 15: the unsupported claims
    retry_count: int            # Stage 15: reset to 0 at the start of each request


# Stage 7
@dataclass
class Context:
    user_id: str            # set by your app after login, never by the model
    role: str = "analyst"       # Stage 14: "viewer" may not use write tools


# Stage 15: a critique is sent to the agent as a HumanMessage with this name. It is not the user.
CRITIQUE = "critique"

def is_user_message(m) -> bool:
    return isinstance(m, HumanMessage) and m.name != CRITIQUE