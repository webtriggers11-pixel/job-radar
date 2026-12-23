# PRD: Job Assistant

Personal, single-user app. Finds relevant jobs every night, sends the best 5 to Telegram every morning, and tracks applications.

## 1. Problem

- The user works full time and has little time to search or apply.
- He sometimes forgets to apply, so anything he must remember to open will fail.
- He has applied to poorly matched postings and received few calls.

## 2. Goals

| Goal | Measure |
|---|---|
| Little daily effort | 10-15 minutes on weekdays, about 30 minutes on Sunday |
| Relevant jobs only | At least 4 of 5 suggested jobs judged relevant by the user |
| No forgetting | Jobs are pushed to Telegram, with one evening reminder |
| Learn what works | Response rate visible by source and score range |

## 3. Out of scope

- Clicking Apply, filling forms or scraping pages on LinkedIn, Naukri, Indeed or Hirist. Their rules restrict automation, and a blocked account would cost more than the time saved.
- Logging in to any job site or storing job site passwords or cookies.
- Solving CAPTCHAs, rotating proxies or hiding automation.
- Multiple users, payments or a mobile app.

## 4. User and default filters

Python backend developer, about 2.5 years of experience, based in Thane/Mumbai.

All values are editable settings. Items marked TO SET must be filled in by the user.

| Setting | Default |
|---|---|
| Target roles | Python Backend, FastAPI, Django, GenAI Backend |
| Experience | Accept jobs whose minimum is 4 years or less |
| Locations | Mumbai, Navi Mumbai, Thane, Pune, Remote (India) |
| Minimum CTC | Set in `backend/private/profile.yaml` |
| Notice period | Set in `backend/private/profile.yaml` |
| Maximum job age | 10 days |
| Jobs per day | 5 |
| Minimum score | 65 of 100 |
| Blocked companies | Current employer, plus any the user adds |

## 5. Daily flow

| Time (Asia/Kolkata) | Event |
|---|---|
| 02:00 | Collect, remove duplicates, filter, score and prepare |
| 08:30 | Telegram sends up to 5 jobs |
| 21:00 | One reminder, only if jobs from today have no action |
| Sunday 11:00 | Telegram lists saved company website applications |

All times are settings.

## 6. Requirements

### Phase 1: daily jobs on Telegram

1. Read job alerts from a dedicated Gmail inbox.
2. Collect jobs from Greenhouse, Lever and Ashby boards for a configured list of companies, and from the Adzuna API for India.
3. Merge the same job found in several sources.
4. Reject jobs with fixed rules before using AI, and store the reason.
5. Score remaining jobs against the resume. Show matching skills, missing skills and a one-line reason.
6. Label the score **Full** when the whole description was available and **Rough** when only alert text was available.
7. Send up to 5 jobs. Never add weak jobs to reach 5. If there are none, send one short message saying so.
8. Each message has these buttons: Open job, Applied, Skip, Save for Sunday.
9. After Skip, ask for a reason: wrong role, experience, location, salary, company, other.
10. If the user replies to a job message with the full description, score it again and update the result.
11. Jobs with no action stay eligible until they expire.
12. If a source or AI provider fails, continue with the others and report the failure in Telegram.

### Phase 2: dashboard

1. Login for one user.
2. **Today:** current jobs with the same actions as Telegram.
3. **Job details:** description, score breakdown, history and notes.
4. **Tracker:** Applied, Interview, Offer, Rejected.
5. **Profile and filters:** resume text, common answers and every setting in section 4.
6. **Rejected jobs:** shows why each was filtered out, with a Restore action.
7. Follow-up reminder 7 days after applying, if the status has not changed.

### Phase 3: application help

1. Draft a short cover note and answers to common questions, using only facts in the profile.
2. For jobs that accept email: show the complete draft, then send only after the user taps Send.
3. For company websites: a Copy Claude prompt button. The prompt contains the job link and approved answers, and tells Claude to stop before submitting.
4. Response rate report by source, role and score range.

### Phase 4 (optional): form-filling extension

Build only if, after 4 weeks of use, the user completes more than 5 company forms a week and Claude in Chrome is too slow.

1. Works only on Greenhouse, Lever and Ashby application pages.
2. Fills fields when the user clicks Fill. Never submits.
3. Has no permission to run on LinkedIn, Naukri, Indeed or Hirist.

## 7. Rules that always apply

- Nothing is submitted or sent to an employer without the user's action on that specific job.
- AI text never invents skills, experience, employers or numbers.
- Missing profile facts are shown as missing, not guessed.

## 8. Known limits

- Alert emails usually contain little more than title, company, location and link, so their scores are rough.
- Job sites change their email layouts, so parsers will sometimes need fixes.
- Free AI tiers change their limits. A failed score is retried the next night.
