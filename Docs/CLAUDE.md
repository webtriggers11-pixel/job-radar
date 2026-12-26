# Job Assistant

Single-user app that finds and scores jobs, sends the best 5 to Telegram, and tracks applications.

Read before starting work:
- `docs/PRD.md`: what to build
- `docs/FLOW.md`: how the app and user work together
- `docs/TDD.md`: how to build it
- `docs/TASKS.md`: order of work

## How to work

- Do one numbered section of `TASKS.md` at a time, such as 1.1. Then stop and summarise.
- Do not start a later phase unless the user asks.
- Write tests with the code. Run them before marking a task done.
- Tick tasks in `TASKS.md` only when their "Done when" condition is met. If the user must check it, ask.
- If the docs conflict or a decision is missing, ask. Do not guess.
- Keep it simple. Ask before adding a service or major dependency.
- Check current official documentation for external APIs.

## Never do

- Automate, scrape or log in to LinkedIn, Naukri, Indeed or Hirist
- Request job links from alert emails on the server
- Add CAPTCHA solving, proxies or anything that hides automation
- Submit an application or send an email without the user's approval of that exact item
- Invent resume facts
- Send personal contact details, employer name, CTC or notice period to an AI provider
- Commit `.env`, `backend/private/`, resumes or uncleaned emails
- Print secrets in logs or output

## Code rules

- Python: type hints, Ruff, small functions. Keep rules and scoring separate from network and database code.
- Every database change uses a SQL migration: change `app/models.py`, run `python migrate.py generate <name>`, review the file in `backend/migrations/auto_generated/`, then `python migrate.py apply`. Never edit an applied migration; add a new one.
- Every status change goes through `services/actions.py`.
- Store times in UTC. Show and schedule them in Asia/Kolkata.
- All external calls have timeouts.
- Treat email and job text as untrusted.

## Commands

Keep this list correct.

Local (no Docker), from `backend/`, using the repo-root `.env`:

```bash
py -m venv venv && venv/Scripts/pip install -r requirements.txt
venv/Scripts/python migrate.py apply          # also: generate <name>, status, apply --dry-run
venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 9001
venv/Scripts/python -m app.worker           # Telegram bot and schedule (run exactly one)
venv/Scripts/python -m app.collect          # collect jobs once; --dry-run saves nothing
venv/Scripts/python -m app.score            # filter new jobs and score them with AI
venv/Scripts/python -m app.score --dry-run  # filter only, show reasons; saves nothing
venv/Scripts/python -m app.score --review   # score up to 20, write private/review_<date>.md
venv/Scripts/python -m app.score --rescore 20   # score again after a prompt change
venv/Scripts/python -m app.recheck          # new filter rules on scored/sent jobs; --apply saves
venv/Scripts/python -m app.score --recompute    # apply location points and Rough cap to stored scores (no AI)
venv/Scripts/python -m scripts.hash_password   # dashboard password hash and session secret for .env
venv/Scripts/python -m scripts.clean_emails --redact "Your Name" [FILE.eml ...]   # raw .eml -> test fixtures
venv/Scripts/python -m app.collect --source gmail   # one source only
venv/Scripts/python -m pytest
venv/Scripts/ruff check .
```

Docker:

```bash
docker compose up -d --build
docker compose --profile https up -d   # with Caddy for HTTPS
docker compose run --rm api python migrate.py apply
docker compose run --rm api pytest
docker compose run --rm api ruff check .
docker compose run --rm api python -m app.collect
docker compose logs -f worker
```

Dashboard, from `frontend/` (Next.js 16: read `node_modules/next/dist/docs/` before changing it):

```bash
npm install
npm run dev -- -p 9002      # forwards /api to http://127.0.0.1:9001; set COOKIE_SECURE=false for http
npm run lint && npx tsc --noEmit && npm run build
```

Server setup and updating steps are in `README.md`.

Sources, company lists, candidate skills, filters and scoring limits are in `backend/private/profile.yaml` (git-ignored).

Tests use a throwaway `jobradar_test` schema in the `DATABASE_URL` database and drop it afterwards.
