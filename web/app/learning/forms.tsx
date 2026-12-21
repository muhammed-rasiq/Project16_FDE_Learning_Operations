"use client";
// P02 forms. All fields are controlled, so typed text survives a failed save, a conflict reload and
// collapsing or expanding the optional section. One short box is enough to share; everything else is
// optional and tucked into "Add more". There are no peer-help actions here (they arrive in P04).
import Link from "next/link";
import { useActionState, useId, useState } from "react";
import { useFormStatus } from "react-dom";
import { messageFor } from "../lib/ui";
import { reviseUpdate, shareUpdate, withdrawUpdate, type FormState } from "./actions";
import { INTENTS, type CheckinView, type Intent } from "./shared";

const FIELD_NAMES: Record<string, string> = {
  summary: "the short update", detail: "the detail", intent: "the label", visibility: "who can see it",
  evidence_links: "the links", project_ref_id: "the project", circle_id: "the circle",
};

type Project = { id: string; external_key: string; title: string; classification: string };
type Values = { summary: string; detail: string; intent: Intent | ""; visibility: "circle" | "private";
                project: string; links: string };

function audience(circleName: string, values: Values, projects: Project[], fixedProject?: string | null) {
  if (values.visibility === "private") return "Only you. Nobody else sees a private reflection, and it is not counted anywhere.";
  const chosen = fixedProject ?? (projects.find(p => p.id === values.project)
    ? `${projects.find(p => p.id === values.project)!.external_key} ${projects.find(p => p.id === values.project)!.title}` : null);
  return `Members, facilitators and mentors of ${circleName}` +
    (chosen ? ` who also have access to ${chosen}.` : ".");
}

function Problem({ state }: { state: FormState }) {
  if (!state.error) return null;
  const fields = (state.fields ?? []).map(f => FIELD_NAMES[f.split(".")[0]] ?? f);
  return <div className="notice error" role="alert">
    <p>{messageFor(state.error)}{fields.length ? <> Please check {fields.join(", ")}.</> : null}</p>
    {state.existingId ? <p><Link href={`/learning/updates/${state.existingId}`}>Open your update to add to it</Link>.
      Your text is still here.</p> : null}
    {state.error === "REVISION_CONFLICT" ? <p>The latest version is shown above. Your text is kept below;
      review it and save again.</p> : null}
  </div>;
}

function Buttons({ draftable, primary }: { draftable: boolean; primary: string }) {
  const { pending } = useFormStatus();
  return <div className="inline">
    <button type="submit" name="mode" value="share" disabled={pending}>{pending ? "Saving…" : primary}</button>
    {draftable ? <button type="submit" name="mode" value="draft" className="secondary" disabled={pending}>
      Save as draft</button> : null}
  </div>;
}

function Fields({ values, set, projects, showProject, fixedProject, open, setOpen, circleName }: {
  values: Values; set: (v: Partial<Values>) => void; projects: Project[]; showProject: boolean;
  fixedProject?: string | null; open: boolean; setOpen: (o: boolean) => void; circleName: string;
}) {
  const id = useId();
  const linksAllowed = Boolean(fixedProject || values.project);
  return <>
    <label htmlFor={`${id}-summary`}>What would you like to share?</label>
    <textarea id={`${id}-summary`} name="summary" required maxLength={280} rows={2} value={values.summary}
      onChange={e => set({ summary: e.target.value })} aria-describedby={`${id}-summary-hint`}
      placeholder="A discovery, an early win, something that failed, a question…" />
    <p id={`${id}-summary-hint`} className="hint">One or two sentences is enough. {280 - values.summary.length} characters left.</p>
    <details open={open} onToggle={e => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary>Add more (optional)</summary>
      <div className="stack">
        <label htmlFor={`${id}-detail`}>Detail</label>
        <textarea id={`${id}-detail`} name="detail" maxLength={4000} rows={5} value={values.detail}
          onChange={e => set({ detail: e.target.value })} />
        <label htmlFor={`${id}-intent`}>Label</label>
        <select id={`${id}-intent`} name="intent" value={values.intent} onChange={e => set({ intent: e.target.value as Intent | "" })}>
          <option value="">No label</option>
          {INTENTS.map(i => <option key={i.value} value={i.value}>{i.label}</option>)}
        </select>
        {showProject ? <>
          <label htmlFor={`${id}-project`}>Project</label>
          <select id={`${id}-project`} name="project_ref_id" value={values.project} onChange={e => set({ project: e.target.value })}>
            <option value="">Not about a specific project</option>
            {projects.map(p => <option key={p.id} value={p.id}>{p.external_key} · {p.title} ({p.classification})</option>)}
          </select>
          {!projects.length ? <p className="hint">You have no project you can post about; general updates are always fine.</p> : null}
        </> : fixedProject ? <p className="hint">Project: {fixedProject}</p> : null}
        {linksAllowed ? <>
          <label htmlFor={`${id}-links`}>Code or repository links (optional, up to 3, one per line)</label>
          <textarea id={`${id}-links`} name="evidence_links" rows={2} value={values.links}
            onChange={e => set({ links: e.target.value })} aria-describedby={`${id}-links-hint`} />
          <p id={`${id}-links-hint`} className="hint">https links only, without passwords or tokens. Links are stored, never opened by the
            service, and shown only to people with access to the project.</p>
        </> : null}
        <fieldset className="choice">
          <legend>Who can see it</legend>
          <label><input type="radio" name="visibility" value="circle" checked={values.visibility === "circle"}
            onChange={() => set({ visibility: "circle" })} /> My circle</label>
          <label><input type="radio" name="visibility" value="private" checked={values.visibility === "private"}
            onChange={() => set({ visibility: "private" })} /> Only me (private reflection)</label>
        </fieldset>
      </div>
    </details>
    <p className="audience" aria-live="polite"><strong>Who will see this:</strong> {audience(circleName, values, projects, fixedProject)}</p>
  </>;
}

export function ShareForm({ circle, projects, initialKey }: {
  circle: { id: string; name: string }; projects: Project[]; initialKey: string;
}) {
  const [state, action] = useActionState(shareUpdate, { key: initialKey });
  const [values, setValues] = useState<Values>({ summary: "", detail: "", intent: "", visibility: "circle", project: "", links: "" });
  const [open, setOpen] = useState(false);
  const set = (v: Partial<Values>) => setValues(old => ({ ...old, ...v }));
  return <form action={action} className="stack share">
    <input type="hidden" name="circle_id" value={circle.id} />
    <Fields values={values} set={set} projects={projects} showProject open={open} setOpen={setOpen} circleName={circle.name} />
    <Problem state={state} />
    <Buttons draftable primary="Share" />
  </form>;
}

export function ReviseForm({ checkin, initialKey }: { checkin: CheckinView; initialKey: string }) {
  const [state, action] = useActionState(reviseUpdate, { key: initialKey, expected: checkin.current.revision });
  const current = checkin.current;
  const [values, setValues] = useState<Values>({
    summary: current.summary, detail: current.detail ?? "", intent: current.intent ?? "",
    visibility: current.visibility ?? "circle", project: checkin.project?.id ?? "",
    links: current.evidence_links.map(l => l.url).join("\n"),
  });
  const [open, setOpen] = useState(true);
  const set = (v: Partial<Values>) => setValues(old => ({ ...old, ...v }));
  const fixedProject = checkin.project ? `${checkin.project.external_key} ${checkin.project.title}` : null;
  return <form action={action} className="stack">
    <input type="hidden" name="checkin_id" value={checkin.id} />
    <input type="hidden" name="expected_revision" value={state.expected ?? current.revision} />
    <Fields values={values} set={set} projects={[]} showProject={false} fixedProject={fixedProject}
      open={open} setOpen={setOpen} circleName={checkin.circle.name} />
    <p className="hint">Saving keeps the earlier version in this update&apos;s history.</p>
    <Problem state={state} />
    <Buttons draftable={checkin.status === "draft"} primary={checkin.status === "draft" ? "Share now" : "Save changes"} />
  </form>;
}

function WithdrawButton() {
  const { pending } = useFormStatus();
  return <button type="submit" className="secondary danger" disabled={pending}>{pending ? "Withdrawing…" : "Withdraw update"}</button>;
}

export function WithdrawForm({ checkin, initialKey }: { checkin: CheckinView; initialKey: string }) {
  const [state, action] = useActionState(withdrawUpdate, { key: initialKey, expected: checkin.current.revision });
  const id = useId();
  return <form action={action} className="stack">
    <input type="hidden" name="checkin_id" value={checkin.id} />
    <input type="hidden" name="expected_revision" value={state.expected ?? checkin.current.revision} />
    <p className="hint">Withdrawing hides this update from everyone else straight away. You keep its history.</p>
    <label><input id={id} type="checkbox" name="confirm" required /> I want to withdraw this update</label>
    <Problem state={state} />
    <WithdrawButton />
  </form>;
}
