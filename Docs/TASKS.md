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
