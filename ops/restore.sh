#!/bin/sh
# Puts a backup back:  ops/restore.sh backups/<file>.dump [--switch] [--erased <file>]
# It goes into a new database beside the running one, which goes on untouched, and its numbers are shown next to today's.
# --switch: also use it from now on. Deepcut is closed meanwhile, and what people did since the backup is gone.
# --sign-out: everybody has to sign in again. For when the running database is lost, because then nobody knows who signed out since the backup.
# --erased: a file with ids of deleted accounts, one a line, for when the running database is lost. They are in the logs: {"erased": "<id>"}
set -eu
cd "$(dirname "$0")/.."
file=$1; shift
switch=; out=; erased=/dev/null
while [ $# -gt 0 ]; do case $1 in --switch) switch=1;; --sign-out) out=1;; --erased) erased=$2; shift;; *) echo "What is $1?" >&2; exit 2;; esac; shift; done
if [ ! -s "$file" ] || [ ! -r "$erased" ]; then echo "Can't read $file or $erased." >&2; exit 2; fi
psql() { docker compose exec -T postgres psql -U deepcut_owner -v ON_ERROR_STOP=1 -qAt "$@"; }
ids() { grep -Eio '[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}' || true; }

if [ -n "$switch" ]; then
    docker compose stop api worker pgbouncer
    trap '[ $? = 0 ] || echo "That did not work. The old database is unchanged. To open Deepcut with it again: docker compose start pgbouncer api worker" >&2' EXIT
fi
# A new server doesn't have the roles yet, and the backup gives them rights. Their passwords come from migrate.
for role in deepcut_api deepcut_worker; do psql -d postgres -c "DO \$\$ BEGIN CREATE ROLE $role LOGIN NOSUPERUSER NOBYPASSRLS; EXCEPTION WHEN duplicate_object THEN NULL; END \$\$"; done
psql -d postgres -c 'DROP DATABASE IF EXISTS deepcut_restored' -c 'CREATE DATABASE deepcut_restored'
docker compose exec -T postgres pg_restore -U deepcut_owner -d deepcut_restored --exit-on-error --single-transaction < "$file"

# People who deleted their account after the backup was made stay deleted.
has() { [ "$(psql -d "$1" -c "SELECT to_regclass('$2') IS NOT NULL")" = t ]; }
again=$( { ids < "$erased"; if has deepcut erased; then psql -d deepcut -c 'SELECT id FROM erased'; fi; } | sort -u)
for id in $again; do echo "DELETE FROM people WHERE id = '$id';"; done | psql -d deepcut_restored
# So do sessions that were ended since, such as the one of a stolen phone.
if [ -n "$out" ]; then psql -d deepcut_restored -c 'DELETE FROM sessions'
elif has deepcut sessions; then { echo "DELETE FROM sessions WHERE NOT id = ANY ('{"; psql -d deepcut -c "SELECT string_agg(id::text, ',') FROM sessions"; echo "}'::uuid[]);"; } | psql -d deepcut_restored; fi
# What was removed or allowed since stays that way.
removed=; if has deepcut removed; then removed=$(psql -d deepcut -c 'SELECT id FROM removed WHERE channel IS NULL'); fi

# The computer that sends the videos sees a new library then, and sends again what came after the backup.
psql -d deepcut_restored -c "UPDATE kv SET value = (value::jsonb || jsonb_build_object('id', md5(random()::text), 'batches', '[]'::jsonb))::text WHERE key = 'received'"

echo "                 today   restored"
for table in people sessions ratings saved watched personal_kv my_topics videos; do
    now=-; if has deepcut $table; then now=$(psql -d deepcut -c "SELECT count(*) FROM $table"); fi
    printf '%-12s %9s  %9s\n' $table "$now" "$(psql -d deepcut_restored -c "SELECT count(*) FROM $table")"
done
open=$(psql -d deepcut_restored -c "SELECT count(*) FROM pg_policies p JOIN pg_class c ON c.relname = p.tablename WHERE c.relrowsecurity AND c.relname IN ('people', 'ratings', 'saved', 'watched', 'personal_kv')")
[ "$open" -ge 5 ] || { echo "The walls between people are missing in this backup." >&2; exit 1; }
if [ -z "$switch" ]; then
    echo "It is in the database deepcut_restored, and nothing uses it. To use it, run this again with --switch. To forget it:"
    echo "  docker compose exec postgres dropdb -U deepcut_owner deepcut_restored"
    exit 0
fi
old=deepcut_before_$(date -u +%Y%m%d%H%M%S)
psql -d postgres --single-transaction -c "ALTER DATABASE deepcut RENAME TO $old" -c 'ALTER DATABASE deepcut_restored RENAME TO deepcut'
trap '[ $? = 0 ] || echo "The backup is in place, but Deepcut did not start with it. The old database is $old. Look at: docker compose logs migrate api worker" >&2' EXIT
docker compose run --rm -T migrate                       # the tables of this release, if the backup is older
if has "$old" removed; then
    psql -d deepcut -c 'DELETE FROM removed'
    # shellcheck disable=SC2086  # several ids
    [ -z "$removed" ] || docker compose run --rm -T migrate python -m hosted.support remove $removed > /dev/null
fi
docker compose up -d --no-deps --no-build --no-recreate --wait pgbouncer api worker      # older versions of compose have no start --wait
echo "Deepcut runs with the backup. The old database is still there, with people's data, so delete it within 7 days:"
echo "  docker compose exec postgres dropdb -U deepcut_owner $old"
