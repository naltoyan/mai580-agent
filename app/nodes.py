"""Node functions. Each node returns an update (a dict), not the whole state."""
from app.llm import model
from app.state import State
from langchain_core.messages import AIMessage, SystemMessage # stage 2


def call_model(state: State) -> dict:
    reply = model.invoke(state["messages"])
    return {"messages": [reply]}

#########
# stage 2
#########

# Asks the model to restate the request in one sentence and list the facts it needs. 
# Saves the result in analysis.
# It has no reducer, so each new value replaces the old one.
def analyze(state: State) -> dict:
    prompt = SystemMessage(
        "Restate the student's request in one sentence and list the facts needed to answer it."
    )
    return {"analysis": model.invoke([prompt] + state["messages"]).content}


# Writes a first answer, using analysis in its system prompt. 
# Saves it in draft. 
# It has no reducer, so each new value replaces the old one.
def generate(state: State) -> dict:
    prompt = SystemMessage(f"You are an academic advisor. Request analysis:\n{state['analysis']}")
    return {"draft": model.invoke([prompt] + state["messages"]).content}

# Rewrites draft to be correct, polite, and under 120 words. 
# Adds the final text to messages as an AIMessage.
def review(state: State) -> dict:
    prompt = SystemMessage(
        "Rewrite the draft so it is correct, polite, and under 120 words. "
        "If it states a fact you cannot verify, say so explicitly.\n\nDRAFT:\n" + state["draft"]
    )
    final = model.invoke([prompt]).content
    return {"messages": [AIMessage(final)]}

# A system message gives instructions to the model. 
# An AI message is a model reply.
