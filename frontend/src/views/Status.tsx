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
type Stats = { statuses: Record<string, number>; sent_today: number; followups_due: number; paused: boolean; last_run: Run | null };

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
