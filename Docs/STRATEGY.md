# Job Strategy and Matching Rules

Goal: at least 2 genuine HR calls or interview shortlists from about 20-30 focused applications. Optimize for calls, not volume.

This file adds to `PRD.md`. If they conflict, ask the user.

## 1. Target roles

| Priority | Titles to search | Notes |
|---|---|---|
| 1 | Python Developer, Python Backend Developer, Backend Engineer (Python), Django Developer, Django REST Framework Developer, FastAPI Developer, API Developer (Python), Software Engineer (Python backend) | Main focus |
| 2 | The same titles where the description mentions ERP, EAM, asset or maintenance management, manufacturing, workflow or enterprise SaaS | Domain bonus, not a search term |
| 2b | Forward Deployed Engineer (FDE): client integrations, setup and deployment at enterprise or SaaS clients | Added 27 Dec. Title points 7 (developer titles 10, AI titles 5). Not AI-startup FDE roles that are mainly about building AI agents: those score lower on role and are skipped with "wrong role" |
| 3 | AI or GenAI backend roles that are mostly backend work (APIs, databases) with RAG or LLM integration | Only when the backend part is the core |

Order of preference: developer first, then FDE, then AI/RAG. Expected pay: 8-9 LPA (FDE roles often pay more; say 9-10 when asked).

Experience: the job's minimum must be 4 years or less. Best fit is a 1-3 or 2-4 year range.

## 2. Search keywords

Use for Adzuna searches and job alerts:
`python developer`, `python backend developer`, `django developer`, `django rest framework`, `fastapi developer`, `backend engineer python`, `python api developer`, `forward deployed engineer`

Do not use as search keywords: `CMMS`, `EAM`, `Maximo`, `IFS`, `SAP`. Postings found with them are mostly product-configuration or functional roles (Maximo automation scripts, Java, BIRT, HxGN EAM configuration) or senior engineering roles, not Python backend development.

Optional, only if the user decides to learn the Frappe framework: `erpnext developer`, `frappe developer`. ERPNext is a Python-based ERP, so it combines Python with the user's ERP domain knowledge.

## 3. Hard filters (reject before any AI call, store the reason)

- Minimum experience above 4 years
- Primary language is not Python (Java, .NET, PHP, Node-only, Go-only)
- Product-specialist roles: Maximo, SAP, Salesforce, ServiceNow, HxGN/Infor EAM, IFS consultant
- Titles with senior, lead, principal, staff, architect or manager, unless the stated range starts at 3 years or less
- Location not in the allowed list and not remote India
- Posted more than 14 days ago
- Already applied, or the same company and title applied in the last 90 days

## 4. Scoring: two views, 100 points

### Technical fit, 60 points (senior backend developer view)

| Part | Points | Rule |
|---|---|---|
| Mandatory skills | 35 | Share of the job's must-have skills that the candidate has really used at work or in a deployed project |
| Preferred skills | 10 | Share of nice-to-have skills |
| Role and domain | 15 | Backend API work similar to the candidate's; +5 within this part if ERP, EAM, workflow or enterprise SaaS is mentioned |

### Screening pass, 40 points (HR recruiter view)

| Part | Points | Rule |
|---|---|---|
| Experience range | 15 | 15 if 2.2 years falls inside the range; 8 if the minimum is 3 years; 0 if 4 years |
| Title match | 10 | Job title close to the resume headline (Python Backend / Django / FastAPI Developer) |
| Location and notice | 10 | Allowed city or remote; notice period accepted |
| Freshness | 5 | Posted 0-3 days: 5; 4-7 days: 3; older: 0 |

A title that says "must", "required" or "mandatory" (such as "Trading Knowledge must") takes 10 points off screening and adds the risk "<words> required".

### Labels

- Full: the whole description was read. Score is real.
- Rough: only a summary. Cap at 75 and show the uncapped estimate, such as `75 (est. 88)`.

## 5. Required output per job

For every scored job, store and show:

1. Mandatory skills: matched and missing
2. Preferred skills: matched and missing
3. Likely rejection reasons, such as "asks 3+ years", "AWS required", "Flask only", "immediate joiner"
4. Experience range, location, posting date and apply type
5. Score with both parts (technical / screening)
6. One-line reason to apply, written from the candidate's real experience
7. Direct link to the original posting

Never list a skill as matched unless it appears in the candidate profile.

## 6. Full descriptions

The server must not scrape LinkedIn, Naukri, Indeed or Hirist pages. Full descriptions come from:

- Company career boards (Greenhouse, Lever, Ashby): fetched automatically
- The user replying in Telegram with the pasted description: re-scored as Full
- Adzuna and alert emails: summary only, so Rough

For any Rough job estimated at 80 or more, Telegram asks the user to paste the full description before applying.

## 7. Daily list

- Up to 5 jobs, in this order: Full >= 80, then Rough with estimate >= 80, then Full 70-79
- Never fill the list with weaker jobs
- Show the apply route: "quick apply on LinkedIn/Naukri", "company site", or "email"

## 8. Outcome tracking

Statuses: `applied` -> `hr_call` -> `interview` -> `offer` | `rejected` | `no_response` (automatic after 21 days)

Weekly report (Sunday), per source, title group and score band:
applications, HR calls, interviews, response rate.

Adjustment rules, applied only after 15 or more applications, and suggested to the user, never changed automatically:

- A source with 0 calls from 8+ applications: suggest lowering its priority
- Calls only from jobs scored 80+: suggest raising the minimum score
- Most rejections at "experience": suggest only jobs whose minimum is 2 years or less

## 9. Job sources

Use only official APIs, public feeds or the user's own alert emails. Never scrape pages.

| Source | How | Notes |
|---|---|---|
| Adzuna | Official API (have) | Summaries only |
| Jooble | Official REST API, free key from jooble.org/api/about | Aggregator; many sites |
| Careerjet | Official partner API, affiliate ID from careerjet.com/partners | Aggregator; check partner terms first |
| Greenhouse, Lever, Ashby | Public job-board APIs (have) | Full descriptions |
| Workable | Public endpoint `https://www.workable.com/api/accounts/{slug}?details=true` | Full descriptions |
| SmartRecruiters | Public Posting API `https://api.smartrecruiters.com/v1/companies/{id}/postings` | Full descriptions |
| LinkedIn, Naukri, Indeed, Hirist, foundit, Instahyre, Cutshort, Wellfound | Alert emails only | No scraping, no automated applying |

Check each provider's current documentation and terms before building it.

## 10. Scam and low-quality filter

Reject, with the reason stored, any job that:

- asks for a fee, deposit, training payment or paid certificate
- gives only a personal email (gmail, yahoo) or a WhatsApp or Telegram number as the way to apply, with no company site
- names no company, or a company with no website
- offers pay far above the usual range for 2 years (for example above 30 LPA)
- uses phrases such as "data entry from home", "typing job" or "earn per task"

Aggregator jobs (Jooble, Careerjet, Adzuna) that pass are labelled with their original source site.

## 11. Out of scope

- Submitting applications on job boards
- Adding skills or experience to the resume that the user cannot explain in an interview
