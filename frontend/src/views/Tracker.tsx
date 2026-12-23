"use client";

import JobCard from "@/components/JobCard";
import { useApi } from "@/components/useApi";
import { daysSince, formatDate, type Job } from "@/lib/api";

type TrackerData = Record<"applied" | "interview" | "offer" | "rejected", Job[]>;
const COLUMNS = [
  ["applied", "Applied"],
  ["interview", "Interview"],
  ["offer", "Offer"],
  ["rejected", "Rejected"],
] as const;

export default function Tracker() {
  const { data, error, reload } = useApi<TrackerData>("/api/tracker");
  if (error) return <p className="text-red-600">{error}</p>;
  if (!data) return <p className="text-sm text-zinc-500">Loading…</p>;
  const due = data.applied.filter((j) => j.followup_due);

  return (
    <div className="space-y-6">
      <h1 className="text-xl font-semibold">Tracker</h1>
      {due.length > 0 && (
        <p className="card border-blue-300 text-sm">
          Follow up on {due.length} application{due.length > 1 ? "s" : ""}: no change in 7 days or more. A Telegram reminder is
          sent once per application.
        </p>
      )}
      {COLUMNS.map(([key, label]) => (
        <section key={key} className="space-y-3">
          <h2 className="text-lg font-semibold">
            {label} ({data[key].length})
          </h2>
          {data[key].length === 0 && <p className="text-sm text-zinc-500">None.</p>}
          {data[key].map((job) => (
            <div key={job.id} className="space-y-1">
              {job.applied_at && (
                <p className="text-xs text-zinc-500">
                  Applied {formatDate(job.applied_at)} ({daysSince(job.applied_at)} days ago)
                </p>
              )}
              <JobCard job={job} compact onChange={reload} />
            </div>
          ))}
        </section>
      ))}
    </div>
  );
}
