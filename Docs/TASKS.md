# Tasks

Work in order. Finish and use one phase before starting the next.

## Before coding (user)

- [ ] Turn on daily job alerts on Naukri, LinkedIn, Indeed and Hirist
- [ ] Forward only job alert emails from the main Gmail to the alerts Gmail
- [x] Turn on 2-Step Verification for the alerts Gmail and create an app password
- [x] Create a Telegram bot with BotFather and get your chat ID
- [ ] Create new Groq and Gemini keys if the old ones were ever shared
- [x] Get a free Adzuna app ID and key
- [ ] Save at least 3 alert emails per site as `.eml` in `backend/private/raw_emails/`
- [x] Decide minimum CTC and notice period (cities: PRD defaults unless changed)
- [ ] List 20-30 companies you want to follow

## Phase 1: daily jobs on Telegram

### 1.1 Setup
- [x] Create the repository structure, Docker Compose, `.env` and `.gitignore`
- [x] Add config, database, models and first migration
- [x] Add `/health` and the pytest setup

**Done when:** `docker compose up` starts everything and tests pass.

### 1.2 Public job sources
- [x] Add `RawJob` and the source interface
- [x] Add Greenhouse, Lever, Ashby and Adzuna
- [x] Add duplicate detection

**Done when:** running the collector twice creates no duplicates.

### 1.3 Gmail alerts
- [x] Add the script that cleans raw emails into test fixtures
- [x] Add the Gmail reader
- [ ] Add one parser per site, using the real samples (Indeed done; LinkedIn, Naukri, Hirist need samples)
- [x] Add the AI extraction fallback (Groq/Gemini call connected in 1.4)

**Done when:** all sample emails give the correct title, company and link.

### 1.4 Filter and score
- [ ] Add filter rules with stored reasons
- [ ] Add the Groq and Gemini client with fallback
- [ ] Add scoring
- [ ] Add a command that scores 20 real jobs for the user to review

Status: all four built and tested (`python -m app.score --review`); waiting for the user's review.

**Done when:** the user agrees with at least 16 of the 20 results.

### 1.5 Telegram
- [x] Add job messages, buttons and skip reasons
- [x] Add scoring again from a pasted description
- [x] Add commands and the chat ID check

**Done when:** every button updates the database and double taps are safe.

### 1.6 Schedule and deploy
- [ ] Add nightly run, morning message, evening reminder and Sunday list
- [ ] Add run lock, missed-run recovery and failure messages
- [ ] Write server setup steps in `README.md`

Status: all three built and tested locally; waiting for 3 days on the server. (Backups dropped at the user's request.)

**Done when:** it runs on the server for 3 days with no manual help.

**Stop here and use it for 1-2 weeks. Adjust filters before Phase 2.**

## Phase 2: dashboard

- [ ] Add login and API routes
- [ ] Add Today and Job details
- [ ] Add Tracker and follow-up reminders
- [ ] Add Profile and filters
- [ ] Add Rejected jobs with Restore
- [ ] Deploy with HTTPS

Status: all six are built and tested locally (API tests, and the dashboard checked in a browser against the real data). Not ticked yet: waiting for the server deploy with a domain, and for the user to check "Done when" with real Telegram and dashboard actions.

**Done when:** an action in Telegram appears in the dashboard, and the reverse.

## Phase 2b: matching strategy (STRATEGY.md)

Rules come from `Docs/STRATEGY.md`. Build one part at a time, with tests, and show the user after each part.

### 2b.0 Candidate profile
- [x] Update `profile.yaml` from the new resume: headline "Junior Software Developer (Backend)", 2+ years, Django REST Framework, FastAPI, PostgreSQL/MySQL, EAM work orders domain (helped build it from the start)

**Done when:** the profile matches the resume and the user confirms it.

### 2b.1 Hard filters and scam filter (sections 3, 10)
- [x] Primary language: reject "wrong primary language" when the description is mainly Java, Spring Boot, .NET, PHP, Node only or Go only, and Python is missing or minor. Python rule before the AI call; the AI's primary language is a second check after it
- [x] Product-specialist roles: Maximo, SAP, Salesforce, ServiceNow, HxGN/Infor EAM, IFS consultant
- [x] Senior, lead, principal, staff, architect, manager: reject unless the stated range starts at 3 years or less
- [x] Already applied, or the same company and title applied in the last 90 days (any city)
- [x] Scam filter: fee or deposit, personal email or WhatsApp/Telegram as the only way to apply, no company named, "data entry from home" style phrases. Pay whose lowest figure is above 30 LPA only adds to another sign; alone it adds the note "Pay seems high for 2 years - check seniority"
- [x] Every rejection stores its reason and shows under Rejected with Restore
- [x] One-time recheck of scored and sent jobs (`python -m app.recheck --apply`, run 26 Dec: 28 moved)

**Done when:** a test case for every rule passes, and a dry run on the jobs in the database shows the new reasons to the user.

### 2b.2 Search keywords (section 2)
- [x] Replace the Adzuna searches with the 7 keywords from section 2 (each keyword in each allowed city; `max_requests` cap)
- [x] Test that CMMS, EAM, Maximo, IFS and SAP are never used as search terms

Checked 26 Dec: 42 requests, 175 unique jobs, no errors, 32 pass the filters.

**Done when:** one Adzuna run uses only the new keywords and stays within the free limit.

### 2b.3 Scoring: technical 60 + screening 40 (section 4)
- [x] AI returns the job's mandatory and preferred skills, role/domain points, primary language, rejection risks and a reason to apply
- [x] Python computes mandatory (35) and preferred (10) from skills really in the profile, and all of screening (experience 15, title 10, location and notice 10, freshness 5)
- [x] Migration: store technical, screening, the uncapped estimate and the skill lists on each score
- [x] Rough stays capped at 75; show "75 (est. 88)" in Telegram and the dashboard
- [x] Re-score open jobs with the new prompt, within the AI limit per run

- [x] Review fixes (26 Dec): scientist, research and researcher are excluded title words; "must", "required" or "mandatory" in a title adds a "<words> required" risk and takes 10 points off screening
- [ ] Later: one job posted by several recruiters (same title, same city, similar description) shown once

**Done when:** tests pass and the user agrees with at least 16 of 20 re-scored jobs. Done 26 Dec: the user agreed.

### 2b.4 Output per job (section 5)
- [x] Telegram and Job details show: mandatory and preferred skills matched and missing, likely rejection reasons, years, location, posting date, apply type, both score parts, reason to apply, direct link
- [x] A skill is listed as matched only if it is in the profile (scores older than v4 show only what is missing)

Status (26 Dec): built and tested; one real job renders all 7 items. Waiting for the user to see it in real Telegram after the deploy.

**Done when:** one real job shows all 7 items in Telegram and in the dashboard.

### 2b.5 Daily list order (section 7)
- [x] Up to 5: Full >= 80, then Rough with estimate >= 80, then Full 70-79; never weaker jobs
- [x] Show the apply route: "quick apply on LinkedIn/Naukri", "company site" or "email"
- [x] Rough jobs with estimate >= 80 ask for the full description

Status (27 Dec): built; a test for each band and for the order. Waiting for the user to see a morning message in this order after the deploy.

**Done when:** tests cover each band and the morning message follows the order.

### 2b.6 Outcome tracking (section 8)
- [x] Migration: statuses `hr_call` and `no_response`; `applied` -> `hr_call` -> `interview` -> `offer` | `rejected`; `no_response` set automatically 21 days after applying
- [x] Telegram buttons and dashboard Tracker for HR call, Interview, No response
- [x] Sunday weekly report per source, title group and score band: applications, HR calls, interviews, response rate (also `/report`)
- [x] Suggestions after 15+ applications (never applied automatically)

Status (27 Dec): built and tested. Waiting for the user: set a status in Telegram, see it on the dashboard and in `/report`.

**Done when:** a status set in Telegram shows in the dashboard and in the next weekly report.

### 2b.7 New sources (section 9)
- [x] Check the current docs and terms of each provider first (27 Dec: Workable and SmartRecruiters docs read, no terms against reading public postings; Jooble's request format is only given with a key and its site terms forbid copying and bots, so ask Jooble before building it)
- [x] Workable (public account endpoint, full descriptions): India or remote jobs, last 14 days
- [x] SmartRecruiters (public Posting API, full descriptions): India only, last 14 days, descriptions for titles that pass the filter (at most 40 per company)
- [ ] Jooble, after the user adds `JOOBLE_API_KEY` to `.env` and Jooble confirms the API terms; label jobs with their original site

Status (27 Dec): both run live (dry run: Workable 339 jobs, SmartRecruiters 161, no errors) and a test runs each twice with no duplicates. Not ticked: the real two runs need the `runs.notes` migration applied first.
- [ ] Careerjet: later, only if the partner terms allow it

**Done when:** each source runs twice with no duplicates and its jobs show on the Status page.

## Phase 2c: dashboard redesign (UI.md)

Next.js stays (UI.md says Vite; the user chose to keep Next.js). One page at a time, checked at 360 px and 1366 px with the demo schema (`python -m scripts.demo_db`), then shown to the user.

- [x] API for cards: verdict, apply route, score parts, must-have and nice-to-have skills, risks; Undo (`undo` action, 30 s); paste description (`POST /api/jobs/{id}/description`); goal numbers in `/api/stats`
- [x] Shared: light theme with dark toggle, colours by meaning, top bar with goal widget and phone menu, toast with Undo, confirm dialog, tooltips, skeletons
- [x] Today page (approved)
- [x] Job details (approved)
- [x] Tracker, with `hr_call` and `no_response` from 2b.6 (approved)
- [x] Not a match (waiting for the user's review)
- [x] Profile and filters (waiting for the user's review)
- [x] Status, with Run now: a flag the worker checks every minute, one run per 10 minutes (waiting for the user's review)

**Done when:** every page passes the user's review at both widths.

## Phase 3: application help

- [ ] Add cover note and answer drafts
- [ ] Add a check for claims that are not in the profile
- [ ] Add the Copy Claude prompt button
- [ ] Add email drafts and approved sending
- [ ] Add the response rate report

**Done when:** no email can be sent without approval of its exact content.

## Phase 4 (optional): extension

Start only if the condition in PRD section 6, Phase 4 is met.

- [ ] Add a Manifest V3 extension limited to Greenhouse, Lever and Ashby
- [ ] Add the Fill button and highlight fields that need review
- [ ] Test that it cannot submit or run on other sites
