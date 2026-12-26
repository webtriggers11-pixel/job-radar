"use client";

import Link from "next/link";
import { useState } from "react";
import { PageSkeleton } from "@/components/Skeleton";
import Tip from "@/components/Tip";
import { useToast } from "@/components/Toast";
import { useApi } from "@/components/useApi";
import { act, notifyJobsChanged, type Job } from "@/lib/api";
import { sourceWord, statusWord } from "@/lib/words";

type Status = "applied" | "hr_call" | "interview" | "offer" | "rejected" | "no_response";
type Row = Job & {
  applied_at: string | null;
  changed_at: string | null;
  days_since_applied: number | null;
  follow_up: boolean;
};
type Rate = { month: string; applications: number; replies: number; percent: number };
type TrackerData = { columns: Record<Status, Row[]>; rate: Rate };

const TABS: Status[] = ["applied", "hr_call", "interview", "offer", "rejected", "no_response"];
const OUTCOMES = new Set<string>(TABS);

const EMPTY: Record<Status, string> = {
  applied: "No open applications. Mark a job as applied on Today and it shows up here.",
  hr_call: "No HR calls yet. Move an application here when a recruiter calls or writes.",
  interview: "No interviews yet.",
  offer: "No offers yet.",
  rejected: "No rejections.",
  no_response: "Nothing here. Applications with no reply for 21 days move here by themselves.",
};

const FOLLOW_UP_TIP =
  "No change for 7 days or more. A short, polite message to the recruiter or a LinkedIn note often gets a reply.";

function daysText(days: number | null): string {
  if (days === null) return "Applied: date unknown";
  if (days === 0) return "Applied today";
  if (days === 1) return "Applied yesterday";
  return `Applied ${days} days ago`;
}

function RateLine({ rate }: { rate: Rate }) {
  if (rate.applications === 0) return <p className="muted">No applications yet in {rate.month}.</p>;
  return (
    <Tip text="Replies are HR calls, interviews and offers, counted for applications sent this month. An application that got a reply and was later rejected still counts.">
      <p className="text-[15px]">
        <span className="font-semibold">{rate.month}:</span> {rate.replies} {rate.replies === 1 ? "reply" : "replies"} from{" "}
        {rate.applications} {rate.applications === 1 ? "application" : "applications"}{" "}
        <span className="font-semibold">({rate.percent}%)</span>
      </p>
    </Tip>
  );
}

function TrackerRow({ job, onChanged }: { job: Row; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const next = job.actions.filter((a) => OUTCOMES.has(a));

  async function move(target: string) {
    setBusy(true);
    try {
      await act(job.id, target);
      notifyJobsChanged();
      onChanged();
      toast(`Moved to ${statusWord(target)}`, {
        undo: async () => {
          try {
            await act(job.id, "undo");
            notifyJobsChanged();
            onChanged();
            toast("Undone");
          } catch (e) {
            toast(e instanceof Error ? e.message : "Could not undo", { tone: "error" });
          }
        },
      });
    } catch (e) {
      toast(e instanceof Error ? e.message : "Something went wrong", { tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="card flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
      <div className="min-w-0 space-y-1">
        <h3 className="font-semibold leading-snug">
          <Link href={`/jobs/${job.id}`} className="hover:underline">
            {job.title}
          </Link>
        </h3>
        <p className="text-[15px] text-zinc-700 dark:text-zinc-200">{job.company}</p>
        <p className="muted flex flex-wrap items-center gap-x-2 gap-y-1">
          <span>
            {daysText(job.days_since_applied)}
            {job.sources.length > 0 && ` · via ${job.sources.map(sourceWord).join(", ")}`}
          </span>
          {job.follow_up && (
            <Tip text={FOLLOW_UP_TIP}>
              <span className="chip chip-amber">Follow up</span>
            </Tip>
          )}
        </p>
      </div>
      <div className="flex shrink-0 items-center gap-2">
        <a href={job.url} target="_blank" rel="noopener noreferrer" className="btn">
          Open ↗
        </a>
        {next.length > 0 ? (
          <label className="flex items-center gap-2">
            <span className="sr-only">Change status of {job.title}</span>
            <select
              className="input w-auto py-1.5"
              value=""
              disabled={busy}
              onChange={(e) => e.target.value && move(e.target.value)}
            >
              <option value="">Move to…</option>
              {next.map((target) => (
                <option key={target} value={target}>
                  {statusWord(target)}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <span className="chip chip-grey">Final</span>
        )}
      </div>
    </li>
  );
}

export default function Tracker() {
  const { data, error, reload } = useApi<TrackerData>("/api/tracker");
  const [tab, setTab] = useState<Status>("applied");
  if (error) return <p className="chip chip-red">{error}</p>;
  if (!data) return <PageSkeleton />;
  const rows = data.columns[tab];
  const due = TABS.flatMap((s) => data.columns[s]).filter((j) => j.follow_up).length;

  return (
    <div className="space-y-4">
      <header className="space-y-1">
        <h1 className="text-2xl font-bold">Tracker</h1>
        <RateLine rate={data.rate} />
        {due > 0 && (
          <p className="text-[15px]">
            <span className="chip chip-amber">Follow up</span> {due} {due === 1 ? "application has" : "applications have"} had no
            change for a week.
          </p>
        )}
      </header>

      <div role="tablist" aria-label="Application status" className="flex flex-wrap gap-1.5">
        {TABS.map((status) => {
          const active = status === tab;
          const count = data.columns[status].length;
          return (
            <button
              key={status}
              role="tab"
              id={`tab-${status}`}
              aria-selected={active}
              aria-controls="tab-panel"
              onClick={() => setTab(status)}
              className={`shrink-0 rounded-full border px-3 py-1.5 text-sm font-medium ${
                active
                  ? "border-blue-700 bg-blue-700 text-white dark:border-blue-400 dark:bg-blue-400 dark:text-zinc-950"
                  : "border-zinc-300 bg-white text-zinc-800 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100 dark:hover:bg-zinc-800"
              }`}
            >
              {statusWord(status)} <span className={active ? "" : "text-zinc-500 dark:text-zinc-400"}>{count}</span>
            </button>
          );
        })}
      </div>

      <div role="tabpanel" id="tab-panel" aria-labelledby={`tab-${tab}`}>
        {rows.length === 0 ? (
          <p className="card muted">{EMPTY[tab]}</p>
        ) : (
          <ul className="space-y-2">
            {rows.map((job) => (
              <TrackerRow key={`${job.id}-${job.status}`} job={job} onChanged={reload} />
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
