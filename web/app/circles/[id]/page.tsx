import Link from "next/link";
import { addCircleMember } from "../../actions";
import { api, requireSession } from "../../lib/api";
import { Denied, Feedback, label, newKey } from "../../lib/ui";
import { act } from "../../sessions/actions";
import { WEEKDAYS, cadenceText } from "../../sessions/shared";

export const dynamic = "force-dynamic";

type Roster = {
  circle: { id: string; key: string; name: string; timezone: string; my_access: string; cadence_version: number;
            cadence: { frequency: string; weekday: number; local_time: string } };
  items: { display_name: string; role: string; joined_at: string; membership_id?: string }[];
  leads: { role: string; display_name: string; since: string }[];
};
type Member = { id: string; display_name: string };
type Circle = { id: string; name: string };

export default async function CirclePage({ params, searchParams }: {
  params: Promise<{ id: string }>; searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  await requireSession();
  const { id } = await params;
  const search = await searchParams;
  const roster = await api<Roster>(`/api/v1/circles/${encodeURIComponent(id)}/members`);
  if (!roster.data) return <main><h1>Circle</h1><Denied error={roster.error} /></main>;
  const { circle, items, leads } = roster.data;
  const manager = circle.my_access === "manage";
  const [members, circles] = manager ? await Promise.all([
    api<{ items: Member[] }>("/api/v1/admin/memberships?status=active"), api<{ items: Circle[] }>("/api/v1/circles"),
  ]) : [null, null];
  return <main>
    <p><Link href="/circles">← Circles</Link></p>
    <h1>{circle.name}</h1>
    <p className="intro"><code>{circle.key}</code> · {circle.timezone} · my access: {label(circle.my_access)}</p>
    <Feedback search={search} />
    <section aria-labelledby="cadence-heading" id="cadence">
      <h2 id="cadence-heading">Meeting cadence</h2>
      <p>{cadenceText(circle.cadence, circle.timezone)} · version {circle.cadence_version}</p>
      {circle.my_access === "manage" || circle.my_access === "facilitator" ? <details>
        <summary>Change the cadence</summary>
        <form action={act} className="stack narrow">
          <input type="hidden" name="op" value="cadence" />
          <input type="hidden" name="idempotency_key" value={newKey()} />
          <input type="hidden" name="circle_id" value={circle.id} />
          <input type="hidden" name="expected_cadence_version" value={circle.cadence_version} />
          <input type="hidden" name="return_to" value={`/circles/${circle.id}#cadence`} />
          <label htmlFor="frequency">How often</label>
          <select id="frequency" name="frequency" defaultValue={circle.cadence.frequency}>
            <option value="weekly">Weekly</option><option value="fortnightly">Every other week</option>
            <option value="monthly">Monthly (first matching weekday)</option></select>
          <label htmlFor="weekday">Day</label>
          <select id="weekday" name="weekday" defaultValue={String(circle.cadence.weekday)}>
            {WEEKDAYS.map((d, i) => <option key={d} value={i}>{d}</option>)}</select>
          <label htmlFor="local_time">Time ({circle.timezone})</label>
          <input id="local_time" name="local_time" type="time" required defaultValue={circle.cadence.local_time} />
          <p className="hint">Sessions already planned keep their time and the cadence version they were planned with.
            Only new sessions use the change.</p>
          <button type="submit">Save the cadence</button>
        </form>
      </details> : null}
      {circle.my_access !== "manage" ? <p><Link href={`/sessions?circle=${circle.id}`}>Sessions of this circle</Link></p>
        : null}
    </section>
    <section aria-labelledby="leads">
      <h2 id="leads">Facilitators and mentors</h2>
      {leads.length ? <ul>{leads.map(l => <li key={`${l.role}-${l.display_name}`}>{label(l.role)} · {l.display_name}</li>)}</ul>
        : <p>No facilitator or mentor assigned.</p>}
    </section>
    <section aria-labelledby="roster">
      <h2 id="roster">Roster ({items.length})</h2>
      {items.length ? <ul>{items.map(m => <li key={m.membership_id ?? m.display_name}>{m.display_name} · {label(m.role)}</li>)}</ul>
        : <p>No members yet.</p>}
    </section>
    {manager && members?.data ? <section aria-labelledby="add-member">
      <h2 id="add-member">Add or move a member</h2>
      <p className="hint">Moving someone changes their circle only. Their project access stays exactly as granted.</p>
      <form action={addCircleMember} className="stack narrow">
        <input type="hidden" name="idempotency_key" value={newKey()} />
        <input type="hidden" name="circle_id" value={circle.id} />
        <label htmlFor="membership_id">Member</label>
        <select id="membership_id" name="membership_id" required>
          {members.data.items.map(m => <option key={m.id} value={m.id}>{m.display_name}</option>)}
        </select>
        <label htmlFor="role">Participation</label>
        <select id="role" name="role"><option value="learner">Learner</option>
          <option value="facilitator">Facilitator</option><option value="mentor">Mentor</option></select>
        <label htmlFor="transfer">Move from another circle (optional)</label>
        <select id="transfer" name="transfer_from_circle_id" defaultValue="">
          <option value="">No, add to this circle</option>
          {(circles?.data?.items ?? []).filter(c => c.id !== circle.id).map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
        <button type="submit">Save</button>
      </form>
    </section> : null}
  </main>;
}
