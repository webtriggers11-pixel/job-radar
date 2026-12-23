"use client";

import { useState } from "react";
import JobList from "@/components/JobList";
import { useApi } from "@/components/useApi";

const NAMES: Record<string, string> = {
  too_old: "Too old",
  experience: "Experience",
  blocked_company: "Blocked company",
  title_keyword: "Title words",
  location: "Location",
  salary: "Salary",
  other: "Other",
};

export default function Rejected() {
  const { data: reasons } = useApi<{ reason: string; count: number }[]>("/api/rejected/reasons");
  const [reason, setReason] = useState("");
  const [query, setQuery] = useState("");
  const base: Record<string, string> = { status: "filtered_out" };
  if (reason) base.reason = reason;

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Rejected by filters</h1>
      <p className="text-sm text-zinc-600 dark:text-zinc-400">
        Restore a job to send it back for scoring. Restored jobs are never filtered again.
      </p>
      <div className="flex flex-wrap gap-2">
        <button className={reason === "" ? "btn-primary" : "btn"} onClick={() => setReason("")}>
          All
        </button>
        {reasons?.map((r) => (
          <button key={r.reason} className={reason === r.reason ? "btn-primary" : "btn"} onClick={() => setReason(r.reason)}>
            {NAMES[r.reason] ?? r.reason} ({r.count})
          </button>
        ))}
      </div>
      <input className="input max-w-sm" placeholder="Search title or company" value={query} onChange={(e) => setQuery(e.target.value)} />
      <JobList key={reason + query} base={base} query={query} />
    </div>
  );
}
