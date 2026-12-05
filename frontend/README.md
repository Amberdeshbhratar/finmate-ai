# FinMate AI — frontend

Next.js 15 (App Router) + TypeScript + Tailwind CSS v4 + Recharts 3. Light and dark themes follow the OS.

| Route | What it does |
|---|---|
| `/` | KPIs, 6-month cash flow, spending by category, data-backed insights, goal progress, recent transactions |
| `/transactions` | Filter by month/type, add and delete transactions |
| `/goals` | Slider scenario planner; every number comes from `POST /api/goals/plan` |
| `/copilot` | Streaming chat: shows routing and each tool call live, then a "Verified against your records" badge when the answer is grounded. `/copilot?q=...` asks a question directly |

The UI never calculates money: amounts arrive as decimal strings from the backend and are only formatted (`lib/format.ts`). Copilot answers are rendered as React elements, never as raw HTML (`components/RichText.tsx`).

## Run

Start the backend first (see `../backend/README.md`), then:

```powershell
npm install
npm run dev
```

Open http://localhost:3000. Set `NEXT_PUBLIC_API_URL` (see `.env.example`) if the API isn't on `http://localhost:8000`.

Sign in on `/login` with the demo account shown there, or create your own.

## Check

```powershell
npm run typecheck
npm run build
```
