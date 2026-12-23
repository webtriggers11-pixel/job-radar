"use client";

import { useState } from "react";
import { act, type ActionResult, type Job } from "@/lib/api";

const LABELS: Record<string, string> = {
  applied: "Applied",
  skip: "Skip",
  save: "Save",
  restore: "Restore",
  interview: "Interview",
  offer: "Offer",
  rejected: "Rejected",
};

export const SKIP_REASONS: [string, string][] = [
  ["role", "Wrong role"],
  ["exp", "Experience"],
  ["loc", "Location"],
  ["sal", "Salary"],
  ["com", "Company"],
  ["oth", "Other"],
];

type Props = {
  job: Pick<Job, "id" | "actions" | "status">;
  onDone: (result: ActionResult) => void;
};

// The same actions as the Telegram buttons; all go through the API's single action route.
export default function Actions({ job, onDone }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [askReason, setAskReason] = useState(false);

  async function run(action: string, reason?: string) {
    setBusy(true);
    setError(null);
    try {
      const result = await act(job.id, action, reason ? { reason } : {});
      setAskReason(action === "skip" && !reason);
      onDone(result);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed");
    } finally {
      setBusy(false);
    }
  }

  const buttons = job.actions.filter((a) => a in LABELS);
  const showReasons = askReason || (job.status === "skipped" && job.actions.includes("skip_reason"));

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        {buttons.map((action) => (
          <button
            key={action}
            disabled={busy}
            onClick={() => run(action)}
            className={action === "applied" ? "btn-primary" : "btn"}
          >
            {LABELS[action]}
          </button>
        ))}
      </div>
      {showReasons && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-zinc-500">Why skip?</span>
          {SKIP_REASONS.map(([code, label]) => (
            <button key={code} disabled={busy} className="btn" onClick={() => run("skip_reason", code)}>
              {label}
            </button>
          ))}
        </div>
      )}
      {error && <p className="text-sm text-red-600">{error}</p>}
    </div>
  );
}
