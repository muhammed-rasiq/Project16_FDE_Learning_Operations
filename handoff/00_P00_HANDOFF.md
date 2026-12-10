# Project 16 · P00 role-neutral source handoff

**Package revision** · v0.1.1 · 5 December 2026  
**Prior verified archive SHA-256** · e83bb62dd03be99d338cdb57e6dcbed4edc2f1e9b99cb322e96233aee2b16b77  
**Current Repomix SHA-256** · 8efc319180979b806e11a33d7d68dbba5187c0e6a873e93a1ee8759bbb986043

This package retains the verified v0.1.0 runtime. The README and architecture document are revised for Project 16 and role-neutral handoff. All other tracked source inputs were compared byte for byte. The new Repomix covers all 36 tracked files. The delivered archive is a starting point, with no assigned-repository commit or phase acceptance implied.

| Check | Evidence available or pending |
|---|---|
| P00-F01 | Prior native PostgreSQL 17.12 migration and seed replay passed. Next.js server-rendered output matched FastAPI. Compose execution needs qualification. |
| P00-I01 | Prior repeated durable worker execution and restart retained one completion and advanced heartbeat. |
| P00-S01 | Prior four automated checks passed, including rejected non-synthetic mode, remote DB host and missing credentials. |
| P00-U01 | Prior SSR HTTP and explicit unavailable state passed. Desktop and narrow visual browser checks were not run. |
| P00-R01 | Prior dependency install, TypeScript/Next.js build and native outage/recovery passed. Compose and pinned images were statically reviewed; container build/run was not executed. |

Review the carried-forward [native smoke transcript](evidence/native-smoke.txt). After adoption, capture the authorized repository, full tested commit, Compose execution, desktop and narrow browser evidence, and fresh sanitized Repomix. Use the current P00 feeder and the RealRails starter registers before requesting formal Product Lead disposition.
