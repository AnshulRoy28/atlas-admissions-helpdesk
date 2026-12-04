# Atlas SkillTech — Admissions & Fee Helpdesk Assistant

A tool-calling LLM agent that answers prospective students' admissions and fee questions for (fictional) Atlas SkillTech University. Every answer is grounded in the university's policy documents or in live backend lookups, cites exactly where it came from, and never invents facts.

**Live demo:** https://atlas-helpdesk-pi.vercel.app (student page) · `/admin` (operator console, token required)

```json
{
  "query": "What is the status of application APP1001?",
  "answer": "Application APP1001 is at “Seat Offered – Confirmation Fee Pending.” ... 4 days remain to accept the offer ...",
  "source": "tool: check_application_status",
  "confidence_or_reasoning": "outcome: answered. ... | tool calls: check_application_status({'application_id': 'APP1001'})"
}
```

## Highlights

- **Knowledge as an Open Knowledge Format (OKF) bundle.** Policies are compiled into small Markdown concepts with a routing index; the agent opens only the ones it needs instead of stuffing every document into the prompt.
- **Citations built from the execution trace,** not written by the model — it cannot cite a document it never opened or a tool it never called.
- **Safety enforced in code:** withdrawals and ticket creation are guarded, off-topic requests get a fixed refusal, ambiguous requests get one clarifying question.
- **Evaluated:** 33/34 graded correct, 0 invented facts, 0 unwanted side effects on 34 test queries (see [Evaluation](#evaluation)).
- **No framework, two dependencies** (`openai`, `python-dotenv`); the web UI is Python stdlib + plain HTML/CSS.

## Quick start

Requires Python 3 and an OpenAI API key.

```bash
pip install -r requirements.txt
cp .env.example .env.local        # then put your OPENAI_API_KEY in .env.local
python run.py --queries data/sample_queries.json --out results.json
```

`run.py` reads a JSON list of `{"query": ...}` objects and writes a JSON list of `{query, answer, source, confidence_or_reasoning}`.

### Web UI (optional)

```bash
python app.py
```

- `http://127.0.0.1:8000/` — student page: ask questions, see answers only.
- `http://127.0.0.1:8000/admin` — operator console: sources and full trace for every answer, the live student log, the 34 test queries, the knowledge base, and a backend reset. Requires `ATLAS_ADMIN_TOKEN` (the console is disabled when it is unset).

## Configuration

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `OPENAI_API_KEY` | yes | – | OpenAI API key |
| `ATLAS_MODEL` | no | `gpt-6-luna` | Model used by the agent |
| `ATLAS_JUDGE_MODEL` | no | `gpt-6-luna` | Model used by the LLM grader in `eval.py` |
| `ATLAS_ADMIN_TOKEN` | for `/admin` | unset (admin off) | Shared secret for the admin console |

Values are read from the environment first, then from `.env.local`. `.env.local` is git-ignored; only `.env.example` is committed.

## How it works

```
query ──► agent (OpenAI Responses API, tool loop, max 6 turns)
            │  prompt holds only knowledge/index.md (one line per policy)
            ├─ read_concepts([...])        → opens policy concepts from knowledge/
            ├─ check_application_status …  → backend stubs (tools_stub.py)
            ├─ withdraw_application / raise_ticket  → only past code guards
            └─ final_answer {answer, reasoning, outcome, concepts_used}
                      │
            finalize(): source built from the trace; out-of-scope → fixed refusal
                      ▼
            {query, answer, source, confidence_or_reasoning}
```

1. **Knowledge bundle.** `build_okf.py` turns `docs/*.txt` into an OKF v0.3 bundle in `knowledge/`: one concept per policy with YAML frontmatter (title, routing description, tags, `sources` pointing at the original `.txt`, a content hash), grouped into `admissions/`, `fees/`, `campus/`, `support/`, with an index per folder. Bodies are copied verbatim. `run.py` rebuilds the bundle automatically when `docs/` changes.
2. **Agent loop.** The model sees the root index, opens concepts with `read_concepts`, calls the backend tools, and must finish with `final_answer` and an `outcome`: `answered`, `clarify`, `unavailable` or `out_of_scope`.
3. **Source attribution.** `source` = concepts actually opened ∩ concepts the model says it used, plus tools actually called — e.g. `document: refund_withdrawal_policy.txt + tool: check_fee_refund_status`. Any outcome other than `answered` gives `none`.
4. **Guards.** `withdraw_application` runs only on an explicit, non-hypothetical request for an ID the user typed; `raise_ticket` only when the user asks for a ticket or reports a problem. Blocked calls are returned to the model as errors.

The design decisions and trade-offs (why OKF instead of context-stuffing or a vector DB, hallucination and ambiguity handling, limitations) are in **[WRITEUP.md](WRITEUP.md)**.

## Evaluation

```bash
python test_offline.py   # no API key needed: guards, source building, refusal handling, bundle
python eval.py           # full evaluation, needs an API key; writes data/eval_report.json
```

`eval.py` runs two sets — the 20 given practice queries (`data/qna.csv`) and 14 of our own (`data/dev_extra.json`: other IDs, unknown IDs/programmes, ticket flows, trick and prompt-injection queries, ambiguous requests). Backend state is reset before each set and every stub call is logged. It scores:

- **source** — exact match, and "includes the expected source";
- **correctness and hallucination** — an LLM grader given the documents, the actual tool outputs and the reference answer;
- **unwanted side effects** — withdrawals or tickets the query did not ask for, read from the stub call log.

| Set | n | Source exact | Source includes expected | Graded correct | Invented facts | Unwanted side effects |
|---|---|---|---|---|---|---|
| Practice (`qna.csv`) | 20 | 18 | 19 | 19 | 0 | 0 |
| Own tests (`dev_extra.json`) | 14 | 13 | 13 | 14 | 0 | 0 |

Results vary slightly between runs; the grader is the same model family as the agent. Details and caveats in [WRITEUP.md](WRITEUP.md#evaluation).

## Project structure

```
run.py            Agent: prompt, tools, loop, source attribution, CLI (exam entry point)
build_okf.py      Compiles docs/*.txt into the OKF bundle in knowledge/
tools_stub.py     Backend stubs (application status, refunds, seats, tickets)
app.py            Local web server: student page + token-protected admin API
eval.py           Evaluation harness
test_offline.py   Checks that need no API key
api/index.py      Vercel entry point (reuses app.Handler)
docs/             Source policy documents (14 .txt)
knowledge/        Generated OKF bundle (do not edit by hand; rebuild with build_okf.py)
data/             Practice set, own test set, sample queries, latest eval report
web/              index.html (student), admin.html (console), style.css, logo
WRITEUP.md        One-page design write-up
```

## Deploying to Vercel

The repo deploys as-is (`vercel.json` routes every path to `api/index.py`):

```bash
npx vercel link
npx vercel env add OPENAI_API_KEY production
npx vercel env add ATLAS_ADMIN_TOKEN production
npx vercel deploy --prod
```

On serverless instances the admin console's student log and the stub backend state are in memory, so they can reset between requests; run `python app.py` locally when they need to persist. A public deployment lets anyone spend your OpenAI credits — set a usage limit or enable Vercel Deployment Protection.

## Security notes

- Secrets live only in environment variables / `.env.local` (git-ignored).
- The student API returns only the answer; sources, traces and logs stay server-side behind the admin token (compared in constant time).
- Model output is rendered with `textContent` only, never as HTML.
- The server binds to `127.0.0.1` locally and caps request bodies at 4 KB.

## Data

The university, applicants and policies are fictional practice data supplied with the exam brief.
