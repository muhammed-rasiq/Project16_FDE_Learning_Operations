// Catch-up brief for a published session: readable by every circle participant (within their access),
// whether or not they joined the call. Participants can add to it afterwards without changing the recap.
import Link from "next/link";
import { api, requireSession } from "../../../lib/api";
import { Denied, Feedback, newKey } from "../../../lib/ui";
import type { CheckinView } from "../../../learning/shared";
import { BriefView } from "../../brief";
import { AddendumForm } from "../../forms";
import { when, type Brief } from "../../shared";

export const dynamic = "force-dynamic";

type Search = Record<string, string | string[] | undefined>;

export default async function BriefPage({ params, searchParams }: {
  params: Promise<{ id: string }>; searchParams: Promise<Search>;
}) {
  await requireSession();
  const { id } = await params;
  const search = await searchParams;
  const cursor = typeof search.addenda_cursor === "string" ? `?addenda_cursor=${encodeURIComponent(search.addenda_cursor)}` : "";
  const brief = await api<Brief>(`/api/v1/sessions/${encodeURIComponent(id)}/brief${cursor}`);
  if (!brief.data) {
    if (brief.error?.code === "BRIEF_NOT_PUBLISHED") return <main><h1>Catch-up brief</h1>
      <section><p>The recap for this session has not been published yet. It will appear here once the facilitators
        publish it.</p><p><Link href={`/sessions/${encodeURIComponent(id)}`}>See the agenda</Link></p></section></main>;
    return <main><h1>Catch-up brief</h1><Denied error={brief.error} /></main>;
  }
  const b = brief.data;
  const here = `/sessions/${b.session.id}/brief`;
  if (b.status === "preview") return <main><h1>Catch-up brief</h1>
    <section><p>Not published yet. <Link href={`/sessions/${b.session.id}/publish`}>Review and publish</Link>.</p></section>
  </main>;
  const mine = await api<{ items: CheckinView[] }>(
    `/api/v1/check-ins/mine?circle_id=${encodeURIComponent(b.session.circle.id)}&limit=20`);
  const updates = (mine.data?.items ?? [])
    .filter(u => (u.status === "submitted" || u.status === "corrected") && u.current.visibility === "circle")
    .map(u => ({ id: u.id, summary: u.current.summary }));
  return <main>
    <p><Link href={`/sessions?circle=${b.session.circle.id}`}>← Sessions of {b.session.circle.name}</Link> ·{" "}
      <Link href={`/sessions/${b.session.id}`}>Agenda</Link></p>
    <h1>Catch-up: {b.session.circle.name}</h1>
    <p className="intro">{when(b.session)} · published {b.session.published_at ?
      new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: b.session.timezone })
        .format(new Date(b.session.published_at)) : ""}</p>
    <Feedback search={search} />
    <BriefView brief={b} here={here} />
    <section aria-labelledby="add">
      <h2 id="add">Add to this brief</h2>
      <AddendumForm sessionId={b.session.id} initialKey={newKey()} updates={updates}
        facilitator={b.session.can_facilitate} />
    </section>
  </main>;
}
