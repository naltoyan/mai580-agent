from langchain_core.messages import HumanMessage
from app.graph import build_graph


graph = build_graph()
print(graph.get_graph().draw_mermaid())

#Stage 3 with update
while True:
    question = input("Your question (or 'quit'): ").strip()
    if not question or question.lower() == "quit":
        break

    for update in graph.stream({"messages": [HumanMessage(question)]},
                                stream_mode="updates"):
        print(update)

        