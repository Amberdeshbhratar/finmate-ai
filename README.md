# FinMate AI

A personal finance app with an AI copilot. Money is calculated by code, never by the language model.

## You can view the website here

[Website link](https://finmate-ai-ecru.vercel.app/)

## Features

- Dashboard, transactions, CSV statement import with review before saving, and goal planning
- Copilot with interactive cards and charts: expenses, goals, trips, SIPs, budgets, loans, reports
- Follow-up messages build on the selections already made
- Sign in with a demo account, username and password, or Google

## Tech stack

Next.js 15, React 19, TypeScript, Tailwind, Recharts · FastAPI, LangGraph · Groq LLM · PostgreSQL (Supabase)

## How we deploy it

```
Browser ──> Vercel (Next.js frontend) ──> Render (FastAPI + LangGraph) ──> Supabase (PostgreSQL)
                                                     ├──> Groq (LLM)
                                                     └──> Google (verifies sign-in)
```

| Part | Host | Configured by |
|---|---|---|
| Frontend | Vercel, root directory `frontend` | `NEXT_PUBLIC_API_URL` |
| API | Render, from `render.yaml` | `DATABASE_URL`, `GROQ_API_KEY`, `GOOGLE_CLIENT_ID`, `FINMATE_CORS_ORIGINS`, `FINMATE_SECRET` |
| Database | Supabase | Session pooler connection string |

Order: GitHub, then the API on Render, then the frontend on Vercel, then connect the two and add the live
address in Google. Step-by-step instructions and known limits are in [DEPLOY.md](DEPLOY.md).

Secrets are entered in each host's dashboard and are never committed.

## Quality and performance metrics

A summary for reviewers is in [docs/FinMate-AI-Quality-and-Performance-Report.pdf](docs/FinMate-AI-Quality-and-Performance-Report.pdf).
The numbers come from the code in this repository.

**Copilot quality** (`backend/evals`, offline, no language model or database needed):

    cd backend
    python -m evals.run        # writes evals/results.json and evals/REPORT.md

| Suite | What it checks |
|---|---|
| Intent routing | 37 labelled requests open the right card, or go to the Copilot |
| Figure accuracy | Card numbers match independent formulas (EMI, SIP, goal inflation) and totals recomputed from raw records |
| Guardrails and grounding | Stock-tip requests are declined; answers about your money are backed by tool calls |
| Follow-up handling | A later message changes the open card and keeps what you chose |
| Safety | Previews save nothing, a double click saves once, new accounts see no one else's data |

The same suites run in `pytest`, so a change that breaks them fails the build. The test cases were written by the
same author as the rules, so a high score shows the rules behave as designed, not that every phrasing is understood.

**Live service metrics** (`/api/metrics`, signed-in users only): request counts, error rate, p50/p95/p99 response
times, per-endpoint timings, and Copilot time to first reply for card answers versus language-model answers.
Only counts and timings are kept in memory: no messages, amounts or user ids. They reset when the server restarts.

## Run locally

See [backend/README.md](backend/README.md), then [frontend/README.md](frontend/README.md).

## Sign-in

- The demo account shown on the login page has sample data.
- Sign-up passwords are stored as scrypt hashes in `finmate_accounts` (row level security on).
- Google sign-in needs an OAuth "Web application" client ID in `GOOGLE_CLIENT_ID`, with the frontend
  address under Authorized JavaScript origins.

## Current limits

Transactions, goals and budgets are held in memory and reset when the API restarts.
Accounts and chat history are kept in PostgreSQL.
