from pydantic import BaseModel, Field
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from app.llm import model


class Plan(BaseModel):
    steps: list[str] = Field(description="Ordered, concrete steps. Each step is one sub-task.")


class Decision(BaseModel):
    done: bool
    final_answer: str | None = None
    remaining_steps: list[str] = []


planner_llm = model.with_structured_output(Plan)
replanner_llm = model.with_structured_output(Decision)


def planner(state):
    plan = planner_llm.invoke([SystemMessage("Break the request into at most 6 steps.")]
                              + state["messages"])
    return {"plan": plan.steps}


def make_executor(react_graph):
    def executor(state):
        step = state["plan"][0]
        out = react_graph.invoke({"messages": [HumanMessage(step)]})
        return {"past_steps": [(step, out["messages"][-1].content)]}
    return executor


def replanner(state):
    d = replanner_llm.invoke([SystemMessage(
        f"Original request: {state['messages'][-1].content}\n"
        f"Plan: {state['plan']}\nCompleted: {state['past_steps']}\n"
        "If the request is fully answered, set done=true and write final_answer. "
        "Otherwise list ONLY the remaining steps.")])
    if d.done:
        return {"plan": [], "messages": [AIMessage(d.final_answer)]}
    return {"plan": d.remaining_steps}


def should_continue(state) -> str:
    return "executor" if state["plan"] else "__end__"