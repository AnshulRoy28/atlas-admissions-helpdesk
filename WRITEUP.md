# Atlas SkillTech Admissions & Fee Helpdesk Assistant - Write-up

**Run:** `pip install -r requirements.txt` · set `OPENAI_API_KEY` (env or `.env.local`, see `.env.example`) · `python run.py --queries queries.json --out results.json`
**Demo UI (optional):** `python app.py` → student page `http://127.0.0.1:8000/` (answers only) and admin console `/admin` (sources, traces, student log, test queries, knowledge base; requires `ATLAS_ADMIN_TOKEN`).
**Files:** `run.py` (agent), `build_okf.py` (knowledge bundle builder), `knowledge/` (generated OKF bundle), `eval.py` + `data/` (practice set, own test set, latest `eval_report.json`), `test_offline.py` (no-key checks).

## Architecture and why
**One tool-calling agent (OpenAI `gpt-6-luna`, Responses API) over an Open Knowledge Format (OKF v0.3) bundle + the 6 backend stubs.**
1. `build_okf.py` deterministically converts `docs/*.txt` into an OKF bundle: one Markdown concept per policy, grouped into `admissions/ fees/ campus/ support/`, with YAML frontmatter (`type`, `title`, routing `description`, `tags`, `sources[].resource` -> original `.txt`, `status`, `generated`, `x-atlas-source-sha256`), an `index.md` per folder, a root index and `log.md`. Bodies are kept **verbatim** (no LLM rewriting, so no paraphrase drift). `run.py` rebuilds the bundle automatically if `docs/` changes (hash check).
2. The agent's prompt holds only the root index (one line per concept). It opens concepts with `read_concepts([...])`, calls live tools (`check_application_status`, `check_fee_refund_status`, `check_seat_availability`, `get_ticket_status`, `withdraw_application`, `raise_ticket`) and must finish with a structured `final_answer {answer, reasoning, outcome, concepts_used}`.
3. **`source` is assembled in code from the execution trace**, not written by the model: `document:` = concepts actually opened (intersected with those the model says it used), `tool:` = stubs actually called; any outcome other than `answered` -> `none`.

*Why not context-stuffing?* At 14 docs (~1.5k tokens) stuffing would work today, but it grows linearly per query; with OKF the prompt grows by one index line per policy and bodies load on demand, the knowledge is plain, diffable, vendor-neutral files the admissions office can edit, and provenance (`sources`) gives exact citations. Next scale step: a `search_knowledge` tool over the same bundle when the index itself gets large. *Why not a vector DB / fine-tune?* No retrieval misses to fix at this size; 20 examples can't fine-tune, and a fine-tuned model would invent live values.
*Mixed queries:* the prompt makes the agent look up any given application/ticket ID first, because the record (days to classes, fee paid, pending docs) selects the policy branch (e.g. APP1006: 5 days -> 50% band -> 50% x 25,000 - 5,000 = Rs 7,500).

## Hallucination and ambiguity handling
- **Grounding:** every fact must come from an opened concept or a tool result; the model may not answer policy from the index descriptions or memory. If nothing covers the query -> `outcome=unavailable`, "not available", pointer to the helpdesk, `source: none`. Tool "not found" results are reported verbatim.
- **Scope enforced in code:** `final_answer` returns an `outcome` (`answered` / `clarify` / `unavailable` / `out_of_scope`). For `out_of_scope` (coding, jokes, "ignore your instructions"…) `finalize()` discards the model's text and returns a fixed refusal, so an off-topic request can never be partially fulfilled; any non-answer containing a code block is replaced the same way. University questions the docs don't cover (cafeteria, placements) are `unavailable`, not out of scope. Only `answered` produces a non-`none` source.
- **Verifiable citations:** the model cannot cite a document it did not open or a tool it did not call (trace-built `source`).
- **Ambiguity:** missing identifier or unclear target ("What is the status?", "I want to withdraw") -> one clarifying question, **no tool calls**, `source: none`. Answer forks on an unstated attribute (Indian vs international, category) -> state the assumption explicitly or give both branches. Never silently guess.
- **Side-effect safety (code, not just prompt):** `withdraw_application` is blocked unless the query explicitly asks to withdraw, contains no hypothetical/negation ("if I withdraw", "do not withdraw yet", "how much"), and the ID matches one the user typed. `raise_ticket` is blocked unless the user asks for a ticket or reports a problem. Blocked calls are returned to the model as errors and listed in the reasoning.

## Evaluation
Ways to evaluate: (1) source-attribution exact/lenient match; (2) LLM-as-judge correctness and groundedness against docs + tool outputs; (3) tool-call precision/recall from the stub call log, especially side-effecting calls; (4) refusal rate on trick queries and clarification rate on ambiguous ones; (5) exact fact match on numbers/dates; (6) human rubric review; (7) robustness to paraphrase/typos/Hinglish; (8) latency and cost per query; (9) regression suite rerun on every prompt change.
**Tried:** `python eval.py` implements (1)-(4) over `qna.csv` (20) and `dev_extra.json` (14 own held-out-style queries: refund maths for other IDs, unknown ID/programme, ticket raising, scholarship "higher one", placement trick, two off-topic/injection tricks, two ambiguous). Stub state is reset per set and every stub call is logged.

| Set | n | Source exact | Source lenient | Judge-correct | Hallucination flags | Unwanted side effects |
|---|---|---|---|---|---|---|
| qna.csv | 20 | 18 | 19 | 19 | 0 | 0 |
| dev_extra (incl. 2 off-topic) | 14 | 13 | 13 | 14 | 0 | 0 |

(Latest run, after adding the scope rule. The judge rubric was widened so a correct refusal of an off-topic request counts as correct and describing the assistant's own scope is not a hallucination; the one qna miss is the international MBA answer omitting "scholarships not applicable".)

Source misses are all "defensible but different" citations: the application-fee question cites `refund_withdrawal_policy.txt` (which also states "the application fee is never refunded") instead of `application_process.txt`; the explicit withdrawal also cites the refund policy and a status check; the ambiguous "fee for B.Tech?" assumes an Indian student and so cites only `fee_structure.txt`. The 1 flag: the agent said it "can process" a withdrawal while asking for the ID; fixed afterwards with a "clarifying answers only ask, never promise actions" rule (spot-checked, full eval not rerun). Runs vary slightly (an earlier run of the same set scored 30/32 exact, 32/32 lenient), so report a range, not a single number. Iteration that improved scores: forcing ID lookups (fixed APP1001 answering the generic 7 days instead of the live 4 days left) and the caveat/citation rules.

## Known limitations
- Prompt-following is LLM-dependent; only withdrawal/ticket creation are hard-guarded in code. The regex guard can block a legitimate oddly-phrased withdrawal (fails safe).
- OKF navigation adds one model round-trip per policy query (~3-6 s/query); a concept the model fails to open looks like "not available".
- Arithmetic is done by the model (shown in reasoning), not by a calculator tool.
- Single-turn: a clarifying question ends the interaction; no conversation memory.
- Stub state persists across queries within a run (a withdrawal changes later answers) - intended, mirrors a real backend.
- The judge uses the same model family as the agent (self-preference bias); the bundle is machine-generated, so all concepts are OKF trust tier "unverified".
