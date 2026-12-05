# Deploying FinMate AI

Frontend on Vercel, API on Render, database on Supabase. Check each service's current free-plan limits.

## 1. Put the code on GitHub
Copy this folder somewhere permanent first. In it:

    git init -b main
    git add .
    git status        # backend/.env must NOT be listed
    git commit -m "FinMate AI"

Create an empty repository on GitHub, then run the `git remote add` and `git push` commands it shows.

## 2. API on Render
New > Blueprint > pick the repository (it reads `render.yaml`). Enter:

| Variable | Value |
|---|---|
| `DATABASE_URL` | Supabase **Session pooler** string (port 5432), `@` in the password written as `%40` |
| `GROQ_API_KEY` | Your Groq key |
| `GOOGLE_CLIENT_ID` | Your OAuth client ID |
| `FINMATE_CORS_ORIGINS` | `http://localhost:3000` for now; fixed in step 4 |

When it is live, `https://<your-api>.onrender.com/api/health` should show `"checkpointer":"postgres"`.

## 3. Frontend on Vercel
Add New > Project > same repository. Set **Root Directory** to `frontend`, and add the environment
variable `NEXT_PUBLIC_API_URL` = your Render URL (no trailing slash). Deploy.
Changing this variable later needs a redeploy.

## 4. Connect the two
- Render: set `FINMATE_CORS_ORIGINS` to your Vercel URL, e.g. `https://finmate.vercel.app` (no trailing slash).
- Google Auth Platform: add the same URL under Authorized JavaScript origins, and publish the app under Audience.

## 5. Check
Demo sign-in, Google sign-in, sign-up, add an expense, ask the Copilot a question.

## Known limits
- Transactions, goals and budgets are in memory: they reset whenever the API restarts or sleeps.
  Accounts and chat history are kept in PostgreSQL.
- Free Render services sleep when idle, so the first visit can take a minute. Open the link before sharing it.
- The demo account is shared, and there is no rate limit on Copilot messages.
- LangGraph checkpoint tables in Supabase need row level security, or the anon key can read chats:

      alter table checkpoints enable row level security;
      alter table checkpoint_blobs enable row level security;
      alter table checkpoint_writes enable row level security;
      alter table checkpoint_migrations enable row level security;
