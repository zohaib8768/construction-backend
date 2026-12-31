#!/bin/sh
set -eu
usage() {
    printf 'Usage: %s [--follow] [--tail N] [--since TIME] [--until TIME] [service ...]\n' "$0"
    printf '%s\n' \
        'Show recent log lines per container with timestamps and no color.' \
        'Use --follow before service names to stream new log lines.' \
        'Use --tail N before service names for 0 to 1000 lines. Default: 100.' \
        'Use --follow --tail 0 to stream new lines without replaying earlier logs.' \
        'Use --since TIME for a timestamp or a recent duration such as 15m.' \
        'Use --until TIME to show logs before that time.' \
        'By default, include services from all Compose profiles.' \
        'Use -h or --help alone to show this help without Docker.'
}
usage_error() {
    usage >&2
    exit 2
}

follow=
line_count=
since=
until=
case "$#:${1-}" in
    1:-h|1:--help)
        usage
        exit 0
        ;;
esac

while [ "$#" -gt 0 ]; do
    case "$1" in
        --follow)
            [ -z "$follow" ] || usage_error
            follow=1
            shift
            ;;
        --tail)
            [ -z "$line_count" ] || usage_error
            line_count="${2-}"
            case "$line_count" in
                ""|0?*|*[!0123456789]*|?????*) usage_error ;;
            esac
            [ "$line_count" -le 1000 ] || usage_error
            shift 2
            ;;
        --since|--until)
            cutoff="${2-}"
            case "$cutoff" in
                ""|-*) usage_error ;;
            esac
            if [ "$1" = "--since" ]; then
                [ -z "$since" ] || usage_error
                since=$cutoff
            else
                [ -z "$until" ] || usage_error
                until=$cutoff
            fi
            shift 2
            ;;
        *) break ;;
    esac
done
# After the optional flags, only service names are accepted.
for service do
    case "$service" in
        ""|-*)
            usage_error
            ;;
    esac
done
# Resolve this checkout even when invoked from another working directory.
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
if [ -n "$until" ]; then
    set -- "--until=$until" "$@"
fi
if [ -n "$since" ]; then
    set -- "--since=$since" "$@"
fi
if [ -n "$follow" ]; then
    set -- --follow "$@"
fi
exec docker compose --profile '*' logs --no-color --timestamps "--tail=${line_count:-100}" "$@"
