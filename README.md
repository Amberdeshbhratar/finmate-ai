# FinMate AI

An India-first personal finance app with an AI copilot. Money is calculated by code, never by the language model.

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
