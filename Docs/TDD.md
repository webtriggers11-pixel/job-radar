# TDD: Job Assistant

Technical design for the requirements in `docs/PRD.md`.

## 1. Stack

| Part | Choice |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, Pydantic; plain SQL migrations (`backend/migrations/`) |
| Database | PostgreSQL 17, external (hf-render server), SSL required |
| Worker | APScheduler and python-telegram-bot in one process |
| AI | Groq first, Gemini as fallback |
| Frontend (Phase 2) | Next.js, TypeScript, Tailwind |
| Deployment | Docker Compose, with Caddy for HTTPS from Phase 2 |
| Tests | pytest |

No Celery or Redis. There is one user and one nightly job.

## 2. Repository

```text
job-assistant/
  CLAUDE.md
  docker-compose.yml
  .gitignore
  docs/            PRD.md  TDD.md  TASKS.md
  backend/
    Dockerfile
    requirements.txt
    migrate.py       migration CLI
    migrations/      manager + auto_generated/*.sql
    app/
      main.py      FastAPI app
      worker.py    scheduler and Telegram bot
      config.py
      db.py
      models.py
      api/         routes (Phase 2)
      sources/     gmail.py  greenhouse.py  lever.py  ashby.py  adzuna.py  workable.py  smartrecruiters.py
      parsers/     naukri.py  linkedin.py  indeed.py  hirist.py
      services/    pipeline.py  dedupe.py  rules.py  scoring.py  actions.py
      llm/         client.py  prompts.py  schemas.py
      telegram/    bot.py  messages.py
    tests/
      fixtures/    cleaned sample emails and API responses
    private/       git-ignored: profile.yaml, raw emails
  frontend/        Phase 2
```

## 3. Processes

- Database: external PostgreSQL 17 (not in Docker Compose), reached with `DATABASE_URL` and `sslmode=require`.
- `worker`: scheduled jobs and the bot. Run exactly one instance.
- `api`: FastAPI on host port 9001. Phase 1 needs only `/health`, bound to localhost.
- `frontend`: from Phase 2, on host port 9002.

The bot uses long polling, so Phase 1 needs no domain or open port.

## 4. Data model

**jobs**

| Column | Notes |
|---|---|
| id | integer primary key |
| fingerprint | unique |
| title, company, location | as received |
| url | original link |
| description | nullable |
| description_level | `full` or `partial` |
| min_exp, max_exp, salary_text | nullable |
| posted_at, first_seen_at | UTC; posted_at nullable |
| apply_type | `job_board`, `company_site`, `email` |
| status | see section 5 |
| reject_reason | nullable |

**job_sources:** id, job_id, source, external_id, url, seen_at. Unique on (source, external_id).

**scores:** id, job_id, total, skills, experience, role, location, matched_skills, missing_skills, reason, technical, screening, estimate, details, model, prompt_version, created_at. Keep old rows; the newest one is current. technical, screening and estimate are empty on scores before score-v4; details holds the parts, mandatory and preferred skills matched and missing, risks and the main language.

**events:** id, job_id, type, data (JSON), created_at. Append only. Records every status change and skip reason.

**deliveries:** id, job_id, sent_on, telegram_message_id. Unique on (job_id, sent_on).

**runs:** id, started_at, finished_at, per-source counts, errors and notes (JSON). `errors` holds real failures only: a source API error, an IMAP login failure, a parser exception on a known sender, a scoring failure. Only these make a run "had problems" in Telegram. `notes` holds the rest, shown on the source's line: a limit reached (Adzuna `max_requests`) and skipped emails (unknown sender, or an alert with no jobs in it). Skipped emails are recorded in `processed_emails` and not read again.

**processed_emails:** message_id unique, source, status, processed_at.

**settings:** single row with filters, schedule times and common answers.

**drafts (Phase 3):** id, job_id, kind, body, approved_at, sent_at.

## 5. Status flow

```text
new -> filtered_out
new -> scored -> sent -> skipped
                      -> saved -> applied
                      -> applied -> hr_call -> interview -> offer
                                                         -> rejected
scored, sent -> filtered_out   (recheck after new filter rules, AI language check)
scored, sent, saved -> expired
filtered_out -> new   (Restore)
```

After `applied` any later step may come directly (an interview invite without an HR call). `applied`, `hr_call` and `interview` can go to `no_response`; `applied` moves there by itself 21 days after applying, in the nightly run. A late reply moves `no_response` on to `hr_call`, `interview`, `offer` or `rejected`. `offer` and `rejected` are final.

All changes go through `services/actions.py`, which checks the transition and writes an event. The bot and API both call it. Repeating an action has no further effect. The dashboard's Undo (30 seconds) writes a reversing event with `undo: true`; dates such as "applied N days ago" and the follow-up clock ignore an undone change.

## 6. Collecting jobs

Each source returns a list of `RawJob`. One source failing must not stop the run.

### Gmail

- IMAP to `imap.gmail.com` using an app password for the alerts inbox only. This needs 2-Step Verification on that account.
- Choose the parser from the original sender and subject. Build these rules from real samples; do not guess sender addresses.
- Readers exist for Indeed (`jobalert.indeed.com`), LinkedIn (`jobalerts-noreply@linkedin.com`) and hirist (`hirist.com`, HTML only: digest, weekly list and single-job layouts). A hirist single-job email with the whole description counts as Full; all other alert jobs are Rough. Naukri has no reader until a job alert sample arrives.
- The Status page shows, per site, emails read in the last run, new jobs, total jobs and failed emails still waiting in the inbox.
- After a successful parse, record the message ID and move the email to Trash.
- If parsing fails, leave the email in place, record the failure and report it in Telegram.
- If a layout parser finds no jobs, try AI extraction from the email text. Accept only links that exist in the email.
- **Never request the job links from the server.** Store them for the user to open.

### Public APIs

| Source | Endpoint |
|---|---|
| Greenhouse | `https://boards-api.greenhouse.io/v1/boards/{company}/jobs?content=true` |
| Lever | `https://api.lever.co/v0/postings/{company}?mode=json` |
| Ashby | `https://api.ashbyhq.com/posting-api/job-board/{company}` |
| Adzuna | `https://api.adzuna.com/v1/api/jobs/in/search/{page}` |

Check each provider's current documentation and terms before implementing. Use timeouts, up to 3 retries with backoff, and a small delay between companies. Adzuna descriptions are excerpts, so mark them `partial`. Adzuna searches each `sources.adzuna.keywords` entry in each of its `locations` (STRATEGY section 2), stops at `max_requests` per run, and refuses CMMS, EAM, Maximo, IFS and SAP as search words.

## 7. Duplicates

1. Match on (source, external_id), taking the ID from the link where possible.
2. Otherwise match on a hash of normalised company, title and city.

When merging, keep all sources and the longest description. If the description changes from partial to full, score again.

## 8. Filter rules

Pure functions, run before AI. Each returns a pass or a reason.

- Older than the maximum age
- Minimum experience above the limit
- Location not allowed and not remote
- Title contains an excluded word, such as intern or Java-only roles
- Blocked company
- Stated maximum salary below the minimum CTC
- STRATEGY section 3 and 10 rules (`services/rules.py`): scam signs, product-specialist roles, wrong primary language (title, or a full description), senior titles unless the range starts at 3 years or less, and the same company and title applied in the last 90 days. Pay whose lowest figure is above 30 LPA only adds to another scam sign; alone it adds a note.
- `python -m app.recheck` runs the rules again on scored and sent jobs after rules change.

**Missing information passes the filter.** It is shown as unknown in the message.

- Required years come from the source, or else from the title and description ("3-5 years of experience"). Only mentions near the word "experience" count.
- Title rule: the title must contain an include word (`filters.title_keywords`) and no exclude word (`filters.excluded_title_words`). Whole words, any case; exclude wins. The reason is `title_keyword`, with the matched word in the event. This keeps the AI calls (Groq free plan: about 100 a day) for real candidates.
- A job the user restores is never rejected by the rules again.
- All values are in `backend/private/profile.yaml` under `filters`.

## 9. Scoring

STRATEGY section 4, prompt `score-v4`. The model only reads the posting: it returns the job's mandatory and preferred skills, role points (0-10), the main language, likely rejection reasons and a one-line reason to apply. Python (`services/fit.py`) works out every other point. Only skills in the profile can match.

| Part | Points | How |
|---|---|---|
| Mandatory skills | 35 | Share of the job's must-haves the profile has; strong and good skills count fully, basic half. None listed: half |
| Preferred skills | 10 | The same share for nice-to-haves. None listed: full points on a full description, half on a summary |
| Role and domain | 15 | AI role 0-10, +5 when the posting mentions ERP, EAM, CMMS, work orders, workflow, enterprise SaaS or manufacturing |
| Experience range | 15 | 15 if the candidate's years are inside the range; 10 if not stated or the range ends below them; 8 if it starts at 3; 0 at 4+ |
| Title match | 10 | 10 Python/Django/FastAPI with backend or developer words; 7 language only; 6 backend; 5 AI or full stack; 3 generic engineer |
| Location and notice | 10 | Location points (10/5/0) x 0.7, plus 3 unless the posting wants immediate joiners or 15 days or less |
| Freshness | 5 | Posted 0-3 days 5; 4-7 days 3; older 0; no date 2 |

Location points: an allowed city (aliases include neighbourhoods; Bengaluru and Bangalore are one city) or remote open to India gives 10. A location that is only the country ("India", "IN") passes the filter but gives 0; it counts as remote only if the location or title says remote. Other vague text such as "Maharashtra" gives 5.

Python adds rejection risks for 3+ years, short notice and Flask-only postings to the model's. When a full description's main language is not Python, the job moves to filtered_out ("wrong primary language"); on a pasted description it is a warning instead. `python -m app.score --rescore-open` scores open jobs again after a prompt change.

Send rule: a job is sent when it scores `scoring.min_score` (default 65) or more. In Telegram a Rough job is labelled "Possible match - paste full description for real score", and a capped score shows the points before the cap, such as "75 (est. 90)".

Rough cap: a job without a full description is capped at `scoring.rough_max_score` (default 75), so Full jobs rank first on a similar match. On equal totals the daily choice puts Full before Rough, then newest first. `python -m app.score --recompute` applies the current location points and cap to stored scores without AI calls and records a `score_adjusted` event.

- Temperature 0. Validate with Pydantic. Retry once on invalid JSON.
- On a rate limit, timeout or second invalid result, use the other provider.
- If both fail, leave the job as `new` for the next run.
- At most `scoring.max_jobs_per_run` AI calls per run, with `scoring.delay_seconds` between calls. The run stops early if every provider is rate limited or three jobs fail in a row.
- Model names come from environment variables.
- Send only skills, experience summary and target roles. Never send name, phone, email, address, employer name, CTC or notice period.
- Treat job text as untrusted data. Put it between delimiters and tell the model to ignore instructions inside it. The model has no tools.

Daily choice: status `scored` or unanswered `sent`, not expired, score at or above the minimum; order by score, then newest; take 5.

## 10. Telegram

- Respond only to `TELEGRAM_CHAT_ID`. Ignore everyone else.
- Callback data is short, such as `a:123`, because Telegram limits it to 64 bytes.
- Escape all job text.
- A reply to a job message containing more than 200 characters is treated as its full description.
- Commands: `/today`, `/run`, `/status`, `/report`, `/pause`, `/resume`. `/report` is the weekly report (also sent on Sundays before the saved list): applications, HR calls, interviews and response rate per source, title group and score band, and suggestions after 15 applications (`services/report.py`). The daily list follows STRATEGY section 7 bands (`delivery.daily_band`).

Example:

```text
82/100 (Full) · Strong match  Python Backend Developer
Example Company, Pune, 2-4 years
Posted 23 Dec · Company site

Technical 52/60 · Screening 30/40
Must-have: has FastAPI, PostgreSQL, Docker; missing Kafka
Nice to have: has none; missing none
Risks: none known
Why apply: Backend API role close to your current work

Open the original posting   (a link)

[Open job] [Applied]
[Skip] [Save for Sunday]
```

## 11. API (Phase 2)

| Method | Path |
|---|---|
| POST | `/api/login`, `/api/logout` |
| GET | `/api/session` (logged in? and the CSRF token) |
| GET | `/api/today`, `/api/tracker`, `/api/rejected/reasons` |
| POST | `/api/run`: Run now. Stores a request in `settings.schedule`; the worker starts it within a minute. 429 while one waits or within 10 minutes of the last run |
| GET | `/api/jobs?status=&source=&q=&reason=&page=` |
| GET | `/api/jobs/{id}` |
| POST | `/api/jobs/{id}/actions` (applied, skip, save, restore, hr_call, interview, offer, rejected, no_response, note, skip_reason, undo) |
| GET, PUT | `/api/settings` |
| GET | `/api/runs`, `/api/stats` |

Login uses an Argon2 password hash and an HttpOnly, Secure, SameSite=Lax cookie signed with `SESSION_SECRET` (14 days). After 5 failed logins in 15 minutes, logins are refused for a while. Changes need the `X-CSRF-Token` header from `/api/login` or `/api/session`.

Dashboard actions use `services/actions.py`, the same as Telegram. Acting on a scored job that Telegram has not sent yet first records it as sent.

Settings: the `settings` row stores the dashboard's edits (`profile` = candidate, `filters` = filters and scoring, `schedule.times`). They override `backend/private/profile.yaml`; sources stay in the YAML. The worker reads them every 30 seconds and moves the schedule within 5 minutes of a change.

Follow-ups: an applied job with no status change for 7 days is shown in the Tracker, and the morning job sends one Telegram reminder for it (event `followup_reminded`).

The dashboard (Next.js) calls `/api` on its own origin; Next.js forwards it to the API. Caddy serves it over HTTPS.

## 12. Email applications (Phase 3)

Default: send from the alerts Gmail by SMTP, with Reply-To and CC set to the main Gmail. This avoids giving the server access to the main inbox. Confirm this choice with the user before building.

Store approval against a hash of the recipient, subject, body and attachment. If any of them changes, ask again. A draft can be sent only once.

## 13. Configuration

```text
DATABASE_URL=
ALERTS_GMAIL_ADDRESS=
ALERTS_GMAIL_APP_PASSWORD=
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
GROQ_API_KEY=
GROQ_MODEL=
GEMINI_API_KEY=
GEMINI_MODEL=
ADZUNA_APP_ID=
ADZUNA_APP_KEY=
TZ=Asia/Kolkata
```

Phase 2 adds `SESSION_SECRET`, `DASHBOARD_PASSWORD_HASH` (make both with `python -m scripts.hash_password`), `DASHBOARD_ADDRESS`, `DASHBOARD_IP` and `DASHBOARD_HTTPS_PORT` for Caddy (HTTPS on the server IP with Caddy's own certificate; no domain), and `COOKIE_SECURE` (default true; false only for plain-http tunnels).

## 14. Reliability and security

- A PostgreSQL advisory lock prevents two nightly runs at once.
- Every step can be run again without duplicate jobs or messages.
- If the server was off at the scheduled time, run when it starts, unless today's run is complete.
- Logs never contain secrets, resume text or email bodies.
- `.env` and `backend/private/` are git-ignored.

## 15. Tests

- Parsers: at least 3 cleaned real emails per site.
- Rules and duplicate detection: table-driven unit tests, including missing values.
- Scoring: mocked providers for success, invalid JSON, rate limit and full failure.
- Actions: every allowed and blocked status change, and double taps.
- Pipeline: full run with mocked sources, run twice, with no duplicates.

Normal tests make no network calls.
