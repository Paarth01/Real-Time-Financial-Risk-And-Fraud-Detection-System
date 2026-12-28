# FinShield: real-time transaction risk monitoring

[![CI](https://github.com/Paarth01/Real-Time-Financial-Risk-And-Fraud-Detection-System/actions/workflows/ci.yml/badge.svg)](https://github.com/Paarth01/Real-Time-Financial-Risk-And-Fraud-Detection-System/actions/workflows/ci.yml)

A full-stack learning project. Transactions are posted to a FastAPI backend
(`POST /api/v1/transactions/`), which scores each one with two rules and an
Isolation Forest. The result is pushed straight to the user's open dashboard
over a WebSocket. The dashboard has no form for entering transactions; the
included simulator generates a steady stream of them for demos, and the
[API section](#api) shows how to post one yourself.

The model is a demonstration. It is trained on synthetic amounts, not on real
fraud data; see [Limitations](#limitations).

## Problem

A fraud check is most useful when it runs as each transaction arrives and the
result reaches the person watching straight away, instead of in a later batch
report.

## How it works

1. A user registers and logs in. The API returns a JWT that expires after 30
   minutes by default.
2. Each new transaction (`POST /api/v1/transactions/`) is scored before it is
   saved, using the fraud engine below.
3. It is stored in PostgreSQL with its status (`completed` or `suspicious`)
   and anomaly score.
4. The API sends it to every dashboard that user has open over a WebSocket
   (`/api/v1/transactions/ws`). The dashboard sends its token as the first
   message, so the token never appears in a URL or a server log.
5. The React dashboard loads the user's 50 most recent transactions, and loads
   them again once the server confirms the socket is registered, so nothing
   saved in between is missed. It then adds each new transaction as it arrives,
   keeping the list newest first with no duplicates.

### Fraud scoring (`backend/services/fraud_service.py`)

The checks run in the order below, and a transaction is flagged when any of
them holds. The amount rule comes first because the model can't score amounts
beyond float32 range.

| Check | Flags when | Score |
| --- | --- | --- |
| Amount rule | the amount is over 10,000 | 1.0 |
| Isolation Forest | the model marks the amount as an outlier **and** it is above the training median (about $152) | the model's anomaly score |
| Velocity rule | the same user already has 3 or more transactions in the last 60 seconds | at least 0.95 |

- **The model.** An Isolation Forest (100 trees, `contamination=0.05`) is
  fitted at startup on 1,000 synthetic amounts drawn from a normal
  distribution (mean 150, s.d. 100), clipped to between $5 and $2,000. It uses
  one feature, the amount.
- **The score.** The anomaly score is the standard Isolation Forest score
  (`-score_samples`), between 0 and 1. Typical amounts score about 0.45–0.58.
  In practice the model flags amounts above about $338.
- **Why one-sided.** Only unusually large amounts are flagged. Clipping the
  training data at $5 leaves the $6–$18 range sparse, so a two-sided check
  would flag small everyday payments.

### Simulator (`backend/simulator.py`)

The simulator logs in as a demo user, registering it if needed, and posts a
transaction every 22–30 seconds:

- **Amounts:** 10% of the regular (non-burst) transactions are
  $5,000–$15,000, half of them from an "Anonymous Proxy" location. The rest,
  and every burst transaction, are $5–$400.
- **Bursts:** 5% of the time it sends a burst of 4 transactions 1–2 seconds
  apart, so the dashboard shows the velocity rule firing.
  - Within one run, normal pacing doesn't trip that rule, as long as each
    request finishes within the simulator's 60-second timeout.
  - Restarting the simulator less than a minute after its last transaction can
    flag up to the first three.
- **Recovery:** it logs in again when its token expires, and it logs and skips
  network errors instead of stopping.

## Tech stack

| Layer | Tools |
| --- | --- |
| Backend | Python, FastAPI, SQLAlchemy 2, PostgreSQL (psycopg2), python-jose (JWT), passlib/bcrypt, scikit-learn |
| Frontend | React 19, Vite 8, React Router 7, axios, lucide-react |
| Tests | pytest |

## Architecture

```mermaid
flowchart LR
    UI["React dashboard"] -- "REST: register, login, list" --> API["FastAPI"]
    SIM["simulator.py"] -- "REST: POST transactions" --> API
    API -- "score: rules + Isolation Forest" --> API
    API <--> DB[("PostgreSQL")]
    API -- "WebSocket: each new transaction" --> UI
```

### API

All routes except the health checks and docs are under `/api/v1`.
`/auth/me` and the REST transaction routes need
`Authorization: Bearer <token>`. The WebSocket takes the token as its first
message instead.

| Method | Path | What it does |
| --- | --- | --- |
| POST | `/api/v1/auth/register` | Create an account from `username`, `email` and `password`. Username: 3–50 letters, digits or `_`. Email: a valid address. Password: 8–128 characters. A username or email that is already taken returns 409. |
| POST | `/api/v1/auth/login` | Return a JWT |
| GET | `/api/v1/auth/me` | The current user's profile |
| POST | `/api/v1/transactions/` | Score, store and broadcast a transaction (`amount` > 0, `transaction_type` `credit` or `debit`, optional `location`) |
| GET | `/api/v1/transactions/?limit=50` | The user's most recent transactions |
| WebSocket | `/api/v1/transactions/ws` | Live feed of the user's new transactions. Send the JWT as the first message within 10 seconds. The server replies `{"type": "ready"}`, then sends each new transaction. A missing or invalid token is closed with code 1008. |
| GET | `/health` | Health check |
| GET | `/docs` | Interactive API docs |

The Authorize button in `/docs` can't log in: it sends a form, but
`/auth/login` expects JSON. To post a transaction by hand, use curl instead:

```bash
TOKEN=$(curl -s -X POST localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username": "<user>", "password": "<password>"}' | python -c "import sys, json; print(json.load(sys.stdin)['access_token'])")

curl -X POST localhost:8000/api/v1/transactions/ \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"amount": 150, "transaction_type": "debit", "location": "Online"}'
```

## Getting started

### Prerequisites

- Python 3.10–3.12; CI tests both ends. The pinned numpy 1.26 and
  scikit-learn 1.3 have no wheels for 3.13 or later.
- Node.js 20.19 or a later 20.x release, or 22.12 or later, as Vite 8
  requires. Node 21 is not supported.
- A PostgreSQL database, either local or hosted. `.env.example` shows a
  Supabase URL.

### Backend

```bash
cd backend
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env              # Windows: copy .env.example .env
                                  # then set DATABASE_URL and SECRET_KEY
uvicorn main:app --reload         # API on http://localhost:8000, docs at /docs
```

- **Tables:** they are created on startup. `python migrate.py` only adds the
  `is_fraud` and `anomaly_score` columns to a database created before they
  existed.
- **Settings:** the values in `backend/config/settings.py` can be overridden in
  `.env`. Change `SECRET_KEY` from its placeholder default. Set `DEBUG=False`
  to stop every SQL statement from being logged.

### Frontend

```bash
cd frontend
npm install
npm run dev                       # http://localhost:5173
```

The frontend calls the API at `http://localhost:8000`, which is hard-coded in
`src/api/axios.js` and `src/pages/DashboardPage.jsx`.

### Simulator

With the API running:

```bash
cd backend
python simulator.py
```

To watch its transactions arrive, log in on the dashboard as the user it
creates (`simulator_bot`; the password is in `simulator.py`).

## Testing

```bash
pip install pytest httpx
python -m pytest backend/tests    # from the repo root
```

There are 29 tests, and they run against a throwaway SQLite database
(`conftest.py`), never your real one.

- **`test_fraud_service.py` (23 tests)** covers:
  - ordinary and unusual amounts;
  - the flag rate on amounts drawn like the training data;
  - the model's own threshold;
  - both rules;
  - the request schema, which rejects infinite and NaN amounts.

  They pass with the pinned scikit-learn 1.3.2 and with 1.10.
- **`test_websocket.py` (6 tests)** runs the app end to end:
  - a socket that sends its token first gets `ready`, then new transactions;
  - an open socket holds no database connection;
  - a socket is unregistered even when it ends with an error;
  - a bad token, no token, or a token in the URL is closed with code 1008.

CI (`.github/workflows/ci.yml`) runs on every push to `main` and every pull
request:

- it runs these tests on Python 3.10 and 3.12;
- it builds the frontend.

## Project structure

```
backend/
  main.py                FastAPI app: CORS, routers, health checks; creates tables
  config/                settings (pydantic-settings, .env) and database engine
  models/                SQLAlchemy models: User, Transaction
  schemas/               Pydantic request/response schemas
  routes/                auth and transaction routes, WebSocket endpoint
  services/              auth (JWT, bcrypt), users, fraud engine
  simulator.py           demo traffic generator
  migrate.py             adds the fraud columns to an older database
  tests/                 fraud engine and live-feed tests
frontend/
  src/pages/             Login, Register, Dashboard
  src/context/           auth state (token in localStorage)
  src/api/               axios client and auth calls
```

## Limitations

- **The model is a demo, not a fraud detector.**
  - It sees one feature, the amount, and is trained on synthetic data.
  - It has not been evaluated on labelled fraud data.
  - It flags the same amounts for every user; there is no per-user baseline.
- **WebSocket connections live in one process's memory.** If the API runs with
  several workers, a dashboard only receives transactions created by the
  worker it is connected to.
- **Tokens are handled simply.**
  - The JWT is stored in `localStorage`, so a cross-site scripting bug could
    read it.
  - There are no refresh tokens.
- **The dashboard's "Active Users" card is a hard-coded placeholder** (1,204,
  "+8.1% this week").
- **Some code is defined but unused.**
  - The `analyst` and `admin` roles and the `require_admin` dependency exist,
    but no route uses them; every user sees only their own transactions.
  - The `pending` and `flagged` statuses are defined but never set.
- **There are no schema migrations.** Tables come from
  `Base.metadata.create_all`, plus `migrate.py`. Alembic is installed but not
  set up.
- **The project is unfinished in other ways:**
  - there is no Docker setup and no license file yet;
  - CI builds the frontend but doesn't lint it, because `npm run lint` reports
    two existing errors in `src/context/AuthContext.jsx`.

## Future work

- Train and evaluate the model on a public labelled dataset, with more features
  (time, location, per-user history), and report precision and recall.
- Fix the two lint errors and add `npm run lint` to CI.
- Move the API URL into a Vite environment variable.
- Fan WebSocket messages out through Redis pub/sub so several workers can
  serve them.
