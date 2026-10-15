#!/bin/sh
set -eu
umask 077
demo_repo_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
demo_receipt_dir=${DEMO_RECEIPT_DIR:-${TMPDIR:-/tmp}/construction-ai-demo}
mkdir -p "$demo_receipt_dir"
chmod 700 "$demo_receipt_dir"
printf 'Credential-free demo receipts: %s\n' "$demo_receipt_dir"
cd "$demo_repo_dir"
exec docker compose run --rm --no-deps \
  --user "$(id -u):$(id -g)" \
  -e DEMO_EMAIL -e DEMO_PASSWORD \
  -v "$demo_repo_dir/fixtures:/fixtures:ro" \
  -v "$demo_receipt_dir:/receipts" \
  api python scripts/seed_demo.py "$@"
