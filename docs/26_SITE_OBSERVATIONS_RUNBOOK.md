# SiteTwin photo observations and review

> Repository layout note: recorded verification commands/results and `apps/api`/`apps/web` paths below belong to the previous workspace layout. They are preserved as historical evidence, not fresh validation of the standalone split. Current backend paths, separate frontend startup/checks and split verification are documented in [repository layout](33_REPOSITORY_LAYOUT.md).

Status: P09.1 complete locally, 2026-10-15. Executed acceptance belongs in [verification](25_P09_SITE_OBSERVATIONS_VERIFICATION.md).

This first SiteTwin slice retains photographic evidence and human-authored observations. It does not analyze images, measure completion, align a photo to BIM or change a model, estimate, schedule or scenario. Capture time/location are supplied by the uploader and remain unverified declarations. A reviewer verifies or rejects the saved statement against its evidence; no engineering or construction-progress certification follows.

## Local preparation

Retain the private `.env` and existing PostgreSQL/media volumes. Start using `docker compose up --build`; optional AI is unnecessary. Choose a project and open **Site observations** from its overview. Only use images you are authorized to retain. Original files can contain sensitive EXIF/GPS or other metadata; authorized source downloads preserve original bytes while browser previews discard source metadata.

For a synthetic demonstration, explicitly select `fixtures/site-observations/synthetic-grid.png` and declare demonstration data. The generated checkerboard depicts no actual site/person/work. Enter clearly invented capture metadata and observations. Never represent this fixture as a real photograph, construction progress or a trained vision result. Normal startup imports nothing.

## Expected workflow

An editor, manager or admin selects a bounded JPEG/PNG and explicitly supplies a timezone-aware timestamp, location, description and data classification. One save publishes the photo and manual observation together. Inspect the saved source hash and sanitized preview afterward. Corrections require another photo/observation upload; earlier evidence remains immutable. Reviewers, managers and admins can append a comment, verification or rejection; verification requires explicit confirmation. Concurrent review submissions must refresh on a stale-history conflict. Comments retain the preceding review status. Every record and file remains scoped to the current project permissions. Review records pin the retained photo hashes; submitting a review does not perform a new filesystem scan. Photo downloads independently check the retained file size and hash and fail closed on missing or changed bytes.

## Limits and provenance

The source must be a genuine single-frame JPEG or PNG, at most the smaller of `MAX_UPLOAD_BYTES` and 5 MiB, at most 4096 pixels per side and 12 million pixels total. The declared media type must match decoded content. Corrupt, animated, unsupported and oversize files are rejected. Canonical PNG preview output is independently bounded to 32 MiB; an image within the source/pixel bounds can still be rejected if conversion exceeds that output limit. Only one upload/decoder is admitted per API process; a concurrent request receives 429 and can be retried after the active request completes. The supplied Linux Docker sandbox requires Landlock ABI >=3 and libseccomp2. The isolated child has 10 CPU seconds, 15 wall-clock seconds, 512 MiB address space, 32 open descriptors and a 32 MiB output-file bound; unsupported isolation fails closed. The child receives no application/database secrets or network access. Antivirus scanning is unavailable. Each project accepts at most 200 immutable observations and each observation at most 500 reviews.

Capture input is a timestamp such as `2026-10-15T09:30:00+05:00` or `2026-10-15T04:30:00Z`. Timezone is explicit; no browser or EXIF timezone is guessed. API storage normalizes to UTC. Location is 1–200 single-line characters, description and review comment 1–2000. The synthetic classification must be deliberately chosen; no preset classification, capture time or observation is saved silently.

Source and preview hashes identify the two retained byte sequences. The observation content hash identifies its frozen metadata/provenance; current review status and latest-review pointers are derived separately. Every review retains the observation hash and prior-review ID/hash. Comments preserve status; `verify` requires explicit human confirmation, while `reject` records a contrary review. On conflict, refresh the review chain and reconfirm verification; typed text should remain available. These decisions do not change any model, price, activity or scenario.

## Persistence and recovery

Use the existing paired PostgreSQL/media backup procedure in [local operations](14_P00_OPERATIONS.md). `docker compose down` preserves data; avoid `down -v`. Correcting a statement uses a new observation rather than an update or migration rollback. Current access protects every saved record and image. Whole-project deletion removes metadata under normal authorization and retains private files according to the existing explicit retention policy. Do not delete volumes as demo cleanup.

Migration `c19f0e74a2b1` follows `258470ad9b63`. Back up PostgreSQL and media together and stop API/worker writers before rollback. Using the retained application image, `docker compose run --no-deps --rm migrate alembic downgrade 258470ad9b63` removes SiteTwin observations/reviews and their guards; prior domain rows and original private files remain. Restore the paired backup if the removed evidence is needed. Upgrade again with `docker compose run --no-deps --rm migrate alembic upgrade head` before restarting the current application. Never use schema rollback to correct a statement. Executed checks are recorded in verification. P09.2 vision/model registration, predictive training and IFC editing remain later slices.
