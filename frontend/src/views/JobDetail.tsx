"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { SKIP_REASONS } from "@/components/Actions";
import JobActions from "@/components/JobActions";
import { FactChips, Risks, ScoreBlock, Skills, VerdictChip, WhyApply } from "@/components/JobParts";
import { PageSkeleton } from "@/components/Skeleton";
import Tip from "@/components/Tip";
import { useToast } from "@/components/Toast";
import { useApi } from "@/components/useApi";
import { act, formatDate, type JobDetail, type ScoreRow } from "@/lib/api";
import { plainReason, sourceWord, statusWord } from "@/lib/words";

// ------------------------------------------------------------ score parts

type Part = { name: string; value: number | null | undefined; max: number; tip: string };

const TECHNICAL_TIP = "How well your skills and past work fit what the job asks for.";
const SCREENING_TIP = "Whether a recruiter would put you on the shortlist: years, title, place, how recent the posting is.";

function partsOf(score: ScoreRow): { technical: Part[]; screening: Part[] } | null {
  if (score.technical === null) return null;
  const p = score.details.parts ?? {};
  return {
    technical: [
      { name: "Must-have skills", value: p.mandatory, max: 35, tip: "Share of the required skills you have. Strong and good skills count fully, basic ones half." },
      { name: "Nice-to-have skills", value: p.preferred, max: 10, tip: "Share of the optional skills you have." },
      {
        name: p.domain ? "Role and domain (domain bonus)" : "Role and domain",
        value: p.role,
        max: 15,
        tip: "How close the work is to what you have done. Up to 5 extra points when the business area matches yours.",
      },
    ],
    screening: [
      { name: "Experience", value: p.experience, max: 15, tip: "Full points when the years asked fit your experience; fewer when they ask for more." },
      { name: "Job title", value: p.title, max: 10, tip: "How close the title is to the roles you are looking for." },
      { name: "Location and notice", value: p.location, max: 10, tip: "Your cities or remote score highest. Points drop if the job needs someone who can join very soon." },
      { name: "How recent", value: p.freshness, max: 5, tip: "Newer postings get more points: fewer people have applied yet." },
    ],
  };
}

function oldParts(score: ScoreRow): Part[] {
  return [
    { name: "Skills", value: score.skills, max: 50, tip: "How many of the job's skills you have." },
    { name: "Experience", value: score.experience, max: 20, tip: "Whether the years asked fit your experience." },
    { name: "Role", value: score.role, max: 20, tip: "How close the work is to what you have done." },
    { name: "Location", value: score.location, max: 10, tip: "Your cities or remote score highest." },
  ];
}

function PartRows({ parts }: { parts: Part[] }) {
  return (
    <ul className="space-y-2">
      {parts.map((part) => {
        const value = part.value ?? 0;
        return (
          <li key={part.name}>
            <div className="flex items-baseline justify-between gap-2 text-[15px]">
              <Tip text={part.tip}>
                <span className="underline decoration-zinc-400 decoration-dotted underline-offset-4">{part.name}</span>
              </Tip>
              <span className="tabular-nums">
                {part.value ?? "?"} / {part.max}
              </span>
            </div>
            <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-zinc-200 dark:bg-zinc-700" aria-hidden>
              <div
                className={value >= part.max * 0.7 ? "h-full bg-green-600" : value >= part.max * 0.4 ? "h-full bg-amber-500" : "h-full bg-red-500"}
                style={{ width: `${Math.min(100, (value / part.max) * 100)}%` }}
              />
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function ScoreBreakdown({ job, score }: { job: JobDetail; score: ScoreRow }) {
  const parts = partsOf(score);
  const capped = score.estimate !== null && score.estimate > score.total;
  return (
    <section className="card space-y-4" aria-labelledby="breakdown">
      <h2 id="breakdown" className="text-lg font-semibold">
        How the score adds up
      </h2>
      {parts ? (
        <div className="grid gap-6 sm:grid-cols-2">
          <div className="space-y-2">
            <Tip text={TECHNICAL_TIP}>
              <h3 className="font-semibold">Technical fit {score.technical} / 60</h3>
            </Tip>
            <PartRows parts={parts.technical} />
          </div>
          <div className="space-y-2">
            <Tip text={SCREENING_TIP}>
              <h3 className="font-semibold">Screening {score.screening} / 40</h3>
            </Tip>
            <PartRows parts={parts.screening} />
          </div>
        </div>
      ) : (
        <PartRows parts={oldParts(score)} />
      )}
      {capped && (
        <p className="chip chip-amber">
          Adds up to {score.estimate}, shown as {score.total}: scores from a summary are capped at 75.
        </p>
      )}
      <p className="muted">
        Scored {formatDate(score.created_at, true)} from {job.description_level === "full" ? "the full description" : "a job-alert summary"}.
      </p>
    </section>
  );
}

// ------------------------------------------------------------- timeline

const SKIP_WORDS = Object.fromEntries(SKIP_REASONS);

const BY_WORDS: Record<string, string> = {
  dashboard: "on the dashboard",
  telegram: "on Telegram",
  schedule: "automatically",
  recheck: "by the filter check",
  ai: "by the scoring check",
};

type Entry = { at: string | null; text: string; tone?: "green" | "amber" | "red" };

function statusText(d: Record<string, unknown>): Entry["text"] {
  const to = String(d.to);
  const from = d.from ? String(d.from) : null;
  if (d.undo) return `Undone: back to ${statusWord(to)}`;
  switch (to) {
    case "scored":
      return from === "filtered_out" ? "Restored" : "Scored";
    case "sent":
      return "Sent to Telegram";
    case "new":
      return "Restored";
    case "filtered_out":
      return `Moved to Not a match: ${plainReason(d.reason ? String(d.reason) : null)}`;
    case "applied":
      return "Marked applied";
    case "saved":
      return "Saved for later";
    case "skipped":
      return "Skipped";
    default:
      return `Moved to ${statusWord(to)}`;
  }
}

function toneOf(to: unknown): Entry["tone"] {
  if (to === "applied" || to === "hr_call" || to === "interview" || to === "offer") return "green";
  if (to === "rejected" || to === "filtered_out") return "red";
  return undefined;
}

function timeline(job: JobDetail): Entry[] {
  const found = job.sources.length ? ` on ${job.sources.map(sourceWord).join(", ")}` : "";
  const out: Entry[] = [{ at: job.first_seen_at, text: `Found${found}` }];
  const sentEvent = job.history.some((e) => e.type === "status" && e.data.to === "sent");
  if (!sentEvent) job.sent_on.forEach((day) => out.push({ at: day, text: "Sent to Telegram" }));
  for (const e of job.history) {
    const d = e.data;
    let text: string;
    let tone: Entry["tone"];
    if (e.type === "status") {
      text = statusText(d);
      tone = d.undo ? undefined : toneOf(d.to);
      const by = BY_WORDS[String(d.by)];
      if (by && !d.undo) text += ` ${by}`;
    } else if (e.type === "skip_reason") text = `Skip reason: ${(SKIP_WORDS[String(d.reason)] ?? String(d.reason)).toLowerCase()}`;
    else if (e.type === "followup_reminded") text = "Follow-up reminder sent";
    else if (e.type === "description_upgraded") text = `Full description found on ${sourceWord(String(d.source))}`;
    else if (e.type === "description_pasted") text = "You pasted the full description";
    else if (e.type === "score_adjusted") text = `Score changed from ${String(d.from)} to ${String(d.to)}`;
    else text = e.type.replaceAll("_", " ");
    out.push({ at: e.created_at, text, tone });
  }
  return out.sort((a, b) => (a.at ?? "").localeCompare(b.at ?? ""));
}

const DOT = { green: "bg-green-600", amber: "bg-amber-500", red: "bg-red-500" };

function Timeline({ job }: { job: JobDetail }) {
  return (
    <section className="card space-y-3" aria-labelledby="history">
      <h2 id="history" className="text-lg font-semibold">
        History
      </h2>
      <ol className="relative space-y-3 border-l-2 border-zinc-200 pl-5 dark:border-zinc-700">
        {timeline(job).map((entry, i) => (
          <li key={i} className="relative">
            <span
              className={`absolute -left-[27px] top-1.5 h-3 w-3 rounded-full ring-4 ring-white dark:ring-zinc-900 ${entry.tone ? DOT[entry.tone] : "bg-zinc-400"}`}
              aria-hidden
            />
            <p className="text-[15px]">{entry.text}</p>
            <p className="muted">{entry.at ? formatDate(entry.at, entry.at.length > 10) : "date unknown"}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}

// ----------------------------------------------------------- description

// Shorter than this fits in the collapsed preview, so no Show button.
const SHORT_TEXT = 300;

function Description({ job }: { job: JobDetail }) {
  const [open, setOpen] = useState(false);
  if (!job.description) return null;
  const full = job.description_level === "full";
  const short = job.description.length <= SHORT_TEXT;
  return (
    <section className="card space-y-3" aria-labelledby="description">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="description" className="text-lg font-semibold">
          {full ? "Full description" : "Summary from the job alert"}
        </h2>
        {!short && (
          <button className="btn" aria-expanded={open} aria-controls="description-text" onClick={() => setOpen(!open)}>
            {open ? "Hide" : "Show all"}
          </button>
        )}
      </div>
      {!full && <p className="muted">Only a summary was available. Use Paste description above for a real score.</p>}
      {open || short ? (
        // Plain text from the posting: rendered as text, never as HTML.
        <p id="description-text" className="whitespace-pre-wrap text-[15px] leading-relaxed">
          {job.description}
        </p>
      ) : (
        <p id="description-text" className="line-clamp-3 text-[15px] text-zinc-600 dark:text-zinc-300">
          {job.description}
        </p>
      )}
    </section>
  );
}

// ----------------------------------------------------------------- notes

function Notes({ job, onSaved }: { job: JobDetail; onSaved: (job: JobDetail) => void }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const result = await act(job.id, "note", { text: note });
      onSaved(result.job);
      setNote("");
      toast("Note saved");
    } catch (e) {
      toast(e instanceof Error ? e.message : "Could not save the note", { tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card space-y-3" aria-labelledby="notes">
      <h2 id="notes" className="text-lg font-semibold">
        Notes
      </h2>
      {job.notes.length === 0 && <p className="muted">No notes yet. Write who you spoke to, follow-up dates, anything useful.</p>}
      <ul className="space-y-2">
        {job.notes.map((n, i) => (
          <li key={i} className="rounded-lg bg-zinc-50 p-3 dark:bg-zinc-800/60">
            <p className="whitespace-pre-wrap text-[15px]">{n.text}</p>
            <p className="muted mt-1">{formatDate(n.created_at, true)}</p>
          </li>
        ))}
      </ul>
      <form onSubmit={save} className="space-y-2">
        <label htmlFor="new-note" className="sr-only">
          New note
        </label>
        <textarea
          id="new-note"
          className="input min-h-20"
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="Add a note"
          maxLength={2000}
        />
        <button className="btn" disabled={busy || !note.trim()}>
          Save note
        </button>
      </form>
    </section>
  );
}

// ------------------------------------------------------------------ page

export default function JobDetailView() {
  const { id } = useParams<{ id: string }>();
  const { data: job, error, setData } = useApi<JobDetail>(`/api/jobs/${id}`);
  const router = useRouter();

  if (error) return <p className="chip chip-red">{error}</p>;
  if (!job) return <PageSkeleton />;
  const score = job.scores[0];
  const otherLinks = job.source_links.filter((s) => s.url !== job.url);

  return (
    <div className="space-y-4">
      {/* Back to the list this job was opened from; Today when opened directly. */}
      <Link
        href="/"
        className="muted hover:underline"
        onClick={(e) => {
          if (window.history.length > 1) {
            e.preventDefault();
            router.back();
          }
        }}
      >
        ← Back
      </Link>

      <section className="card space-y-4" aria-labelledby="job-title">
        <div className="flex items-start justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <VerdictChip job={job} />
            <span className="chip chip-grey">{statusWord(job.status)}</span>
          </div>
          <ScoreBlock job={job} />
        </div>
        <div className="-mt-1">
          <h1 id="job-title" className="text-xl font-bold leading-snug sm:text-2xl">
            {job.title}
          </h1>
          <p className="text-base text-zinc-700 dark:text-zinc-200">{job.company}</p>
        </div>
        {job.status === "filtered_out" && job.reject_reason && (
          <p className="chip chip-red">Not a match: {plainReason(job.reject_reason)}</p>
        )}
        <JobActions job={job} more onDone={(updated) => setData(updated)} />
        {otherLinks.length > 0 && (
          <p className="muted">
            Also posted on:{" "}
            {otherLinks.map((s, i) => (
              <span key={s.url}>
                {i > 0 && ", "}
                <a href={s.url} target="_blank" rel="noopener noreferrer" className="underline">
                  {sourceWord(s.source)} ↗
                </a>
              </span>
            ))}
          </p>
        )}
      </section>

      {score && <ScoreBreakdown job={job} score={score} />}

      <section className="card space-y-4" aria-labelledby="fit">
        <h2 id="fit" className="text-lg font-semibold">
          The job and you
        </h2>
        <FactChips job={job} />
        <Skills job={job} />
        <Risks risks={job.risks} />
        <WhyApply reason={job.reason} />
      </section>
      <Description job={job} />
      <Timeline job={job} />
      <Notes job={job} onSaved={setData} />
    </div>
  );
}
