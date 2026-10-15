#!/bin/sh
set -eu
umask 077
directory="${1:-backups/$(date +%Y%m%d-%H%M%S)}"
if [ "$#" -gt 1 ]; then
    echo "Usage: $0 [new-or-empty-destination]" >&2
    exit 2
fi
command -v python3 >/dev/null
command -v docker >/dev/null

# A sibling directory allows atomic publication of the validated pair. Never
# open or truncate files in a pre-existing backup, including hidden files.
staging="$(python3 - "$directory" <<'PY'
import os
import sys
import tempfile
from pathlib import Path

destination = Path(sys.argv[1]).absolute()
if destination.is_symlink() or (
    destination.exists()
    and (not destination.is_dir() or any(destination.iterdir()))
):
    sys.exit("Backup destination must be absent or an empty directory, not a symlink")
destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
print(tempfile.mkdtemp(prefix=".backup-stage-", dir=destination.parent))
PY
)"
running_writers=""
recover_writers=0
cleanup() {
    status=$?
    trap - EXIT HUP INT TERM
    if [ "$recover_writers" -eq 1 ]; then
        # Values come only from the fixed service allowlist below.
        if ! docker compose start $running_writers; then
            echo "Backup writer recovery failed; restart these services: $running_writers" >&2
            status=1
        fi
    fi
    if [ -n "$staging" ]; then
        rm -rf -- "$staging"
    fi
    exit "$status"
}
# Install recovery before attempting stop: even a partially failed stop must
# restore the services that were running, without starting previously idle ones.
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
services="$(docker compose ps --status running --services)"
for service in $services; do
    case "$service" in
        api|worker) running_writers="$running_writers $service" ;;
    esac
done
if [ -n "$running_writers" ]; then
    recover_writers=1
    docker compose stop $running_writers
fi
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$staging/database.dump"
docker compose run --rm -T --no-deps api tar -czf - -C /app/data media > "$staging/media.tar.gz"
# This reads the custom-format dump without connecting to or changing a DB.
docker compose exec -T postgres pg_restore --list < "$staging/database.dump" > /dev/null
# Listing alone can accept a truncated data section. Read/decompress every dump
# entry into a discarded SQL script; no connection or SQL execution occurs.
docker compose exec -T postgres pg_restore --exit-on-error --file=/dev/null < "$staging/database.dump"
python3 - "$staging" "$directory" <<'PY'
import hashlib
import gzip
import os
import sys
import tarfile
from pathlib import Path, PurePosixPath

staging, destination = (Path(value).absolute() for value in sys.argv[1:])
names = ("database.dump", "media.tar.gz")
def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as content:
        for chunk in iter(lambda: content.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()

for name in names:
    if not (staging / name).stat().st_size:
        sys.exit(f"Backup validation failed: empty {name}")
# Read gzip to EOF so CRC/truncated trailer failures cannot hide beyond tar's
# end-of-archive blocks, then validate the listing without extracting files.
with gzip.open(staging / "media.tar.gz", "rb") as compressed:
    while compressed.read(1024 * 1024):
        pass
with tarfile.open(staging / "media.tar.gz", "r:gz") as archive:
    members = archive.getmembers()
    if not members:
        sys.exit("Backup validation failed: empty media archive")
    for member in members:
        path = PurePosixPath(member.name)
        if path.is_absolute() or ".." in path.parts or not path.parts or path.parts[0] != "media":
            sys.exit("Backup validation failed: archive outside media directory")
        if member.issym() or member.islnk() or not (member.isfile() or member.isdir()):
            sys.exit("Backup validation failed: unsupported archive entry")
        if member.isfile():
            with archive.extractfile(member) as content:
                while content.read(1024 * 1024):
                    pass
digests = {name: digest(staging / name) for name in names}
manifest = staging / "SHA256SUMS"
manifest.write_text("".join(f"{digests[name]}  {name}\n" for name in names), encoding="ascii")
for path in (*[staging / name for name in names], manifest):
    os.chmod(path, 0o600)
    with path.open("rb") as content:
        os.fsync(content.fileno())
# Recheck the persisted bytes against the manifest before making them visible.
for line in manifest.read_text(encoding="ascii").splitlines():
    expected, name = line.split("  ", 1)
    if digest(staging / name) != expected:
        sys.exit("Backup validation failed: checksum mismatch")
# POSIX directory rename is atomic, accepts an empty destination directory and
# refuses a nonempty destination that appeared during capture. It never merges
# files into or overwrites an existing complete backup.
if destination.is_symlink():
    sys.exit("Backup destination became a symlink during capture")
os.rename(staging, destination)
PY
staging=""
echo "Validated database/media backup published to $directory (SHA256SUMS included)."
