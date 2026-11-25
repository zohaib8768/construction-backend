#!/bin/sh
set -eu
usage() {
    printf 'Usage: %s [--tail N] [service ...]\n' "$0"
    printf '%s\n' \
        'Show recent log lines per container with timestamps and no color.' \
        'Use --tail N before service names for 1 to 1000 lines. Default: 100.' \
        'Default: all services in this Compose project.' \
        'Use -h or --help alone to show this help without Docker.'
}
usage_error() {
    usage >&2
    exit 2
}

line_count=100
case "${1-}" in
    -h|--help)
        if [ "$#" -eq 1 ]; then
            usage
            exit 0
        fi
        usage_error
        ;;
    --tail)
        line_count="${2-}"
        case "$line_count" in
            ""|0*|*[!0123456789]*|?????*) usage_error ;;
        esac
        [ "$line_count" -le 1000 ] || usage_error
        shift 2
        ;;
esac
# After the optional line count, only service names are accepted.
for service do
    case "$service" in
        ""|-*)
            usage_error
            ;;
    esac
done
# Resolve this checkout even when invoked from another working directory.
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
exec docker compose logs --no-color --timestamps "--tail=$line_count" "$@"
