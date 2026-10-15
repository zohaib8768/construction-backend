# Explicit synthetic case study

These invented inputs are an opt-in local demonstration, not startup seeds, market prices, validated productivity or a construction programme. `manifest.json` pins exact CSV bytes with SHA256 and declares every concept, mapping, exclusion, addition, calendar, productivity rule and alternative. No IFC or AI output is fabricated.

With a running Docker Compose stack, run from the repository root:

```sh
./scripts/seed-demo.sh --email your-account@example.com
```

Use an existing organization administrator. Enter its password at the hidden prompt, or supply `DEMO_PASSWORD` through your own secret-handling environment. For a fresh organization/account, add `--register` and choose a new email/password; there is no default account or password. The wrapper starts a short-lived API-image CLI with read-only fixtures. It does not rebuild the image or change configuration. After pulling repository changes, the normal `docker compose up --build -d --wait` must have built the API image containing the CLI.

Every creation run makes a new labeled project. It performs authenticated public HTTP creates only, never overwrites or deletes existing records, and never approves, applies, purchases or invokes AI. A failure may leave the successfully created subset; its credential-free receipt retains those IDs. Fix the underlying issue and explicitly create another fresh project, or remove an unwanted partial project yourself through the normal UI. No automatic repair occurs.

The baseline has 160 m² GFA, 32 m³ slab volume, PKR 960,000.00 direct priced scope and PKR 1,104,000.00 after independently based 10% overhead and 5% tax. Footprint and gross envelope wall area are explicitly excluded from pricing. Activity C deliberately has a blank CSV duration and an explicit GFA/30 m² per workday rule: its six days produce an 11-workday project finishing 2026-10-30. The 12 m width alternative has 192 m² GFA, 38.4 m³ slab volume, PKR 1,324,800.00 priced subtotal and a PKR 220,800.00 (20%) delta. C becomes seven days; the project is 12 workdays, finishing 2026-11-02. The saved baseline remains unchanged. None of these figures is a whole-project budget or structural claim.

Receipts are written to `${DEMO_RECEIPT_DIR:-${TMPDIR:-/tmp}/construction-ai-demo}` on the host. They contain source IDs/hashes, fixture digest, actual HTTP timings, expected benchmark literals and project/report URLs, with no email/password/cookies. Existing receipts are never replaced. To verify one again without domain writes, pass its filename under the mounted `/receipts` directory and a new output filename:

```sh
./scripts/seed-demo.sh --email your-account@example.com \
  --reuse /receipts/demo-PRIOR-UUID.json \
  --output /receipts/verification-NEW-NAME.json
```

The reuse path logs in, then performs GETs only. Missing permissions, modified/missing sources, wrong fixture hashes and incomplete receipts fail explicitly. A new successful verification receipt can also be verified again. Browser cookies are separate: sign into the normal UI with the same account before opening printed URLs. Use `--web-url` and `--origin` for explicitly configured alternate local ports.

IFC imports and revision reviews remain manual through the printed project links; use the separately attributed IFC/revision fixtures if needed. Optional local AI is enabled and invoked separately by a human. No provider download or inference is part of this command.
