// P03 shared types and display pieces for sessions, the one agenda and the catch-up brief.
// Nothing here shows attendance, participation counts or rankings: the brief says plainly that
// attendance is not recorded, and anything outside the viewer's access is simply not shown.
import Link from "next/link";
import { Links, intentLabel, type Evidence, type Intent, type ProjectRef } from "../learning/shared";

export type SessionState = "planned" | "open" | "closed" | "published" | "cancelled";
export type Mode = "live" | "hybrid" | "async";
export type ItemStatus = "queued" | "discussing" | "discussed" | "parked";

export type SessionView = {
  id: string; circle: { id: string; name: string }; mode: Mode; state: SessionState; version: number;
  starts_at: string; timezone: string; local_start: string; utc_offset: string; zone_abbreviation: string;
  duration_minutes: number; cadence_version: number; cancel_reason: string | null;
  opened_at: string | null; closed_at: string | null; published_at: string | null; cancelled_at: string | null;
  can_facilitate: boolean;
};

export type AgendaItem = {
  id: string; number: number; origin: "async" | "live" | "carried"; status: ItemStatus; early: boolean;
  timebox_minutes: number | null; decision: string | null; version?: number; topic: string | null;
  milestone?: boolean;
  source?: {
    checkin_id: string; window_key: string; author: { display_name: string; is_you: boolean };
    project: ProjectRef | null; newer_version_available: boolean; withdrawn: boolean;
    pinned: { summary: string; detail: string | null; intent: Intent | null; submitted_at: string | null;
              evidence_links: Evidence[]; revision?: number };
  };
  followup?: { id: string; title: string; owner: string; state: string; due_on: string | null };
};

export type Followup = {
  id: string; title: string; due_on: string | null; state: "open" | "done" | "dropped"; version: number;
  owner: { display_name: string; is_you: boolean }; agenda_item_id: string | null; session_id: string;
  state_at_recap?: string;
};

export type Candidate = {
  checkin_id: string; window_key: string; summary: string; intent: Intent | null; has_detail: boolean;
  author: { display_name: string; is_you: boolean }; project: ProjectRef | null;
};

export type Agenda = {
  session: SessionView; items: AgendaItem[]; followups: Followup[];
  candidates?: Candidate[]; carry_candidates?: Followup[];
  owners?: { principal_id: string; display_name: string }[];
};

export type Recap = {
  id: string; content_version: number; content: string; visibility: "circle" | "facilitators";
  created_at: string; author: string; correction_reason: string | null;
};

export type Addendum = {
  id: string; content: string; scope: "circle" | "facilitators"; created_at: string;
  author: { display_name: string; is_you: boolean }; recap_version_at_time: number | null;
  attached_update: { checkin_id: string; summary: string } | null;
};

export type Brief = {
  status: "published" | "preview"; session: SessionView; recap: Recap | null; original_recap: Recap | null;
  revisions: { content_version: number; created_at: string; correction_reason: string | null }[];
  items: AgendaItem[]; milestones: AgendaItem[]; followups: Followup[]; my_open_followups: Followup[];
  addenda: Addendum[]; addenda_next_cursor: string | null; attendance: "not recorded";
};

export const EDITABLE: SessionState[] = ["planned", "open"];
export const NOTES_OPEN: SessionState[] = ["planned", "open", "closed"];

export const MODES: { value: Mode; label: string }[] = [
  { value: "hybrid", label: "Hybrid (call plus shared updates)" },
  { value: "live", label: "Live call" },
  { value: "async", label: "Asynchronous only" },
];

export const STATE_LABEL: Record<SessionState, string> = {
  planned: "Planned", open: "In progress", closed: "Closed, recap pending", published: "Recap published",
  cancelled: "Cancelled",
};

export const STATUS_LABEL: Record<ItemStatus, string> = {
  queued: "Up next", discussing: "Discussing now", discussed: "Discussed", parked: "Parked for later",
};

const ORIGIN_LABEL = { async: "Shared before the session", live: "Raised in the session", carried: "Carried forward" };

export const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

/** "Wed 30 Dec 2026, 10:00 IST (UTC+05:30)" from the API's local view of the circle's zone. */
export function when(s: Pick<SessionView, "local_start" | "zone_abbreviation" | "utc_offset">): string {
  const [datePart, time] = s.local_start.split("T");
  const date = new Date(`${datePart}T00:00:00Z`);
  const day = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric",
    timeZone: "UTC" }).format(date);
  return `${day}, ${time} ${s.zone_abbreviation} (UTC${s.utc_offset})`;
}

export function shortDay(isoDate: string | null): string {
  if (!isoDate) return "";
  return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" })
    .format(new Date(`${isoDate.slice(0, 10)}T00:00:00Z`));
}

export function stamp(iso: string | null, timeZone: string): string {
  if (!iso) return "";
  return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
    timeZone, timeZoneName: "short" }).format(new Date(iso));
}

export function cadenceText(c: { frequency: string; weekday: number; local_time: string }, zone: string): string {
  const every = c.frequency === "weekly" ? "Every" : c.frequency === "fortnightly" ? "Every other"
    : "First";
  const suffix = c.frequency === "monthly" ? " of the month" : "";
  return `${every} ${WEEKDAYS[c.weekday] ?? "?"}${suffix} at ${c.local_time} (${zone})`;
}

export function StateBadge({ state }: { state: SessionState }) {
  return <span className={`badge state-${state}`}>{STATE_LABEL[state]}</span>;
}

export function itemTitle(item: AgendaItem): string {
  if (item.origin === "async" && item.source) return item.source.pinned.summary;
  return item.topic ?? "";
}

/** One agenda item, as everyone sees it. Facilitator controls are passed in as children. */
export function ItemBody({ item, timeZone, showDecision = true }: {
  item: AgendaItem; timeZone: string; showDecision?: boolean;
}) {
  const s = item.source;
  const intent = s ? intentLabel(s.pinned.intent) : null;
  return <>
    <p className="tags">
      <span className={`badge origin-${item.origin}`}>{ORIGIN_LABEL[item.origin]}</span>
      {item.early ? <span className="badge early">Early discovery</span> : null}
      {item.milestone ? <span className="badge milestone">Milestone</span> : null}
      <span className={`badge status-${item.status}`}>{STATUS_LABEL[item.status]}</span>
      {item.timebox_minutes ? <span className="badge">{item.timebox_minutes} min</span> : null}
      {s?.project ? <span className="badge project">{s.project.external_key} · {s.project.title}</span> : null}
      {intent ? <span className="badge intent">{intent}</span> : null}
    </p>
    <p className="summary">{itemTitle(item)}</p>
    {s ? <>
      <p className="hint">{s.author.is_you ? "Your update" : `Shared by ${s.author.display_name}`}
        {" "}for {shortDay(s.window_key)}{s.pinned.submitted_at ? <> · {stamp(s.pinned.submitted_at, timeZone)}</> : null}
        {s.pinned.revision ? <> · your version {s.pinned.revision}</> : null}</p>
      {s.pinned.detail ? <details><summary>Read the detail</summary><p className="detail">{s.pinned.detail}</p></details>
        : null}
      <Links links={s.pinned.evidence_links} />
      {s.withdrawn ? <p className="notice" role="status">You withdrew this update. Others no longer see it here.</p> : null}
      {s.newer_version_available ? <p className="hint">The author has updated this since it was added.{" "}
        <Link href={`/learning/updates/${s.checkin_id}`}>See the latest version</Link>.</p> : null}
    </> : null}
    {item.followup ? <p className="hint">Commitment from an earlier session: {item.followup.owner}
      {item.followup.due_on ? <>, due {shortDay(item.followup.due_on)}</> : null} · now {item.followup.state}</p> : null}
    {showDecision && item.decision ? <div className="decision"><p className="label">Outcome</p>
      <p className="detail">{item.decision}</p></div> : null}
  </>;
}

export function FollowupLine({ f }: { f: Followup }) {
  return <>
    <strong>{f.title}</strong>
    <span className="hint"> · {f.owner.is_you ? "you" : f.owner.display_name}
      {f.due_on ? <> · due {shortDay(f.due_on)}</> : null}</span>{" "}
    <span className={`badge fu-${f.state}`}>{f.state}</span>
    {f.state_at_recap && f.state_at_recap !== f.state ? <span className="hint"> (was {f.state_at_recap} at the recap)</span>
      : null}
  </>;
}

export const ATTENDANCE_NOTE = "Attendance is not recorded. This brief is the same whether or not you joined the call.";
export const UNKNOWN_NOTE = "Anything outside what you can access is left out. Missing context is unknown, " +
  "not a sign that someone did not take part.";
