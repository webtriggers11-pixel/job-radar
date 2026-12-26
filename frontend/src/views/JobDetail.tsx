"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import Actions from "@/components/Actions";
import { ScoreBadge, StatusBadge } from "@/components/JobCard";
import { useApi } from "@/components/useApi";
import { act, formatDate, type JobDetail } from "@/lib/api";

function describe(event: JobDetail["history"][number]): string {
  const d = event.data as Record<string, string>;
  if (event.type === "status") {
    const extra = [d.reason, d.detail, d.by === "dashboard" ? "from dashboard" : null].filter(Boolean);
    return `${d.from ?? "start"} → ${d.to}${extra.length ? ` (${extra.join(", ")})` : ""}`;
  }
  if (event.type === "skip_reason") return `skip reason: ${d.reason}`;
  if (event.type === "followup_reminded") return "follow-up reminder sent";
  return event.type.replaceAll("_", " ");
}

export default function JobDetailView() {
  const { id } = useParams<{ id: string }>();
  const { data: job, error, setData } = useApi<JobDetail>(`/api/jobs/${id}`);
  const [notice, setNotice] = useState<string | null>(null);
  const [note, setNote] = useState("");

  if (error) return <p className="text-red-600">{error}</p>;
  if (!job) return <p className="text-sm text-zinc-500">Loading…</p>;

  async function addNote(event: FormEvent) {
    event.preventDefault();
    if (!job) return;
    const result = await act(job.id, "note", { text: note });
    setData(result.job);
    setNote("");
    setNotice(result.notice);
  }

  const score = job.scores[0];

  return (
    <div className="space-y-6">
      <Link href="/" className="text-sm text-zinc-500 hover:underline">
        ← Today
      </Link>
      <header className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-xl font-semibold">{job.title}</h1>
          <StatusBadge status={job.status} />
          <ScoreBadge score={job.score} label={job.label} />
        </div>
        <p className="text-zinc-600 dark:text-zinc-400">
          {job.company} · {job.location ?? "location unknown"} · {job.years ?? "years unknown"}
          {job.salary ? ` · ${job.salary}` : ""}
        </p>
        <p className="text-sm text-zinc-500">
          Posted {formatDate(job.posted_at)} · first seen {formatDate(job.first_seen_at)}
          {job.sent_on.length > 0 && ` · sent ${job.sent_on.join(", ")}`}
          {job.skip_reason && ` · skip reason: ${job.skip_reason}`}
        </p>
        {job.reject_reason && <p className="text-sm">Rejected by filter: {job.reject_reason}</p>}
        <Actions
          job={job}
          onDone={(result) => {
            setData(result.job);
            setNotice(result.notice);
          }}
        />
        {notice && <p className="text-sm text-green-700 dark:text-green-400">{notice}</p>}
      </header>

      {score && (
        <section className="card space-y-2">
          <h2 className="font-semibold">Why this score</h2>
          <p className="text-sm">{score.reason}</p>
          <table className="text-sm">
            <tbody>
              {(
                [
                  ["Skills", score.skills, 50],
                  ["Experience", score.experience, 20],
                  ["Role", score.role, 20],
                  ["Location", score.location, 10],
                ] as const
              ).map(([name, value, max]) => (
                <tr key={name}>
                  <td className="pr-4 text-zinc-500">{name}</td>
                  <td>
                    {value} / {max}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="text-sm">Matches: {score.matched_skills.join(", ") || "none listed"}</p>
          <p className="text-sm">Missing: {score.missing_skills.join(", ") || "none listed"}</p>
          <p className="text-xs text-zinc-500">
            {job.label === "Rough" && "Possible match - paste full description for real score. Rough: scored from a partial description. "}
            {score.model} · {score.prompt_version} · {formatDate(score.created_at, true)}
          </p>
        </section>
      )}

      <section className="card space-y-2">
        <h2 className="font-semibold">Links</h2>
        <ul className="space-y-1 text-sm">
          {job.source_links.map((s) => (
            <li key={s.url + s.source}>
              <a href={s.url} target="_blank" rel="noopener noreferrer" className="underline">
                {s.source}
              </a>{" "}
              <span className="text-zinc-500">seen {formatDate(s.seen_at)}</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="card space-y-2">
        <h2 className="font-semibold">Notes</h2>
        {job.notes.map((n, i) => (
          <p key={i} className="whitespace-pre-wrap text-sm">
            <span className="text-zinc-500">{formatDate(n.created_at, true)}:</span> {n.text}
          </p>
        ))}
        <form onSubmit={addNote} className="flex gap-2">
          <input className="input" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Add a note" maxLength={2000} />
          <button className="btn" disabled={!note.trim()}>
            Save
          </button>
        </form>
      </section>

      <section className="card space-y-2">
        <h2 className="font-semibold">History</h2>
        <ul className="space-y-1 text-sm">
          {job.history.map((e, i) => (
            <li key={i}>
              <span className="text-zinc-500">{formatDate(e.created_at, true)}</span> {describe(e)}
            </li>
          ))}
        </ul>
      </section>

      {job.description && (
        <section className="card space-y-2">
          <h2 className="font-semibold">Description ({job.description_level})</h2>
          {/* Plain text from the posting: rendered as text, never as HTML. */}
          <p className="max-h-[32rem] overflow-y-auto whitespace-pre-wrap text-sm">{job.description}</p>
        </section>
      )}
    </div>
  );
}
