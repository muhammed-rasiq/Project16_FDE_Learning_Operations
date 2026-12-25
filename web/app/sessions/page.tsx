// Sessions of a learning circle: upcoming and past, each with its local time in the circle's zone.
// Facilitators plan the next one here, from the circle's cadence or at a specific local time.
import Link from "next/link";
import { api, requireSession } from "../lib/api";
import { Denied, Feedback, newKey } from "../lib/ui";
import { participation } from "../learning/data";
import { act } from "./actions";
import { MODES, StateBadge, cadenceText, when, type SessionView } from "./shared";

export const dynamic = "force-dynamic";

type Search = Record<string, string | string[] | undefined>;
type List = { items: SessionView[]; next_cursor: string | null; can_plan: boolean };
type Roster = { circle: { timezone: string; cadence: { frequency: string; weekday: number; local_time: string };
                          cadence_version: number } };

export default async function SessionsPage({ searchParams }: { searchParams: Promise<Search> }) {
  const session = await requireSession();
  const search = await searchParams;
  const circles = await participation(session);
  if (!circles.length) return <main><h1>Sessions</h1>
    <section><p>You are not part of a learning circle yet, so there are no sessions to show.</p></section></main>;
  const wanted = typeof search.circle === "string" ? search.circle : circles[0].id;
  const circle = circles.find(c => c.id === wanted) ?? circles[0];
  const cursor = typeof search.cursor === "string" ? `&cursor=${encodeURIComponent(search.cursor)}` : "";
  const [list, roster] = await Promise.all([
    api<List>(`/api/v1/sessions?circle_id=${encodeURIComponent(circle.id)}&limit=10${cursor}`),
    api<Roster>(`/api/v1/circles/${encodeURIComponent(circle.id)}/members`),
  ]);
  if (!list.data) return <main><h1>Sessions</h1><Denied error={list.error} /></main>;
  const existing = typeof search.session === "string" ? search.session : null;
  const here = `/sessions?circle=${circle.id}`;
  const now = Date.now();
  const upcoming = list.data.items.filter(s => new Date(s.starts_at).getTime() >= now && s.state !== "cancelled")
    .reverse();
  const rest = list.data.items.filter(s => !upcoming.includes(s));
  const zone = roster.data?.circle.timezone ?? "";
  return <main>
    <h1>Sessions</h1>
    <p className="intro">Live, hybrid or asynchronous sessions of your circle. Every session ends with a catch-up
      brief, so nobody has to join every call to stay connected.</p>
    {circles.length > 1 ? <nav aria-label="Circles" className="tabs"><ul>
      {circles.map(c => <li key={c.id}><Link href={`/sessions?circle=${c.id}`}
        aria-current={c.id === circle.id ? "page" : undefined}>{c.name}</Link></li>)}
    </ul></nav> : null}
    <Feedback search={search} />
    {existing ? <p><Link href={`/sessions/${existing}`}>Open the session already planned for that time</Link></p> : null}
    {roster.data ? <p className="hint">Cadence: {cadenceText(roster.data.circle.cadence, zone)} ·{" "}
      <Link href={`/circles/${circle.id}#cadence`}>circle settings</Link></p> : null}

    <section aria-labelledby="upcoming">
      <h2 id="upcoming">Coming up in {circle.name}</h2>
      {upcoming.length ? <ul className="cards">{upcoming.map(s => <SessionCard key={s.id} s={s} />)}</ul>
        : <p>No session is planned yet.</p>}
    </section>

    {list.data.can_plan ? <section aria-labelledby="plan">
      <h2 id="plan">Plan a session</h2>
      <form action={act} className="stack narrow">
        <input type="hidden" name="op" value="plan" />
        <input type="hidden" name="idempotency_key" value={newKey()} />
        <input type="hidden" name="circle_id" value={circle.id} />
        <input type="hidden" name="return_to" value={`${here}#plan`} />
        <label htmlFor="mode">Format</label>
        <select id="mode" name="mode" defaultValue="hybrid">
          {MODES.map(m => <option key={m.value} value={m.value}>{m.label}</option>)}
        </select>
        <fieldset className="choice column">
          <legend>When</legend>
          <label><input type="radio" name="when" value="cadence" defaultChecked /> Next free time from the circle’s
            cadence</label>
          <label><input type="radio" name="when" value="specific" /> A specific time (in {zone || "the circle’s zone"})</label>
        </fieldset>
        <div className="inline">
          <label htmlFor="local_date">Date</label><input id="local_date" name="local_date" type="date" />
          <label htmlFor="local_time">Time</label><input id="local_time" name="local_time" type="time" />
        </div>
        <p className="hint">Only used for a specific time. Times that do not exist because of a daylight-saving change
          are refused rather than moved.</p>
        <label htmlFor="duration_minutes">Length (minutes)</label>
        <input id="duration_minutes" name="duration_minutes" type="number" min={5} max={480} defaultValue={60}
          className="short" />
        <button type="submit">Plan the session</button>
      </form>
    </section> : null}

    <section aria-labelledby="past">
      <h2 id="past">Earlier and cancelled</h2>
      {rest.length ? <ul className="cards">{rest.map(s => <SessionCard key={s.id} s={s} />)}</ul>
        : <p>No earlier sessions.</p>}
      {list.data.next_cursor ? <p><Link href={`${here}&cursor=${encodeURIComponent(list.data.next_cursor)}`}>
        Older sessions</Link></p> : null}
    </section>
  </main>;
}

function SessionCard({ s }: { s: SessionView }) {
  return <li className="card">
    <p className="card-head"><strong>{when(s)}</strong> <StateBadge state={s.state} /></p>
    <p className="hint">{MODES.find(m => m.value === s.mode)?.label} · {s.duration_minutes} minutes</p>
    {s.cancel_reason ? <p>Cancelled: {s.cancel_reason}</p> : null}
    <p className="inline">
      {s.state !== "cancelled" ? <Link href={`/sessions/${s.id}`}>
        {s.can_facilitate && s.state !== "published" ? "Open the facilitator console" : "Agenda"}</Link> : null}
      {s.state === "published" ? <Link href={`/sessions/${s.id}/brief`}>Read the catch-up brief</Link> : null}
      {s.can_facilitate && (s.state === "closed" || s.state === "published") ?
        <Link href={`/sessions/${s.id}/publish`}>{s.state === "closed" ? "Write and publish the recap" : "Recap versions"}</Link>
        : null}
    </p>
  </li>;
}
