"use client";

import { useEffect, useState } from "react";
import { PageSkeleton } from "@/components/Skeleton";
import Tip from "@/components/Tip";
import { useToast } from "@/components/Toast";
import { useApi } from "@/components/useApi";
import { api, formatDate } from "@/lib/api";
import { statusWord, timeAgo } from "@/lib/words";

type State = "green" | "amber" | "red";
type SourceRow = {
  source: string;
  last_run: string | null;
  error: string | null;
  note: string | null; // not a failure: a limit reached, emails skipped
  state: State;
  found?: number;
  new?: number;
  scored?: number;
  filtered?: number;
  failed?: number;
  left_new?: number;
};
type Run = {
  id: number;
  started_at: string;
  finished_at: string | null;
  counts: Record<string, Record<string, number>>;
  errors: Record<string, string>;
  complete: boolean;
};
type GmailSite = {
  site: string;
  reader: boolean;
  emails_last_run: number;
  jobs_last_run: number;
  jobs_total: number;
  failed_waiting: number;
};
type Gmail = {
  configured: boolean;
  last_run: { started_at: string; counts: Record<string, number>; error: string | null; failed_emails: number } | null;
  sites: GmailSite[];
};
type RunNow = { requested_at: string | null; next_allowed_at: string | null };
type Stats = {
  statuses: Record<string, number>;
  sent_today: number;
  followups_due: number;
  paused: boolean;
  gmail: Gmail;
  sources: SourceRow[];
  run_now: RunNow;
};

const NAMES: Record<string, string> = {
  gmail: "Job alert emails",
  adzuna: "Job search (Adzuna)",
  greenhouse: "Careers pages (Greenhouse)",
  lever: "Careers pages (Lever)",
  ashby: "Careers pages (Ashby)",
  workable: "Careers pages (Workable)",
  smartrecruiters: "Careers pages (SmartRecruiters)",
  scoring: "AI scoring",
};
const SITE_NAMES: Record<string, string> = { indeed: "Indeed", linkedin: "LinkedIn", hirist: "Hirist", naukri: "Naukri" };
const DOT: Record<State, string> = { green: "bg-green-600", amber: "bg-amber-500", red: "bg-red-600" };
const STATE_WORDS: Record<State, string> = { green: "Working", amber: "Check", red: "Problem" };
// Status chips in pipeline order (plain words; unknown ones go last).
const ORDER = ["New", "Saved for later", "Applied", "HR call", "Interview", "Offer", "Rejected", "No response", "Skipped", "Not a match", "Expired"];
const STUCK_MINUTES = 3; // the worker checks every minute

function time(iso: string): string {
  return new Date(iso).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" });
}

function when(iso: string | null): string {
  if (!iso) return "never";
  const ago = timeAgo(iso);
  return `${formatDate(iso, true)}${ago === "today" || ago === "yesterday" ? "" : ago ? ` (${ago})` : ""}`;
}

function counts(row: SourceRow): string {
  if (row.source === "scoring") {
    const parts = [`${row.scored ?? 0} scored`, `${row.filtered ?? 0} turned down by filters`];
    if (row.failed) parts.push(`${row.failed} failed`);
    if (row.left_new) parts.push(`${row.left_new} waiting for the next run`);
    return parts.join(" · ");
  }
  return `${row.found ?? 0} found · ${row.new ?? 0} new`;
}

// Plain words for messages the backend writes in English shorthand.
function plainError(message: string): string {
  const m = message.match(/^stopped at (\d+) requests/);
  if (m) return `Stopped at the limit of ${m[1]} searches; the rest run next time.`;
  return message;
}

function stateTip(row: SourceRow): string {
  if (row.state === "red") return "The last run of this source failed. The message below says why.";
  if (row.state === "amber")
    return row.error || row.note?.startsWith("stopped at") ? "It stopped early, but what it found was saved." : "Not run for more than a day and a half.";
  return "The last run worked.";
}

// ------------------------------------------------------------- run now

function RunNowButton({ state, onChanged }: { state: RunNow; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const [now, setNow] = useState(() => Date.now());
  const waiting = state.requested_at !== null;
  const stuck = waiting && now - new Date(state.requested_at!).getTime() > STUCK_MINUTES * 60_000;

  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(() => {
      setNow(Date.now());
      onChanged(); // until the worker picks it up
    }, 15_000);
    return () => clearInterval(timer);
  }, [waiting, onChanged]);

  async function run() {
    setBusy(true);
    try {
      const result = await api.post<{ notice: string }>("/api/run");
      toast(result.notice);
      onChanged();
    } catch (e) {
      toast(e instanceof Error ? e.message : "Could not start a run", { tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  let note = "Finds and scores new jobs now instead of waiting for the night. Takes a few minutes.";
  if (waiting) note = stuck ? "Not started yet. Is the worker running on the server?" : "Requested. It starts within a minute.";
  else if (state.next_allowed_at) note = `One run per 10 minutes. You can start the next at ${time(state.next_allowed_at)}.`;

  return (
    <div className="flex flex-col items-start gap-1 sm:items-end">
      <button className="btn-primary" disabled={busy || waiting || state.next_allowed_at !== null} onClick={run}>
        {waiting ? "Waiting to start…" : "Run now"}
      </button>
      <p className={`muted max-w-72 sm:text-right ${stuck ? "text-amber-800 dark:text-amber-300" : ""}`}>{note}</p>
    </div>
  );
}

// -------------------------------------------------------------- pieces

function Sources({ rows }: { rows: SourceRow[] }) {
  if (rows.length === 0) return <p className="card muted">No runs yet.</p>;
  return (
    <ul className="card divide-y divide-zinc-200 p-0 dark:divide-zinc-800">
      {rows.map((row) => (
        <li key={row.source} className="flex items-start gap-3 p-4">
          <Tip text={stateTip(row)}>
            <span className={`mt-1.5 block h-3 w-3 shrink-0 rounded-full ${DOT[row.state]}`} role="img" aria-label={STATE_WORDS[row.state]} />
          </Tip>
          <div className="min-w-0 flex-1 space-y-0.5">
            <div className="flex flex-wrap items-baseline justify-between gap-x-3">
              <h3 className="font-semibold">{NAMES[row.source] ?? row.source}</h3>
              <span className="muted">Last run {when(row.last_run)}</span>
            </div>
            <p className="text-[15px]">{counts(row)}</p>
            {row.error && (
              <p className={`text-[15px] ${row.state === "red" ? "text-red-700 dark:text-red-300" : "text-amber-800 dark:text-amber-300"}`}>
                {plainError(row.error)}
              </p>
            )}
            {row.note && (
              <p className={`text-[15px] ${row.state === "amber" ? "text-amber-800 dark:text-amber-300" : "muted"}`}>
                {plainError(row.note)}
              </p>
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}

function GmailCard({ gmail }: { gmail: Gmail }) {
  const run = gmail.last_run;
  return (
    <section className="card space-y-3" aria-labelledby="alerts">
      <div>
        <h2 id="alerts" className="text-lg font-semibold">
          Job alert emails by site
        </h2>
        <p className="muted">Alerts forwarded to your alerts inbox, read in each run.</p>
      </div>
      {!gmail.configured && <p className="chip chip-red">Not set up: the alerts inbox address or app password is missing on the server.</p>}
      {gmail.configured && !run && <p className="muted">No run has read the alerts inbox yet.</p>}
      {run && (
        <>
          {run.error && <p className="chip chip-red">Error: {run.error}</p>}
          {run.failed_emails > 0 && (
            <p className="chip chip-amber">{run.failed_emails} emails could not be read; they stay in the inbox.</p>
          )}
          {!run.error && (run.counts.fetched ?? 0) === 0 && (
            <p className="muted">No alert emails in the last run. Check that job alerts are still forwarded to the alerts inbox.</p>
          )}
          <ul className="grid gap-2 sm:grid-cols-2">
            {gmail.sites.map((s) => (
              <li key={s.site} className="rounded-lg border border-zinc-200 p-3 dark:border-zinc-800">
                <p className="font-medium">{SITE_NAMES[s.site] ?? s.site}</p>
                {s.reader ? (
                  <>
                    <p className="text-[15px]">
                      Last run: {s.emails_last_run} emails, {s.jobs_last_run} new jobs
                    </p>
                    <p className="muted">
                      {s.jobs_total} {s.jobs_total === 1 ? "job" : "jobs"} in total
                    </p>
                    {s.failed_waiting > 0 && <p className="chip chip-amber mt-1">{s.failed_waiting} could not be read</p>}
                  </>
                ) : (
                  <p className="muted">No alert email from this site has arrived yet.</p>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function RecentRuns({ runs }: { runs: Run[] }) {
  return (
    <details className="card">
      <summary className="cursor-pointer text-lg font-semibold">Recent runs ({runs.length})</summary>
      <ul className="mt-3 space-y-3">
        {runs.map((run) => {
          const found = Object.entries(run.counts)
            .filter(([k]) => k !== "scoring")
            .reduce((n, [, c]) => n + (c.fetched ?? 0), 0);
          const fresh = Object.entries(run.counts)
            .filter(([k]) => k !== "scoring")
            .reduce((n, [, c]) => n + (c.new ?? 0), 0);
          const scoring = run.counts.scoring;
          return (
            <li key={run.id} className="border-t border-zinc-200 pt-3 first:border-0 first:pt-0 dark:border-zinc-800">
              <p className="font-medium">
                {formatDate(run.started_at, true)}
                {run.finished_at ? `, took ${Math.max(1, Math.round((+new Date(run.finished_at) - +new Date(run.started_at)) / 60_000))} min` : ""}
                {!run.complete && <span className="chip chip-amber ml-2">Did not finish</span>}
              </p>
              <p className="muted">
                {found} found · {fresh} new{scoring ? ` · ${scoring.scored ?? 0} scored` : ""}
              </p>
              {Object.entries(run.errors).map(([source, message]) => (
                <p key={source} className="text-[15px] text-red-700 dark:text-red-300">
                  {NAMES[source] ?? source}: {plainError(message)}
                </p>
              ))}
            </li>
          );
        })}
      </ul>
    </details>
  );
}

// ---------------------------------------------------------------- page

export default function Status() {
  const { data: stats, error, reload } = useApi<Stats>("/api/stats");
  const { data: runs } = useApi<Run[]>("/api/runs");
  if (error) return <p className="chip chip-red">{error}</p>;
  if (!stats) return <PageSkeleton />;
  // Plain words merge some statuses ("New" is scored and sent alike).
  const jobs = Object.entries(
    Object.entries(stats.statuses).reduce<Record<string, number>>((all, [status, n]) => {
      const word = statusWord(status);
      all[word] = (all[word] ?? 0) + n;
      return all;
    }, {}),
  )
    .filter(([, n]) => n > 0)
    .sort(([a], [b]) => ORDER.indexOf(a) - ORDER.indexOf(b));

  return (
    <div className="space-y-4">
      <header className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="space-y-1">
          <h1 className="text-2xl font-bold">Status</h1>
          <p className="text-[15px]">
            Daily messages: <b>{stats.paused ? "paused" : "on"}</b> · sent today: {stats.sent_today} · follow-ups due:{" "}
            {stats.followups_due}
          </p>
        </div>
        <RunNowButton state={stats.run_now} onChanged={reload} />
      </header>

      <section className="space-y-2" aria-labelledby="sources">
        <h2 id="sources" className="text-lg font-semibold">
          Sources
        </h2>
        <Sources rows={stats.sources} />
      </section>

      <GmailCard gmail={stats.gmail} />

      <section className="card space-y-2" aria-labelledby="jobs">
        <h2 id="jobs" className="text-lg font-semibold">
          All jobs by status
        </h2>
        <ul className="flex flex-wrap gap-1.5">
          {jobs.map(([word, n]) => (
            <li key={word} className="chip chip-grey">
              {word}: {n}
            </li>
          ))}
        </ul>
      </section>

      {runs && runs.length > 0 && <RecentRuns runs={runs} />}
    </div>
  );
}
