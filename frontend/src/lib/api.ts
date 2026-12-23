// Small client for the FastAPI dashboard API. Same origin: /api is forwarded by Next.js.
// The session is an HttpOnly cookie; changes also send the CSRF token from /api/session.

export type Job = {
  id: number;
  title: string;
  company: string;
  location: string | null;
  years: string | null;
  salary: string | null;
  url: string;
  status: string;
  reject_reason: string | null;
  description_level: string;
  label: "Full" | "Rough";
  apply_type: string | null;
  posted_at: string | null;
  first_seen_at: string | null;
  sources: string[];
  score: number | null;
  matched_skills: string[];
  missing_skills: string[];
  reason: string | null;
  followup_due: boolean;
  actions: string[];
  applied_at?: string | null;
};

export type ScoreRow = {
  total: number;
  skills: number;
  experience: number;
  role: number;
  location: number;
  matched_skills: string[];
  missing_skills: string[];
  reason: string;
  model: string;
  prompt_version: string;
  created_at: string;
};

export type JobDetail = Job & {
  description: string | null;
  skip_reason: string | null;
  scores: ScoreRow[];
  history: { type: string; data: Record<string, unknown>; created_at: string }[];
  notes: { text: string; created_at: string }[];
  source_links: { source: string; url: string; seen_at: string }[];
  sent_on: string[];
};

export type Page<T> = { items: T[]; total: number; page: number; pages: number };

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

let csrf: string | null = null;

export function setCsrf(token: string | null) {
  csrf = token;
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrf) headers["X-CSRF-Token"] = csrf;
  const response = await fetch(path, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: "same-origin",
    cache: "no-store",
  });
  if (response.status === 401 && !path.startsWith("/api/login")) {
    // Outside React, so no router here; a full load also clears in-memory state.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.assign("/login");
  }
  if (!response.ok) {
    let message = response.statusText;
    try {
      const data = await response.json();
      if (typeof data.detail === "string") message = data.detail;
      else if (Array.isArray(data.detail)) message = data.detail.map((d: { msg: string }) => d.msg).join("; ");
    } catch {
      /* not JSON */
    }
    throw new ApiError(response.status, message);
  }
  return (await response.json()) as T;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body ?? {}),
  put: <T>(path: string, body: unknown) => request<T>("PUT", path, body),
};

export type ActionResult = { notice: string; changed: boolean; job: JobDetail };

export function act(jobId: number, action: string, extra: { reason?: string; text?: string } = {}) {
  return api.post<ActionResult>(`/api/jobs/${jobId}/actions`, { action, ...extra });
}

const IST = "Asia/Kolkata";

export function formatDate(iso: string | null | undefined, withTime = false): string {
  if (!iso) return "unknown";
  const options: Intl.DateTimeFormatOptions = { day: "numeric", month: "short", timeZone: IST };
  if (withTime) Object.assign(options, { hour: "2-digit", minute: "2-digit", hour12: false });
  return new Date(iso).toLocaleString("en-IN", options);
}

export function daysSince(iso: string | null | undefined): number | null {
  if (!iso) return null;
  return Math.floor((Date.now() - new Date(iso).getTime()) / 86_400_000);
}
