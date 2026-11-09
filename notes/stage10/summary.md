# Direct vs workflow vs agent vs hybrid

30 requests (10 simple, 10 predictable, 10 complex) · gpt-4.1-mini · cost at $0.4/M input, $0.1/M cached input, $1.6/M output · all chat-model calls counted (routers, memory, tools), embeddings excluded

## 1. Headline results (per request)

| Version | Task success | Simple | Predictable | Complex | Tokens | LLM calls | Latency (s) | Cost (USD) | Cost per success (USD) |
|---|---|---|---|---|---|---|---|---|---|
| Direct LLM | **37%** (auto) | 10/10 | 1/10 | 0/10 | 703 | 2.0 | 2.3 | 0.00046 | 0.00126 |
| Workflow only | **77%** (auto) | 10/10 | 9/10 | 4/10 | 1,892 | 3.6 | 3.5 | 0.00097 | 0.00127 |
| Agent only | **80%** (auto) | 10/10 | 5/10 | 9/10 | 4,902 | 3.9 | 3.9 | 0.00168 | 0.00209 |
| Hybrid (complex → planner) | **67%** (auto) | 10/10 | 8/10 | 2/10 | 5,110 | 6.4 | 6.6 | 0.00231 | 0.00347 |
| Hybrid (complex → agent) | **80%** (auto) | 10/10 | 8/10 | 6/10 | 3,807 | 4.6 | 4.1 | 0.00133 | 0.00166 |

## 2. Cost per request by class (USD)

| Version | Simple | Predictable | Complex |
|---|---|---|---|
| Direct LLM | 0.00036 | 0.00041 | 0.00061 |
| Workflow only | 0.00065 | 0.00095 | 0.00132 |
| Agent only | 0.00064 | 0.00138 | 0.00300 |
| Hybrid (complex → planner) | 0.00052 | 0.00102 | 0.00539 |
| Hybrid (complex → agent) | 0.00051 | 0.00102 | 0.00245 |

## 3. Routing accuracy: Hybrid (complex → planner)

| True class ↓ / routed to → | simple | predictable | complex | Correctly routed |
|---|---|---|---|---|
| simple | 10 | 0 | 0 | 10/10 |
| predictable | 2 | 8 | 0 | 8/10 |
| complex | 0 | 4 | 6 | 6/10 |

## 3. Routing accuracy: Hybrid (complex → agent)

| True class ↓ / routed to → | simple | predictable | complex | Correctly routed |
|---|---|---|---|---|
| simple | 10 | 0 | 0 | 10/10 |
| predictable | 2 | 8 | 0 | 8/10 |
| complex | 0 | 4 | 6 | 6/10 |

## 4. Reliability for the cost

- Pareto frontier (nothing else is both at least as reliable and cheaper): Direct LLM, Workflow only, Hybrid (complex → agent).
- Highest task success: Agent only, Hybrid (complex → agent) (80%).
- Cheapest version within 5 points of the best: **Workflow only** (77%, $0.00097 per request, $0.97 per 1,000 requests).
- Lowest cost per successful request: **Direct LLM**.

![Reliability vs cost](reliability_vs_cost.png)

*Rows marked (auto) use the automatic check only; correct success.csv and re-run --summarize before reporting.*
