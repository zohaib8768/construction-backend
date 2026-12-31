#!/bin/sh
set -eu

repo_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
temp_dir=$(mktemp -d)
trap 'rm -rf "$temp_dir"' 0
trap 'exit 1' HUP INT TERM

# Capture Docker invocations so the check needs no Docker installation or daemon.
cat > "$temp_dir/docker" <<'STUB'
#!/bin/sh
printf '%s\n' "$(pwd -P)" "$@" > "$COMPOSE_HELPER_TRACE"
STUB
chmod +x "$temp_dir/docker"
PATH="$temp_dir:$PATH"
COMPOSE_HELPER_TRACE="$temp_dir/trace"
export PATH COMPOSE_HELPER_TRACE
cd "$temp_dir"

expect_call() {
    expected=$1
    script=$2
    shift 2
    : > "$COMPOSE_HELPER_TRACE"
    "$repo_dir/scripts/$script" "$@"
    if ! printf '%s\n' "$repo_dir" "$expected" | diff -u - "$COMPOSE_HELPER_TRACE"; then
        printf 'Unexpected Docker call from %s %s\n' "$script" "$*" >&2
        exit 1
    fi
}

expect_local() {
    expected_status=$1
    script=$2
    shift 2
    : > "$COMPOSE_HELPER_TRACE"
    status=0
    output=$("$repo_dir/scripts/$script" "$@" 2>&1) || status=$?
    if [ "$status" -ne "$expected_status" ] || [ -s "$COMPOSE_HELPER_TRACE" ]; then
        printf 'Unexpected result from %s %s\n%s\n' "$script" "$*" "$output" >&2
        exit 1
    fi
    case "$output" in
        Usage:*) ;;
        *) printf 'Missing usage output from %s\n' "$script" >&2; exit 1 ;;
    esac
}

profile_command=$(printf '%s\n' compose --profile '*')
logs_command=$(printf '%s\n' "$profile_command" logs --no-color --timestamps)

expect_call "$(printf '%s\n' "$profile_command" config --quiet)" check-compose.sh
expect_call "$(printf '%s\n' "$profile_command" config --services)" check-compose.sh --services
expect_call "$(printf '%s\n' "$profile_command" config --profiles)" check-compose.sh --profiles
expect_call "$(printf '%s\n' "$profile_command" config --images)" check-compose.sh --images
expect_call "$(printf '%s\n' "$profile_command" config --networks)" check-compose.sh --networks
expect_call "$(printf '%s\n' "$profile_command" config --volumes)" check-compose.sh --volumes
expect_call "$(printf '%s\n' "$profile_command" ps --all)" status.sh
expect_call "$(printf '%s\n' "$profile_command" ps --status running)" status.sh --running
expect_call "$(printf '%s\n' "$profile_command" ps --all --services)" status.sh --services
expect_call "$(printf '%s\n' "$profile_command" ps --status running --services)" \
    status.sh --running --services
expect_call "$(printf '%s\n' "$profile_command" ps --status running --services)" \
    status.sh --services --running
expect_call "$(printf '%s\n' "$profile_command" ps --all api)" \
    status.sh api
expect_call "$(printf '%s\n' "$profile_command" ps --status running --services api postgres)" \
    status.sh --running --services api postgres
expect_call "$(printf '%s\n' "$logs_command" --tail=100)" logs.sh
expect_call "$(printf '%s\n' "$logs_command" --tail=20 --since=15m api)" \
    logs.sh --since 15m --tail 20 api
expect_call "$(printf '%s\n' "$logs_command" --tail=100 --until=5m api)" \
    logs.sh --until 5m api
expect_call "$(printf '%s\n' "$logs_command" --tail=20 --since=15m --until=5m api)" \
    logs.sh --until 5m --since 15m --tail 20 api
expect_call "$(printf '%s\n' "$logs_command" --tail=20 --follow --since=15m api)" \
    logs.sh --tail 20 --follow --since 15m api
expect_call "$(printf '%s\n' "$logs_command" --tail=0 --follow api)" \
    logs.sh --follow --tail 0 api
expect_local 0 status.sh --help
expect_local 0 logs.sh --help
expect_local 0 check-compose.sh --help
expect_local 2 check-compose.sh --unknown
expect_local 2 check-compose.sh --profiles --services
expect_local 2 check-compose.sh --images --services
expect_local 2 check-compose.sh --networks --volumes
expect_local 2 status.sh --running --all
expect_local 2 status.sh --services --services
expect_local 2 status.sh --services --help
expect_local 2 status.sh api --running
expect_local 2 status.sh ""
expect_local 2 logs.sh --since --follow
expect_local 2 logs.sh --follow --follow
expect_local 2 logs.sh --tail 00
expect_local 2 logs.sh --tail 1001
expect_local 2 logs.sh api --follow
expect_local 2 logs.sh --until
expect_local 2 logs.sh --until 5m --until 3m
expect_local 2 logs.sh api --until 5m

printf '%s\n' 'Compose helper checks passed.'
