"use client";

import { useState } from "react";
import JobCard from "./JobCard";
import { useApi } from "./useApi";
import type { Job, Page } from "@/lib/api";

// Paged list of jobs. `base` holds fixed filters, e.g. {status: "filtered_out"}.
export default function JobList({ base, query = "" }: { base: Record<string, string>; query?: string }) {
  const [page, setPage] = useState(1);
  const params = new URLSearchParams({ ...base, page: String(page) });
  if (query.trim()) params.set("q", query.trim());
  const { data, error } = useApi<Page<Job>>(`/api/jobs?${params}`);

  if (error) return <p className="text-red-600">{error}</p>;
  if (!data) return <p className="text-sm text-zinc-500">Loading…</p>;

  return (
    <div className="space-y-3">
      <p className="text-sm text-zinc-500">{data.total} jobs</p>
      {data.items.map((job) => (
        <JobCard key={job.id} job={job} compact />
      ))}
      {data.pages > 1 && (
        <div className="flex items-center gap-3 text-sm">
          <button className="btn" disabled={page <= 1} onClick={() => setPage(page - 1)}>
            Previous
          </button>
          <span>
            Page {data.page} of {data.pages}
          </span>
          <button className="btn" disabled={page >= data.pages} onClick={() => setPage(page + 1)}>
            Next
          </button>
        </div>
      )}
    </div>
  );
}
