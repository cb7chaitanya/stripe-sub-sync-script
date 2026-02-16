# Stripe subscription sync

Syncs Stripe subscription status (`active` / `inactive`) to a Postgres `users` table. Idempotent, batched, with retries and advisory locking.

## Setup

```bash
python -m venv venv
source venv/bin/activate  # or venv\Scripts\activate on Windows
pip install -r requirements.txt
cp .env.example .env
# Edit .env: set STRIPE_API_KEY (and DB_* if not using defaults)
```

## Database

Start Postgres (e.g. via Docker):

```bash
docker compose up -d
```

Schema and seed data are in `init-db/`. To add users: `python seed_users.py email1@example.com email2@example.com`.

## Run

```bash
python sync_subscriptions.py
```

Exit code 0 on success; exit code 1 if advisory lock is held by another run or if Stripe errors exceed `STRIPE_ERROR_EXIT_THRESHOLD` (default 0). See script docstring for optional env vars.
