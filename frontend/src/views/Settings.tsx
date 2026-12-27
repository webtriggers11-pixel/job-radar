"use client";

import { useState, type FormEvent, type ReactNode } from "react";
import { PageSkeleton } from "@/components/Skeleton";
import { useToast } from "@/components/Toast";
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
type Scoring = {
  min_score: number;
  max_jobs_per_run: number;
  delay_seconds: number;
  description_chars: number;
  rough_max_score: number;
};
type Schedule = { nightly: string; morning: string; evening: string; sunday: string };
type SettingsData = {
  candidate: Candidate;
  filters: Filters;
  scoring: Scoring;
  schedule: Schedule;
  paused: boolean;
  sources: Record<string, string[]>;
  search: { keywords: string[]; locations: string[]; max_requests: number };
};
type Editable = Pick<SettingsData, "candidate" | "filters" | "scoring" | "schedule" | "paused">;

const editable = ({ candidate, filters, scoring, schedule, paused }: SettingsData): Editable => ({
  candidate,
  filters,
  scoring,
  schedule,
  paused,
});

const parseLines = (text: string) =>
  text
    .split(/\n|,/)
    .map((s) => s.trim())
    .filter(Boolean);

// ---------------------------------------------------------------- fields

function Card({ title, intro, children }: { title: string; intro: string; children: ReactNode }) {
  const id = title.toLowerCase().replace(/\W+/g, "-");
  return (
    <section className="card space-y-4" aria-labelledby={id}>
      <div>
        <h2 id={id} className="text-lg font-semibold">
          {title}
        </h2>
        <p className="muted">{intro}</p>
      </div>
      <div className="grid gap-x-6 gap-y-5 md:grid-cols-2">{children}</div>
    </section>
  );
}

function Field({ label, hint, wide, children }: { label: string; hint: string; wide?: boolean; children: ReactNode }) {
  return (
    <label className={`block space-y-1 ${wide ? "md:col-span-2" : ""}`}>
      <span className="block text-[15px] font-medium">{label}</span>
      <span className="muted block">{hint}</span>
      {children}
    </label>
  );
}

function ListField({ label, hint, value, onChange, rows = 4, wide }: {
  label: string;
  hint: string;
  value: string[];
  onChange: (v: string[]) => void;
  rows?: number;
  wide?: boolean;
}) {
  // Keep the raw text while typing; store the parsed list.
  const [text, setText] = useState(value.join("\n"));
  return (
    <Field label={`${label} (${value.length})`} hint={`${hint} One per line.`} wide={wide}>
      <textarea
        className="input"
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

function NumberField({ label, hint, value, onChange, step = 1, min = 0, max, optional }: {
  label: string;
  hint: string;
  value: number | null;
  onChange: (v: number | null) => void;
  step?: number;
  min?: number;
  max?: number;
  optional?: boolean;
}) {
  return (
    <Field label={label} hint={hint}>
      <input
        type="number"
        inputMode="decimal"
        step={step}
        min={min}
        max={max}
        className="input sm:max-w-48"
        value={value ?? ""}
        required={!optional}
        onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}
      />
    </Field>
  );
}

function Toggle({ label, hint, checked, onChange }: {
  label: string;
  hint: string;
  checked: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <label className="flex items-start gap-3">
      <input type="checkbox" className="mt-1 h-4 w-4 accent-blue-700" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span>
        <span className="block text-[15px] font-medium">{label}</span>
        <span className="muted block">{hint}</span>
      </span>
    </label>
  );
}

const SOURCE_NAMES: Record<string, string> = {
  greenhouse: "Company careers pages (Greenhouse)",
  lever: "Company careers pages (Lever)",
  ashby: "Company careers pages (Ashby)",
  workable: "Company careers pages (Workable)",
  smartrecruiters: "Company careers pages (SmartRecruiters)",
};

// ------------------------------------------------------------------ page

export default function Settings() {
  const { data, error, setData } = useApi<SettingsData>("/api/settings");
  const [saved, setSaved] = useState<string | null>(null); // JSON of the last saved values
  const [saving, setSaving] = useState(false);
  const [version, setVersion] = useState(0); // remount list fields after a save or discard
  const toast = useToast();

  if (error) return <p className="chip chip-red">{error}</p>;
  if (!data) return <PageSkeleton />;
  const s = data;
  const current = JSON.stringify(editable(s));
  if (saved === null) setSaved(current); // first load: what the server has
  const dirty = saved !== null && saved !== current;

  const setCandidate = (patch: Partial<Candidate>) => setData({ ...s, candidate: { ...s.candidate, ...patch } });
  const setSkills = (patch: Partial<Candidate["skills"]>) => setCandidate({ skills: { ...s.candidate.skills, ...patch } });
  const setFilters = (patch: Partial<Filters>) => setData({ ...s, filters: { ...s.filters, ...patch } });
  const setScoring = (patch: Partial<Scoring>) => setData({ ...s, scoring: { ...s.scoring, ...patch } });
  const setSchedule = (patch: Partial<Schedule>) => setData({ ...s, schedule: { ...s.schedule, ...patch } });

  async function save(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    try {
      const result = await api.put<SettingsData>("/api/settings", editable(s));
      setData(result);
      setSaved(JSON.stringify(editable(result)));
      setVersion((v) => v + 1);
      toast("Saved. The next run uses these settings; new times apply within 5 minutes.");
    } catch (e) {
      toast(e instanceof Error ? e.message : "Save failed", { tone: "error" });
    } finally {
      setSaving(false);
    }
  }

  function discard() {
    if (saved === null) return;
    setData({ ...s, ...(JSON.parse(saved) as Editable) });
    setVersion((v) => v + 1);
  }

  return (
    <form key={version} onSubmit={save} className="space-y-4 pb-24">
      <header className="space-y-1">
        <h1 className="text-2xl font-bold">Profile & filters</h1>
        <p className="muted">What the assistant knows about you and which jobs it lets through. Changes apply to the next run.</p>
      </header>

      <Card title="About me" intro="Used to judge experience, pay and notice period. Pay and notice stay on this server.">
        <NumberField
          label="Experience (years)"
          hint="Your total work experience. Jobs asking for far more score lower."
          step={0.5}
          value={s.candidate.experience_years}
          onChange={(v) => setCandidate({ experience_years: v ?? 0 })}
        />
        <NumberField
          label="Notice period (days)"
          hint="Jobs that need someone to join much sooner lose a few points."
          optional
          value={s.candidate.notice_period_days}
          onChange={(v) => setCandidate({ notice_period_days: v })}
        />
        <NumberField
          label="Minimum pay (LPA)"
          hint="Jobs whose highest stated pay is below this are turned down."
          optional
          step={0.5}
          value={s.candidate.min_ctc_lpa}
          onChange={(v) => setCandidate({ min_ctc_lpa: v })}
        />
        <NumberField
          label="Target pay (LPA)"
          hint="For your reference and later application drafts; not used to filter."
          optional
          step={0.5}
          value={s.candidate.target_ctc_lpa}
          onChange={(v) => setCandidate({ target_ctc_lpa: v })}
        />
        <ListField
          label="Roles you want"
          hint="Job titles close to these get the most title points."
          value={s.candidate.target_roles}
          onChange={(v) => setCandidate({ target_roles: v })}
          wide
        />
        <Field
          label="Experience summary"
          hint="Sent to the AI with each job to judge fit. Never put contact details or employer names here."
          wide
        >
          <textarea className="input" rows={5} value={s.candidate.experience_summary} onChange={(e) => setCandidate({ experience_summary: e.target.value })} />
        </Field>
        <Field label="Resume text" hint="Kept for application drafts later. Not sent to the AI for scoring." wide>
          <textarea className="input" rows={5} value={s.candidate.resume_text} onChange={(e) => setCandidate({ resume_text: e.target.value })} />
        </Field>
      </Card>

      <Card title="Skills" intro="A job's skills are matched against these. Only skills listed here are ever shown as a match.">
        <ListField
          label="Strong"
          hint="Used daily; count fully."
          rows={8}
          value={s.candidate.skills.strong}
          onChange={(v) => setSkills({ strong: v })}
        />
        <ListField
          label="Good"
          hint="Used in real work; count fully."
          rows={8}
          value={s.candidate.skills.good}
          onChange={(v) => setSkills({ good: v })}
        />
        <ListField
          label="Basic"
          hint="Some exposure; count half."
          value={s.candidate.skills.basic}
          onChange={(v) => setSkills({ basic: v })}
        />
      </Card>

      <Card title="Job filters" intro="Checked before any AI scoring. Turned-down jobs go to Not a match, where you can restore them.">
        <NumberField
          label="Oldest posting (days)"
          hint="Older postings are turned down."
          min={1}
          value={s.filters.max_age_days}
          onChange={(v) => setFilters({ max_age_days: v ?? 14 })}
        />
        <NumberField
          label="Most years a job may ask for"
          hint="A job whose minimum is above this is turned down."
          value={s.filters.max_min_experience}
          onChange={(v) => setFilters({ max_min_experience: v ?? 4 })}
        />
        <ListField
          label="Cities"
          hint="Jobs elsewhere are turned down. Bangalore and Bengaluru count as one."
          value={s.filters.locations}
          onChange={(v) => setFilters({ locations: v })}
        />
        <div className="space-y-5">
          <Toggle
            label="Remote jobs open to India"
            hint="Let them through even when no city of yours is named."
            checked={s.filters.allow_remote_india}
            onChange={(v) => setFilters({ allow_remote_india: v })}
          />
          <ListField
            label="Blocked companies"
            hint="Never shown."
            rows={3}
            value={s.filters.blocked_companies}
            onChange={(v) => setFilters({ blocked_companies: v })}
          />
        </div>
        <ListField
          label="Title must include one of"
          hint="Whole words, any case."
          rows={8}
          value={s.filters.title_keywords}
          onChange={(v) => setFilters({ title_keywords: v })}
        />
        <ListField
          label="Title must not include"
          hint="Wins over the include list."
          rows={8}
          value={s.filters.excluded_title_words}
          onChange={(v) => setFilters({ excluded_title_words: v })}
        />
      </Card>

      <Card title="Scoring" intro="How jobs are scored out of 100 and which ones reach you.">
        <NumberField
          label="Lowest score to send"
          hint="Jobs below this are not sent to Telegram or listed on Today."
          max={100}
          value={s.scoring.min_score}
          onChange={(v) => setScoring({ min_score: v ?? 65 })}
        />
        <NumberField
          label="Cap for summary-only jobs"
          hint="A job scored from an alert summary shows at most this; paste the full description for a real score."
          max={100}
          value={s.scoring.rough_max_score}
          onChange={(v) => setScoring({ rough_max_score: v ?? 75 })}
        />
        <NumberField
          label="Most jobs scored per run"
          hint="Keeps each run inside the free AI limits. The rest wait for the next run."
          min={1}
          value={s.scoring.max_jobs_per_run}
          onChange={(v) => setScoring({ max_jobs_per_run: v ?? 60 })}
        />
      </Card>

      <section className="card space-y-4" aria-labelledby="sources">
        <div>
          <h2 id="sources" className="text-lg font-semibold">
            Sources
          </h2>
          <p className="muted">Where jobs come from. Changed in the profile file on the server, not here.</p>
        </div>
        <dl className="space-y-3 text-[15px]">
          <div>
            <dt className="font-medium">Job search (Adzuna)</dt>
            <dd className="muted">
              {s.search.keywords.length} keywords × {s.search.locations.length} places, at most {s.search.max_requests} searches per
              run.
            </dd>
            <dd className="mt-1 flex flex-wrap gap-1.5">
              {s.search.keywords.map((k) => (
                <span key={k} className="chip chip-grey">
                  {k}
                </span>
              ))}
            </dd>
            <dd className="mt-1 flex flex-wrap gap-1.5">
              {s.search.locations.map((k) => (
                <span key={k} className="chip chip-grey">
                  📍 {k}
                </span>
              ))}
            </dd>
          </div>
          {Object.entries(SOURCE_NAMES).map(([key, name]) => (
            <div key={key}>
              <dt className="font-medium">
                {name} ({(s.sources[key] ?? []).length})
              </dt>
              <dd className="muted">{(s.sources[key] ?? []).join(", ") || "None"}</dd>
            </div>
          ))}
          <div>
            <dt className="font-medium">Job alert emails</dt>
            <dd className="muted">LinkedIn, Naukri, Indeed and Hirist alerts from your alerts inbox. See Status for the last check.</dd>
          </div>
        </dl>
      </section>

      <Card title="Schedule" intro="All times are India time.">
        {(
          [
            ["nightly", "Find and score jobs", "The nightly run."],
            ["morning", "Morning list", "Today's best jobs on Telegram."],
            ["evening", "Evening reminder", "Lists today's jobs you have not acted on."],
            ["sunday", "Sunday saved jobs", "Jobs you saved for later, every Sunday."],
          ] as const
        ).map(([key, label, hint]) => (
          <Field key={key} label={label} hint={hint}>
            <input
              type="time"
              className="input sm:max-w-48"
              value={s.schedule[key]}
              onChange={(e) => setSchedule({ [key]: e.target.value })}
              required
            />
          </Field>
        ))}
        <Toggle
          label="Pause daily messages"
          hint="No scheduled runs or messages until you turn this off. Same as /pause in Telegram."
          checked={s.paused}
          onChange={(v) => setData({ ...s, paused: v })}
        />
      </Card>

      <div
        className={`fixed inset-x-0 bottom-0 z-30 border-t border-zinc-200 bg-white/95 backdrop-blur transition dark:border-zinc-800 dark:bg-zinc-900/95 ${
          dirty ? "translate-y-0" : "translate-y-full"
        }`}
        aria-hidden={!dirty}
      >
        <div className="mx-auto flex max-w-4xl items-center justify-between gap-3 px-4 py-3">
          <p className="text-[15px] font-medium">You have unsaved changes</p>
          <div className="flex gap-2">
            <button type="button" className="btn" onClick={discard} tabIndex={dirty ? 0 : -1}>
              Discard
            </button>
            <button className="btn-primary" disabled={saving} tabIndex={dirty ? 0 : -1}>
              {saving ? "Saving…" : "Save"}
            </button>
          </div>
        </div>
      </div>
    </form>
  );
}
