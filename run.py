from langchain_core.messages import HumanMessage
from langgraph.errors import GraphRecursionError
from langchain_core.messages import AIMessage
from app.graph import build_graph, build_pre
import uuid #stage 6
from langgraph.checkpoint.sqlite import SqliteSaver
from pathlib import Path


#stage 6
thread_id = str(uuid.uuid4())
DB_PATH = "memory.db"
THREAD_FILE = Path("current_thread.txt")
THREAD_FILE.write_text(thread_id)
config = {"configurable": {"thread_id": thread_id}} 


with SqliteSaver.from_conn_string("memory.db") as saver:
    graph = build_graph(checkpointer=saver)
    THREAD_FILE.read_text().strip()

    #Stage 4 with update
    while True:
        question = input("You: ")
        if question.lower() in ("exit", "quit"):
            break

        if question == "/new":
            thread_id = str(uuid.uuid4())
            THREAD_FILE.write_text(thread_id)
            print(f"New thread: {thread_id}")
            continue

        #thread_id = str(uuid.uuid4())
        #config = {"configurable": {"thread_id": thread_id}} 
        
        result = graph.invoke({"messages": [HumanMessage(question)]}, config) #stage 6
        print("Assistant:", result["messages"][-1].content)


        # Print the state automatically after the third turn in a thread
        turns = sum(isinstance(m, HumanMessage) for m in result["messages"])
        if turns == 3:
            print("\n--- State ---")
            print("Values:", graph.get_state(config).values)
            # get_state_history returns an iterator, so convert it to a list to count it
            print("History length:", len(list(graph.get_state_history(config))))
            print("-------------\n")
