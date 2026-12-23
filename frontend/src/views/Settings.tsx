"use client";

import { useState, type FormEvent, type ReactNode } from "react";
import { useApi } from "@/components/useApi";
import { api } from "@/lib/api";

type Candidate = {
  experience_years: number;
  min_ctc_lpa: number | null;
  target_ctc_lpa: number | null;
  notice_period_days: number | null;
  skills: { strong: string[]; good: string[]; basic: string[] };
  experience_summary: string;
  target_roles: string[];
  resume_text: string;
};
type Filters = {
  max_age_days: number;
  max_min_experience: number;
  locations: string[];
  allow_remote_india: boolean;
  excluded_title_words: string[];
  title_keywords: string[];
  blocked_companies: string[];
};
type Scoring = { min_score: number; max_jobs_per_run: number; delay_seconds: number; description_chars: number };
type Schedule = { nightly: string; morning: string; evening: string; sunday: string };
type SettingsData = {
  candidate: Candidate;
  filters: Filters;
  scoring: Scoring;
  schedule: Schedule;
  paused: boolean;
  sources: Record<string, string[]>;
};

const lines = (value: string[]) => value.join("\n");
const parseLines = (text: string) =>
  text
    .split(/\n|,/)
    .map((s) => s.trim())
    .filter(Boolean);

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block space-y-1 text-sm">
      <span className="font-medium">{label}</span>
      {children}
      {hint && <span className="block text-xs text-zinc-500">{hint}</span>}
    </label>
  );
}

function ListField({ label, hint, value, onChange, rows = 4 }: {
  label: string;
  hint?: string;
  value: string[];
  onChange: (v: string[]) => void;
  rows?: number;
}) {
  // Keep the raw text while typing; store the parsed list.
  const [text, setText] = useState(lines(value));
  return (
    <Field label={label} hint={hint ?? "One per line."}>
      <textarea
        className="input font-mono"
        rows={rows}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          onChange(parseLines(e.target.value));
        }}
      />
    </Field>
  );
}

function NumberField({ label, hint, value, onChange, step = 1, optional }: {
  label: string;
  hint?: string;
  value: number | null;
  onChange: (v: number | null) => void;
  step?: number;
  optional?: boolean;
}) {
  return (
    <Field label={label} hint={hint}>
      <input
        type="number"
        step={step}
        className="input"
        value={value ?? ""}
        required={!optional}
        onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}
      />
    </Field>
  );
}

export default function Settings() {
  const { data, error, setData } = useApi<SettingsData>("/api/settings");
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [version, setVersion] = useState(0); // remount list fields after a save

  if (error) return <p className="text-red-600">{error}</p>;
  if (!data) return <p className="text-sm text-zinc-500">Loading…</p>;
  const s = data;

  const setCandidate = (patch: Partial<Candidate>) => setData({ ...s, candidate: { ...s.candidate, ...patch } });
  const setSkills = (patch: Partial<Candidate["skills"]>) => setCandidate({ skills: { ...s.candidate.skills, ...patch } });
  const setFilters = (patch: Partial<Filters>) => setData({ ...s, filters: { ...s.filters, ...patch } });
  const setScoring = (patch: Partial<Scoring>) => setData({ ...s, scoring: { ...s.scoring, ...patch } });
  const setSchedule = (patch: Partial<Schedule>) => setData({ ...s, schedule: { ...s.schedule, ...patch } });

  async function save(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setMessage(null);
    try {
      const { candidate, filters, scoring, schedule, paused } = s;
      const saved = await api.put<SettingsData>("/api/settings", { candidate, filters, scoring, schedule, paused });
      setData(saved);
      setVersion((v) => v + 1);
      setMessage({ ok: true, text: "Saved. The next run uses these settings; schedule changes apply within 5 minutes." });
    } catch (e) {
      setMessage({ ok: false, text: e instanceof Error ? e.message : "Save failed" });
    } finally {
      setSaving(false);
    }
  }

  return (
    <form key={version} onSubmit={save} className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">Profile & filters</h1>
        <button className="btn-primary" disabled={saving}>
          {saving ? "Saving…" : "Save"}
        </button>
      </div>
      {message && <p className={`text-sm ${message.ok ? "text-green-700 dark:text-green-400" : "text-red-600"}`}>{message.text}</p>}

      <section className="card grid gap-4 md:grid-cols-2">
        <h2 className="font-semibold md:col-span-2">Profile</h2>
        <NumberField label="Experience (years)" step={0.5} value={s.candidate.experience_years} onChange={(v) => setCandidate({ experience_years: v ?? 0 })} />
        <NumberField label="Notice period (days)" optional value={s.candidate.notice_period_days} onChange={(v) => setCandidate({ notice_period_days: v })} />
        <NumberField label="Minimum CTC (LPA)" optional step={0.5} value={s.candidate.min_ctc_lpa} onChange={(v) => setCandidate({ min_ctc_lpa: v })} hint="Jobs whose highest stated pay is below this are rejected." />
        <NumberField label="Target CTC (LPA)" optional step={0.5} value={s.candidate.target_ctc_lpa} onChange={(v) => setCandidate({ target_ctc_lpa: v })} />
        <ListField label="Strong skills" value={s.candidate.skills.strong} onChange={(v) => setSkills({ strong: v })} />
        <ListField label="Good skills" value={s.candidate.skills.good} onChange={(v) => setSkills({ good: v })} />
        <ListField label="Basic skills" value={s.candidate.skills.basic} onChange={(v) => setSkills({ basic: v })} />
        <ListField label="Target roles" value={s.candidate.target_roles} onChange={(v) => setCandidate({ target_roles: v })} />
        <div className="md:col-span-2">
          <Field label="Experience summary" hint="Sent to the AI for scoring. No contact details or employer name.">
            <textarea className="input" rows={4} value={s.candidate.experience_summary} onChange={(e) => setCandidate({ experience_summary: e.target.value })} />
          </Field>
        </div>
        <div className="md:col-span-2">
          <Field label="Resume text" hint="Stored for Phase 3 drafts. Not sent to the AI for scoring.">
            <textarea className="input" rows={6} value={s.candidate.resume_text} onChange={(e) => setCandidate({ resume_text: e.target.value })} />
          </Field>
        </div>
      </section>

      <section className="card grid gap-4 md:grid-cols-2">
        <h2 className="font-semibold md:col-span-2">Filters</h2>
        <NumberField label="Maximum job age (days)" value={s.filters.max_age_days} onChange={(v) => setFilters({ max_age_days: v ?? 10 })} />
        <NumberField label="Highest minimum experience (years)" value={s.filters.max_min_experience} onChange={(v) => setFilters({ max_min_experience: v ?? 4 })} hint="Jobs asking for more than this are rejected." />
        <ListField label="Cities" value={s.filters.locations} onChange={(v) => setFilters({ locations: v })} />
        <div className="space-y-4">
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={s.filters.allow_remote_india} onChange={(e) => setFilters({ allow_remote_india: e.target.checked })} />
            Allow remote jobs open to India
          </label>
          <ListField label="Blocked companies" value={s.filters.blocked_companies} onChange={(v) => setFilters({ blocked_companies: v })} rows={3} />
        </div>
        <ListField label="Title must include one of" rows={8} value={s.filters.title_keywords} onChange={(v) => setFilters({ title_keywords: v })} hint="Whole words, any case. One per line." />
        <ListField label="Title must not include" rows={8} value={s.filters.excluded_title_words} onChange={(v) => setFilters({ excluded_title_words: v })} hint="Wins over the include list. One per line." />
      </section>

      <section className="card grid gap-4 md:grid-cols-2">
        <h2 className="font-semibold md:col-span-2">Scoring</h2>
        <NumberField label="Minimum score to send" value={s.scoring.min_score} onChange={(v) => setScoring({ min_score: v ?? 65 })} hint="0 to 100." />
        <NumberField label="Most jobs scored per run" value={s.scoring.max_jobs_per_run} onChange={(v) => setScoring({ max_jobs_per_run: v ?? 60 })} />
      </section>

      <section className="card grid gap-4 md:grid-cols-2">
        <h2 className="font-semibold md:col-span-2">Schedule (India time)</h2>
        {(
          [
            ["nightly", "Collect and score"],
            ["morning", "Morning jobs"],
            ["evening", "Evening reminder"],
            ["sunday", "Sunday saved jobs"],
          ] as const
        ).map(([key, label]) => (
          <Field key={key} label={label} hint="HH:MM, 24-hour.">
            <input className="input" pattern="[0-2][0-9]:[0-5][0-9]" value={s.schedule[key]} onChange={(e) => setSchedule({ [key]: e.target.value })} required />
          </Field>
        ))}
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={s.paused} onChange={(e) => setData({ ...s, paused: e.target.checked })} />
          Pause daily messages (same as /pause in Telegram)
        </label>
      </section>

      <section className="card space-y-2 text-sm">
        <h2 className="font-semibold">Sources</h2>
        <p className="text-zinc-500">Edited in backend/private/profile.yaml.</p>
        {Object.entries(s.sources).map(([name, items]) => (
          <p key={name}>
            <b>{name}</b> ({items.length}): {items.join(", ") || "none"}
          </p>
        ))}
      </section>
    </form>
  );
}
