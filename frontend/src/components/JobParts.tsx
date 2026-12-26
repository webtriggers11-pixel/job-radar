"use client";

// Pieces of a job shown on both the Today card and the Job details page.
import type { Job } from "@/lib/api";
import { levelWord, sourceWord, timeAgo, VERDICTS } from "@/lib/words";
import Tip from "./Tip";

// ------------------------------------------------------------------ score

const CAP_TIP =
  "Only a summary was available, so the score is capped at 75. Based on the summary it would be {est}. Paste the full description for a real score.";

export function ScoreBlock({ job }: { job: Job }) {
  if (job.score === null) return <span className="muted">Not scored yet</span>;
  const capped = job.estimate !== null && job.estimate > job.score;
  const hasParts = job.technical !== null && job.screening !== null;
  return (
    <div className="flex flex-col items-end gap-1 text-right">
      <div className="flex items-baseline gap-1">
        <span className="text-3xl font-bold leading-none tabular-nums">{job.score}</span>
        {capped && (
          <Tip align="right" text={CAP_TIP.replace("{est}", String(job.estimate))}>
            <span className="text-sm font-medium text-amber-800 underline decoration-dotted dark:text-amber-300">
              (est. {job.estimate})
            </span>
          </Tip>
        )}
      </div>
      {hasParts && (
        <Tip align="right" text="Technical fit (skills, role and domain) is out of 60. Screening (experience, title, location and notice, how recent) is out of 40.">
          <span className="flex flex-col items-end gap-1">
            <span className="flex h-2 w-36 overflow-hidden rounded-full bg-zinc-200 dark:bg-zinc-700" aria-hidden>
              <span className="bg-blue-600 dark:bg-blue-400" style={{ width: `${job.technical}%` }} />
              <span className="bg-violet-500 dark:bg-violet-400" style={{ width: `${job.screening}%` }} />
            </span>
            <span className="muted">
              <span className="whitespace-nowrap">Technical {job.technical}/60</span> ·{" "}
              <span className="whitespace-nowrap">Screening {job.screening}/40</span>
            </span>
          </span>
        </Tip>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ facts

type Fact = { text: string; tone: "grey" | "amber" | "red"; tip?: string };

function facts(job: Job): Fact[] {
  const out: Fact[] = [];
  const placePoints = job.parts.location;
  if (!job.location) out.push({ text: "Location unknown", tone: "amber" });
  else if (placePoints !== undefined && placePoints < 10)
    out.push({ text: job.location, tone: "amber", tip: "Not one of your cities, only the country, or the job wants someone who can join very soon." });
  else out.push({ text: job.location, tone: "grey" });

  if (job.years === null) out.push({ text: "Years not stated", tone: "amber" });
  else if ((job.min_exp ?? 0) >= 4) out.push({ text: job.years, tone: "red", tip: "Asks for more years than you have." });
  else if ((job.min_exp ?? 0) >= 3) out.push({ text: job.years, tone: "amber", tip: "Asks for a little more than your experience." });
  else out.push({ text: job.years, tone: "grey" });

  out.push(job.salary ? { text: job.salary, tone: "grey" } : { text: "Salary not stated", tone: "amber" });

  const age = timeAgo(job.posted_at);
  if (!age) out.push({ text: "Posting date unknown", tone: "amber" });
  else {
    const old = (job.parts.freshness ?? 5) === 0;
    out.push({ text: `Posted ${age}`, tone: old ? "amber" : "grey", tip: old ? "Older than a week: it may have many applicants already." : undefined });
  }

  if (job.sources.length > 0) out.push({ text: `via ${job.sources.map(sourceWord).join(", ")}`, tone: "grey" });
  out.push({
    text: levelWord(job.description_level),
    tone: job.description_level === "full" ? "grey" : "amber",
    tip: job.description_level === "full" ? undefined : "Only a job-alert summary was available. Paste the full description to score it properly.",
  });
  return out;
}

export function FactChips({ job }: { job: Job }) {
  return (
    <ul className="flex flex-wrap gap-1.5" aria-label="Facts">
      {facts(job).map((f) => {
        const chip = <span className={`chip chip-${f.tone}`}>{f.text}</span>;
        return <li key={f.text}>{f.tip ? <Tip text={f.tip}>{chip}</Tip> : chip}</li>;
      })}
    </ul>
  );
}

// ----------------------------------------------------------------- skills

export function Skills({ job }: { job: Job }) {
  const must = job.must_have;
  const nice = job.nice_to_have;
  const anything = must.matched.length + must.missing.length + nice.matched.length + nice.missing.length > 0;
  if (!anything) return <p className="muted">No skills listed in the posting.</p>;
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <div>
        <h3 className="mb-1 text-sm font-semibold text-green-800 dark:text-green-300">✓ Matches</h3>
        <ul className="flex flex-wrap gap-1.5">
          {must.matched.map((s) => (
            <li key={s} className="chip chip-green">{s}</li>
          ))}
          {nice.matched.map((s) => (
            <li key={s} className="chip chip-green opacity-80" title="Nice to have">{s} (nice)</li>
          ))}
          {must.matched.length + nice.matched.length === 0 && <li className="muted">None</li>}
        </ul>
      </div>
      <div>
        <h3 className="mb-1 text-sm font-semibold text-red-800 dark:text-red-300">✗ Missing</h3>
        <ul className="flex flex-wrap gap-1.5">
          {must.missing.map((s) => (
            <li key={s} className="chip chip-red" title="Must have">{s}</li>
          ))}
          {nice.missing.map((s) => (
            <li key={s} className="chip chip-grey" title="Nice to have">{s} (nice)</li>
          ))}
          {must.missing.length + nice.missing.length === 0 && <li className="muted">Nothing missing</li>}
        </ul>
      </div>
    </div>
  );
}

// ------------------------------------------------------------ verdict etc.

export function VerdictChip({ job }: { job: Job }) {
  const verdict = VERDICTS[job.verdict];
  return (
    <Tip text={verdict.tip}>
      <span className={`chip ${verdict.chip} whitespace-nowrap px-3 py-1 text-base font-bold`}>{verdict.label}</span>
    </Tip>
  );
}

export function Risks({ risks }: { risks: string[] }) {
  if (risks.length === 0) return null;
  return (
    <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 dark:border-amber-700 dark:bg-amber-950/50">
      <h3 className="text-sm font-semibold text-amber-900 dark:text-amber-200">Check before applying</h3>
      <ul className="mt-1 list-disc pl-5 text-[15px] text-amber-950 dark:text-amber-100">
        {risks.map((r) => (
          <li key={r}>{r.charAt(0).toUpperCase() + r.slice(1)}</li>
        ))}
      </ul>
    </div>
  );
}

export function WhyApply({ reason }: { reason: string | null }) {
  if (!reason) return null;
  return (
    <p className="text-[15px]">
      <span className="font-bold">Why apply:</span> <span className="font-semibold">{reason}</span>
    </p>
  );
}
