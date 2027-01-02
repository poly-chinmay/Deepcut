#!/bin/sh
# Restores the database as it was at one moment into a new one beside the old one, and looks whether it is whole.
# The old one isn't touched, and Deepcut goes on using it. docs/deploy.md says how to change over, or how to clear up after a drill.
#   infra/restore.sh us-east-1 deepcut-restored latest
#   infra/restore.sh us-east-1 deepcut-restored 2027-01-31T14:05:00Z
set -eu
[ $# = 3 ] || { echo "usage: infra/restore.sh REGION NEW-NAME latest|TIME" >&2; exit 2; }
region=$1 new=$2 moment=$3
cd "$(dirname "$0")"
out() { terraform output -json "$1" | python3 -c 'import json, sys; print(json.load(sys.stdin)[sys.argv[1]])' "$2"; }
if [ "$moment" = latest ]; then when=--use-latest-restorable-time; else when="--restore-time=$moment"; fi

# The second one costs about as much as the first for as long as it is there.
aws rds restore-db-instance-to-point-in-time --region "$region" "$when" \
  --source-db-instance-identifier "$(out database name)" --target-db-instance-identifier "$new" \
  --db-subnet-group-name "$(out database subnets)" --vpc-security-group-ids "$(out database group)" --db-parameter-group-name "$(out database parameters)" \
  --no-publicly-accessible --copy-tags-to-snapshot --deletion-protection --backup-retention-period 7 \
  --manage-master-user-password --master-user-secret-kms-key-id "$(out database key)" > /dev/null
echo "Restoring. This takes 10 minutes or more."
aws rds wait db-instance-available --region "$region" --db-instance-identifier "$new"
address=$(aws rds describe-db-instances --region "$region" --db-instance-identifier "$new" --query 'DBInstances[0].Endpoint.Address' --output text)

# Nobody outside can reach it, so the container of migrate looks, as the worker, which can't see anything personal. Of the people it
# tells only about how many there are, from the database's own notes.
overrides=$(python3 - "$address" <<'PY'
import json, sys
look = """
import os, psycopg
with psycopg.connect(host=os.environ["LOOK_AT"], dbname="deepcut", user="deepcut_worker", password=os.environ["WORKER_DB_PASSWORD"], sslmode="verify-full", sslrootcert="/run/deepcut/ca.crt") as db:
    videos = db.execute("SELECT count(*) FROM videos").fetchone()[0]
    newest = db.execute("SELECT to_timestamp(max(at)) FROM searches").fetchone()[0]
    people = db.execute("SELECT reltuples::bigint FROM pg_class WHERE oid = 'people'::regclass").fetchone()[0]
    print(f"Restored: {videos} videos, last collected {newest}, about {people} people", flush=True)
    raise SystemExit(0 if videos else 1)
"""
start = "umask 077; printf '%s\\n' \"$CA\" > /run/deepcut/ca.crt; exec python -c \"$LOOK\""
print(json.dumps({"containerOverrides": [{"name": "migrate", "command": [start], "environment": [{"name": "LOOK_AT", "value": sys.argv[1]}, {"name": "LOOK", "value": look}]}]}))
PY
)
cluster=$(out migrate cluster)
task=$(aws ecs run-task --region "$region" --launch-type FARGATE --cluster "$cluster" --task-definition "$(out tasks migrate)" --network-configuration "$(out migrate network)" --overrides "$overrides" --query 'tasks[0].taskArn' --output text)
aws ecs wait tasks-stopped --region "$region" --cluster "$cluster" --tasks "$task"
code=$(aws ecs describe-tasks --region "$region" --cluster "$cluster" --tasks "$task" --query 'tasks[0].containers[0].exitCode' --output text)
aws logs tail /deepcut/migrate --region "$region" --since 10m --format short | grep Restored || true
[ "$code" = 0 ] || { echo "$new is there, but it didn't pass the check ($code). Its log is /deepcut/migrate." >&2; exit 1; }
echo "$new is whole. Deepcut still uses $(out database name)."
