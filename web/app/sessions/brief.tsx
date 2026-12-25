// The catch-up brief, shared by the published page and the facilitator's publish review.
// Order: what you need first (recap, milestones, your own commitments), then what was discussed,
// then what people added afterwards, clearly separated from the recap itself.
import Link from "next/link";
import { newKey } from "../lib/ui";
import { act } from "./actions";
import {
  ATTENDANCE_NOTE, FollowupLine, ItemBody, UNKNOWN_NOTE, shortDay, stamp, when, type Brief, type Followup,
} from "./shared";

export function BriefView({ brief, preview = false, here }: { brief: Brief; preview?: boolean; here: string }) {
  const s = brief.session;
  const zone = s.timezone;
  const discussed = brief.items.filter(i => i.status === "discussed").length;
  return <>
    <p className="notice attendance" role="note">{ATTENDANCE_NOTE} {UNKNOWN_NOTE}</p>
    <section aria-labelledby="glance">
      <h2 id="glance">At a glance</h2>
      <p>{when(s)} · {brief.items.length === 1 ? "1 item" : `${brief.items.length} items`} on the agenda,{" "}
        {discussed} discussed · {brief.milestones.length === 1 ? "1 milestone" : `${brief.milestones.length} milestones`} ·{" "}
        {brief.followups.length === 1 ? "1 follow-up" : `${brief.followups.length} follow-ups`}</p>
      <p className="hint">Counts cover only what you can see.</p>
    </section>

    <section aria-labelledby="recap-heading" className="recap">
      <h2 id="recap-heading">Recap{preview ? " (not yet published)" : ""}</h2>
      {brief.recap ? <>
        <p className="hint">Written by {brief.recap.author} · {stamp(brief.recap.created_at, zone)}
          {brief.recap.visibility === "facilitators" ? " · facilitators only" : ""}
          {brief.recap.content_version > 1 ? <> · corrected (version {brief.recap.content_version})</> : null}</p>
        {brief.recap.correction_reason ? <p className="notice" role="note">Correction: {brief.recap.correction_reason}</p>
          : null}
        <p className="detail">{brief.recap.content}</p>
        {brief.original_recap ? <details><summary>Read the original recap (version 1,{" "}
          {stamp(brief.original_recap.created_at, zone)})</summary>
          <p className="detail">{brief.original_recap.content}</p>
          {brief.revisions.length > 2 ? <ol className="history">{brief.revisions.slice(1).map(r =>
            <li key={r.content_version}>Version {r.content_version} · {stamp(r.created_at, zone)} · {r.correction_reason}</li>)}
          </ol> : null}
        </details> : null}
      </> : <p>No recap has been written yet.</p>}
    </section>

    {brief.milestones.length ? <section aria-labelledby="milestones">
      <h2 id="milestones">Milestones worth revisiting</h2>
      <ul className="cards">{brief.milestones.map(m => <li key={m.id} className="card milestone">
        <ItemBody item={m} timeZone={zone} />
        {m.source ? <p><Link href={`/learning/updates/${m.source.checkin_id}`}>Open the update</Link></p> : null}
      </li>)}</ul>
    </section> : null}

    {brief.my_open_followups.length ? <section aria-labelledby="mine">
      <h2 id="mine">Your open commitments in {s.circle.name}</h2>
      <ul className="rows">{brief.my_open_followups.map(f => <li key={f.id}>
        <span><FollowupLine f={f} /></span>
        {!preview ? <DoneButton f={f} back={here} /> : null}
      </li>)}</ul>
    </section> : null}

    <section aria-labelledby="discussed">
      <h2 id="discussed">What was on the agenda</h2>
      {brief.items.length ? <ol className="agenda">{brief.items.map(i => <li key={i.id} className="card item">
        <p className="item-number" aria-hidden="true">{i.number}</p>
        <div><ItemBody item={i} timeZone={zone} />
          {i.source ? <p><Link href={`/learning/updates/${i.source.checkin_id}`}>Open the update</Link></p> : null}</div>
      </li>)}</ol> : <p>Nothing on the agenda that you can see.</p>}
    </section>

    <section aria-labelledby="fu" id="followups">
      <h2 id="fu">Follow-ups</h2>
      {brief.followups.length ? <ul className="rows">{brief.followups.map(f => <li key={f.id}>
        <span><FollowupLine f={f} /></span></li>)}</ul> : <p>No follow-ups were agreed.</p>}
    </section>

    {!preview ? <section aria-labelledby="addenda-heading" id="addenda" className="addenda">
      <h2 id="addenda-heading">Added after the session</h2>
      <p className="hint">Contributions from the circle after the recap. They are not part of the recap and do not
        change it.</p>
      {brief.addenda.length ? <ul className="cards">{brief.addenda.map(d => <li key={d.id} className="card">
        <p className="card-head"><strong>{d.author.is_you ? "You" : d.author.display_name}</strong>
          <span className="hint"> · {stamp(d.created_at, zone)}
            {d.recap_version_at_time ? <> · added to recap version {d.recap_version_at_time}</> : null}</span>
          {d.scope === "facilitators" ? <span className="badge">Facilitators only</span> : null}</p>
        <p className="detail">{d.content}</p>
        {d.attached_update ? <p className="hint">Attached update:{" "}
          <Link href={`/learning/updates/${d.attached_update.checkin_id}`}>{d.attached_update.summary}</Link></p> : null}
      </li>)}</ul> : <p>Nothing added yet.</p>}
      {brief.addenda_next_cursor ? <p><Link href={`${here}?addenda_cursor=${encodeURIComponent(brief.addenda_next_cursor)}#addenda`}>
        More additions</Link></p> : null}
    </section> : null}
  </>;
}

function DoneButton({ f, back }: { f: Followup; back: string }) {
  return <form action={act}>
    <input type="hidden" name="op" value="followup_state" />
    <input type="hidden" name="idempotency_key" value={newKey()} />
    <input type="hidden" name="session_id" value={f.session_id} />
    <input type="hidden" name="followup_id" value={f.id} />
    <input type="hidden" name="expected_version" value={f.version} />
    <input type="hidden" name="state" value="done" />
    <input type="hidden" name="return_to" value={back} />
    <button type="submit" className="secondary" aria-label={`Mark done: ${f.title}`}>Mark done</button>
  </form>;
}

export function sessionDay(brief: Brief): string {
  return shortDay(brief.session.local_start);
}
