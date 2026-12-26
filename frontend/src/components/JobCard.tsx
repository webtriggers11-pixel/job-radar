"use client";

import Link from "next/link";
import { useState } from "react";
import { formatDate, type Job } from "@/lib/api";
import Actions from "./Actions";

export function ScoreBadge({ score, label, estimate = null }: { score: number | null; label: string; estimate?: number | null }) {
  if (score === null) return <span className="text-xs text-zinc-500">not scored</span>;
  const colour =
    score >= 80 ? "bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-100"
    : score >= 65 ? "bg-amber-100 text-amber-800 dark:bg-amber-900 dark:text-amber-100"
    : "bg-zinc-100 text-zinc-700 dark:bg-zinc-800 dark:text-zinc-200";
  return (
    <span className={`rounded px-2 py-0.5 text-xs font-medium ${colour}`} title={`${label} description`}>
      {score}
      {estimate !== null && estimate > score && ` (est. ${estimate})`} · {label}
    </span>
  );
}

export function StatusBadge({ status }: { status: string }) {
  return (
    <span className="rounded bg-zinc-100 px-2 py-0.5 text-xs text-zinc-700 dark:bg-zinc-800 dark:text-zinc-200">
      {status.replace("_", " ")}
    </span>
  );
}

type Props = { job: Job; onChange?: (job: Job) => void; compact?: boolean };

export default function JobCard({ job: initial, onChange, compact }: Props) {
  const [job, setJob] = useState(initial);
  const [notice, setNotice] = useState<string | null>(null);

  return (
    <article className="card space-y-2">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <Link href={`/jobs/${job.id}`} className="font-medium hover:underline">
            {job.title}
          </Link>
          <p className="text-sm text-zinc-600 dark:text-zinc-400">
            {job.company} · {job.location ?? "location unknown"} · {job.years ?? "years unknown"}
            {job.salary ? ` · ${job.salary}` : ""}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {job.followup_due && (
            <span className="rounded bg-blue-100 px-2 py-0.5 text-xs text-blue-800 dark:bg-blue-900 dark:text-blue-100">
              follow up
            </span>
          )}
          <StatusBadge status={job.status} />
          <ScoreBadge score={job.score} label={job.label} estimate={job.estimate} />
        </div>
      </div>
      {!compact && job.reason && <p className="text-sm">{job.reason}</p>}
      {!compact && (job.matched_skills.length > 0 || job.missing_skills.length > 0) && (
        <p className="text-xs text-zinc-600 dark:text-zinc-400">
          {job.matched_skills.length > 0 && <>Matches: {job.matched_skills.join(", ")}. </>}
          {job.missing_skills.length > 0 && <>Missing: {job.missing_skills.join(", ")}.</>}
        </p>
      )}
      {job.reject_reason && <p className="text-xs text-zinc-500">Rejected: {job.reject_reason}</p>}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Actions
          job={job}
          onDone={(result) => {
            setNotice(result.notice);
            setJob(result.job);
            onChange?.(result.job);
          }}
        />
        <div className="flex items-center gap-3 text-xs text-zinc-500">
          <span>{job.sources.join(", ")}</span>
          <span>seen {formatDate(job.first_seen_at)}</span>
          <a href={job.url} target="_blank" rel="noopener noreferrer" className="underline">
            Open posting
          </a>
        </div>
      </div>
      {notice && <p className="text-sm text-green-700 dark:text-green-400">{notice}</p>}
    </article>
  );
}
