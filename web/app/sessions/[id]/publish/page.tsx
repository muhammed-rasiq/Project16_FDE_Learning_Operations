// Publish review (facilitators): write the recap, preview the brief exactly as readers will get it
// (still filtered by each reader's access), then publish. After publishing, corrections create a new
// version with a reason; the original stays readable.
import Link from "next/link";
import { api, requireSession } from "../../../lib/api";
import { Denied, Feedback, newKey } from "../../../lib/ui";
import { act } from "../../actions";
import { BriefView } from "../../brief";
import { RecapForm } from "../../forms";
import { itemTitle, when, type Agenda, type Brief } from "../../shared";

export const dynamic = "force-dynamic";

type Search = Record<string, string | string[] | undefined>;

export default async function PublishPage({ params, searchParams }: {
  params: Promise<{ id: string }>; searchParams: Promise<Search>;
}) {
  await requireSession();
  const { id } = await params;
  const search = await searchParams;
  const agenda = await api<Agenda>(`/api/v1/sessions/${encodeURIComponent(id)}/agenda`);
  if (!agenda.data) return <main><h1>Publish review</h1><Denied error={agenda.error} /></main>;
  const s = agenda.data.session;
  const back = <p><Link href={`/sessions/${s.id}`}>← Back to the session</Link></p>;
  if (!s.can_facilitate) return <main>{back}<h1>Publish review</h1><Denied error={{ code: "FORBIDDEN" }} /></main>;
  if (s.state !== "closed" && s.state !== "published") return <main>{back}<h1>Publish review</h1>
    <section><p>{s.state === "cancelled" ? "This session was cancelled; there is nothing to publish."
      : "End the session first. The recap is written once the conversation is over."}</p></section></main>;
  const brief = await api<Brief>(`/api/v1/sessions/${s.id}/brief`);
  const b = brief.data;
  const choices = agenda.data.items.filter(i => i.origin === "async")
    .map(i => ({ id: i.id, label: `${i.number}. ${itemTitle(i)}` }));
  const latest = b?.recap ?? null;
  const previous = latest ? { id: latest.id, content: latest.content, visibility: latest.visibility,
    milestones: (b?.milestones ?? []).map(m => m.id), version: latest.content_version } : null;
  return <main>
    {back}
    <h1>Publish review · {s.circle.name}</h1>
    <p className="intro">{when(s)}</p>
    <Feedback search={search} />
    {s.state === "closed" && latest ? <section aria-labelledby="publish" className="controls">
      <h2 id="publish">Ready to publish?</h2>
      <p>Check the preview below. Once published, the recap and its snapshot stay as they are; later changes are new
        versions with a reason, and participants can add to the brief without changing it.</p>
      <form action={act}>
        <input type="hidden" name="op" value="transition" />
        <input type="hidden" name="idempotency_key" value={newKey()} />
        <input type="hidden" name="session_id" value={s.id} />
        <input type="hidden" name="action" value="publish" />
        <input type="hidden" name="expected_version" value={s.version} />
        <input type="hidden" name="return_to" value={`/sessions/${s.id}/publish`} />
        <button type="submit">Publish to the circle</button>
      </form>
    </section> : null}
    {s.state === "published" ? <p className="notice ok" role="status">Published.{" "}
      <Link href={`/sessions/${s.id}/brief`}>Open the catch-up brief</Link>.</p> : null}

    <section aria-labelledby="write">
      <h2 id="write">{latest ? "Correct the recap" : "Write the recap"}</h2>
      {latest ? <details>
        <summary>Make a correction (version {latest.content_version + 1})</summary>
        <RecapForm sessionId={s.id} initialKey={newKey()} choices={choices} previous={previous} />
      </details> : <RecapForm sessionId={s.id} initialKey={newKey()} choices={choices} previous={null} />}
    </section>

    {b && latest ? <section aria-labelledby="preview" className="preview">
      <h2 id="preview">{s.state === "published" ? "As published" : "Preview"}</h2>
      <p className="hint">This is what you can see. Each reader sees only the items and milestones they are allowed
        to see today, numbered without gaps.</p>
      <BriefView brief={b} preview here={`/sessions/${s.id}/publish`} />
    </section> : null}
  </main>;
}
