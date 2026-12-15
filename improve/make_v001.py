"""Stage 16, run ONCE, before editing nodes.py: write config/v001.json from the values in your code now.

    python improve/make_v001.py

It copies AGENT_PROMPT, DIRECT_PROMPT, DATA_ANSWER_RULES and the route descriptions of
COMPLEXITY_PROMPT from app/nodes.py, k from app/rag.py and MAX_RETRIES from app/reflection.py,
then checks that the router prompt rebuilt from the config is identical to the one in the code.
"""
import inspect
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.nodes as nodes
import app.rag as rag
import app.reflection as reflection
from app.config import CONFIG_DIR, complexity_prompt

out = CONFIG_DIR / "v001.json"
if out.exists() and "--force" not in sys.argv:
    raise SystemExit(f"{out} already exists. Versions are never overwritten (use --force only if you must).")

prompt = nodes.COMPLEXITY_PROMPT
head, _, examples = prompt.partition("\n\nExamples:\n")
lines = head.split("\n")
desc, rule = {}, []
for line in lines[1:]:
    m = re.match(r"^(simple|predictable|complex) = (.*?);?$", line)
    if m:
        desc[m.group(1)] = m.group(2)
    else:
        rule.append(line)

config = {
    "version": "v001",
    "parent": None,
    "agent_prompt": nodes.AGENT_PROMPT,
    "direct_prompt": nodes.DIRECT_PROMPT,
    "data_answer_rules": nodes.DATA_ANSWER_RULES,
    "router_descriptions": desc,
    "router_intro": lines[0],                   # fixed parts of the router prompt (not editable)
    "router_rule": "\n".join(rule),
    "router_examples": examples.split("\n"),
    "retrieval_k": inspect.signature(rag.retrieve_docs).parameters["k"].default or 4,
    "max_retries": getattr(reflection, "MAX_RETRIES", 2),   # Stage 15 value (2 if already moved)
}
if set(desc) != {"simple", "predictable", "complex"}:
    raise SystemExit(f"Could not find the three route descriptions in COMPLEXITY_PROMPT (found {sorted(desc)}).")
if complexity_prompt(config) != prompt:
    raise SystemExit("The router prompt rebuilt from the config differs from COMPLEXITY_PROMPT. Send it to me.")

CONFIG_DIR.mkdir(exist_ok=True)
out.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
(CONFIG_DIR / "current.txt").write_text("v001\n", encoding="utf-8")
print(f"Wrote {out} (k={config['retrieval_k']}, max_retries={config['max_retries']}) and config/current.txt")
