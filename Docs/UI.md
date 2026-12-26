# Dashboard UI Redesign

Goal: in 10 seconds the user knows which jobs to apply to today, why, and what to do next.

Keep the stack: React, Vite, TypeScript, Tailwind. Ask before adding a component library.

## 1. Problems seen on the live site (26 Dec)

- Every card looks the same: all show "75 · Rough", so nothing stands out.
- Internal words confuse: `sent`, `scored`, `Rough`, model names like `groq/openai/gpt-oss-20b`, `score-v3`.
- No clear verdict: the user must judge each job from a one-line reason.
- Key facts are hidden: "years unknown", "India", posting age, and the apply route are small grey text.
- Matched and missing skills are small grey text and hard to scan.
- "Applied" is the brightest button, so it is easy to tap by mistake, and there is no undo.
- No way to paste a full description from the web dashboard.
- Small, low-contrast grey text on a dark background.

## 2. Plain words

| Internal | Show as |
|---|---|
| sent / scored | New |
| saved | Saved for later |
| Rough | Estimated: summary only |
| Full | Full description |
| filtered_out | Not a match |
| title_keyword | Title not a backend role |

Never show model names, prompt versions or database ids.

## 3. Colours and text

- Light theme by default, with a dark-mode toggle. Text contrast at least WCAG AA.
- Body text at least 14 px; secondary text at least 13 px.
- One meaning per colour, used everywhere:
  - green: strong match, matched skill
  - amber: check first, unknown or risky fact
  - red: missing must-have skill, rejection risk
  - grey: weak or inactive
- Works on a phone (360 px wide), because the user often checks on the go.

## 4. Top bar

Left: app name. Middle: navigation. Right: a goal widget:
`HR calls: 0 / 2 · Applied this week: 4`

## 5. Today page

Header: `5 jobs today · 2 strong · 3 check first`, plus the time of the last nightly run.

Job card, top to bottom:

1. Verdict chip, the biggest element:
   - **Strong match**: Full description and score 80+
   - **Check first**: Estimated score, or a known risk
   - **Weak**: everything else
2. Title, company, and score shown as `82` with a small bar split into Technical (x/60) and Screening (y/40). For estimates: `75 (est. 88)` with a tooltip explaining the cap.
3. Fact chips: location · years · salary · posted "2 days ago" · source. Amber when unknown, red when outside the user's range (for example "4–6 yrs").
4. Two columns: ✓ Matches (green chips) and ✗ Missing (red chips). Must-have skills first.
5. Risks (amber list), for example "Asks 3+ years", "AWS required".
6. One line in bold: **Why apply:** ...
7. Apply route label: "Quick apply on LinkedIn", "Company site", or "Email".
8. Buttons:
   - Primary: **Open & apply** (opens the posting in a new tab)
   - Secondary: **Mark applied** (confirm dialog, then a toast with Undo for 10 seconds)
   - **Paste description** (opens a text box, re-scores as Full, then updates the card)
   - **Skip** (asks for a reason from a short list)
   - **Save**

Empty state: "No strong matches today. Last run: 02:00. Check Rejected if you expected a job."

## 6. Job details page

Sections in order: verdict and score breakdown, facts, matches and missing, risks, why apply, full description (collapsed, expandable), history timeline (found, sent, applied, HR call...), notes box.

## 7. Tracker page

Columns or tabs: Applied · HR call · Interview · Offer · Rejected · No response.

Each row: title, company, days since applied, source, and a "Follow up" badge after 7 days with no change. Status changes by dropdown or drag, each with Undo.

Top: response rate this month, for example `2 HR calls from 18 applications (11%)`.

## 8. Not a match (Rejected) page

Group by reason with counts, for example "Too much experience required (42)". Search box. Each row has **Restore**.

## 9. Profile and filters page

Group into cards: About me, Skills, Job filters, Scoring, Sources, Schedule. Next to each setting, one line explaining what it changes. Save button with a success toast.

## 10. Status page

One row per source: last run time, jobs found, errors. Green, amber or red dot. A button to run now.

## 11. Rules

- Loading skeletons instead of blank pages.
- Every destructive or status-changing action has Undo.
- Keyboard: Tab order works; buttons have visible focus.
- Tooltips on every score and label the user may not understand.
- Check every page at 360 px and 1366 px before calling it done.
