from langchain_core.messages import HumanMessage
from app.graph import build_graph
from langchain_core.callbacks import get_usage_metadata_callback #stage 2 (for usage_metadata)

graph = build_graph()

#stage 1
""" while True:
    question = input("you> ").strip()
    if question in {"exit", "quit"}:
        print(graph.get_graph().draw_mermaid())
        break
    result = graph.invoke({"messages": [HumanMessage(question)]})
    print("agent>", result["messages"][-1].content)
    #print(graph.get_graph().draw_mermaid()) """


#stage 2
#for update in graph.stream({"messages": [HumanMessage("Can I take 21 credits?")]},
 #                          stream_mode="updates"):
 #   print(update)          # {"analyze": {...}} then {"generate": {...}} ...


#Stage 2 with usage_metadata
while True:
    question = input("Your question (or 'quit'): ").strip()
    if not question or question.lower() == "quit":
        break

    with get_usage_metadata_callback() as cb:
        for update in graph.stream({"messages": [HumanMessage(question)]},
                                   stream_mode="updates"):
            print(update)

    print(cb.usage_metadata)