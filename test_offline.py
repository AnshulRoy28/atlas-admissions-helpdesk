"""No-API-key checks for the deterministic parts: side-effect guards, concept dispatch, source building.
Run: python test_offline.py"""
import run

q_hypo = "My ID is APP1004. If I withdraw now, how much refund will I get? Do not withdraw yet."
q_real = "Please withdraw my application APP1003, I got admission elsewhere."
assert run.guard("withdraw_application", {"application_id": "APP1004"}, q_hypo)
assert run.guard("withdraw_application", {"application_id": "APP1003"}, q_real) is None
assert run.guard("withdraw_application", {"application_id": "APP1001"}, q_real)  # ID not stated by user
assert run.guard("raise_ticket", {"category": "Fee", "description": "x"}, "What is the BBA fee?")
assert run.guard("raise_ticket", {"category": "Fee", "description": "x"}, "Please raise a ticket, my refund has not been received") is None

trace = []
out = run.dispatch("read_concepts", {"ids": ["fees/refund_withdrawal_policy", "nope/x"]}, "q", trace)
assert "Refund" in out["fees/refund_withdrawal_policy"]["body"] and "error" in out["nope/x"]
run.dispatch("read_concepts", {"ids": ["admissions/application_process.md"]}, "q", trace)
trace.append(("tool", "check_application_status", {}))
trace.append(("blocked", "withdraw_application", {}))
assert run.build_source(trace, True, ["fees/refund_withdrawal_policy"]) == \
    "document: refund_withdrawal_policy.txt + tool: check_application_status"
assert run.build_source(trace, True, []) == \
    "document: refund_withdrawal_policy.txt + document: application_process.txt + tool: check_application_status"
assert run.build_source(trace, False, []) == "none"
assert run.build_source([], True, []) == "none"
assert len(run.CONCEPTS) == 14

# finalize: scope is enforced in code, not trusted to the model
code = "Sure!\n```python\nprint(1 + 2)\n```"
f = run.finalize({"outcome": "out_of_scope", "answer": code, "reasoning": "r", "concepts_used": []}, [])
assert f["answer"] == run.OUT_OF_SCOPE_MSG and f["source"] == "none" and "```" not in f["answer"]
f = run.finalize({"outcome": "clarify", "answer": code, "reasoning": "r", "concepts_used": []}, [])
assert f["answer"] == run.OUT_OF_SCOPE_MSG
f = run.finalize({"outcome": "clarify", "answer": "What is your application ID?", "reasoning": "r", "concepts_used": []}, [])
assert f["answer"] == "What is your application ID?" and f["source"] == "none"
f = run.finalize({"outcome": "answered", "answer": "Rs 1,20,000.", "reasoning": "r",
                  "concepts_used": ["fees/refund_withdrawal_policy"]}, trace)
assert f["answer"] == "Rs 1,20,000." and f["source"].startswith("document: refund_withdrawal_policy.txt")
assert f["confidence_or_reasoning"].startswith("outcome: answered")
f = run.finalize({"outcome": "bogus", "answer": "x", "reasoning": "r"}, trace)  # unknown outcome -> treated as unavailable
assert f["source"] == "none"
print("offline checks OK")
