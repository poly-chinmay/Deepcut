#!/bin/sh
# Makes a backup of the database in backups/, and deletes those of 7 days and older, as the privacy page promises.
# For the setup of compose.yaml. In the cloud the database service does this, see docs/deploy.md.
set -eu
cd "$(dirname "$0")/.."
umask 077
mkdir -p backups
file=backups/$(date -u +%Y-%m-%dT%H%M%SZ).dump
trap 'rm -f "$file.part"' EXIT
docker compose exec -T postgres pg_dump -U deepcut_owner -Fc deepcut > "$file.part"
docker compose exec -T postgres pg_restore --list < "$file.part" > /dev/null        # it can be read to its end
mv "$file.part" "$file"
find backups -name '*.dump' -mmin +10079 -delete
echo "$file"
