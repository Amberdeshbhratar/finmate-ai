# FinMate AI — backend

FastAPI + LangGraph copilot over a deterministic Decimal finance engine.

```
finmate/
  calc/engine.py      SIP, inflation, goal plans, XIRR, transaction accounting (no AI)
  store.py            user-scoped in-memory store + demo users (rahul, priya)
  services.py         analytics, recurring detection, insights, INR formatting
  copilot/tools.py    8 LangChain tools; user id comes from run config, never the model
  copilot/graph.py    classify → expense | goal_planning | general | advice | unsupported → finalize
  copilot/offline.py  deterministic policy used when no OPENAI_API_KEY is set
  imports/parser.py   bank CSV parsing (preamble, Dr/Cr, Indian formats), rule categories, duplicate checks
  imports/graph.py    analyse → review (interrupt) → commit: nothing is saved until the user approves
  persistence.py      Postgres checkpointer (DATABASE_URL), in-memory otherwise
  api.py              REST + SSE endpoints
```

## Run

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\uvicorn finmate.api:app --reload
```

> On Windows, if a package fails with "The filename or extension is too long", create the venv at a shorter path (e.g. `C:\venvs\finmate`).

### LLM

Without a key the copilot runs in offline mode. To use Groq, put your key in `backend/.env` (ignored by git; see `.env.example`):

    GROQ_API_KEY=your-key

`OPENAI_API_KEY` also works (Groq wins if both are set). Override with `FINMATE_MODEL` / `FINMATE_MAX_TOKENS`. Restart the server after changes; `/api/health` should report `"copilot_mode": "llm"`. In LLM mode your questions and lookup results are sent to the provider.

### Persistent memory (PostgreSQL)

By default, conversations and pending imports are held in memory and lost on restart. To keep them, create a database and add this line to `backend/.env`:

    DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/finmate

The checkpoint tables are created at startup, and `/api/health` reports `"checkpointer": "postgres"`. If the URL is set but the database can't be reached, the API does not start. `set-key.ps1` rewrites `.env`, so add this line again after running it.

Only LangGraph state is persisted: transactions and goals are still in memory. Checkpoints contain financial data and there is no delete or retention feature yet.

To run the persistence tests, set `TEST_DATABASE_URL` to a throwaway database.

Auth: sign in through `/api/auth/signup`, `/api/auth/login` or `/api/auth/google`, then send `Authorization: Bearer <token>`. Development tokens work only in tests.

## Endpoints

| Method | Path | |
|---|---|---|
| GET | `/api/dashboard?month=YYYY-MM` | summary, net worth, goals, data-backed insights |
| GET/POST/DELETE | `/api/transactions` | list (filters: month, category, kind), create, delete |
| GET | `/api/analytics/compare?earlier=&later=` | month-on-month by category |
| GET | `/api/analytics/recurring` | recurring expenses |
| GET | `/api/goals`, POST `/api/goals/plan` | saved goals with plans; ad-hoc scenario |
| POST | `/api/imports` | `{filename, content}` (CSV text, ≤2 MB) → parsed, categorised, duplicate-checked rows; the import graph pauses for review |
| GET | `/api/imports/{id}` | the pending review, or the final result |
| POST | `/api/imports/{id}/commit` | `{rows: [{row_id, include, kind?, category?}]}` resumes the graph and saves approved rows |
| POST | `/api/imports/{id}/cancel` | discards; nothing is saved |
| POST | `/api/copilot/chat` | `{message, conversation_id}` → `{answer, intent, tools_used, grounded, mode}` |
| POST | `/api/copilot/stream` | SSE: `intent`, `tool_call`, `tool_result`, `token` (LLM mode), `answer`, `done` |
| GET | `/api/copilot/history?conversation_id=` | the conversation so far |

## Guarantees enforced in code

- Numbers about the user come only from tools. `finalize` replaces any expense/goal answer that had no successful tool call (`grounded: false`).
- Goal answers always carry the "not guaranteed" disclaimer.
- Requests for specific buy/sell recommendations get a fixed, SEBI-aware decline.
- Conversation threads are keyed `user_id:conversation_id`; tools read the user from config.
- Tool errors (e.g. a bad month format) go back to the model so it can retry.

## Test

```powershell
.venv\Scripts\python -m pytest -q
```

The LLM path is tested with a scripted chat model (`tests/conftest.py`), so no network or key is needed.

## Interactive assistant

`finmate/assistant/` turns recognised requests into forms, cards and charts (transactions, goals, trips and purchases, portfolio, SIP, budgets, expenses, health, loans, reports). Requests are recognised by keyword rules, and all numbers come from code, not the LLM. Anything not recognised goes to the LangGraph copilot.

| Method | Path | |
|---|---|---|
| POST | `/api/assistant/run` | `{flow, values}` → recalculated card; saves nothing |
| POST | `/api/assistant/commit` | `{flow, values, request_id}` → saves a transaction, goal or budget once |

The stream endpoint returns the card as `ui` on the `answer` event. `/api/copilot/chat` does not use the assistant.
