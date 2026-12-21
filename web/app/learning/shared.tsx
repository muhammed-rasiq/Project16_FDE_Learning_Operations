// P02 shared types and presentational pieces for Learning Circle screens (server components).
import Link from "next/link";

export type Intent = "learning" | "achievement" | "help" | "discussion" | "experience";
export type Evidence = { url: string; classification: string };
export type ProjectRef = { id: string; external_key: string; title: string };

export type CheckinView = {
  id: string;
  circle: { id: string; name: string; timezone: string };
  project: ProjectRef | null;
  window_key: string;
  author: { display_name: string; is_you: boolean };
  current: {
    summary: string; detail: string | null; intent: Intent | null; submitted_at: string | null; late: boolean;
    evidence_links: Evidence[]; revision?: number; visibility?: "circle" | "private"; revised_at?: string;
  };
  // author only
  status?: "draft" | "submitted" | "corrected" | "withdrawn";
  version?: number; created_at?: string; updated_at?: string; withdrawn_at?: string | null;
  project_hidden?: boolean; audience?: { kind: string; description: string };
};

export type HistoryItem = {
  summary: string; detail: string | null; intent: Intent | null; submitted_at: string | null; late: boolean;
  evidence_links: Evidence[]; revision?: number; visibility?: string; revised_at?: string;
};

export type PulseCard = {
  id: string; author: { display_name: string; is_you: boolean }; project: ProjectRef | null; window_key: string;
  intent: Intent | null; summary: string; has_detail: boolean; corrected: boolean; late: boolean;
  updated_at: string; evidence_links: Evidence[];
};

export type Pulse = {
  circle: { id: string; name: string; timezone: string };
  window: { from: string; to: string; today: string; stale: boolean };
  coverage: { visible_contributions: number; general: number; note: string;
              projects: (ProjectRef & { visible_contributions: number })[] };
  items: PulseCard[];
  next_cursor: string | null;
};

export const INTENTS: { value: Intent; label: string }[] = [
  { value: "learning", label: "Something I learned" },
  { value: "achievement", label: "An achievement" },
  { value: "help", label: "Looking for help" },
  { value: "discussion", label: "Something to discuss" },
  { value: "experience", label: "An experience to share" },
];

export function intentLabel(intent: Intent | null | undefined): string | null {
  return INTENTS.find(i => i.value === intent)?.label ?? null;
}

export function day(isoDate: string): string {
  return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" })
    .format(new Date(`${isoDate}T00:00:00Z`));
}

export function moment(iso: string | null | undefined, timeZone: string): string {
  if (!iso) return "";
  return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
    timeZone }).format(new Date(iso));
}

export function Links({ links }: { links: Evidence[] }) {
  if (!links.length) return null;
  return <ul className="evidence" aria-label="Evidence links">
    {links.map(l => <li key={l.url}>
      <a href={l.url} rel="noopener noreferrer nofollow" target="_blank">{l.url.replace(/^https:\/\//, "")}</a>
      {" "}<span className={`badge ${l.classification}`}>{l.classification}</span></li>)}
  </ul>;
}

export function Tags({ intent, project, late, corrected }: {
  intent: Intent | null; project: ProjectRef | null; late?: boolean; corrected?: boolean;
}) {
  const label = intentLabel(intent);
  return <p className="tags">
    {project ? <span className="badge project">{project.external_key} · {project.title}</span>
      : <span className="badge">General</span>}
    {label ? <span className="badge intent">{label}</span> : null}
    {corrected ? <span className="badge">Updated</span> : null}
    {late ? <span className="badge late">Added after its day</span> : null}
  </p>;
}

export function Card({ card, timeZone }: { card: PulseCard; timeZone: string }) {
  return <li className="card">
    <p className="card-head"><strong>{card.author.is_you ? "You" : card.author.display_name}</strong>
      <span className="hint"> · {moment(card.updated_at, timeZone)}</span></p>
    <Tags intent={card.intent} project={card.project} late={card.late} corrected={card.corrected} />
    <p className="summary">{card.summary}</p>
    <Links links={card.evidence_links} />
    <p><Link href={`/learning/updates/${card.id}`}>{card.has_detail ? "Read the full update" : "Open"}</Link></p>
  </li>;
}

export function Coverage({ pulse }: { pulse: Pulse }) {
  const { coverage } = pulse;
  return <div className="coverage" aria-label="Coverage">
    <p><strong>{coverage.visible_contributions === 1 ? "1 contribution" :
      `${coverage.visible_contributions} contributions`}</strong> visible to you
      {" "}from {day(pulse.window.from)} to {day(pulse.window.to)}
      {coverage.visible_contributions ? <>: {coverage.general} general
        {coverage.projects.map(p => <span key={p.id}>, {p.visible_contributions} on {p.external_key} {p.title}</span>)}
      </> : null}.</p>
    <p className="hint">{coverage.note}</p>
  </div>;
}

export type Participation = { id: string; name: string; role: string };
