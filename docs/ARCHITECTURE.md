# Project 16 · P00 architecture record

- **ADR-001 · One application stack.** Next.js and TypeScript render the P00 workspace from FastAPI. PostgreSQL is authoritative. SQLAlchemy owns connections and Alembic owns migrations. Python and npm package versions are locked. API and web publish on loopback only in the Compose profile.
- **ADR-002 · Local synthetic boundary.** Application settings accept exactly local-synthetic mode and restricted database hosts. Production identity and organizational grants start at P01. Use the supplied local rehearsal only with the synthetic fixtures.
- **ADR-003 · Durable probe.** One startup probe uses a unique idempotency key. Claim and completion commit atomically in PostgreSQL. Worker heartbeat and probe state are read from the datastore. Real learning jobs and all external side effects are outside P00.
- **ADR-004 · Role-task evolution.** The shell displays running status and contextual synthetic scenario labels, with explicit unavailable and unseeded states. Domain modules come from their phase feeders. The current source has no future-module placeholders.
- **ADR-005 · Operations.** Database or schema failure returns a redacted 503. Structured request logs include correlation ID, route, status and latency. The two RealRails repository starter registers are installed.
