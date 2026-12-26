"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { CardSkeleton } from "@/components/Skeleton";
import { useToast } from "@/components/Toast";
import { useApi } from "@/components/useApi";
import { act, formatDate, notifyJobsChanged, type Job, type Page } from "@/lib/api";
import { plainReason, sourceWord } from "@/lib/words";

// Group names for the reason groups in services/dashboard.py (REASON_GROUPS).
const GROUPS: Record<string, string> = {
  too_old: "Posted too long ago",
  experience: "Too much experience required",
  senior_title: "Senior or lead title",
  title_keyword: "Title has a word you excluded",
  location: "Outside your cities",
  wrong_language: "Main language is not Python",
  product_specialist: "Product specialist, not developer",
  salary: "Salary too low",
  scam: "Looks like a scam",
  blocked_company: "Company you blocked",
  already_applied: "Applied there recently",
  other: "Other reasons",
};

const orderOf = (reason: string) => {
  const i = Object.keys(GROUPS).indexOf(reason);
  return i === -1 ? Object.keys(GROUPS).length : i;
};

function Row({ job, onChanged }: { job: Job; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  async function restore() {
    setBusy(true);
    try {
      await act(job.id, "restore");
      notifyJobsChanged();
      onChanged();
      toast("Restored. It will be scored in the next run.", {
        undo: async () => {
          try {
            await act(job.id, "undo");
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
        <p className="text-[15px] text-zinc-700 dark:text-zinc-200">
          {job.company}
          {job.location && <span className="muted"> · {job.location}</span>}
        </p>
        <p className="text-[15px] text-red-800 dark:text-red-300">{plainReason(job.reject_reason)}</p>
        <p className="muted">
          Found {formatDate(job.first_seen_at)}
          {job.sources.length > 0 && ` · via ${job.sources.map(sourceWord).join(", ")}`}
        </p>
      </div>
      <div className="flex shrink-0 gap-2">
        <a href={job.url} target="_blank" rel="noopener noreferrer" className="btn">
          Open ↗
        </a>
        <button className="btn" disabled={busy} onClick={restore}>
          Restore
        </button>
      </div>
    </li>
  );
}

export default function Rejected() {
  const { data: groups, reload: reloadGroups } = useApi<{ reason: string; count: number }[]>("/api/rejected/reasons");
  const [group, setGroup] = useState("");
  const [typed, setTyped] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);

  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery(typed.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [typed]);

  const params = new URLSearchParams({ status: "filtered_out", page: String(page) });
  if (group) params.set("reason", group);
  if (query) params.set("q", query);
  const { data, error, reload } = useApi<Page<Job>>(`/api/jobs?${params}`);
  const all = groups?.reduce((n, g) => n + g.count, 0) ?? 0;

  function changed() {
    reload();
    reloadGroups();
  }

  function pick(next: string) {
    setGroup(next);
    setPage(1);
  }

  return (
    <div className="space-y-4">
      <header className="space-y-1">
        <h1 className="text-2xl font-bold">Not a match</h1>
        <p className="muted">
          Jobs your filters turned down, before any AI scoring. Restore one to have it scored in the next run; a restored job
          is never filtered again.
        </p>
      </header>

      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Reason">
        {[["", "All", all] as const, ...[...(groups ?? [])]
            // fixed order, so a chip does not jump when its count changes
            .sort((a, b) => orderOf(a.reason) - orderOf(b.reason))
            .map((g) => [g.reason, GROUPS[g.reason] ?? g.reason, g.count] as const)].map(
          ([key, label, count]) => {
            const active = key === group;
            return (
              <button
                key={key || "all"}
                aria-pressed={active}
                onClick={() => pick(key)}
                className={`rounded-full border px-3 py-1.5 text-sm font-medium ${
                  active
                    ? "border-blue-700 bg-blue-700 text-white dark:border-blue-400 dark:bg-blue-400 dark:text-zinc-950"
                    : "border-zinc-300 bg-white text-zinc-800 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100 dark:hover:bg-zinc-800"
                }`}
              >
                {label} <span className={active ? "" : "text-zinc-500 dark:text-zinc-400"}>({count})</span>
              </button>
            );
          },
        )}
      </div>

      <div>
        <label htmlFor="search" className="sr-only">
          Search title or company
        </label>
        <input
          id="search"
          type="search"
          className="input sm:max-w-sm"
          placeholder="Search title or company"
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
        />
      </div>

      {error && <p className="chip chip-red">{error}</p>}
      {!data && !error && (
        <div className="space-y-2">
          <CardSkeleton />
          <CardSkeleton />
        </div>
      )}
      {data && data.items.length === 0 && (
        <p className="card muted">{query ? `Nothing matches "${query}".` : "Nothing here."}</p>
      )}
      {data && data.items.length > 0 && (
        <>
          <p className="muted">
            {data.total} {data.total === 1 ? "job" : "jobs"}
            {group && ` · ${GROUPS[group] ?? group}`}
          </p>
          <ul className="space-y-2">
            {data.items.map((job) => (
              <Row key={job.id} job={job} onChanged={changed} />
            ))}
          </ul>
          {data.pages > 1 && (
            <nav className="flex items-center justify-between gap-2" aria-label="Pages">
              <button className="btn" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                ← Newer
              </button>
              <span className="muted">
                Page {data.page} of {data.pages}
              </span>
              <button className="btn" disabled={page >= data.pages} onClick={() => setPage(page + 1)}>
                Older →
              </button>
            </nav>
          )}
        </>
      )}
    </div>
  );
}
