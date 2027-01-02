#!/bin/sh
# Every 5 minutes, from a timer: looks for what needs a person, and leaves it in state/watch/trouble. Then https://DOMAIN/up answers 503,
# and the service that watches it from outside rings the phone. `deepcut status` shows what it is.
set -u
cd "$(dirname "$0")/.." || exit
watch=${WATCH:-state/watch}
found=$(
    used=$(df -P . | awk 'NR == 2 { print $5 + 0 }')
    [ "$used" -lt 85 ] || echo "The disk is $used% full."
    began=$(find .env -mmin +1560 2>/dev/null)                                       # a new server has no backup yet
    [ -z "$began" ] || [ -n "$(find backups -name '*.dump' -mmin -1560 2>/dev/null)" ] || echo "There is no backup from the last 26 hours."
    [ ! -e state/backup-failed ] || echo "The last backup failed: journalctl -u deepcut-backup"
    for part in edge api worker postgres pgbouncer redis certificate; do
        ids=$(docker compose ps -q "$part" 2>/dev/null)
        [ -n "$ids" ] || { echo "$part is not running."; continue; }
        # shellcheck disable=SC2086  # several ids
        docker inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}' $ids | grep -qE '^(restarting|exited|dead|paused)|unhealthy' && echo "$part is not well."
    done
    sql() { docker compose exec -T postgres psql -U deepcut_owner -qAt -d deepcut -c "$1" 2>/dev/null; }
    late=$(sql "SELECT count(*) FROM jobs WHERE kind = 'mail' AND (state = 'failed' AND added_at > unix_now() - 3600 OR state = 'waiting' AND added_at < unix_now() - 300)")
    [ "${late:-0}" = 0 ] || echo "$late mails with codes did not go out in the last hour."
    docker compose logs --since 10m --no-log-prefix api 2>/dev/null | grep -q '"too_many_codes"' && echo "Very many codes were asked for. Someone may be flooding: deepcut logs"
    ends() { docker compose exec -T edge sh -c "openssl x509 -checkend $2 -noout -in $1 || echo soon" 2>/dev/null | grep -q soon; }
    ends /tmp/tls.crt 1209600 && echo "The certificate for the website ends within 14 days: docker compose logs certificate"
    [ -z "$(find .env -mmin +60)" ] || ! docker compose exec -T edge openssl x509 -noout -issuer -in /tmp/tls.crt 2>/dev/null | grep -q "on this machine" ||
        echo "There is no certificate from Let's Encrypt yet, so browsers warn: docker compose logs certificate"
    ends /run/deepcut/ca.crt 2592000 && echo "The certificates between the parts end within 30 days, see docs/trial.md."
    true
)
if [ -n "$found" ]; then echo "$found" > "$watch/new" && chmod 644 "$watch/new" && mv "$watch/new" "$watch/trouble"; echo "$found"
else rm -f "$watch/trouble"; fi
