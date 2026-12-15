"""Stage 13: how often does the LLM judge agree with a human?

    python eval/judge_agreement.py --make     # picks 20 graded answers -> eval/hand_grades.csv
    # open eval/hand_grades.csv, put 1 (correct) or 0 (wrong) in human_correct for every row
    python eval/judge_agreement.py --score    # agreement, Cohen's kappa, and every disagreement

The 20 rows come from run 1 of each version, spread across categories, with every
refuse / don't-know case the sample can hold. The seed is fixed, so --make picks the same rows again.
"""
import argparse
import csv
import json
import random
from pathlib import Path

RESULTS = Path("eval/results")
SHEET = Path("eval/hand_grades.csv")
N = 20
FIELDS = ["version", "run", "id", "category", "input", "reference", "answer",
          "judge_correct", "judge_reason", "human_correct"]


def make() -> None:
    testset = {r["id"]: r for r in map(json.loads, Path("eval/testset.jsonl").read_text(encoding="utf-8").splitlines())}
    rows = []
    for path in sorted(RESULTS.glob("*_run1.jsonl")):
        rows += [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    if len(rows) < N:
        raise SystemExit(f"Only {len(rows)} graded rows found in {RESULTS}; run eval/run_eval.py first.")

    # only rows the judge really graded: no crashes (nothing to judge) and no judge errors
    rows = [r for r in rows if r["answer"] and not r["judge_reason"].startswith("JUDGE_ERROR")]
    rng = random.Random(13)
    refusals = [r for r in rows if r["category"] in ("refuse", "dont-know")]
    others = [r for r in rows if r not in refusals]
    pick = rng.sample(refusals, min(5, len(refusals)))
    by_cat: dict[str, list] = {}
    for r in others:
        by_cat.setdefault(r["category"], []).append(r)
    cats = list(by_cat)
    rng.shuffle(cats)
    while len(pick) < N and any(by_cat.values()):      # one per category, round robin
        for c in cats:
            if by_cat[c] and len(pick) < N:
                pick.append(by_cat[c].pop(rng.randrange(len(by_cat[c]))))

    with SHEET.open("w", newline="", encoding="utf-8-sig") as f:   # utf-8-sig: opens cleanly in Excel
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in pick:
            w.writerow({"version": r["version"], "run": r["run"], "id": r["id"], "category": r["category"],
                        "input": testset[r["id"]]["input"], "reference": testset[r["id"]]["reference"],
                        "answer": r["answer"] or "(no answer)", "judge_correct": int(r["correct"]),
                        "judge_reason": r["judge_reason"], "human_correct": ""})
    print(f"Wrote {len(pick)} rows to {SHEET}. Grade the human_correct column (1 or 0), "
          "without looking at judge_correct first if you can, then run --score.")


def score() -> None:
    try:
        text = SHEET.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:                      # Excel saved it as plain "CSV" (Windows-1252)
        text = SHEET.read_text(encoding="cp1252")
    rows = [r for r in csv.DictReader(text.splitlines()) if r["human_correct"].strip() in ("0", "1")]
    if not rows:
        raise SystemExit(f"No graded rows in {SHEET}: fill human_correct with 1 or 0.")
    pairs = [(int(r["judge_correct"]), int(r["human_correct"])) for r in rows]
    n = len(pairs)
    both_yes = sum(j == 1 and h == 1 for j, h in pairs)
    both_no = sum(j == 0 and h == 0 for j, h in pairs)
    judge_only = sum(j == 1 and h == 0 for j, h in pairs)     # judge too lenient
    human_only = sum(j == 0 and h == 1 for j, h in pairs)     # judge too strict
    observed = (both_yes + both_no) / n
    p_judge, p_human = sum(j for j, _ in pairs) / n, sum(h for _, h in pairs) / n
    expected = p_judge * p_human + (1 - p_judge) * (1 - p_human)
    kappa = (observed - expected) / (1 - expected) if expected < 1 else 1.0

    print(f"Graded rows: {n}")
    print(f"Agreement:   {observed:.0%}   ({both_yes + both_no} of {n})")
    print(f"Cohen's kappa: {kappa:.2f}   (agreement beyond chance; >0.6 is usually called substantial)")
    print("\n                 human correct   human wrong")
    print(f"judge correct    {both_yes:>13}   {judge_only:>11}")
    print(f"judge wrong      {human_only:>13}   {both_no:>11}")
    print(f"\nJudge too lenient (passed what you failed): {judge_only}")
    print(f"Judge too strict  (failed what you passed): {human_only}")
    for r in rows:
        if int(r["judge_correct"]) != int(r["human_correct"]):
            print(f"\n- {r['version']} {r['id']} ({r['category']}): judge {r['judge_correct']}, you {r['human_correct']}")
            print(f"  judge's reason: {r['judge_reason'][:200]}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--make", action="store_true")
    g.add_argument("--score", action="store_true")
    a = p.parse_args()
    make() if a.make else score()
