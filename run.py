from langchain_core.messages import HumanMessage
from langgraph.errors import GraphRecursionError
from langchain_core.messages import AIMessage
from app.graph import build_graph, build_pre


graph = build_graph()
prebuilt = build_pre()

# Diagrams
print(graph.get_graph().draw_mermaid())
print(prebuilt.get_graph().draw_mermaid())

#Stage 4 with update
while True:
    question = input("You: ")
    if question.lower() in ("exit", "quit"):
        break
    
    try:
        out = graph.invoke({"messages": [("user", question)]}, {"recursion_limit": 12})
    except GraphRecursionError:
        out = {"messages": [AIMessage("Sorry, I could not finish this request within my step budget.")]}
    
    print("Analyst:", out["messages"][-1].content)