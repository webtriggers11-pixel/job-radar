"use client";

import { useApi } from "@/components/useApi";
import { formatDate } from "@/lib/api";

type Run = {
  id: number;
  started_at: string;
  finished_at: string | null;
  counts: Record<string, Record<string, number>>;
  errors: Record<string, string>;
  complete: boolean;
};
type GmailRun = {
  id: number;
  started_at: string;
  counts: Record<string, number>;
  error: string | null;
  failed_emails: number;
};
type GmailSite = {
  site: string;
  reader: boolean;
  emails_last_run: number;
  jobs_last_run: number;
  jobs_total: number;
  failed_waiting: number;
};
const SITE_NAMES: Record<string, string> = { indeed: "Indeed", linkedin: "LinkedIn", hirist: "Hirist", naukri: "Naukri" };
type Stats = {
  statuses: Record<string, number>;
  sent_today: number;
  followups_due: number;
  paused: boolean;
  last_run: Run | null;
  gmail: { configured: boolean; last_run: GmailRun | null; sites: GmailSite[] };
};

function GmailCard({ gmail }: { gmail: Stats["gmail"] }) {
  const run = gmail.last_run;
  return (
    <section className="card space-y-1 text-sm">
      <h2 className="font-semibold">Gmail alerts</h2>
      {!gmail.configured && <p className="text-red-600">Not set up: the alerts Gmail address or app password is missing in .env.</p>}
      {gmail.configured && !run && <p className="text-zinc-500">No run has read the alerts inbox yet.</p>}
      {run && (
        <>
          <p>
            Last read {formatDate(run.started_at, true)} (run {run.id}): {run.counts.fetched ?? 0} jobs found, {run.counts.new ?? 0} new,{" "}
            {run.counts.merged ?? 0} merged.
          </p>
          {run.error && <p className="text-red-600">Error: {run.error}</p>}
          {run.failed_emails > 0 && <p className="text-amber-600">{run.failed_emails} emails could not be read; they stay in the inbox.</p>}
          {!run.error && (run.counts.fetched ?? 0) === 0 && (
            <p className="text-zinc-500">No alert emails found. Check that job alerts are forwarded to the alerts inbox.</p>
          )}
          <SiteTable sites={gmail.sites} />
        </>
      )}
    </section>
  );
}

function SiteTable({ sites }: { sites: GmailSite[] }) {
  if (!sites.length) return null;
  return (
    <table className="mt-2 w-full text-left">
      <thead className="text-zinc-500">
        <tr>
          <th className="py-1 font-normal">Site</th>
          <th className="font-normal">Emails last run</th>
          <th className="font-normal">New jobs last run</th>
          <th className="font-normal">Jobs in total</th>
          <th className="font-normal">Could not read</th>
        </tr>
      </thead>
      <tbody>
        {sites.map((s) => (
          <tr key={s.site} className="border-t border-zinc-200 dark:border-zinc-800">
            <td className="py-1">{SITE_NAMES[s.site] ?? s.site}</td>
            {s.reader ? (
              <>
                <td>{s.emails_last_run}</td>
                <td>{s.jobs_last_run}</td>
                <td>{s.jobs_total}</td>
                <td className={s.failed_waiting > 0 ? "text-amber-600" : ""}>
                  {s.failed_waiting > 0 ? `${s.failed_waiting} waiting in inbox` : "0"}
                </td>
              </>
            ) : (
              <td colSpan={4} className="text-zinc-500">
                No reader yet: no job alert email from this site has arrived.
              </td>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default function Status() {
  const { data: stats } = useApi<Stats>("/api/stats");
  const { data: runs, error } = useApi<Run[]>("/api/runs");
  if (error) return <p className="text-red-600">{error}</p>;

  return (
    <div className="space-y-6">
      <h1 className="text-xl font-semibold">Status</h1>
      {stats && (
        <section className="card space-y-2 text-sm">
          <p>
            Daily messages: <b>{stats.paused ? "paused" : "on"}</b> · sent today: {stats.sent_today} · follow-ups due:{" "}
            {stats.followups_due}
          </p>
          <div className="flex flex-wrap gap-3">
            {Object.entries(stats.statuses).map(([status, n]) => (
              <span key={status}>
                {status.replace("_", " ")}: <b>{n}</b>
              </span>
            ))}
          </div>
        </section>
      )}
      {stats && <GmailCard gmail={stats.gmail} />}
      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Recent runs</h2>
        {runs?.map((run) => (
          <div key={run.id} className="card space-y-1 text-sm">
            <p>
              <b>Run {run.id}</b> · {formatDate(run.started_at, true)}
              {run.finished_at ? ` → ${formatDate(run.finished_at, true)}` : " (running or stopped)"}
              {!run.complete && " · not complete"}
            </p>
            <ul className="text-zinc-600 dark:text-zinc-400">
              {Object.entries(run.counts).map(([source, counts]) => (
                <li key={source}>
                  {source}:{" "}
                  {Object.entries(counts)
                    .map(([k, v]) => `${k} ${typeof v === "object" ? JSON.stringify(v) : v}`)
                    .join(", ")}
                </li>
              ))}
            </ul>
            {Object.entries(run.errors).map(([source, message]) => (
              <p key={source} className="text-red-600">
                {source}: {message}
              </p>
            ))}
          </div>
        ))}
      </section>
    </div>
  );
}
