"""ONE state class. Add a field when a stage needs it. Never start a new class."""
from typing import Annotated
from typing_extensions import TypedDict
from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class State(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]   # Stage 1
    intent: str        # Stage 3

#stage 7
from dataclasses import dataclass
@dataclass
class Context:
    user_id: str            # set by your app after login, never by the model
