export const dynamic = "force-dynamic";

type Summary = {
  mode: string;
  schema_revision: string;
  worker: { state: "waiting" | "active" | "stale"; last_seen_at: string | null };
  probe: { state: "queued" | "succeeded" | "unseeded"; completed_at: string | null };
  samples: { id: string; label: string }[];
};

async function loadSummary(): Promise<Summary | null> {
  try {
    const origin = process.env.FDE_API_ORIGIN ?? "http://127.0.0.1:8000";
    const response = await fetch(new URL("/api/v1/foundation/summary", origin), {
      cache: "no-store", signal: AbortSignal.timeout(3500)
    });
    return response.ok ? await response.json() as Summary : null;
  } catch {
    return null;
  }
}

export default async function Page() {
  const summary = await loadSummary();
  return <main>
    <h1>Learning workspace</h1>
    <p className="intro">Inspect runtime health and the synthetic learning scenarios.</p>
    {summary ? <>
      <section aria-labelledby="runtime">
        <h2 id="runtime">Runtime status</h2>
        <dl>
          <div><dt>Database revision</dt><dd><code>{summary.schema_revision}</code></dd></div>
          <div><dt>Worker heartbeat</dt><dd>{summary.worker.state}</dd></div>
          <div><dt>Durable probe</dt><dd>{summary.probe.state}</dd></div>
        </dl>
      </section>
      <section aria-labelledby="samples">
        <h2 id="samples">Synthetic scenarios ({summary.samples.length})</h2>
        {summary.samples.length > 0 ? <ul>{summary.samples.map(sample =>
          <li key={sample.id}>{sample.label}</li>)}</ul> : <p>No synthetic scenarios have been seeded.</p>}
      </section>
    </> : <p className="notice" role="status">Runtime data is unavailable. Check API readiness and refresh.</p>}
  </main>;
}
