1. Why does the node return {"messages": [reply]} and not the full message list?
The node returns a state update, not the new state. The graph machinery merges that update into the existing state using a reducer defined on the messages key

2. What would happen if messages had no reducer?
If messages had no reducer, the default behavior is to overwrite the key, so then returning the full list would be required to avoid losing history.

3. Which of your five questions did the model get wrong, and why could it not know the answer?
All followup questions.
Because the reducer only merges within a single invoke call. It has nothing to merge across calls, since each invoke starts with a fresh, empty state.