// Project pulse for one circle and a window of days. Everything shown is already scoped by the API.
import Link from "next/link";
import { api, requireSession } from "../../lib/api";
import { Denied } from "../../lib/ui";
import { participation } from "../data";
import { Card, Coverage, day, type Pulse } from "../shared";

export const dynamic = "force-dynamic";

type Search = Record<string, string | string[] | undefined>;
const one = (v: string | string[] | undefined) => (typeof v === "string" ? v : "");

export default async function PulsePage({ searchParams }: { searchParams: Promise<Search> }) {
  const session = await requireSession();
  const search = await searchParams;
  const circles = await participation(session);
  const circleId = one(search.circle) || circles[0]?.id;
  if (!circleId) return <main><h1>Project pulse</h1>
    <section><p>The pulse is for members, facilitators and mentors of a learning circle.</p></section></main>;
  const query = new URLSearchParams({ circle_id: circleId });
  for (const name of ["as_of", "days", "cursor"]) if (one(search[name])) query.set(name, one(search[name]));
  const pulse = await api<Pulse>(`/api/v1/pulse?${query}`);
  if (!pulse.data) return <main><h1>Project pulse</h1>
    {pulse.error?.code === "FORBIDDEN"
      ? <section><p className="notice" role="status">The pulse is for members, facilitators and mentors of this circle.
          Administering the organization does not include reading circle contributions.</p></section>
      : <Denied error={pulse.error} />}</main>;
  const p = pulse.data;
  const days = one(search.days) || "7";
  const older = p.next_cursor ? new URLSearchParams({ circle: circleId, days, cursor: p.next_cursor,
    ...(one(search.as_of) ? { as_of: one(search.as_of) } : {}) }) : null;
  return <main>
    <p><Link href={`/learning?circle=${circleId}`}>← Your Learning Circle</Link></p>
    <h1>Project pulse · {p.circle.name}</h1>
    <p className="intro">What has been shared in this circle that you are allowed to see.</p>
    {p.window.stale ? <p className="notice" role="status">You are looking at an earlier window, ending {day(p.window.to)}.{" "}
      <Link href={`/learning/pulse?circle=${circleId}`}>Show the latest</Link></p> : null}
    <form method="get" className="inline filters" aria-label="Window">
      <input type="hidden" name="circle" value={circleId} />
      <label htmlFor="as_of">Up to</label>
      <input id="as_of" name="as_of" type="date" max={p.window.today} defaultValue={p.window.to} />
      <label htmlFor="days">Days</label>
      <select id="days" name="days" defaultValue={days}>
        {["1", "7", "14", "31"].map(d => <option key={d} value={d}>{d === "1" ? "1 day" : `${d} days`}</option>)}
      </select>
      <button type="submit" className="secondary">Show</button>
    </form>
    <section aria-labelledby="coverage"><h2 id="coverage" className="sr-only">Coverage</h2><Coverage pulse={p} /></section>
    <section aria-labelledby="contributions">
      <h2 id="contributions">Contributions</h2>
      {p.items.length ? <ul className="cards">{p.items.map(card => <Card key={card.id} card={card} timeZone={p.circle.timezone} />)}</ul>
        : <p>Nothing shared in this window. Sharing is optional, and a quiet window says nothing about anyone.</p>}
      {older ? <p><Link href={`/learning/pulse?${older}`}>Older contributions</Link></p> : null}
      {search.cursor ? <p><Link href={`/learning/pulse?circle=${circleId}&days=${days}${one(search.as_of) ? `&as_of=${one(search.as_of)}` : ""}`}>
        Back to the newest</Link></p> : null}
    </section>
  </main>;
}
