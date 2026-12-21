# App Flow

Who does what, from finding a job to tracking the result. Details are in `PRD.md` and `TDD.md`. If this file disagrees with them, ask the user.

## 1. Overview

```mermaid
flowchart TD
    A[Job alert emails] --> C[Collect jobs]
    B[Career page and job APIs] --> C
    C --> D[Merge duplicates]
    D --> E{Pass fixed rules?}
    E -- No --> F[Filtered out, reason saved]
    F -. Restore .-> E
    E -- Yes --> G[AI scores against resume]
    G --> H{Score 65 or more?}
    H -- No --> I[Kept, not sent]
    H -- Yes --> J[Top 5 sent to Telegram]
    J --> K{User action}
    K -- Skip --> L[Reason saved]
    K -- Save for Sunday --> M[Sunday list]
    K -- Open job --> N[User applies]
    K -- No action --> O[9 PM reminder]
    O --> K
    M --> N
    N --> P[User taps Applied]
    P --> Q[Tracker and 7-day follow-up]
```

## 2. One-time setup (user)

1. Turn on job alerts on the job sites.
2. Filter those alerts in the main Gmail and forward them to the alerts Gmail.
3. Add keys to `.env` on the server.
4. Add profile, common answers and filters. Phase 1 uses `backend/private/profile.yaml`; Phase 2 uses the dashboard.

## 3. Every night (app)

1. Read alert emails and job APIs.
2. Merge duplicates.
3. Reject jobs that fail the rules.
4. Score the rest.
5. From Phase 3, prepare a cover note and answers for good matches.

The app never opens the job links from alert emails.

## 4. Every morning (user, about 10 minutes)

Telegram sends up to 5 jobs at 08:30. For each job:

| Button | Result |
|---|---|
| Open job | Opens the original page |
| Applied | Saves the application and starts the follow-up timer |
| Skip | Asks for a reason |
| Save for Sunday | Adds the job to the Sunday list |

If a score is Rough, the user can reply with the full description to get a new score.

## 5. Applying (user)

| Job type | Steps |
|---|---|
| LinkedIn, Naukri, Indeed, Hirist | Open the job, copy prepared answers if needed, apply on the site, tap Applied |
| Company website | Save for Sunday, open on laptop, copy the Claude prompt, check the filled form, submit, tap Applied |
| Email | Read the draft, tap Send. The app sends it and marks it Applied |

Prepared answers, the Claude prompt and email sending arrive in Phase 3. Until then the user fills these in manually.

## 6. If the user forgets

1. One reminder at 21:00.
2. Jobs with no action can appear again in a later top 5.
3. Jobs expire after 10 days.

## 7. Dashboard (Phase 2, about once a week)

| Screen | User does |
|---|---|
| Today | Same actions as Telegram, on a bigger screen |
| Job details | Reads the description, score and missing skills; adds notes |
| Tracker | Moves jobs to Interview, Offer or Rejected |
| Rejected jobs | Restores any job filtered out by mistake |
| Profile and filters | Updates resume, CTC, notice period, cities and minimum score |

Telegram and the dashboard share the same data, so an action in one appears in the other.

## 8. Improving matches

1. Skip reasons and restored jobs show which filters are wrong.
2. The user changes the filters. The app never changes them by itself.
3. From Phase 3, a report shows which sources and scores get replies.
