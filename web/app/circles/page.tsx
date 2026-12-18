import Link from "next/link";
import { createCircle } from "../actions";
import { api, can, requireSession } from "../lib/api";
import { Denied, Feedback, label, newKey } from "../lib/ui";

export const dynamic = "force-dynamic";

type Circle = {
  id: string; key: string; name: string; timezone: string; my_access: string; member_count: number;
  cadence: { frequency?: string; weekday?: number; local_time?: string };
};
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

export default async function CirclesPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const session = await requireSession();
  const search = await searchParams;
  const circles = await api<{ items: Circle[] }>("/api/v1/circles");
  if (!circles.data) return <main><h1>Circles</h1><Denied error={circles.error} /></main>;
  return <main>
    <h1>Circles</h1>
    <p className="intro">Continuing professional circles. Joining a circle does not grant project access.</p>
    <Feedback search={search} />
    <section aria-labelledby="circle-list">
      <h2 id="circle-list">{can(session, "circles.manage") ? "All circles" : "My circles"}</h2>
      {circles.data.items.length ? <div className="table-wrap"><table>
        <caption className="sr-only">Circles</caption>
        <thead><tr><th scope="col">Circle</th><th scope="col">Rhythm</th><th scope="col">Members</th><th scope="col">My access</th></tr></thead>
        <tbody>{circles.data.items.map(c => <tr key={c.id}>
          <th scope="row"><Link href={`/circles/${c.id}`}>{c.name}</Link> <code>{c.key}</code></th>
          <td>{label(c.cadence.frequency ?? "weekly")}, {DAYS[c.cadence.weekday ?? 0]} {c.cadence.local_time} ({c.timezone})</td>
          <td>{c.member_count}</td><td>{label(c.my_access)}</td>
        </tr>)}</tbody>
      </table></div> : <p>You are not in a circle yet.</p>}
    </section>
    {can(session, "circles.manage") ? <section aria-labelledby="new-circle">
      <h2 id="new-circle">Create a circle</h2>
      <form action={createCircle} className="stack narrow">
        <input type="hidden" name="idempotency_key" value={newKey()} />
        <label htmlFor="key">Key</label><input id="key" name="key" required pattern="[a-z0-9][a-z0-9-]{1,62}" />
        <label htmlFor="name">Name</label><input id="name" name="name" required maxLength={120} />
        <label htmlFor="timezone">Time zone</label><input id="timezone" name="timezone" required defaultValue="Asia/Kolkata" />
        <label htmlFor="frequency">Rhythm</label>
        <select id="frequency" name="frequency"><option value="weekly">Weekly</option>
          <option value="fortnightly">Fortnightly</option><option value="monthly">Monthly</option></select>
        <label htmlFor="weekday">Day</label>
        <select id="weekday" name="weekday" defaultValue="2">{DAYS.map((d, i) => <option key={d} value={i}>{d}</option>)}</select>
        <label htmlFor="local_time">Local time</label><input id="local_time" name="local_time" type="time" required defaultValue="10:00" />
        <button type="submit">Create circle</button>
      </form>
    </section> : null}
  </main>;
}
