# P08 case-study and release verification

> Repository layout note: recorded verification commands/results and `apps/api`/`apps/web` paths below belong to the previous workspace layout. They are preserved as historical evidence, not fresh validation of the standalone split. Current backend paths, separate frontend startup/checks and split verification are documented in [repository layout](33_REPOSITORY_LAYOUT.md).

Status: **complete locally**, 2026-10-15. P00–P08 are complete; P09 remains future scope. The optional P08 live-model rerun was explicitly skipped at the user's request to save resources. Prior genuine-model results remain recorded in [P06 verification](21_P06_VERIFICATION.md); they are not new P08 inference results.

## Delivered scope

P08 composes the existing authenticated modules without adding business arithmetic or AI authority. It supplies an opt-in synthetic dataset and public-HTTP seed/reuse command, an authenticated workflow guide, keyboard/focus/error improvements, desktop/mobile case-study coverage, bounded benchmark artifacts, local release gates and hardened paired database/media backups. Normal startup creates no demo accounts or business data. See the [case-study runbook](24_CASE_STUDY_RUNBOOK.md).

Private note downloads now restrict access to validated text assets and verify regular-file type, exact size and SHA256 on the same symlink-safe nonblocking handle used for streaming. Generic note routes cannot bypass canonical IFC download authorization/integrity checks. Five regression cases cover file substitution and IFC route separation. The frontend proxy retains authorized report/content hash headers; the web container no longer receives database/session secrets.

No database schema or public endpoint payload changed in P08. Existing migrations and the exact deployed 59-path OpenAPI contract remain current. No Django, cloud storage, cloud deployment or new dependencies were introduced.

## Executed verification

The local check stages were run sequentially to limit resource use. Their aggregate results are below; neither an uninterrupted monolithic `check.sh` run nor a hosted GitHub Actions run is claimed.

| Check | Actual result |
|---|---|
| `docker compose run --build --rm test` | 513 backend tests passed, no skips, 139.32 s; separate `_test` database upgrade/downgrade-to-base/upgrade passed |
| Root script pytest stage, through the API image with read-only `/checks` | 38 passed, 16.68 s: 15 release gates, 22 backup/failure/recovery cases, one seed wrapper case |
| API and root-script Ruff lint/format stages | Passed; API format check covered 112 files |
| `docker compose run --no-deps --rm -T web-check` | ESLint, full TypeScript and 82 tests across 11 files passed on the final production UI; 85.62 s total |
| `docker compose build api`, then `docker compose build web`, then `docker compose build e2e` | Final resumed images built successfully in sequence; Next.js 16.4.0 build included full-project TypeScript, including the final browser timing configuration |
| `docker compose run --no-deps --rm -T -v "$PWD/test-results:/app/test-results" e2e` | Final clean Chromium suite: **17 passed, one optional P06 live-AI case skipped**, 1.9 min, one worker, zero retries |
| Render all profiles into `python /checks/check-release.py compose` | Passed, 11 services: local-only ports/networks, persistent storage, health/security and bounded native workloads |
| `python /checks/check-release.py runtime` with read-only scripts/contracts mounts | Passed, 10 public HTTP checks, zero successful domain mutations; API/web health, anonymous denial/security headers, untrusted Origin rejection and exact deployed OpenAPI |
| `docker compose exec -T api alembic check` | No new upgrade operations detected |
| Native `import ifcopenshell` | IfcOpenShell 0.9.0 loaded |
| `docker compose exec -T worker celery -A app.worker.celery_app inspect ping --timeout 5` | Pong; one node online |
| Final static review | Shell syntax and `git diff --check` passed; changed-file private-key/token pattern scan passed and `.env` excluded |

Backend/script tests and the final UI component suite passed before the user-requested shutdown. Production code was unchanged afterward; only the central browser timing configuration changed. The resumption rebuilt the final images and ran the complete browser regression and final deployed checks, without repeating unchanged suites or downloading AI. Browser regression includes actual Celery/IfcOpenShell imports, local Fragments selection, IFC estimating, revision comparisons/reviews/reproducible reports and all earlier conceptual workflows.

## Corrected failures and interruptions

The first check wrapper was edited while running and exited 127 after backend/script stages; this was an interrupted verification attempt. The host-only seed wrapper test was moved into the standalone script suite, leaving the final 513 backend cases without skips.

The first full browser run passed 16 prior cases but timed out in the new case-study units selector; named combobox roles corrected the accessible-label mismatch, and the targeted case then passed. Later full attempts hit cumulative 30-second workflow budgets in scheduling/estimating after successful saves and exact numeric assertions. The central workflow budget is now 90 seconds, with 30-second action/navigation limits; assertion timeouts, zero retries and one worker remain unchanged. The final complete suite passed with this configuration. Earlier interrupted/failed attempts are not counted as successful release runs.

The previous disk-pressure cleanup removed historical `/tmp` logs, seed receipts, test backup copies and intermediate benchmark/screenshots. Their executed results are retained below; those former files are no longer available. Final browser evidence was regenerated during this resumption.

## Final standard case-study sample

Dataset `synthetic-case-study/1.0.0`; artifact schema `case-study-browser-benchmark/1.0.0`. The final artifact at `test-results/case-study-synthetic-case--c4e9d-enario-evidence-and-reports-chromium/case-study-benchmark.json` has status `completed`, one sample and nine completed stages. Total automation wall time was **14880.52 ms**:

| Stage | Wall time (ms) |
|---|---:|
| Registration and explicit project setup | 1580.54 |
| Onboarding, keyboard and desktop evidence | 922.53 |
| Concept preview and save | 2089.71 |
| Rate CSV, scope and estimate | 2719.82 |
| Activity CSV, calendar, productivity and schedule | 2067.92 |
| Coherent baseline freeze | 759.79 |
| Explicit width scenario | 1475.46 |
| Saved evidence (AI not requested) | 959.44 |
| Reports, immutable sources and mobile | 2295.24 |

Manifest SHA256: `3c4a00a2851a0d26ae8f951359f67b2ecac79fc957ce7c5084fc172f765da3cb`. All three CSV byte sizes/hashes matched the manifest. Saved source/engine hashes, evidence hash and actual HTML/JSON report byte hashes are retained in the local artifact. Exact observed outputs matched the fixture:

- Concept quantities: footprint 80 m2, GFA 160 m2, gross envelope 216 m2, slab 32 m3. The 12 m width alternative produced 96, 192, 240 and 38.4 respectively.
- Priced scope: two priced and two explicitly excluded quantities; PKR 960000.00 direct and 1104000.00 after independent additions. Alternative PKR 1324800.00; delta PKR 220800.00, 20%. These are synthetic scoped figures, not a whole-project budget.
- Explicit GFA/productivity rule: 11 workdays finishing 2026-10-30 to 12 finishing 2026-11-02; critical A–C–D. The separate fixed-duration graph remains a distinct 10-day fixture.
- Saved evidence delta/citation matched the immutable scenario hash. Report downloads matched saved evidence, and the baseline remained byte-equivalent after scenario/export/reload.

All three regenerated PNGs were visually inspected: `case-study-desktop-guide.png`, `case-study-desktop-scenario.png`, `case-study-mobile-scenario.png`. Guide skip navigation focused the main region. Named metric regions accepted keyboard horizontal panning; at 390×844 the delta cell was fully visible with no overall page overflow. The wide table scrolls within its region. These are basic accessibility checks, not a full WCAG audit. Sidebar account identity is masked.

AI was `not_requested`, provider `Unavailable`, and the saved-evidence/citation workflow still passed. The user explicitly declined the optional P08 live-AI rerun because it would require downloading the roughly 7 GB provider image removed during cleanup. The opt-in `P08_LIVE_AI=1` branch is implemented but unexecuted in P08; it must obtain a genuine saved 201 answer with allowlisted citations before recording completion. No simulated provider response is counted as genuine inference.

## Measurement environment and limits

Docker Linux arm64; Chromium 156.0.8078.4; Node.js 22.23.3; one browser worker. E2E was capped at two CPUs/2 GiB; Celery at one CPU/1 GiB/256 PIDs. API/web had no explicit CPU/RAM caps. Docker VM memory was approximately 7.748 GiB. Optional inference was off. Host load, unrelated-container load and caches remained uncontrolled.

Measurements include browser actions, network, rendering and assertions against an already-running retained-data stack; builds/startup are excluded. Earlier completed intermediate sample: 39227.50 ms under different host load, before the central timing fix. These are individual automation samples with prior failures, not controlled repetitions, engine CPU measurements, human task durations, percentiles, throughput guarantees or time-savings evidence. Synthetic prices/productivity establish neither market accuracy nor engineering validity.

## Actual demo and restart persistence

The real authenticated public-HTTP seed created nine saved sources in 19 calls. Reuse verified source IDs, hashes and exact values in 10 calls without domain writes. `docker compose --profile ai down` without `-v`, followed by a healthy restart and another 10-call reuse, preserved those values/IDs/hashes. The single automation samples were 0.441639, 0.239801 and 0.316486 seconds; they are not engine or user-performance benchmarks. Historical receipts were deleted during the requested disk cleanup.

The seed uses existing authorized APIs, explicit existing-admin login or opt-in registration, a fresh labelled project, immutable inputs and no IFC import/inference/approval. Creation reserves a private receipt before HTTP side effects. Limits are 32 calls, 2 MiB responses, HTTPX 30-second read/write/pool inactivity and five-second connect timeouts; there is no overall request wall-clock deadline. Reuse performs GETs after login and never repairs/overwrites data.

## Actual backup and isolated restore

`./scripts/backup.sh /tmp/construction-p08-backup` published a validated 650368-byte custom database dump and 175861-byte media archive with verified `SHA256SUMS`, 0600 files and a 0700 directory. Previously running writers recovered. All 38 archive media files matched the check-time volume hashes.

`pg_restore --exit-on-error --no-owner` restored a fresh disposable `construction_p08_restore_test` database. All 29 tables/4736 rows matched the application database by per-table counts and ordered serialized-row hashes. Only the temporary database was dropped. This was an isolated database restore and media-content verification, not a destructive application restore or production media extraction. The temporary backup/log copies were later deleted at the user's disk-cleanup request.

The hardened script validates full dump SQL generation without executing it, gzip EOF/CRC and safe tar paths/types, hashes/fsyncs files and atomically publishes a matched pair. It rejects nonempty/symlink destinations and recovers only previously running writers on failures/signals. Twenty-two dedicated failure/recovery cases passed. Restore remains manual and explicit.

## Local release and resource handling

The configured GitHub Actions workflow uses read-only repository permissions, same-ref cancellation and a 45-minute bound around local Docker checks. **Hosted CI was not executed.** No benchmark upload, cloud storage integration or remote deployment is configured. Security evidence consists of targeted regressions/configuration/runtime gates; no full penetration test or dependency-advisory audit is claimed.

All data remains in the four named PostgreSQL/media/Redis/model-weight volumes and the retained private `.env`. Shutdown uses Compose down without `-v`. The temporary browser image and all 34 resumption build-cache records were removed after verification; all 22 older unrelated cache records were retained. Core runtime images remain for the next startup. Only small sanitized final case-study JSON/PNG evidence is retained locally; prior large caches/logs were removed. No unrelated host development servers are stopped. P09 has not been started.
