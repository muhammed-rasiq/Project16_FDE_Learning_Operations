"use client";
// P03 forms that carry typed text. Fields are controlled, so the text survives a failed save
// (a conflict, a missing reason, a locked session). Each failure renews the Idempotency-Key.
import { useActionState, useId, useState, type ReactNode } from "react";
import { useFormStatus } from "react-dom";
import { messageFor } from "../lib/ui";
import { actKeep, type KeepState } from "./actions";

const FIELD_NAMES: Record<string, string> = {
  topic: "the topic", timebox_minutes: "the timebox", reason: "the reason", decision: "the outcome note",
  title: "the follow-up", owner_principal_id: "the owner", due_on: "the due date", content: "the text",
  correction_reason: "the reason for the correction", milestone_item_ids: "the milestones", scope: "who can see it",
  source_checkin_id: "the attached update",
};

function Problem({ state, extra }: { state: KeepState; extra?: Record<string, ReactNode> }) {
  if (!state.error) return null;
  const fields = (state.fields ?? []).map(f => FIELD_NAMES[f.split(".")[0]] ?? f);
  return <div className="notice error" role="alert">
    <p>{messageFor(state.error)}{fields.length ? <> Please check {fields.join(", ")}.</> : null}</p>
    {extra?.[state.error] ?? null}
    <p className="hint">Your text is still here.</p>
  </div>;
}

function Submit({ label, busy = "Saving…", className }: { label: string; busy?: string; className?: string }) {
  const { pending } = useFormStatus();
  return <button type="submit" className={className} disabled={pending}>{pending ? busy : label}</button>;
}

function useKeep(initialKey: string) {
  return useActionState<KeepState, FormData>(actKeep, { key: initialKey });
}

const CONFLICT = <p>Someone changed this at the same time. Reload the page to see the latest, then save again.</p>;

export function TopicForm({ sessionId, initialKey }: { sessionId: string; initialKey: string }) {
  const [state, action] = useKeep(initialKey);
  const [topic, setTopic] = useState("");
  const [timebox, setTimebox] = useState("");
  const [early, setEarly] = useState(false);
  const id = useId();
  return <form action={action} className="stack">
    <input type="hidden" name="op" value="add_topic" />
    <input type="hidden" name="session_id" value={sessionId} />
    <Problem state={state} />
    <label htmlFor={`${id}-topic`}>Topic raised in the session</label>
    <input id={`${id}-topic`} name="topic" required maxLength={280} value={topic} onChange={e => setTopic(e.target.value)}
      placeholder="A question, a discovery, something to decide…" />
    <div className="inline">
      <label htmlFor={`${id}-tb`}>Timebox (minutes, optional)</label>
      <input id={`${id}-tb`} name="timebox_minutes" type="number" min={1} max={240} className="short" value={timebox}
        onChange={e => setTimebox(e.target.value)} />
      <label><input type="checkbox" name="early" checked={early} onChange={e => setEarly(e.target.checked)} />
        {" "}Early discovery</label>
    </div>
    <Submit label="Add to the agenda" />
  </form>;
}

export function CancelForm({ sessionId, version, initialKey }: { sessionId: string; version: number; initialKey: string }) {
  const [state, action] = useKeep(initialKey);
  const [reason, setReason] = useState("");
  const id = useId();
  return <form action={action} className="stack narrow">
    <input type="hidden" name="op" value="transition" />
    <input type="hidden" name="action" value="cancel" />
    <input type="hidden" name="session_id" value={sessionId} />
    <input type="hidden" name="expected_version" value={state.current ?? version} />
    <Problem state={state} extra={{ VERSION_CONFLICT: CONFLICT }} />
    <label htmlFor={`${id}-reason`}>Why is it cancelled?</label>
    <input id={`${id}-reason`} name="reason" required maxLength={500} value={reason}
      onChange={e => setReason(e.target.value)} aria-describedby={`${id}-hint`} />
    <p id={`${id}-hint`} className="hint">Shown to the circle. The session stays in the history; nothing is deleted.</p>
    <Submit label="Cancel this session" className="danger secondary" busy="Cancelling…" />
  </form>;
}

type Owner = { principal_id: string; display_name: string };

/** The discussion panel for one item: an outcome note, optionally with one follow-up commitment.
 *  With a follow-up, the note and the commitment are saved together (both or neither). */
export function DiscussForm({ sessionId, itemId, version, decision, owners, canFollowUp, initialKey }: {
  sessionId: string; itemId: string; version: number; decision: string | null; owners: Owner[];
  canFollowUp: boolean; initialKey: string;
}) {
  const [state, action] = useKeep(initialKey);
  const [note, setNote] = useState(decision ?? "");
  const [done, setDone] = useState(true);
  const [title, setTitle] = useState("");
  const [owner, setOwner] = useState("");
  const [due, setDue] = useState("");
  const id = useId();
  const withFollowup = canFollowUp && title.trim().length > 0;
  return <form action={action} className="stack">
    <input type="hidden" name="op" value={withFollowup ? "followup" : "item"} />
    <input type="hidden" name="session_id" value={sessionId} />
    <input type="hidden" name="item_id" value={itemId} />
    <input type="hidden" name="expected_version" value={state.current ?? version} />
    {!withFollowup && done ? <input type="hidden" name="status" value="discussed" /> : null}
    <Problem state={state} extra={{ VERSION_CONFLICT: CONFLICT }} />
    <label htmlFor={`${id}-note`}>Outcome or what was learned</label>
    <textarea id={`${id}-note`} name="decision" rows={3} maxLength={4000} value={note}
      onChange={e => setNote(e.target.value)} />
    {!withFollowup ? <label><input type="checkbox" checked={done} onChange={e => setDone(e.target.checked)} />
      {" "}Mark as discussed</label> : <p className="hint">Saving with a follow-up marks the item as discussed.</p>}
    {canFollowUp ? <fieldset className="followup-fields">
      <legend>Follow-up (optional)</legend>
      <label htmlFor={`${id}-title`}>What will happen next</label>
      <input id={`${id}-title`} name="title" maxLength={280} value={title} onChange={e => setTitle(e.target.value)} />
      <div className="inline">
        <label htmlFor={`${id}-owner`}>Owner</label>
        <select id={`${id}-owner`} name="owner_principal_id" value={owner} onChange={e => setOwner(e.target.value)}
          required={withFollowup}>
          <option value="">Choose one person</option>
          {owners.map(o => <option key={o.principal_id} value={o.principal_id}>{o.display_name}</option>)}
        </select>
        <label htmlFor={`${id}-due`}>Due (optional)</label>
        <input id={`${id}-due`} name="due_on" type="date" value={due} onChange={e => setDue(e.target.value)} />
      </div>
    </fieldset> : null}
    <Submit label={withFollowup ? "Save outcome and follow-up" : "Save outcome"} />
  </form>;
}

/** A follow-up without an agenda item (for example, agreed at the end of the call). */
export function FollowupForm({ sessionId, owners, initialKey }: { sessionId: string; owners: Owner[]; initialKey: string }) {
  const [state, action] = useKeep(initialKey);
  const [title, setTitle] = useState("");
  const [owner, setOwner] = useState("");
  const [due, setDue] = useState("");
  const id = useId();
  return <form action={action} className="stack narrow">
    <input type="hidden" name="op" value="followup" />
    <input type="hidden" name="session_id" value={sessionId} />
    <Problem state={state} />
    <label htmlFor={`${id}-title`}>Follow-up</label>
    <input id={`${id}-title`} name="title" required maxLength={280} value={title} onChange={e => setTitle(e.target.value)} />
    <label htmlFor={`${id}-owner`}>Owner</label>
    <select id={`${id}-owner`} name="owner_principal_id" required value={owner} onChange={e => setOwner(e.target.value)}>
      <option value="">Choose one person</option>
      {owners.map(o => <option key={o.principal_id} value={o.principal_id}>{o.display_name}</option>)}
    </select>
    <label htmlFor={`${id}-due`}>Due (optional)</label>
    <input id={`${id}-due`} name="due_on" type="date" value={due} onChange={e => setDue(e.target.value)} />
    <Submit label="Add follow-up" />
  </form>;
}

type MilestoneChoice = { id: string; label: string };

export function RecapForm({ sessionId, initialKey, choices, previous }: {
  sessionId: string; initialKey: string; choices: MilestoneChoice[];
  previous: { id: string; content: string; visibility: "circle" | "facilitators"; milestones: string[];
              version: number } | null;
}) {
  const [state, action] = useKeep(initialKey);
  const [content, setContent] = useState(previous?.content ?? "");
  const [visibility, setVisibility] = useState(previous?.visibility ?? "circle");
  const [milestones, setMilestones] = useState<string[]>(previous?.milestones ?? []);
  const [reason, setReason] = useState("");
  const id = useId();
  const toggle = (value: string, on: boolean) => setMilestones(m => on ? [...m, value] : m.filter(x => x !== value));
  return <form action={action} className="stack">
    <input type="hidden" name="op" value="recap" />
    <input type="hidden" name="session_id" value={sessionId} />
    {previous ? <input type="hidden" name="supersedes_id" value={previous.id} /> : null}
    <Problem state={state} extra={{ RECAP_CONFLICT: <p>Another facilitator saved a correction first. Reload the page
      to see it, then correct that version.</p> }} />
    <label htmlFor={`${id}-content`}>{previous ? `Corrected recap (replaces version ${previous.version})` : "Recap"}</label>
    <textarea id={`${id}-content`} name="content" required rows={8} maxLength={8000} value={content}
      onChange={e => setContent(e.target.value)} aria-describedby={`${id}-hint`} />
    <p id={`${id}-hint`} className="hint">Write it for someone who could not join: what was learned, what was decided,
      what happens next. It is written by you; nothing is generated. {8000 - content.length} characters left.</p>
    {choices.length ? <fieldset className="choice column">
      <legend>Milestones worth revisiting (shared updates only)</legend>
      {choices.map(c => <label key={c.id}><input type="checkbox" name="milestone" value={c.id}
        checked={milestones.includes(c.id)} onChange={e => toggle(c.id, e.target.checked)} /> {c.label}</label>)}
    </fieldset> : null}
    <fieldset className="choice">
      <legend>Who can read the recap</legend>
      <label><input type="radio" name="visibility" value="circle" checked={visibility === "circle"}
        onChange={() => setVisibility("circle")} /> The whole circle</label>
      <label><input type="radio" name="visibility" value="facilitators" checked={visibility === "facilitators"}
        onChange={() => setVisibility("facilitators")} /> Facilitators only</label>
    </fieldset>
    <p className="hint">Each reader still sees only the items and milestones they are allowed to see. The recap text
      itself is shown to everyone who can read it, so keep restricted project details in the linked items.</p>
    {previous ? <>
      <label htmlFor={`${id}-reason`}>Reason for the correction</label>
      <input id={`${id}-reason`} name="correction_reason" required maxLength={500} value={reason}
        onChange={e => setReason(e.target.value)} />
      <p className="hint">The earlier version stays readable in the brief, with this reason.</p>
    </> : null}
    <Submit label={previous ? "Save the correction" : "Save the recap"} />
  </form>;
}

export function AddendumForm({ sessionId, initialKey, updates, facilitator }: {
  sessionId: string; initialKey: string; updates: { id: string; summary: string }[]; facilitator: boolean;
}) {
  const [state, action] = useKeep(initialKey);
  const [content, setContent] = useState("");
  const [scope, setScope] = useState("circle");
  const [attached, setAttached] = useState("");
  const id = useId();
  return <form action={action} className="stack">
    <input type="hidden" name="op" value="addendum" />
    <input type="hidden" name="session_id" value={sessionId} />
    <Problem state={state} />
    <label htmlFor={`${id}-content`}>Add something after the session</label>
    <textarea id={`${id}-content`} name="content" required rows={4} maxLength={4000} value={content}
      onChange={e => setContent(e.target.value)} aria-describedby={`${id}-hint`}
      placeholder="A thought you did not get to share, an answer you found later, a link to a related learning…" />
    <p id={`${id}-hint`} className="hint">Shown below the recap as your addition, with your name. The recap itself does
      not change. {4000 - content.length} characters left.</p>
    {updates.length ? <>
      <label htmlFor={`${id}-attach`}>Attach one of your shared updates (optional)</label>
      <select id={`${id}-attach`} name="source_checkin_id" value={attached} onChange={e => setAttached(e.target.value)}>
        <option value="">No attachment</option>
        {updates.map(u => <option key={u.id} value={u.id}>{u.summary}</option>)}
      </select>
    </> : null}
    <fieldset className="choice">
      <legend>Who can read it</legend>
      <label><input type="radio" name="scope" value="circle" checked={scope === "circle"}
        onChange={() => setScope("circle")} /> Everyone who can read this brief</label>
      <label><input type="radio" name="scope" value="facilitators" checked={scope === "facilitators"}
        onChange={() => setScope("facilitators")} /> {facilitator ? "Facilitators only" : "Only the facilitators and you"}</label>
    </fieldset>
    <Submit label="Add to the brief" />
  </form>;
}
