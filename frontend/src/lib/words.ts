// Plain words for the user (UI.md section 2). Never show internal names.

export const STATUS_WORDS: Record<string, string> = {
  new: "New",
  scored: "New",
  sent: "New",
  saved: "Saved for later",
  skipped: "Skipped",
  applied: "Applied",
  hr_call: "HR call",
  interview: "Interview",
  offer: "Offer",
  rejected: "Rejected",
  no_response: "No response",
  expired: "Expired",
  filtered_out: "Not a match",
};

export function statusWord(status: string): string {
  return STATUS_WORDS[status] ?? status.replace("_", " ");
}

export function levelWord(level: string): string {
  return level === "full" ? "Full description" : "Estimated: summary only";
}

export const SOURCE_WORDS: Record<string, string> = {
  linkedin: "LinkedIn",
  naukri: "Naukri",
  indeed: "Indeed",
  hirist: "Hirist",
  adzuna: "Adzuna",
  greenhouse: "Company careers page",
  lever: "Company careers page",
  ashby: "Company careers page",
  workable: "Company careers page",
  smartrecruiters: "Company careers page",
};

export function sourceWord(source: string): string {
  return SOURCE_WORDS[source] ?? source;
}

export type Verdict = "strong" | "check" | "weak";

export const VERDICTS: Record<Verdict, { label: string; chip: string; tip: string }> = {
  strong: {
    label: "Strong match",
    chip: "chip-green",
    tip: "The full description was read, the score is 80 or more and nothing stands in the way.",
  },
  check: {
    label: "Check first",
    chip: "chip-amber",
    tip: "Worth applying, but check first: the score is estimated from a summary, or there is a known risk.",
  },
  weak: {
    label: "Weak",
    chip: "chip-grey",
    tip: "A low score. Apply only if something else makes it interesting.",
  },
};

export function timeAgo(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const days = Math.floor((Date.now() - new Date(iso).getTime()) / 86_400_000);
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  return `${days} days ago`;
}

// One job's reason in plain words. The stored reasons come from services/rules.py.
export function plainReason(reason: string | null): string {
  if (!reason) return "No reason recorded";
  const r = reason.trim();
  const after = (prefix: string) => r.slice(prefix.length).replace(/^[:\s]+/, "");
  let m: RegExpMatchArray | null;
  if ((m = r.match(/^older than (\d+) days/i))) return `Posted more than ${m[1]} days ago`;
  if ((m = r.match(/^needs (\d+)\+? years/i))) return `Asks for ${m[1]}+ years of experience`;
  if (/^senior title/i.test(r)) return `Senior title ("${after("senior title")}")`;
  if (/^title_keyword/i.test(r)) return "The title has a word you excluded";
  if (/^remote not wanted/i.test(r)) return "Remote only, and remote is turned off";
  if (/^location/i.test(r)) return `Not one of your cities: ${after("location")}`;
  if (/^wrong primary language/i.test(r)) return `Main language is ${after("wrong primary language")}, not Python`;
  if (/^product specialist/i.test(r)) return "A product specialist role, not a developer role";
  if (/^salary/i.test(r)) return "Salary below your minimum";
  if (/^scam/i.test(r)) return `Looks like a scam: ${after("scam")}`;
  if (/^blocked company/i.test(r)) return "A company on your blocked list";
  if (/^already applied/i.test(r)) return "You applied to this company for this role in the last 90 days";
  return r.charAt(0).toUpperCase() + r.slice(1);
}
