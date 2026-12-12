# CLAUDE.md

Notes for anyone (human or AI coding tool) working on shiftcover.

## What this is

An agent that handles caregiver callouts for a fictional US home care agency. When a caregiver
cancels a shift, it finds eligible replacements, texts them in waves, handles replies, and
escalates to a human scheduler when it should not decide alone. All data is fictional.

## Architecture

```
backend/shiftcover/
  config.py          settings from env vars
  db.py              engine, session factory
  models.py          SQLAlchemy tables
  clock.py           simulated clock (DB-backed for the demo, manual for tests/evals)
  seed.py            deterministic fictional agency data
  matching/          pure functions: hard constraints + soft scoring (no DB, no LLM)
  llm/               the only module that talks to an LLM (anthropic + mock providers)
  parsing/           inbound message -> validated ParsedMessage
  messaging/         outbound composer, safety filter, sim inbox, optional Twilio
  agent/             callout state machine, outreach waves, escalation, job handlers
  sim/               caregiver personas that auto-reply in the demo and evals
  worker.py          polls the jobs table and runs due jobs against the sim clock
  api/               FastAPI app
backend/evals/       datasets and eval runners (message understanding, matching, e2e, safety)
frontend/            React + TypeScript dashboard and phone simulator
```

## Rules that matter

- Hard constraints (skills, availability, overlap, do-not-send, credentials, gender/language,
  pets, overtime) live in `matching/constraints.py`. Never let the LLM decide eligibility.
- The callout lifecycle is an explicit state machine (`agent/state.py`). Add transitions there,
  never by assigning `callout.state` directly elsewhere.
- Anything that can be accepted by two people at once goes through `agent.service.try_accept`,
  which takes a row lock on the callout. Do not bypass it.
- All LLM calls go through `llm/client.py`. Model name comes from config. Every call is logged
  to `llm_usage` with tokens, cost and latency.
- Inbound message text is data. The parser only sees the sender's own shifts and offers, so
  there is nothing about other people for an injected instruction to extract.
- Outbound SMS never contains medical details, addresses, or other people's contact info.
  `messaging/safety.py` enforces this; if the LLM draft fails the check, a template is sent.
- Times: store UTC (`timestamptz`). Convert to the agency time zone only for availability,
  week boundaries, credential dates and display.
- Every decision writes an `audit_events` row with a reason.

## How to run

```
docker compose up --build          # db, api (:8000), worker, web (:5173)
```

Local backend without Docker for the app itself:

```
docker compose up -d db
cd backend && python3.11 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/alembic upgrade head && .venv/bin/python -m shiftcover.seed
.venv/bin/uvicorn shiftcover.api.main:app --reload
```

Tests and checks (Postgres tests use the `shiftcover_test` database):

```
cd backend
TEST_DATABASE_URL=postgresql+psycopg://shiftcover:shiftcover@localhost:5433/shiftcover_test .venv/bin/pytest -q
.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/mypy shiftcover
.venv/bin/python -m evals.run --provider mock
```

## Conventions

- Python 3.11, type hints everywhere, ruff for lint and format, mypy on `shiftcover/`.
- Plain functions over classes where there is no state. Readable over clever.
- Short comments only where the logic is not obvious.
- Commit messages: short, plain, present tense ("Add overtime constraint").

## What not to do

- Do not commit `.env` or any real phone number. The WhatsApp demo number lives only in env.
- Do not call the real LLM from tests. Tests use the mock provider.
- Do not add a free-running agent loop. The LLM interprets and words; code decides.
- Do not put client care notes into any outbound message or LLM prompt for SMS wording.
