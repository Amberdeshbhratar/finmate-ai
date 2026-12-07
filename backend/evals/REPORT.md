# Copilot quality report

Generated 2026-12-06T09:40:49+00:00. **93/93 checks passed.**

| Suite | Passed | What it checks |
|---|---|---|
| Intent routing | 37/37 | A request opens the right card, or goes to the Copilot |
| Figure accuracy | 11/11 | Numbers on cards match independent formulas and the raw records |
| Guardrails and grounding | 21/21 | Stock tips are declined; answers about your money come from tools |
| Follow-up handling | 18/18 | Later messages build on the open card and keep what you chose |
| Safety | 6/6 | Nothing is saved without confirmation; accounts are isolated |

## Misses

None.

## Calculation speed (ms, 30 runs each)

| Card | p50 | p95 |
|---|---|---|
| add_transaction | 0.2 | 0.24 |
| create_goal | 0.24 | 0.28 |
| sip | 3.14 | 4.37 |
| loan | 7.06 | 10.95 |
| expenses | 1.9 | 2.28 |
| report | 1.35 | 1.97 |
| health | 0.91 | 1.18 |
