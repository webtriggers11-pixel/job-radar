"use client";

import Link from "next/link";
import { useState } from "react";
import type { Job } from "@/lib/api";
import JobActions from "./JobActions";
import { FactChips, Risks, ScoreBlock, Skills, VerdictChip, WhyApply } from "./JobParts";

type Props = { job: Job; onChanged: () => void; compact?: boolean };

export default function MatchCard({ job: initial, onChanged, compact = false }: Props) {
  const [job, setJob] = useState(initial);
  return (
    <article className="card space-y-3" aria-labelledby={`job-${job.id}`}>
      <div className="flex items-start justify-between gap-3">
        <VerdictChip job={job} />
        <ScoreBlock job={job} />
      </div>
      <div className="-mt-1">
        <h2 id={`job-${job.id}`} className="text-lg font-semibold leading-snug">
          <Link href={`/jobs/${job.id}`} className="hover:underline">
            {job.title}
          </Link>
        </h2>
        <p className="text-[15px] text-zinc-700 dark:text-zinc-200">{job.company}</p>
      </div>

      <FactChips job={job} />

      {!compact && (
        <>
          <Skills job={job} />
          <Risks risks={job.risks} />
          <WhyApply reason={job.reason} />
        </>
      )}

      <JobActions job={job} onDone={(updated, kind) => (kind === "paste" ? setJob(updated) : onChanged())} />
    </article>
  );
}
