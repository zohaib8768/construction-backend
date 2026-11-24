#!/bin/sh
set -eu
usage() {
    printf 'Usage: %s [service ...]\n' "$0"
    printf '%s\n' \
        'Show the latest 100 log lines per container with timestamps and no color.' \
        'Only service names are accepted; output does not follow new logs.' \
        'Default: all services in this Compose project.' \
        'Use -h or --help alone to show this help without Docker.'
}
case "${1-}" in
    -h|--help)
        if [ "$#" -eq 1 ]; then
            usage
            exit 0
        fi
        usage >&2
        exit 2
        ;;
esac
# Resolve this checkout even when invoked from another working directory.
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
# Only service names are accepted; inspection stays bounded and never follows.
for service do
    case "$service" in
        ""|-*)
            usage >&2
            exit 2
            ;;
    esac
done
exec docker compose logs --no-color --timestamps --tail=100 "$@"
