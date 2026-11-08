# Plain ReAct loop vs plan-and-execute

8 requests · same agent and tools in both versions · tokens = chat-model calls only

## Per request

| Request | Version | Parts answered | Complete | Tool calls | LLM calls | Tokens | Latency (s) |
|---|---|---|---|---|---|---|---|
| R1 | plain | 4/4 | yes | 7 | 6 | 12,706 | 7.2 |
| R1 | planner | 3/4 | no | 8 | 14 | 17,761 | 17.8 |
| R2 | plain | 3/4 (1?) | no | 6 | 5 | 12,459 | 5.0 |
| R2 | planner | 2/4 (1?) | no | 9 | 14 | 20,568 | 20.4 |
| R3 | plain | 3/4 | no | 5 | 5 | 11,023 | 5.5 |
| R3 | planner | 2/4 | no | 12 | 10 | 14,939 | 15.2 |
| R4 | plain | 4/4 | yes | 6 | 6 | 12,674 | 6.4 |
| R4 | planner | 3/4 | no | 11 | 16 | 19,952 | 19.1 |
| R5 | plain | 3/4 | no | 6 | 4 | 6,011 | 4.1 |
| R5 | planner | 2/4 | no | 4 | 9 | 7,885 | 9.9 |
| R6 | plain | 3/3 | yes | 1 | 2 | 2,219 | 2.4 |
| R6 | planner | 3/3 | yes | 3 | 10 | 8,357 | 11.3 |
| R7 | plain | 3/3 | yes | 3 | 3 | 3,520 | 3.3 |
| R7 | planner | 2/3 | no | 4 | 9 | 7,244 | 8.7 |
| R8 | plain | 3/3 | yes | 4 | 4 | 5,095 | 3.4 |
| R8 | planner | 3/3 | yes | 6 | 13 | 10,364 | 11.4 |

## Totals

| Version | Complete requests | Parts answered | Tool calls / request | LLM calls / request | Tokens / request | Latency / request (s) |
|---|---|---|---|---|---|---|
| plain | 5/8 | 26/29 | 4.8 | 4.4 | 8,213 | 4.7 |
| planner | 2/8 | 20/29 | 7.1 | 11.9 | 13,384 | 14.2 |

## Where planning was worse than the plain loop

- **R1**: answered fewer parts (3 vs 4) while using 1.4x the tokens.
- **R2**: answered fewer parts (2 vs 3) while using 1.7x the tokens.
- **R3**: answered fewer parts (2 vs 3) while using 1.4x the tokens.
- **R4**: answered fewer parts (3 vs 4) while using 1.6x the tokens.
- **R5**: answered fewer parts (2 vs 3) while using 1.3x the tokens.
- **R7**: answered fewer parts (2 vs 3) while using 2.1x the tokens.
- **R6**: same parts answered (3) but 3.8x the tokens and 4.7x the latency.
- **R8**: same parts answered (3) but 2.0x the tokens and 3.4x the latency.

Strongest case: **R1**.

*2 part(s) still need a manual judgement in completion.csv (shown as ?).*
