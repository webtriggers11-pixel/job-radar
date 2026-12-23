"use client";

import { useState } from "react";
import JobList from "@/components/JobList";

const STATUSES = ["", "new", "scored", "sent", "saved", "skipped", "applied", "interview", "offer", "rejected", "expired", "filtered_out"];
const SOURCES = ["", "greenhouse", "lever", "ashby", "adzuna", "gmail"];

export default function AllJobs() {
  const [status, setStatus] = useState("");
  const [source, setSource] = useState("");
  const [query, setQuery] = useState("");
  const base: Record<string, string> = {};
  if (status) base.status = status;
  if (source) base.source = source;

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">All jobs</h1>
      <div className="flex flex-wrap gap-2">
        <select className="input w-auto" value={status} onChange={(e) => setStatus(e.target.value)}>
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {s ? s.replace("_", " ") : "Any status"}
            </option>
          ))}
        </select>
        <select className="input w-auto" value={source} onChange={(e) => setSource(e.target.value)}>
          {SOURCES.map((s) => (
            <option key={s} value={s}>
              {s || "Any source"}
            </option>
          ))}
        </select>
        <input className="input max-w-sm" placeholder="Search title or company" value={query} onChange={(e) => setQuery(e.target.value)} />
      </div>
      <JobList key={status + source + query} base={base} query={query} />
    </div>
  );
}
