"use client";

import Link from "next/link";
import MatchCard from "@/components/MatchCard";
import { PageSkeleton } from "@/components/Skeleton";
import { useApi } from "@/components/useApi";
import { formatDate, type Job } from "@/lib/api";

type Run = { finished_at: string | null; started_at: string | null };
type TodayData = {
  jobs: Job[];
  saved: Job[];
  min_score: number;
  counts: { strong: number; check: number; weak: number };
  last_run: Run | null;
};

function lastRunText(run: Run | null): string {
  const at = run?.finished_at ?? run?.started_at;
  return at ? formatDate(at, true) : "not yet";
}

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

export default function Today() {
  const { data, error, reload } = useApi<TodayData>("/api/today");
  if (error) return <p className="chip chip-red">{error}</p>;
  if (!data) return <PageSkeleton />;
  const { counts } = data;
  const summary = [
    plural(data.jobs.length, "job") + " today",
    counts.strong > 0 && `${counts.strong} strong`,
    counts.check > 0 && `${counts.check} check first`,
    counts.weak > 0 && `${counts.weak} weak`,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <div className="space-y-8">
      <section className="space-y-4">
        <header className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <h1 className="text-2xl font-bold">Today</h1>
            <p className="text-[15px] font-medium">{summary}</p>
          </div>
          <p className="muted">Last run: {lastRunText(data.last_run)}</p>
        </header>
        {data.jobs.length === 0 ? (
          <div className="card space-y-1">
            <p className="text-[15px] font-medium">No strong matches today.</p>
            <p className="muted">
              Last run: {lastRunText(data.last_run)}. Check <Link href="/rejected" className="underline">Not a match</Link> if
              you expected a job.
            </p>
          </div>
        ) : (
          data.jobs.map((job) => <MatchCard key={`${job.id}-${job.status}`} job={job} onChanged={reload} />)
        )}
      </section>
      {data.saved.length > 0 && (
        <section className="space-y-3">
          <h2 className="text-lg font-semibold">Saved for later ({data.saved.length})</h2>
          {data.saved.map((job) => (
            <MatchCard key={`${job.id}-${job.status}`} job={job} onChanged={reload} compact />
          ))}
        </section>
      )}
    </div>
  );
}
