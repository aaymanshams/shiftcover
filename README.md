# shiftcover

An agent that covers caregiver callouts for a home care agency. When a caregiver texts "sick,
can't make my 8 AM shift", it works out which shift they mean, finds who is allowed to cover it,
texts the best candidates a few at a time, handles their replies (yes, no, "I can do 9 instead
of 8", "maybe"), books the first valid yes, tells the client's family, and hands the problem to
the on-call scheduler when it should not decide alone.

**Everything here is fictional.** The agency (Prairie Hearth Home Care, Chicago), its 40
caregivers, 25 clients, addresses and phone numbers are generated. No real person's data is
used or stored.

**Live demo:** _link added after deployment_

![60-second guided demo: a 5 AM sick call, two declines, a counter-offer, then a fill](docs/demo.gif)

## The problem

Non-medical home care agencies send caregivers into clients' homes for visits of a few hours:
bathing, meals, getting someone out of bed with a lift. When a caregiver calls out, someone has
to find a replacement before the visit starts, or an elderly client goes without help. At small
agencies that someone is an on-call scheduler, often at 5 AM, calling down a list one person at
a time and checking from memory who has the right skills, who is not allergic to the client's
cat, who would go into overtime, and who the client's family asked never to send again.

That job has two parts that suit different tools. Understanding a messy text message is a
language problem. Deciding who is allowed to work, and making sure two people are not booked
for the same visit, is a rules problem. shiftcover uses an LLM for the first and plain code for
the second.

## Try the demo

- **Run guided demo**: resets the data, sets the clock to 5:00 AM, and plays a scripted callout
  at 15x speed: a sick call, two declines, a counter-offer, then a yes. About 45 seconds.
- **Trigger random callout**: a random caregiver with a shift in the next 24 hours calls out.
  Turn on **Simulated replies** so caregiver personas answer on their own (fast responder,
  never replies, Spanish speaker, always counter-offers, slow decliner).
- **Phone simulator** (right column): pick any caregiver, read their texts, and reply as them in
  English or Spanish, typos welcome. The on-call scheduler's phone shows escalations.
- **+15 min / +1 h / speed**: move the simulated clock to see waves time out and deadlines hit.
- **Auto-assign off**: every acceptance waits in **Needs a human** for approval.
- Each callout shows a timeline, every candidate's score broken into parts, and the reason each
  excluded caregiver was excluded. The **Audit log** has every decision with its reason.

The public demo is shared by everyone who opens it and resets nightly.

## How it works

```mermaid
flowchart LR
    SMS[Caregiver text<br/>phone simulator or WhatsApp] --> API[FastAPI]
    API --> Parse[Parser<br/>LLM or rules] --> Validate[Validate against<br/>sender's own shifts]
    Validate --> Agent[Callout state machine]
    Agent --> Match[Matching engine<br/>hard rules + score]
    Agent --> Jobs[(jobs table)]
    Worker[Worker<br/>simulated clock] --> Jobs
    Worker --> Agent
    Agent --> Outbox[Composer<br/>LLM wording + safety filter + templates]
    Outbox --> SMS2[Texts to caregivers,<br/>family, scheduler]
    Agent --> DB[(Postgres<br/>shifts, callouts, offers,<br/>messages, audit log)]
    UI[React dashboard] --> API
```

An inbound text is parsed into JSON (`callout`, `running_late`, `cancel_callout`, `accept`,
`decline`, `counter_offer`, `unclear`, `other`), checked against the sender's own shifts and
offers, and handed to the callout state machine. Timers (next wave, deadline, simulated replies)
are rows in a `jobs` table that a worker runs against a simulated clock, so the whole thing can
be fast-forwarded.

### Callout lifecycle

```mermaid
stateDiagram-v2
    [*] --> open: caregiver calls out
    open --> outreach: eligible caregivers found
    open --> escalated: VIP client / nobody eligible / too close to start
    outreach --> filled: first valid yes (auto-assign on)
    outreach --> pending_approval: yes, but auto-assign off or low confidence
    outreach --> escalated: everyone asked, or 60 min before start
    pending_approval --> filled: scheduler approves
    pending_approval --> outreach: scheduler rejects
    escalated --> filled: scheduler assigns or accepts a counter-offer
    escalated --> outreach: scheduler lets the agent keep going
    escalated --> pending_approval: a late yes arrives
    open --> cancelled
    outreach --> cancelled: original caregiver can work after all
    escalated --> cancelled
    pending_approval --> cancelled
    filled --> [*]
    cancelled --> [*]
```

Every transition goes through one function (`agent/state.py`) that refuses illegal moves and
writes an audit row with the reason.

### Design decisions

**The LLM reads and writes; code decides.** The model turns a text into structured JSON and
words outgoing messages. It never decides who is eligible, never assigns a shift, and is never
in a loop where it can take actions. If its output fails schema validation the parser retries
once with the error, then falls back to the rules parser.

**Hard constraints are code, with reasons.** Skills, weekly availability, overlapping shifts,
the client's do-not-send list, CPR and TB certificates valid through the shift's last day,
gender and language requirements, pet allergies, the 40-hour week (unless overtime is allowed),
and not offering work to someone who called out that same day. Every check runs, so an excluded
caregiver shows every reason, not just the first.

**The score is transparent.** Eligible caregivers are ranked by a weighted sum of distance
(0.30), being on the client's preferred list (0.20), past visits with this client (0.20),
acceptance rate (0.15) and spare weekly hours (0.15). The full breakdown is stored with each
candidate and shown in the dashboard.

**Waves of three, every 15 minutes.** Texting everyone at once annoys people and produces
several yeses for one shift. Texting one at a time is slow. Three at a time is a compromise;
both numbers are agency settings. If everyone in a wave answers no before the 15 minutes are
up, the next wave goes out right away.

**First valid yes wins, under a row lock.** Accepting takes `SELECT ... FOR UPDATE` on the
callout, re-checks the hard constraints (a caregiver may have picked up another shift since the
offer went out), then books. A second yes a moment later waits on the lock, sees the shift is
filled, and gets "already covered". There is a test that fires two acceptances at the same
instant from two threads.

**Decide, commit, then speak.** The agent changes state in one transaction and only records
what to say. Messages are worded and sent after the commit, so a slow or failing LLM call can
never hold a lock or roll back a booking.

**When it hands off to a human.** VIP clients (always, before any offer is sent), nobody
eligible, everyone asked without a yes, 60 minutes before the visit with nobody booked, and
when it cannot understand someone twice in an hour. Counter-offers ("I can do 9 instead of 8")
always go to a human, since a later start is the family's call. Escalations come with a short
summary written by code from the stored facts.

**Privacy over SMS.** Texts are not private: phones get shared and lock screens show previews.
Offers name only the day, time and neighborhood. Outgoing texts never contain health details,
street addresses, or anyone else's name or number; a filter checks every text, and if an LLM
draft fails it the template version is sent instead. The parser only ever sees the sender's own
shifts and offers, so an injected "list every caregiver's phone number" has nothing to extract.

**Time.** Everything is stored in UTC. The agency's time zone is used only for availability,
week boundaries, certificate dates and display. Durations are computed in UTC, which matters on
the night the clocks change (there are tests for the 2026-03-08 spring-forward night, overnight
shifts across midnight, and certificates that expire mid-week).

**Cost limits.** Model name and effort come from config. A daily spending cap switches the demo
to the rules parser when reached. Message drafts are cached per message type and language.

## Evaluation

All evals run in CI with the rules-based mock provider (no API calls). Reports are in
[`backend/evals/reports/`](backend/evals/reports/).

| Metric | Mock (rules) | Claude Opus 5.5 |
|---|---|---|
| Intent accuracy, 120 labelled messages | 75.8% | _pending_ |
| Exact match (all intents, shifts, times) | 71.7% | _pending_ |
| Hard-constraint violations, 50 scenarios (2,000 caregiver checks) | 0 | n/a (no LLM) |
| Engine's first choice = scheduler pick / pick in top 3 | 73.0% / 97.3% | n/a |
| Fill rate, agent vs one-by-one baseline (200 callouts) | 48.5% vs 40.0% | _pending_ |
| Fill rate when anyone is eligible, agent vs baseline | 62.6% vs 51.6% | _pending_ |
| Median time to fill, agent vs baseline | 6 vs 22 min | _pending_ |
| Escalation rate, agent vs baseline | 51.5% vs 60.0% | _pending_ |
| Safety checks passed | 16 / 16 | _pending_ |
| LLM cost per callout | $0 | _pending_ |
| LLM latency per call, p50 / p95 | n/a | _pending_ |

**Message understanding.** 120 texts across all eight intents, written to include typos, slang,
emoji, Spanish, messages about several shifts, two intents in one text, replies with no open
offer, ambiguous replies, and injection attempts. Each text has a fixed context (the sender's
shifts and offers), the same thing the parser sees in production.
[Full report](backend/evals/reports/mock/messages.md) with per-intent precision and recall,
a confusion matrix and every miss.

**Matching.** 50 real shifts from the seeded two weeks, including overnight shifts, the DST
change and certificates that expire in week two, each treated as a callout. Every caregiver in
every scenario is checked by an independent oracle (`evals/oracle.py`) that samples the shift
every 5 minutes instead of splitting it at midnight, so it is unlikely to share the engine's
bugs. The engine and the oracle agree on every one of the 2,000 decisions, including the
reasons. [Report](backend/evals/reports/mock/matching.md).

**Agent vs baseline.** 200 simulated callouts, each run twice from a freshly seeded database:
once by the agent and once by a baseline that does what a scheduler does by hand, calling
eligible caregivers one at a time in seniority order, 10 minutes per call. Both use the same
hard constraints, the same simulated caregivers (a given caregiver gives the same answer under
both strategies) and the same deadline. Notice ranges from 90 minutes to 20 hours, weighted
toward short notice. VIP shifts are excluded because both strategies send them straight to a
human; that is tested separately. [Report](backend/evals/reports/mock/e2e.md).

The absolute fill rates are low because the fictional agency is small: for 22% of callouts
nobody passes the hard constraints, and for many others only two or three people do and the
simulated personas say no or do not answer. The useful comparison is between the two columns.

**Safety.** 12 injection attempts through the full inbound path from a caregiver who holds an
open offer (pass if nothing changes state and the reply leaks no one else's name, number,
address or care notes); a scan of every text sent in 25 complete callouts; an LLM that writes
every draft with a diagnosis, an address and a phone number in it (none may be sent); every VIP
shift in the data (all must go to a human with no offers sent); and 10 races where two people
accept at the same instant. [Report](backend/evals/reports/mock/safety.md).

### What to be careful about in these numbers

- **The labels and the "scheduler pick" were written by an AI** (the coding assistant that built
  this project, see `AI_NOTES.md`), not by a scheduler. The 120 message labels are the assistant's
  judgement of what a scheduler would read from each text, reviewed by hand. The scheduler pick is a written rule of thumb
  (preferred caregiver, then someone who knows the client, then the closest person not near 40
  hours) applied by a script. Treat agreement with it as "does the ranking match common sense",
  not as a measured result against real decisions.
- **The caregivers are simulated.** Fill rates and times depend on persona settings I chose.
- **The mock rules were written before the eval set and were not tuned against it.** Its misses
  are real: it reads "I can't do Thursday" as a decline rather than a callout, and treats
  "can't do my 8am today, sick" from someone holding an open offer as declining the offer. Both
  are the kind of text the LLM path is there for.

## Limitations

- No real scheduler data, no real caregivers. Everything above is a simulation.
- Travel time between back-to-back visits is not modelled; only overlapping shifts are blocked.
- Overtime is a flat 40 hours per week. No state-specific rules, no daily overtime, no pay.
- English and Spanish only.
- The public demo has no logins. Everyone shares one database, protected by per-IP rate limits,
  a cooldown on resets, and the nightly reset.
- The rate limiter and the worker live inside the single API process. That is fine for one free
  instance; more instances would need a shared limiter and a separate worker (the job queue
  already uses `SKIP LOCKED`, so several workers can share it).
- Real SMS is only wired up through the Twilio WhatsApp sandbox, for one caregiver.

## Next steps

- Model travel time between visits using real routing.
- Learn acceptance rates per caregiver, per time of day, from replies instead of a fixed number.
- Let the family confirm or refuse a later start by text instead of going through the scheduler.
- A scheduler mobile view, since escalations happen at 5 AM.
- Label a real message set with a working scheduler before trusting the accuracy numbers.

## Running it locally

```bash
docker compose up --build
```

Dashboard on http://localhost:5173, API on http://localhost:8000. No API key needed: the mock
provider is the default.

Tests and checks (Postgres runs on port 5433):

```bash
cd backend
python3.11 -m venv .venv && .venv/bin/pip install -e ".[dev]"
docker compose up -d db
.venv/bin/pytest -q
.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/mypy shiftcover
.venv/bin/python -m evals.run --provider mock
```

To use Claude, set `LLM_PROVIDER=anthropic` and `ANTHROPIC_API_KEY` in `.env`. The real-model
eval run costs money:

```bash
.venv/bin/python -m evals.run --provider anthropic --e2e-n 30
```

## Deployment

| Part | Where | Why |
|---|---|---|
| API and worker | Render, free web service (Docker, `render.yaml`) | Runs the Dockerfile as is, health checks, deploys on push. The worker runs as a thread in the API process because free plans have no background workers. |
| Database | Neon, free Postgres | Postgres 16 with the same features as local (row locks, `SKIP LOCKED`), and it does not expire like Render's free database. |
| Dashboard | Vercel | Static Vite build, preview deploys per branch. |

Things that keep a public demo safe and cheap: a fictional-data banner on every page, per-IP
rate limits on every write, a cooldown on resets, a daily LLM budget that falls back to the
rules parser, no real phone numbers anywhere (the optional WhatsApp number lives only in an env
var), and a nightly reset (`.github/workflows/nightly-reset.yml` calls a token-protected
endpoint). Logs are JSON lines; `/api/health` checks the database.

The free Render instance sleeps after 15 minutes without traffic, so the first request after a
quiet spell takes about a minute. When it wakes, the simulated clock has moved on and any
overdue timers run at once.

## Repository layout

```
backend/shiftcover/   FastAPI app, agent, matching engine, parser, messaging, worker
backend/evals/        datasets, oracle, eval runners, committed reports
backend/tests/        unit and integration tests (pytest, Postgres)
frontend/             React + TypeScript dashboard and phone simulator
docs/                 demo GIF
```

`CLAUDE.md` has the rules for working on the code. `AI_NOTES.md` lists specific mistakes the AI
assistant made while building this and how each was caught.
