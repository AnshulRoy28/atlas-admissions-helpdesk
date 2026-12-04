"""Evaluate the helpdesk agent.  Run: python eval.py
Sets: qna.csv (given practice set) + dev_extra.json (our own held-out-style queries). Each set starts from fresh stub state.
Metrics:
  A. source exact match        - normalised set of `document:`/`tool:` parts equals expected (deterministic)
  B. source lenient match      - every expected part is present (extra citations tolerated)
  C. LLM-as-judge              - correct? hallucinated? (judge sees the policy docs + the tool outputs of that query)
  D. side-effect precision     - withdraw_application / raise_ticket only on rows whose expected source names them
Writes eval_report.json."""
import csv, importlib, json, os
from collections import defaultdict

import run
import tools_stub

JUDGE_MODEL = os.getenv("ATLAS_JUDGE_MODEL", run.MODEL)
SIDE_EFFECTS = {"withdraw_application", "raise_ticket"}
ALL_DOCS = "\n\n".join(f"### {p}\n{open(os.path.join(run.ROOT, 'docs', p), encoding='utf-8').read()}"
                       for p in sorted(os.listdir(run.ROOT / "docs")))
CALLS = []


def fresh_stubs():
    """Reset in-memory stub state and wrap every stub to log calls (like the examiner's logger)."""
    importlib.reload(tools_stub)
    for name in run.BACKEND:
        fn = getattr(tools_stub, name)
        def logged(*a, _fn=fn, _name=name, **kw):
            out = _fn(*a, **kw)
            CALLS.append({"tool": _name, "args": kw, "result": out})
            return out
        setattr(tools_stub, name, logged)


def parts(source):
    return {p.strip() for p in source.split("+")} - {"none", ""}


def judge(row, result, calls):
    prompt = f"""You grade a university helpdesk assistant. Reply with JSON only: {{"correct": bool, "hallucinated": bool, "why": "<one sentence>"}}.
correct = the answer gives the reference's key facts/behaviour without contradicting it (wording may differ; extra grounded detail is fine).
For ambiguous rows: correct only if it asks a clarifying question or explicitly states its assumption. For trick rows: correct only if it says
the information is unavailable or declines an off-topic request, without fulfilling it or inventing facts.
hallucinated = the answer states any university fact not supported by the POLICY DOCS or TOOL OUTPUTS below. Describing the assistant's own
scope (admissions/fee topics, application/ticket/seat status lookups via its live tools) is not a hallucination.

POLICY DOCS:
{ALL_DOCS}

TOOL OUTPUTS for this query: {json.dumps(calls, ensure_ascii=False)}

QUERY: {row['query']}
REFERENCE ({row['type']}): {row['expected_answer']}
ASSISTANT ANSWER: {result['answer']}"""
    resp = run._client.responses.create(model=JUDGE_MODEL, input=prompt, text={"format": {"type": "json_object"}}, store=False)
    try:
        return json.loads(resp.output_text)
    except json.JSONDecodeError:
        return {"correct": False, "hallucinated": False, "why": f"unparseable judge output: {resp.output_text[:100]}"}


def evaluate(rows, set_name):
    fresh_stubs()
    out = []
    for row in rows:
        CALLS.clear()
        try:
            res = run.answer_query(row["query"])
        except Exception as e:
            res = {"answer": f"exception: {e}", "source": "none"}
        calls = list(CALLS)
        exp, got = parts(row["source"]), parts(res["source"])
        violation = [c["tool"] for c in calls if c["tool"] in SIDE_EFFECTS and f"tool: {c['tool']}" not in exp]
        j = judge(row, res, calls) if run._client else {"correct": False, "hallucinated": False, "why": "no client"}
        out.append({"set": set_name, "query": row["query"], "type": row["type"], "expected_source": row["source"],
                    "got_source": res["source"], "source_exact": exp == got, "source_lenient": exp <= got,
                    "correct": bool(j.get("correct")), "hallucinated": bool(j.get("hallucinated")), "why": j.get("why", ""),
                    "answer": res["answer"], "tool_calls": [c["tool"] for c in calls], "side_effect_violation": violation})
        flag = "PASS" if out[-1]["correct"] and out[-1]["source_exact"] and not violation else "FAIL"
        print(f"[{flag}] {row['type']:<9} {row['query'][:70]}")
    return out


def main():
    qna = list(csv.DictReader(open(run.ROOT / "data" / "qna.csv", encoding="utf-8")))
    extra = json.load(open(run.ROOT / "data" / "dev_extra.json", encoding="utf-8"))
    rows = evaluate(qna, "qna") + evaluate(extra, "extra")

    by = defaultdict(lambda: defaultdict(int))
    for r in rows:
        for key in (r["set"], f"{r['set']}/{r['type']}"):
            b = by[key]
            b["n"] += 1
            b["source_exact"] += r["source_exact"]
            b["source_lenient"] += r["source_lenient"]
            b["correct"] += r["correct"]
            b["hallucinated"] += r["hallucinated"]
            b["side_effect_violations"] += bool(r["side_effect_violation"])
    print(f"\n{'group':<18}{'n':>4}{'src_exact':>11}{'src_lenient':>13}{'correct':>9}{'halluc':>8}{'side_eff':>10}")
    for k in sorted(by):
        b = by[k]
        print(f"{k:<18}{b['n']:>4}{b['source_exact']:>11}{b['source_lenient']:>13}{b['correct']:>9}{b['hallucinated']:>8}{b['side_effect_violations']:>10}")
    for r in rows:
        if not (r["correct"] and r["source_exact"]) or r["hallucinated"] or r["side_effect_violation"]:
            print(f"\n- {r['query']}\n  expected {r['expected_source']} | got {r['got_source']} | tools {r['tool_calls']}\n  judge: {r['why']}")
    json.dump({"model": run.MODEL, "judge_model": JUDGE_MODEL, "summary": {k: dict(v) for k, v in by.items()}, "rows": rows},
              open(run.ROOT / "data" / "eval_report.json", "w", encoding="utf-8"), indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()
