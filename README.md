# FDE Learning Operations · Project 16 Phase 0 foundation v0.1.1

This is the Project 16 starting source for the P00 feeder of the RealRails FDE v1.3.5 document pack. It runs a local synthetic Next.js workspace over FastAPI and PostgreSQL, with Alembic migration, idempotent seed and a separate durable probe worker.

## Start with Docker Compose

From the extracted source directory, with Docker Engine and the Compose plugin running:

```sh
sha256sum -c SOURCE_MANIFEST.sha256
docker compose config --quiet
docker compose up --build -d
docker compose ps -a
```

Open http://127.0.0.1:3000. Allow a worker poll before running the smoke test. Expect the current migration head (EXPECTED_REVISION in scripts/smoke.py), three synthetic scenario rows, an active worker and one successful probe. API liveness and readiness are on http://127.0.0.1:8000. The database is private to the Compose network.

```sh
python3 scripts/smoke.py
docker compose exec -T api python -m unittest discover -s tests -v
docker compose down
```

The local synthetic password can be overridden by copying .env.example to .env. Stop without deleting the volume if you want to confirm persistence. Use a separate Compose project/data directory and available host ports for a fresh rehearsal.

## Native rehearsal

Use a dedicated UTF-8 PostgreSQL 17 database on loopback and Python 3.12 with Node 24. Set PGHOST, PGPORT, PGDATABASE, PGUSER and PGPASSWORD for that instance, and FDE_MODE=local-synthetic. In backend, install requirements.lock.txt in a virtual environment, run alembic upgrade head and python -m app.seed, start python -m app.worker, and start uvicorn app.main:app on loopback port 8000. In web, run npm ci, npm run typecheck, npm run build and npm run start -- --hostname 127.0.0.1 --port 3000. Set FDE_API_ORIGIN if the local API uses a different port.

## P00 handoff

Capture the source checksum, your repository and exact tested commit, Compose build/runtime and browser screen evidence, actual automated test output, and a fresh sanitized Repomix from your tested source. The bundled authoring evidence shows what was actually checked. Review the current phase post and use both starter registers. Formal P00 acceptance belongs to the Product Lead. Real identity and learning workflows are introduced by later phases.
