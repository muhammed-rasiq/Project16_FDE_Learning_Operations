// Your Learning Circle: one-box quick share for the chosen circle, then what the circle has shared.
import Link from "next/link";
import { api, requireSession } from "../lib/api";
import { Feedback, newKey } from "../lib/ui";
import { contributableProjects, participation } from "./data";
import { ShareForm } from "./forms";
import { Card, Coverage, type Pulse } from "./shared";

export const dynamic = "force-dynamic";

type Search = Record<string, string | string[] | undefined>;

export default async function LearningHome({ searchParams }: { searchParams: Promise<Search> }) {
  const session = await requireSession();
  const search = await searchParams;
  const circles = await participation(session);
  if (!circles.length) return <main>
    <h1>Your Learning Circle</h1>
    <section><p>You are not part of a learning circle yet. Once you join one, you can share discoveries,
      early wins and questions with it here.</p></section>
  </main>;
  const wanted = typeof search.circle === "string" ? search.circle : circles[0].id;
  const circle = circles.find(c => c.id === wanted) ?? circles[0];
  const [projects, pulse] = await Promise.all([
    contributableProjects(),
    api<Pulse>(`/api/v1/pulse?circle_id=${encodeURIComponent(circle.id)}&limit=5`),
  ]);
  const update = typeof search.update === "string" ? search.update : null;
  return <main>
    <h1>Your Learning Circle</h1>
    <p className="intro">Share what you are learning, whenever it suits you. Short is fine; you can add more later.</p>
    {circles.length > 1 ? <nav aria-label="Circles" className="tabs"><ul>
      {circles.map(c => <li key={c.id}><Link href={`/learning?circle=${c.id}`}
        aria-current={c.id === circle.id ? "page" : undefined}>{c.name}</Link></li>)}
    </ul></nav> : null}
    <Feedback search={search} />
    {update ? <p><Link href={`/learning/updates/${update}`}>Open the update you just saved</Link></p> : null}
    <section aria-labelledby="share">
      <h2 id="share">Share with {circle.name}</h2>
      <ShareForm key={circle.id} circle={{ id: circle.id, name: circle.name }} projects={projects} initialKey={newKey()} />
    </section>
    <section aria-labelledby="pulse">
      <h2 id="pulse">Recently shared in {circle.name}</h2>
      {pulse.data ? <>
        <Coverage pulse={pulse.data} />
        {pulse.data.items.length ? <ul className="cards">{pulse.data.items.map(card =>
          <Card key={card.id} card={card} timeZone={pulse.data!.circle.timezone} />)}</ul>
          : <p>Nothing shared in the last week yet. Sharing is optional, and a quiet week says nothing about anyone.</p>}
        <p><Link href={`/learning/pulse?circle=${circle.id}`}>Open the full project pulse</Link> ·{" "}
          <Link href="/learning/mine">My updates</Link></p>
      </> : <p className="notice" role="status">The pulse is not available right now.</p>}
    </section>
  </main>;
}
