"use client";

import JobCard from "@/components/JobCard";
import { useApi } from "@/components/useApi";
import type { Job } from "@/lib/api";

type TodayData = { jobs: Job[]; saved: Job[]; min_score: number };

export default function Today() {
  const { data, error } = useApi<TodayData>("/api/today");
  if (error) return <p className="text-red-600">{error}</p>;
  if (!data) return <p className="text-sm text-zinc-500">Loading…</p>;

  return (
    <div className="space-y-8">
      <section className="space-y-3">
        <div className="flex items-baseline justify-between">
          <h1 className="text-xl font-semibold">Today</h1>
          <span className="text-sm text-zinc-500">best 5 with score ≥ {data.min_score}</span>
        </div>
        {data.jobs.length === 0 ? (
          <p className="card text-sm text-zinc-600">
            No strong matches right now. New jobs are collected and scored every night.
          </p>
        ) : (
          data.jobs.map((job) => <JobCard key={job.id} job={job} />)
        )}
      </section>
      {data.saved.length > 0 && (
        <section className="space-y-3">
          <h2 className="text-lg font-semibold">Saved ({data.saved.length})</h2>
          {data.saved.map((job) => (
            <JobCard key={job.id} job={job} compact />
          ))}
        </section>
      )}
    </div>
  );
}
