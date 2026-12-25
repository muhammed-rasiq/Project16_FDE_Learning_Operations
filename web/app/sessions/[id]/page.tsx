// The session page. Facilitators get the console: one agenda that brings early discoveries, updates
// shared before the session, topics raised live and carried-forward commitments together, with quick
// controls for running a live call. Everyone else gets the same agenda read-only.
import Link from "next/link";
import { api, requireSession } from "../../lib/api";
import { Denied, Feedback, newKey } from "../../lib/ui";
import { intentLabel } from "../../learning/shared";
import { act } from "../actions";
import { CancelForm, DiscussForm, FollowupForm, TopicForm } from "../forms";
import {
  EDITABLE, ItemBody, MODES, NOTES_OPEN, STATUS_LABEL, StateBadge, FollowupLine, itemTitle, shortDay, when,
  type Agenda, type AgendaItem, type Followup, type ItemStatus,
} from "../shared";

export const dynamic = "force-dynamic";

type Search = Record<string, string | string[] | undefined>;

export default async function SessionPage({ params, searchParams }: {
  params: Promise<{ id: string }>; searchParams: Promise<Search>;
}) {
  await requireSession();
  const { id } = await params;
  const search = await searchParams;
  const agenda = await api<Agenda>(`/api/v1/sessions/${encodeURIComponent(id)}/agenda`);
  if (!agenda.data) return <main><h1>Session</h1><Denied error={agenda.error} /></main>;
  const { session: s, items, followups } = agenda.data;
  const lead = s.can_facilitate;
  const editable = lead && EDITABLE.includes(s.state);
  const notes = lead && NOTES_OPEN.includes(s.state);
  const here = `/sessions/${s.id}`;
  const now = items.find(i => i.status === "discussing");
  const counts = {
    early: items.filter(i => i.early).length, async: items.filter(i => i.origin === "async").length,
    live: items.filter(i => i.origin === "live").length, carried: items.filter(i => i.origin === "carried").length,
    parked: items.filter(i => i.status === "parked").length,
  };
  return <main className="wide">
    <p><Link href={`/sessions?circle=${s.circle.id}`}>← Sessions of {s.circle.name}</Link></p>
    <h1>{s.circle.name} · {when(s)}</h1>
    <p className="intro"><StateBadge state={s.state} /> {MODES.find(m => m.value === s.mode)?.label} ·{" "}
      {s.duration_minutes} minutes{lead ? " · you are facilitating" : ""}</p>
    <Feedback search={search} />
    {s.cancel_reason ? <p className="notice" role="status">This session was cancelled: {s.cancel_reason}</p> : null}
    {s.state === "published" ? <p className="notice ok" role="status">The recap is published.{" "}
      <Link href={`${here}/brief`}>Read the catch-up brief</Link>.</p> : null}

    {lead && s.state !== "cancelled" ? <Controls agenda={agenda.data} here={here} /> : null}

    {notes && (s.state === "open" || s.state === "planned") ? <section aria-labelledby="now" className="now">
      <h2 id="now">Now discussing</h2>
      {now ? <><p className="summary">{now.number}. {itemTitle(now)}</p>
        <p><a href={`#item-${now.id}`}>Go to its notes</a>
          {now.timebox_minutes ? <> · timebox {now.timebox_minutes} minutes</> : null}</p></>
        : <p>Nothing yet. Choose “Discuss now” on an item to bring it here.</p>}
    </section> : null}

    <div className="console">
      <section aria-labelledby="agenda-heading" id="agenda">
        <h2 id="agenda-heading">Agenda ({items.length})</h2>
        {items.length ? <p className="hint">{counts.early} early · {counts.async} shared before ·{" "}
          {counts.live} raised live · {counts.carried} carried forward · {counts.parked} parked.
          {" "}Everything is in one list; order it however suits the conversation.</p> : null}
        {items.length ? <ol className="agenda">
          {items.map((item, index) => <li key={item.id} id={`item-${item.id}`}
            className={`card item status-${item.status}${item.early ? " early" : ""}`}>
            <p className="item-number" aria-hidden="true">{item.number}</p>
            <div>
              <ItemBody item={item} timeZone={s.timezone} />
              {lead ? <ItemControls item={item} index={index} agenda={agenda.data!} editable={editable} notes={notes}
                here={here} /> : null}
            </div>
          </li>)}
        </ol> : <p>The agenda is empty.{editable ? " Add shared updates or a topic from the side panel." :
          " Facilitators prepare it from what the circle shares."}</p>}
        {!lead ? <p className="hint">Want something discussed? <Link href={`/learning?circle=${s.circle.id}`}>Share an
          update with your circle</Link>; facilitators add shared updates to the agenda.</p> : null}
      </section>

      {editable ? <aside aria-label="Add to the agenda" className="add">
        <AddPanel agenda={agenda.data} here={here} />
      </aside> : null}
    </div>

    <section aria-labelledby="followups-heading" id="followups">
      <h2 id="followups-heading">Follow-ups from this session</h2>
      {followups.length ? <ul className="rows">{followups.map(f => <li key={f.id}>
        <span><FollowupLine f={f} /></span>
        {(lead || f.owner.is_you) ? <FollowupButtons f={f} sessionId={s.id} back={here} /> : null}
      </li>)}</ul> : <p>No follow-ups yet.</p>}
      {notes && agenda.data.owners ? <details><summary>Add a follow-up not tied to an item</summary>
        <FollowupForm sessionId={s.id} owners={agenda.data.owners} initialKey={newKey()} /></details> : null}
      <p className="hint">Follow-ups are light commitments with one owner, not project tasks. An open one can be carried
        into the next session once.</p>
    </section>
  </main>;
}

function Hidden({ op, sessionId, back, extra = {} }: {
  op: string; sessionId: string; back: string; extra?: Record<string, string | number>;
}) {
  return <>
    <input type="hidden" name="op" value={op} />
    <input type="hidden" name="idempotency_key" value={newKey()} />
    <input type="hidden" name="session_id" value={sessionId} />
    <input type="hidden" name="return_to" value={back} />
    {Object.entries(extra).map(([k, v]) => <input key={k} type="hidden" name={k} value={v} />)}
  </>;
}

function Controls({ agenda, here }: { agenda: Agenda; here: string }) {
  const s = agenda.session;
  const transition = (action: string, label: string, className?: string) =>
    <form action={act}><Hidden op="transition" sessionId={s.id} back={here}
      extra={{ action, expected_version: s.version }} /><button type="submit" className={className}>{label}</button></form>;
  return <section aria-labelledby="controls" className="controls">
    <h2 id="controls">Session controls</h2>
    <div className="inline">
      {s.state === "planned" ? transition("open", "Start the session") : null}
      {s.state === "open" ? transition("close", "End the session") : null}
      {s.state === "closed" ? <Link className="button" href={`${here}/publish`}>Write and publish the recap</Link> : null}
      {s.state === "published" ? <Link className="button secondary" href={`${here}/publish`}>Correct the recap</Link> : null}
    </div>
    {s.state === "open" ? <p className="hint">Ending the session keeps notes and follow-ups editable until the recap is
      published.</p> : null}
    {s.state === "planned" || s.state === "open" ? <details><summary>Cancel this session</summary>
      <CancelForm sessionId={s.id} version={s.version} initialKey={newKey()} /></details> : null}
  </section>;
}

const STATUS_BUTTONS: { to: ItemStatus; label: string; from: ItemStatus[] }[] = [
  { to: "discussing", label: "Discuss now", from: ["queued", "parked", "discussed"] },
  { to: "discussed", label: "Mark discussed", from: ["discussing"] },
  { to: "parked", label: "Park for later", from: ["queued", "discussing"] },
  { to: "queued", label: "Back to the queue", from: ["parked", "discussed"] },
];

function ItemControls({ item, index, agenda, editable, notes, here }: {
  item: AgendaItem; index: number; agenda: Agenda; editable: boolean; notes: boolean; here: string;
}) {
  const s = agenda.session;
  const ids = agenda.items.map(i => i.id);
  const moved = (to: number) => { const copy = [...ids]; copy.splice(index, 1); copy.splice(to, 0, item.id); return copy; };
  const back = `${here}#item-${item.id}`;
  const name = `item ${item.number}`;
  return <div className="item-controls">
    <div className="inline">
      {editable && index > 0 ? <form action={act}><Hidden op="move" sessionId={s.id} back={back}
        extra={{ expected_version: s.version, item_ids: moved(index - 1).join(","), item_id: item.id }} />
        <button type="submit" className="secondary" aria-label={`Move ${name} up`}>↑ Up</button></form> : null}
      {editable && index < ids.length - 1 ? <form action={act}><Hidden op="move" sessionId={s.id} back={back}
        extra={{ expected_version: s.version, item_ids: moved(index + 1).join(","), item_id: item.id }} />
        <button type="submit" className="secondary" aria-label={`Move ${name} down`}>↓ Down</button></form> : null}
      {notes ? STATUS_BUTTONS.filter(b => b.from.includes(item.status)).map(b =>
        <form action={act} key={b.to}><Hidden op="item" sessionId={s.id} back={back}
          extra={{ item_id: item.id, expected_version: item.version ?? 1, status: b.to }} />
          <button type="submit" className="secondary" aria-label={`${b.label}: ${name}`}>{b.label}</button></form>) : null}
      {editable ? <form action={act}><Hidden op="item" sessionId={s.id} back={back}
        extra={{ item_id: item.id, expected_version: item.version ?? 1, early: item.early ? "false" : "true" }} />
        <button type="submit" className="secondary">{item.early ? "Not early" : "Mark as early discovery"}</button></form>
        : null}
    </div>
    {notes ? <details open={item.status === "discussing"}>
      <summary>Notes and follow-up{item.decision ? " (outcome saved)" : ""}</summary>
      <DiscussForm sessionId={s.id} itemId={item.id} version={item.version ?? 1} decision={item.decision}
        owners={agenda.owners ?? []} canFollowUp={Boolean(agenda.owners?.length)} initialKey={newKey()} />
    </details> : null}
    <p className="sr-only">Status: {STATUS_LABEL[item.status]}</p>
  </div>;
}

function FollowupButtons({ f, sessionId, back }: { f: Followup; sessionId: string; back: string }) {
  const states = f.state === "open" ? [["done", "Mark done"], ["dropped", "Drop"]] : [["open", "Reopen"]];
  return <span className="inline">{states.map(([state, label]) => <form action={act} key={state}>
    <Hidden op="followup_state" sessionId={f.session_id || sessionId} back={`${back}#followups`}
      extra={{ followup_id: f.id, expected_version: f.version, state }} />
    <button type="submit" className="secondary" aria-label={`${label}: ${f.title}`}>{label}</button>
  </form>)}</span>;
}

function AddPanel({ agenda, here }: { agenda: Agenda; here: string }) {
  const s = agenda.session;
  const candidates = agenda.candidates ?? [];
  const carry = agenda.carry_candidates ?? [];
  return <>
    <section aria-labelledby="add-shared">
      <h2 id="add-shared">Shared before the session</h2>
      <p className="hint">Updates the circle shared in the two weeks before this session that you can read. The agenda
        keeps the version you add; later edits are offered, not swapped in.</p>
      {candidates.length ? <ul className="cards compact">{candidates.map(c => <li key={c.checkin_id} className="card">
        <p className="summary">{c.summary}</p>
        <p className="hint">{c.author.is_you ? "You" : c.author.display_name} · {shortDay(c.window_key)}
          {c.project ? <> · {c.project.external_key}</> : null}{intentLabel(c.intent) ? <> · {intentLabel(c.intent)}</> : null}</p>
        <form action={act} className="inline"><Hidden op="add_update" sessionId={s.id} back={`${here}#agenda`}
          extra={{ checkin_id: c.checkin_id }} />
          <label><input type="checkbox" name="early" /> Early discovery</label>
          <button type="submit" aria-label={`Add to the agenda: ${c.summary}`}>Add</button></form>
      </li>)}</ul> : <p>No other shared updates to add.</p>}
    </section>
    <section aria-labelledby="add-live">
      <h2 id="add-live">Raised in the session</h2>
      <TopicForm sessionId={s.id} initialKey={newKey()} />
    </section>
    <section aria-labelledby="add-carry">
      <h2 id="add-carry">Carry forward</h2>
      <p className="hint">Open follow-ups from earlier sessions. Each can be carried into a session once.</p>
      {carry.length ? <ul className="rows">{carry.map(f => <li key={f.id}>
        <span><FollowupLine f={f} /></span>
        <form action={act}><Hidden op="carry" sessionId={s.id} back={`${here}#agenda`} extra={{ followup_id: f.id }} />
          <button type="submit" className="secondary" aria-label={`Carry forward: ${f.title}`}>Carry forward</button></form>
      </li>)}</ul> : <p>No open follow-ups to carry.</p>}
    </section>
  </>;
}
