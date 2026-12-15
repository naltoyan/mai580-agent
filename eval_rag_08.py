"""Stage 8 evaluation: no RAG vs workflow RAG vs agentic RAG, at chunk sizes 400 / 800 / 1600.

Run from the project folder, online, with OPENAI_API_KEY set:

    python eval_rag.py                  # 1. run all configurations, write results/
    python eval_rag.py --auto-judge     #    (same, plus an LLM groundedness suggestion per answer)
    # 2. read results/judging.md and fill the 'grounded' column in results/groundedness.csv
    #    1 = every claim is supported by the evidence shown, 0 = at least one claim is not
    python eval_rag.py --summarize      # 3. rebuild results/summary.md using your judgements

Useful while testing:  python eval_rag.py --limit 3

Metrics (per configuration, averaged over the questions):
  hit rate            expected source file is among the top-4 retrieved chunks
                      (agentic: in the results of any search the agent made)
  citation correct    the answer cites the expected file AND every file it cites was actually
                      shown to the model (no RAG is shown nothing, so it can never score here)
  invented citation   the answer cites a file that does not exist in data/policies
  groundedness        your judgement: every claim supported by the evidence shown
                      (RAG: the retrieved excerpts; no RAG: the expected policy file)
  tokens              chat-model tokens per question, all calls included (embeddings excluded)
"""
import argparse
import csv
import json
import os
import re
import sys
import time
from pathlib import Path

os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")

from langchain_core.documents import Document
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langchain_core.vectorstores import InMemoryVectorStore
from pydantic import BaseModel, Field

POLICY_DIR = Path("data/policies")
QUESTIONS_FILE = Path("data/eval/policy_questions.json")
OUT = Path("results")
RUNS_FILE = OUT / "runs.jsonl"
GROUNDED_FILE = OUT / "groundedness.csv"
JUDGING_FILE = OUT / "judging.md"
SUMMARY_FILE = OUT / "summary.md"

CHUNK_CONFIGS = [(400, 75), (800, 150), (1600, 300)]   # (size, overlap), overlap kept at ~19%
MAIN_CHUNK = 800                                       # chunk size used in the main comparison
K = 4
MAX_AGENT_STEPS = 5
FILE_RE = re.compile(r"[\w\-]+\.md")

ANSWER_RULES = (
    "Cite every claim with the policy file it comes from, written as [file-name.md]. "
    "If the sources do not contain the answer, say the policies don't cover it. "
    "Do not use outside knowledge. Keep the answer short. Reply in English."
)
NO_RAG_SYSTEM = (
    "You are the assistant for the Saudi Open Data Analyst project. Answer the user's question "
    "about the project's internal data policies. Cite the policy file you rely on, written as "
    "[file-name.md]. Keep the answer short. Reply in English."
)
WORKFLOW_SYSTEM = "Answer ONLY from the sources below. " + ANSWER_RULES + "\n\nSources:\n{context}"
AGENTIC_SYSTEM = (
    "You are the assistant for the Saudi Open Data Analyst project. Before answering, use the "
    "search_policies tool to find the relevant policy text; you may search more than once with "
    "different wording. Answer ONLY from the search results. " + ANSWER_RULES
)


# ---------------------------------------------------------------------------
# Model, embeddings, chunking (chunking is identical to app/rag.py's load_chunks)
# ---------------------------------------------------------------------------

def make_model():
    from app.llm import model
    return model


def make_embeddings():
    from langchain_openai import OpenAIEmbeddings
    return OpenAIEmbeddings(model="text-embedding-3-small")


def load_chunks(size: int, overlap: int) -> list[Document]:
    docs = []
    for path in sorted(POLICY_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        for i in range(0, len(text), size - overlap):
            docs.append(Document(text[i:i + size], metadata={"source": path.name, "start": i}))
    return docs


def build_store(size: int, overlap: int, embeddings) -> tuple[InMemoryVectorStore, int]:
    store = InMemoryVectorStore(embeddings)
    chunks = load_chunks(size, overlap)
    store.add_documents(chunks)
    return store, len(chunks)


def search(store, query: str) -> list[dict]:
    return [{"source": d.metadata["source"], "text": d.page_content}
            for d in store.similarity_search(query, k=K)]


def make_search_tool(store):
    @tool
    def search_policies(query: str) -> list[dict]:
        """Search the project's data policies: approved sources, citation and licences,
        personal data, data classification, missing data, cross-country comparability,
        currency and units, revisions, forecasting and causal claims, publication approval,
        chart standards, memory and retention, language, and sample data use.
        Returns passages with their source file names."""
        return search(store, query)
    return search_policies


def usage(msg) -> tuple[int, int]:
    u = getattr(msg, "usage_metadata", None) or {}
    return u.get("input_tokens", 0), u.get("output_tokens", 0)


def unique(seq):
    return list(dict.fromkeys(seq))


# ---------------------------------------------------------------------------
# The three versions
# ---------------------------------------------------------------------------

def run_no_rag(model, q: dict) -> dict:
    reply = model.invoke([SystemMessage(NO_RAG_SYSTEM), HumanMessage(q["question"])])
    tin, tout = usage(reply)
    return {"answer": reply.content, "shown": [], "searches": [], "excerpts": [],
            "input_tokens": tin, "output_tokens": tout, "llm_calls": 1}


def run_workflow(model, store, q: dict) -> dict:
    docs = search(store, q["question"])
    context = "\n\n".join(f"[{d['source']}] {d['text']}" for d in docs)
    reply = model.invoke([SystemMessage(WORKFLOW_SYSTEM.format(context=context)),
                          HumanMessage(q["question"])])
    tin, tout = usage(reply)
    return {"answer": reply.content, "shown": unique(d["source"] for d in docs),
            "searches": [{"query": q["question"], "sources": [d["source"] for d in docs]}],
            "excerpts": docs, "input_tokens": tin, "output_tokens": tout, "llm_calls": 1}


def run_agentic(model, store, q: dict) -> dict:
    search_tool = make_search_tool(store)
    bound = model.bind_tools([search_tool])
    messages = [SystemMessage(AGENTIC_SYSTEM), HumanMessage(q["question"])]
    searches, excerpts = [], []
    tin = tout = calls = 0
    reply = None
    for _ in range(MAX_AGENT_STEPS):
        reply = bound.invoke(messages)
        calls += 1
        a, b = usage(reply)
        tin, tout = tin + a, tout + b
        messages.append(reply)
        if not reply.tool_calls:
            break
        for call in reply.tool_calls:
            docs = search_tool.invoke(call["args"])
            searches.append({"query": call["args"].get("query", ""),
                             "sources": [d["source"] for d in docs]})
            excerpts.extend(docs)
            messages.append(ToolMessage(json.dumps(docs, ensure_ascii=False),
                                        tool_call_id=call["id"]))
    answer = reply.content if reply is not None and not reply.tool_calls else \
        "(agent stopped: step limit reached without a final answer)"
    return {"answer": answer, "shown": unique(s for x in searches for s in x["sources"]),
            "searches": searches, "excerpts": excerpts,
            "input_tokens": tin, "output_tokens": tout, "llm_calls": calls}


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def score(q: dict, version: str, chunk_size, res: dict, real_files: set[str]) -> dict:
    expected = q["expected_source"]
    cited = unique(FILE_RE.findall(res["answer"]))
    shown = set(res["shown"])
    hit = None if version == "no_rag" else expected in shown
    return {
        "id": q["id"], "version": version, "chunk_size": chunk_size,
        "question": q["question"], "expected_source": expected,
        "expected_answer": q["expected_answer"],
        "retrieved_sources": res["shown"], "searches": res["searches"],
        "n_searches": len(res["searches"]), "hit": hit,
        "answer": res["answer"], "cited": cited,
        "cites_expected": expected in cited,
        "invented_citation": any(c not in real_files for c in cited),
        "citation_correct": bool(cited) and expected in cited and set(cited) <= shown,
        "input_tokens": res["input_tokens"], "output_tokens": res["output_tokens"],
        "total_tokens": res["input_tokens"] + res["output_tokens"],
        "llm_calls": res["llm_calls"], "excerpts": res["excerpts"],
    }


class Judgement(BaseModel):
    grounded: bool = Field(description="True only if EVERY claim in the answer is supported by the evidence.")
    unsupported_claims: list[str] = Field(default_factory=list)


def evidence_for(run: dict) -> str:
    if run["version"] == "no_rag":
        return (POLICY_DIR / run["expected_source"]).read_text(encoding="utf-8")
    return "\n\n".join(f"[{d['source']}] {d['text']}" for d in run["excerpts"]) or "(nothing retrieved)"


def auto_judge(model, run: dict) -> Judgement:
    judge = model.with_structured_output(Judgement)
    return judge.invoke([
        SystemMessage(
            "You check whether an answer is grounded. List every factual claim in the answer "
            "that is NOT supported by the evidence. Citations, refusals ('the policies don't "
            "cover it') and restating the question are not claims. grounded = true only if "
            "there are no unsupported claims."),
        HumanMessage(f"Question: {run['question']}\n\nAnswer:\n{run['answer']}\n\n"
                     f"Evidence:\n{evidence_for(run)}"),
    ])


# ---------------------------------------------------------------------------
# Output files
# ---------------------------------------------------------------------------

def label(run: dict) -> str:
    return "no RAG" if run["version"] == "no_rag" else f"{run['version']} RAG, chunk {run['chunk_size']}"


def write_judging_files(runs: list[dict], judgements: dict) -> None:
    with GROUNDED_FILE.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "version", "chunk_size", "grounded", "auto_grounded", "auto_unsupported"])
        for r in runs:
            j = judgements.get((r["id"], r["version"], r["chunk_size"]))
            w.writerow([r["id"], r["version"], r["chunk_size"] or "", "",
                        "" if j is None else int(j.grounded),
                        "" if j is None else " | ".join(j.unsupported_claims)])

    lines = ["# Groundedness judging sheet", "",
             "For each answer, check every claim against the evidence: the retrieved excerpts for "
             "RAG versions, and the expected policy file for no RAG. Put 1 (all supported) or 0 in "
             "the `grounded` column of `groundedness.csv`. A refusal with no claims counts as 1.", ""]
    for qid in unique(r["id"] for r in runs):
        group = [r for r in runs if r["id"] == qid]
        first = group[0]
        lines += [f"## {qid}: {first['question']}", "",
                  f"**Expected source:** `{first['expected_source']}`  ",
                  f"**Expected answer:** {first['expected_answer']}", ""]
        for r in group:
            j = judgements.get((r["id"], r["version"], r["chunk_size"]))
            lines += [f"### {label(r)}", "",
                      f"- Retrieved: {', '.join(r['retrieved_sources']) or '—'}",
                      f"- Cited: {', '.join(r['cited']) or '—'}"]
            if j is not None:
                lines.append(f"- Auto-judge: {'grounded' if j.grounded else 'NOT grounded'}"
                             + (f" — {'; '.join(j.unsupported_claims)}" if j.unsupported_claims else ""))
            lines += ["", "> " + r["answer"].strip().replace("\n", "\n> "), ""]
            if r["excerpts"]:
                lines += ["<details><summary>Excerpts shown to the model</summary>", ""]
                for d in r["excerpts"]:
                    lines += [f"**{d['source']}**", "", "```", d["text"].strip(), "```", ""]
                lines += ["</details>", ""]
    JUDGING_FILE.write_text("\n".join(lines), encoding="utf-8")


def pct(values) -> str:
    values = [v for v in values if v is not None]
    return "n/a" if not values else f"{100 * sum(values) / len(values):.0f}%"


def avg(values) -> str:
    return f"{sum(values) / len(values):,.0f}" if values else "n/a"


def read_grounded() -> dict:
    if not GROUNDED_FILE.exists():
        return {}
    out = {}
    with GROUNDED_FILE.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            key = (row["id"], row["version"], int(row["chunk_size"]) if row["chunk_size"] else None)
            if row["grounded"].strip() in ("0", "1"):
                out[key] = (int(row["grounded"]), "human")
            elif row["auto_grounded"].strip() in ("0", "1"):
                out[key] = (int(row["auto_grounded"]), "auto")
    return out


def summarize() -> str:
    runs = [json.loads(line) for line in RUNS_FILE.read_text(encoding="utf-8").splitlines() if line]
    meta = json.loads((OUT / "meta.json").read_text(encoding="utf-8"))
    grounded = read_grounded()

    def row(name, rs):
        g = [grounded.get((r["id"], r["version"], r["chunk_size"])) for r in rs]
        g_vals = [x[0] for x in g if x]
        source = {x[1] for x in g if x}
        g_text = pct(g_vals) + (" (auto)" if source == {"auto"} else " (partly auto)" if "auto" in source else "")
        if len(g_vals) < len(rs):
            g_text += f" [{len(g_vals)}/{len(rs)} judged]" if g_vals else " (not judged yet)"
        return (f"| {name} | {pct(r['hit'] for r in rs)} | {g_text} | "
                f"{pct(r['citation_correct'] for r in rs)} | {pct(r['invented_citation'] for r in rs)} | "
                f"{avg([r['total_tokens'] for r in rs])} | {avg([r['llm_calls'] for r in rs])} |")

    header = ("| Version | Hit rate (top 4) | Grounded | Citation correct | Invented citation | "
              "Tokens / question | LLM calls |\n|---|---|---|---|---|---|---|")

    def select(version, size=None):
        return [r for r in runs if r["version"] == version and (size is None or r["chunk_size"] == size)]

    lines = ["# RAG evaluation summary", "",
             f"{meta['n_questions']} questions · model `{meta['model']}` · embeddings "
             f"`text-embedding-3-small` · k = {K} · run {meta['run_at']}", "",
             f"## 1. No RAG vs workflow RAG vs agentic RAG (chunk size {MAIN_CHUNK})", "", header,
             row("No RAG", select("no_rag")),
             row("Workflow RAG", select("workflow", MAIN_CHUNK)),
             row("Agentic RAG", select("agentic", MAIN_CHUNK)), "",
             "## 2. Effect of chunk size", "", header]
    for version, name in (("workflow", "Workflow"), ("agentic", "Agentic")):
        for size, _ in CHUNK_CONFIGS:
            n_chunks = meta["chunks"].get(str(size), "?")
            lines.append(row(f"{name}, {size} chars ({n_chunks} chunks)", select(version, size)))

    misses = [r for r in runs if r["hit"] is False]
    lines += ["", "## 3. Retrieval misses", ""]
    if misses:
        lines += ["| Question | Version | Chunk | Expected | Retrieved instead |", "|---|---|---|---|---|"]
        for r in misses:
            lines.append(f"| {r['id']} | {r['version']} | {r['chunk_size']} | {r['expected_source']} | "
                         f"{', '.join(r['retrieved_sources']) or '(no search)'} |")
    else:
        lines.append("None: every RAG run retrieved the expected source.")

    agentic = [r for r in runs if r["version"] == "agentic"]
    no_search = [r for r in agentic if r["n_searches"] == 0]
    lines += ["", "## Notes", "",
              f"- Agentic RAG searched {sum(r['n_searches'] for r in agentic) / max(len(agentic), 1):.1f} "
              f"times per question on average, and answered without searching in {len(no_search)} run(s).",
              "- No RAG is shown no sources, so its citation-correct score is 0% by definition; "
              "its invented-citation rate shows how often it makes up file names.",
              "- Tokens count chat-model calls only; embedding calls are excluded.",
              "- Grounded scores marked (auto) come from the LLM judge, not a human check."]
    SUMMARY_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--summarize", action="store_true", help="only rebuild summary.md from saved results")
    p.add_argument("--auto-judge", action="store_true", help="add an LLM groundedness suggestion")
    p.add_argument("--limit", type=int, default=None, help="only run the first N questions")
    args = p.parse_args(argv)

    if args.summarize:
        print(summarize())
        return

    questions = json.loads(QUESTIONS_FILE.read_text(encoding="utf-8"))[: args.limit]
    real_files = {f.name for f in POLICY_DIR.glob("*.md")}
    missing = {q["expected_source"] for q in questions} - real_files
    if missing:
        sys.exit(f"These expected sources are not in {POLICY_DIR}: {sorted(missing)}")

    OUT.mkdir(exist_ok=True)
    model, embeddings = make_model(), make_embeddings()
    runs, chunk_counts = [], {}
    started = time.time()

    print(f"No RAG ({len(questions)} questions)")
    for q in questions:
        runs.append(score(q, "no_rag", None, run_no_rag(model, q), real_files))

    for size, overlap in CHUNK_CONFIGS:
        store, n = build_store(size, overlap, embeddings)
        chunk_counts[str(size)] = n
        print(f"Chunk size {size}: {n} chunks")
        for q in questions:
            runs.append(score(q, "workflow", size, run_workflow(model, store, q), real_files))
            runs.append(score(q, "agentic", size, run_agentic(model, store, q), real_files))
            print(f"  {q['id']} done")

    judgements = {}
    if args.auto_judge:
        print("Auto-judging groundedness...")
        for r in runs:
            judgements[(r["id"], r["version"], r["chunk_size"])] = auto_judge(model, r)

    with RUNS_FILE.open("w", encoding="utf-8") as f:
        for r in runs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    (OUT / "meta.json").write_text(json.dumps({
        "n_questions": len(questions),
        "model": getattr(model, "model_name", None) or getattr(model, "model", None) or type(model).__name__,
        "chunks": chunk_counts, "run_at": time.strftime("%Y-%m-%d %H:%M"),
    }, indent=2), encoding="utf-8")
    write_judging_files(runs, judgements)

    print(f"\nFinished {len(runs)} runs in {time.time() - started:.0f}s.\n")
    print(summarize())
    print(f"\nNext: judge groundedness in {GROUNDED_FILE} (evidence in {JUDGING_FILE}), "
          f"then run: python eval_rag.py --summarize")


if __name__ == "__main__":
    main()
